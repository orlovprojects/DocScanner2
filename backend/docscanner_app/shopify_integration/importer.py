"""Shopify užsakymai ir grąžinimai -> išrašytos SF ir kreditinės."""
import hashlib
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ..models import (
    Counterparty, CreditUsageLog, CustomUser, Invoice, InvoiceLineItem, InvoiceSeries,
    InvoiceSettings, Product,
)
from . import mapper
from .buyer_vat import buyer_countries, find_candidates, is_vat_format
from .client import ShopifyAuthError, ShopifyError, graphql
from .mapper import Review
from .payments import create_payments
from .models import ShopifyDocument, ShopifyStore, ShopifySync
from .queries import ORDERS_BY_ID, ORDERS_LIGHT, OrderLoader
from .texts import country_name, text

logger = logging.getLogger("docscanner_app")

CREDIT_COST = Decimal("0.80")       # už kiekvieną sukurtą dokumentą
DETAILS_LIMIT = 100                 # tiek įspėjimų saugoma prie vieno sinchronizavimo
SHOPIFY_HISTORY_DAYS = 60           # senesnių užsakymų Shopify nerodo be read_all_orders
VILNIUS = ZoneInfo("Europe/Vilnius")

SELLER_COPY = (
    "seller_name", "seller_name_normalized", "seller_id", "seller_vat_code", "seller_address",
    "seller_country", "seller_country_iso", "seller_phone", "seller_email", "seller_bank_name",
    "seller_iban", "seller_swift", "seller_is_person",
)
BUYER_COPY = (
    "buyer_counterparty_id", "buyer_id_programoje", "buyer_name", "buyer_name_normalized",
    "buyer_id", "buyer_vat_code", "buyer_address", "buyer_country", "buyer_country_iso",
    "buyer_is_person", "buyer_vat_val", "buyer_delivery_address", "buyer_email",
)


class NoCredits(Exception):
    pass


def legacy_id(gid):
    return gid.rsplit("/", 1)[-1]


def local_date(value):
    return parse_datetime(value).astimezone(VILNIUS).date()


def paid_at(order):
    """Kada užsakymas apmokėtas."""
    times = [
        t["processedAt"] for t in order["transactions"]
        if t["kind"] in ("SALE", "CAPTURE") and t["status"] == "SUCCESS" and t["processedAt"]
    ]
    return max(times) if times else order["processedAt"]


# ────────────────────────────────────────────────────────────
# Kas nauja Shopify
# ────────────────────────────────────────────────────────────

def _utc(value):
    return f"{value.astimezone(ZoneInfo('UTC')):%Y-%m-%dT%H:%M:%SZ}"


def _light_orders(store, date_from=None, date_to=None):
    """
    Shopify neleidžia filtruoti pagal apmokėjimo ar grąžinimo datą, todėl prašome platesnio
    rato: pasikeitę nuo pradžios ir sukurti iki pabaigos. Tikslias datas atrenka discover().
    """
    if store.is_etsy:
        from .etsy import load_orders

        yield from load_orders(store)
        return
    if store.is_woo:
        from .woo import load_orders

        yield from load_orders(store, date_from, date_to)
        return

    start = date_from or store.import_from or (timezone.localdate() - timedelta(days=SHOPIFY_HISTORY_DAYS))
    since = datetime.combine(start, time.min, VILNIUS)
    if not date_from and store.scan_from:
        since = store.scan_from
    query = f"updated_at:>='{_utc(since)}'"
    if date_to:
        query += f" AND created_at:<'{_utc(datetime.combine(date_to + timedelta(days=1), time.min, VILNIUS))}'"
    after, seen = None, set()
    while True:
        page = graphql(store, ORDERS_LIGHT, {"query": query, "after": after})["orders"]
        for o in page["nodes"]:
            seen.add(o["id"])
            yield o
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]

    # Anksčiau neužbaigti: tikrinami visada, net jei užsakymas nepasikeitė
    open_ids = set(
        store.documents.filter(
            company_profile_id=store.company_profile_id, status__in=["review", "waiting"],
        ).values_list("order_id", flat=True)
    )
    ids = [i for i in (f"gid://shopify/Order/{x}" for x in sorted(open_ids)) if i not in seen]
    for i in range(0, len(ids), 20):
        for o in graphql(store, ORDERS_BY_ID, {"ids": ids[i:i + 20]})["nodes"]:
            if o:
                yield o


def sale_docs(store, order_id):
    """Užsakymo sąskaitos: pirminė ir papildomos."""
    return list(store.documents.filter(
        company_profile_id=store.company_profile_id, order_id=order_id, kind__in=["order", "edit"], status="created",
    ).select_related("invoice").order_by("id"))


def discover(store, date_from=None, date_to=None):
    """
    Dokumentai, kuriuos reikia sukurti, chronologine tvarka:
    [{"kind", "id", "order_id", "order_name", "at", "review"}]

    Laikotarpis (abi datos imtinai) taikomas dokumento datai: užsakymui ir papildymui - apmokėjimo,
    grąžinimui - grąžinimo. Be laikotarpio imama viskas nuo store.import_from.
    """
    first_day = date_from or store.import_from

    def in_period(value):
        day = local_date(value)
        return (not first_day or day >= first_day) and (not date_to or day <= date_to)

    known = {
        (d.kind, d.shopify_id): d.status
        for d in store.documents.filter(company_profile_id=store.company_profile_id)
        .only("kind", "shopify_id", "status")
    }

    def addition(o, order_id, paid):
        """Užsakymas papildytas ir primokėtas jau po sąskaitos išrašymo."""
        if not o["edited"] or mapper.money(o["totalOutstandingSet"]) > 0 or not in_period(paid):
            return None
        received = mapper.money(o["totalReceivedSet"])
        key = f"{order_id}-{received:.2f}"
        status = known.get(("edit", key))
        if status in ("created", "skipped"):
            return None
        invoiced = sum(
            (l["gross"] for d in sale_docs(store, order_id) for l in mapper.load_lines(d.lines)), Decimal("0"),
        )
        return {"kind": "edit", "id": key, "at": paid, "review": status == "review"} if received > invoiced else None

    events = []
    for o in _light_orders(store, date_from, date_to):
        if o["test"] or o["displayFinancialStatus"] not in mapper.PAID_STATUSES:
            continue
        order_id, paid = legacy_id(o["id"]), paid_at(o)
        base = {"order_id": order_id, "order_name": o["name"], "shop_invoice": o.get("shopInvoice", "")}
        if "shopTax" in o:
            base.update(shop_tax=o["shopTax"], country=mapper.vat_country(o, store.vat_country_source))

        status = known.get(("order", order_id))
        if in_period(paid) and status not in ("created", "skipped"):
            events.append({**base, "kind": "order", "id": order_id, "at": paid, "review": status == "review"})
        elif status == "created" and (event := addition(o, order_id, paid)):
            events.append({**base, **event})

        for r in o["refunds"]:
            rid = legacy_id(r["id"])
            status = known.get(("refund", rid))
            if status in ("created", "skipped") or mapper.money(r["totalRefundedSet"]) <= 0:
                continue
            if not in_period(r["createdAt"]):
                continue
            events.append({
                **base, "kind": "refund", "id": rid, "at": max(r["createdAt"], paid),
                "review": status == "review",
            })

    events.sort(key=lambda e: (parse_datetime(e["at"]), e["kind"] == "refund"))
    return events


def vat_mismatch(store, events):
    """Ar parduotuvės PVM sutampa su nustatymais: kad klaida paaiškėtų dar prieš sukuriant sąskaitas."""
    extra = missing = 0
    for e in events:
        if e["kind"] != "order" or "shop_tax" not in e:
            continue
        payer = payer_status(store, local_date(e["at"]))[0]
        abroad = e["country"] in mapper.EU_COUNTRIES and e["country"] != "LT"
        if e["shop_tax"]:
            extra += not payer and not (store.oss_enabled and abroad)
        else:
            missing += payer and store.use_shop_vat and e["country"] == "LT"
    return {"vat_unexpected": extra, "vat_missing": missing}


def existing_count(store, date_from=None, date_to=None):
    """Kiek šio laikotarpio dokumentų jau sukurta anksčiau, todėl jie nekartojami."""
    qs = store.documents.filter(company_profile_id=store.company_profile_id, status="created", invoice__isnull=False)
    first_day = date_from or store.import_from
    if first_day:
        qs = qs.filter(invoice__invoice_date__gte=first_day)
    if date_to:
        qs = qs.filter(invoice__invoice_date__lte=date_to)
    return qs.count()


def available_credits(user):
    return (user.credits or Decimal("0")) - (user.credits_reserved or Decimal("0"))


# ────────────────────────────────────────────────────────────
# PVM ir pirkėjas
# ────────────────────────────────────────────────────────────

def settings_error(store):
    """(laukas, priežastis), jei su tokiais nustatymais sąskaitų išrašyti nepavyks."""
    from ..serializers import _seller_from_profile

    seller = _seller_from_profile(store.company_profile)
    if not seller["seller_name"] or not seller["seller_id"]:
        return "", "Įmonės profilyje nėra pavadinimo arba kodo"

    if store.vat_payer_mode == "non_payer" or invoice_vat_code(store):
        return None
    if store.vat_payer_until:
        if store.import_from and store.import_from > store.vat_payer_until:
            return None
        return "former_vat_code", "Įrašykite PVM kodą"
    if store.vat_payer_mode == "payer":
        return "former_vat_code", "Įrašykite PVM kodą"
    return None


def invoice_vat_code(store):
    return store.former_vat_code.strip() or (store.company_profile.vat_code or "").strip()


def _always_payer(store):
    """PVM mokėtojas be išregistravimo datos."""
    if store.vat_payer_mode == "non_payer" or store.vat_payer_until:
        return False
    return store.vat_payer_mode == "payer" or bool((store.company_profile.vat_code or "").strip())


def payer_status(store, on_date):
    """(ar PVM mokėtojas tą dieną, PVM kodas sąskaitai)"""
    code = invoice_vat_code(store)
    if store.vat_payer_mode == "non_payer":
        payer = False
    elif store.vat_payer_until:
        payer = on_date <= store.vat_payer_until
    else:
        payer = _always_payer(store)
    if payer and not code:
        raise Review("Nenurodytas įmonės PVM kodas")
    return payer, code if payer else ""


def _country_name(a, language):
    # Shopify šalį visada atsiunčia angliškai
    return country_name(a.get("countryCodeV2"), language, a.get("country") or "")


def _address_text(a, language):
    if not a:
        return ""
    city = " ".join(x for x in (a["city"], a["provinceCode"], a["zip"]) if x)
    return ", ".join(x for x in (a["address1"], a["address2"], city, _country_name(a, language)) if x)


def buyer_fields(order, vat_code, vat_status, language="lt"):
    bill, ship = order.get("billingAddress") or {}, order.get("shippingAddress") or {}
    main = bill or ship
    company = (main.get("company") or "").strip()
    code = (order.get("buyerCode") or "")[:50]      # įmonės kodas, kol kas tik iš WooCommerce
    is_person = not (vat_code or company or code)
    known = (company or main.get("name") or ship.get("name") or "").strip()[:255]
    name = known or text("person", language)

    fields = {
        "buyer_name": name,
        "buyer_name_normalized": name.upper(),
        "buyer_vat_code": vat_code,
        "buyer_vat_val": vat_status,
        "buyer_address": _address_text(main, language)[:255],
        "buyer_country": _country_name(main, language)[:50],
        "buyer_country_iso": main.get("countryCodeV2") or "",
        "buyer_delivery_address": _address_text(ship, language) if ship and ship != main else "",
        "buyer_is_person": is_person,
        "buyer_id": code,
        "buyer_email": order.get("buyerEmail") or "",
        "buyer_id_programoje": "",
    }
    if is_person:
        # Pastovus kodas eksportui: tas pats žmogus tuo pačiu adresu - ta pati kortelė
        raw = "|".join([(known or text("person", "lt")).upper(), (main.get("zip") or "").upper(), fields["buyer_country_iso"]])
        fields["buyer_id_programoje"] = f"S{int(hashlib.sha256(raw.encode()).hexdigest(), 16) % 10**9:09d}"
    return fields


BUYER_AUTO = (
    "buyer_name", "buyer_name_normalized", "buyer_vat_code", "buyer_vat_val", "buyer_address", "buyer_country",
    "buyer_country_iso", "buyer_delivery_address", "buyer_is_person", "buyer_id_programoje",
)


def buyer_snapshot(invoice, order=None):
    out = {f: getattr(invoice, f) for f in BUYER_AUTO}
    if order is not None:
        bill, ship = order.get("billingAddress"), order.get("shippingAddress")
        out["same_address"] = bool(ship) and (not bill or bill == ship)
    return out


def follow_address(order, doc):
    """
    Shopify leidžia pakeisti tik pristatymo adresą. Jei kuriant sąskaitą jis sutapo su mokėtojo
    adresu, naujas adresas galioja abiem.
    """
    if doc.buyer.get("same_address") and order.get("shippingAddress"):
        order["billingAddress"] = order["shippingAddress"]


def _person_counterparty(store, fields):
    cp = Counterparty.objects.filter(
        company_profile_id=store.company_profile_id, id_programoje=fields["buyer_id_programoje"],
    ).first()
    return cp or Counterparty.objects.create(
        user=store.user, company_profile_id=store.company_profile_id,
        name=fields["buyer_name"], address=fields["buyer_address"],
        country=fields["buyer_country"], country_iso=fields["buyer_country_iso"],
        is_person=True, id_programoje=fields["buyer_id_programoje"], source="israsymas",
    )


def vat_context(store, order, lines, is_payer):
    """(taisyklės PVM skaičiavimui, pirkėjo PVM kodas, VIES būsena)"""
    candidates = find_candidates(order, own_codes=(store.former_vat_code, store.company_profile.vat_code))
    ctx = mapper.VatContext(
        is_payer=is_payer,
        country=mapper.vat_country(order, store.vat_country_source),
        oss=store.oss_enabled,
        use_shop_vat=store.use_shop_vat,
    )
    skus = {l["sku"] for l in lines if l["sku"]}
    products = Product.objects.filter(
        user=store.user, company_profile_id=store.company_profile_id, kodas__in=skus,
    )
    for p in products:
        ctx.product_kinds[p.kodas] = mapper.PASLAUGA if p.preke_paslauga == "paslauga" else mapper.PREKE
        if p.pvm_procentas is not None:
            ctx.product_rates[p.kodas] = Decimal(p.pvm_procentas)

    inv_settings = InvoiceSettings.objects.filter(
        user=store.user, company_profile_id=store.company_profile_id,
    ).first()
    if inv_settings and inv_settings.default_vat_percent:
        ctx.default_rate = Decimal(inv_settings.default_vat_percent).normalize()

    needs_vies = (is_payer or ctx.oss) and ctx.country in mapper.EU_COUNTRIES and ctx.country != "LT"
    if not needs_vies:
        # PVM nuo kodo nepriklauso, į sąskaitą rašome tik aiškiai pirkėjo kodą
        countries = buyer_countries(order)
        codes = [c.code for c in candidates if c.explicit or c.code[:2] in countries]
        code = next((c for c in codes if is_vat_format(c)), "")
        if codes and not code:
            return ctx, codes[0], "invalid_format"
        return ctx, code, ""

    from ..validators.vat_validator import validate_vat

    bad, unavailable = ("", ""), False
    for c in candidates:
        vat_status = validate_vat(c.code, ctx.country)["status"]
        if vat_status == "valid":
            if c.code.startswith("LT"):
                ctx.oss = False                 # Lietuvos įmonė: ne OSS, bet ir ne 0 %
            else:
                ctx.buyer_vat_valid = True
            return ctx, c.code, vat_status
        if vat_status == "unavailable":
            unavailable = True
        elif c.explicit and not bad[0]:
            bad = (c.code, vat_status)
    if unavailable:
        raise Review("Nepavyko patikrinti pirkėjo PVM kodo VIES sistemoje, bandykite vėliau")
    return ctx, *bad


# ────────────────────────────────────────────────────────────
# Sąskaitos kūrimas
# ────────────────────────────────────────────────────────────

def pick_series(store, invoice_type, prefix):
    InvoiceSeries.create_defaults_for_user(store.user, store.company_profile_id)
    qs = InvoiceSeries.objects.select_for_update().filter(
        user=store.user, company_profile_id=store.company_profile_id,
        invoice_type=invoice_type, is_active=True,
    )
    series = qs.filter(prefix=prefix).first() if prefix else None
    series = series or qs.filter(is_default=True).first() or qs.first()
    if series is None:
        raise Review("Nerasta aktyvi serija šiam dokumento tipui")
    return series


def _allocate_number(store, invoice_type, prefix):
    series = pick_series(store, invoice_type, prefix)
    while True:
        used_prefix, number, _n = series.allocate_number()
        taken = Invoice.objects.filter(
            user=store.user, company_profile_id=store.company_profile_id,
            document_series=used_prefix, document_number=number,
        ).exists()
        if not taken:
            return used_prefix, number


def document_discount(lines, percent=None):
    """
    Viso užsakymo nuolaida kaip „Nuolaida visai sąskaitai“.

    DokSkene ji skaičiuojama nuo sumos be PVM, o Shopify - nuo sumos su PVM. Jei dėl apvalinimo
    PVM ar galutinė suma nesutaptų iki cento, nuolaida paliekama eilutėse (order_discount = 0).
    """
    from ..utils.invoice_math import distribute_document_discount

    if any(l["order_discount"] for l in lines):
        rows = []
        for l in lines:
            net, vat = mapper.split_vat(l["gross"] + l["order_discount"], l["rate"])
            rows.append({
                "net": int(net * 100), "vat": int(vat * 100), "gross": int((net + vat) * 100), "rate": l["rate"],
            })
        before = sum((Decimal(r["net"]) for r in rows), Decimal("0")) / 100
        discount = before - sum(l["net"] for l in lines)
        _after, header = distribute_document_discount("kaina_be_pvm", rows, int(discount * 100))
        net, vat = sum(l["net"] for l in lines), sum(l["vat"] for l in lines)
        rates = {l["rate"] for l in lines}
        if (
            len(rates) == 1
            and header["vat"] == int(vat * 100)
            # DK generatorius PVM skaičiuoja nuo bendros sumos
            and mapper.cents(net * max(rates) / 100) == vat
        ):
            if percent is not None and mapper.cents(before * percent / 100) != discount:
                percent = None
            return {
                "invoice_discount_wo_vat": discount,
                "invoice_discount_with_vat": sum(l["order_discount"] for l in lines),
                "invoice_discount_percent": percent,
            }

    for l in lines:
        l["order_discount"] = Decimal("0")
    return {
        "invoice_discount_wo_vat": None, "invoice_discount_with_vat": None, "invoice_discount_percent": None,
    }


def _create_lines(invoice, lines, sign):
    for i, l in enumerate(lines):
        qty = Decimal(l["qty"])
        if l["order_discount"]:
            # Eilutė rodoma prieš viso užsakymo nuolaidą
            l = mapper.finish_line({
                **l, "gross": l["gross"] + l["order_discount"], "discount": l["discount"] - l["order_discount"],
            })
        InvoiceLineItem.objects.create(
            invoice=invoice,
            line_id=f"shopify-shipping-{l['key']}" if l["shipping"] else f"shopify-{l['key']}",
            prekes_kodas=(
                "KOREKCIJA" if str(l["key"]).startswith("correction")
                else l["sku"] or ("PRISTATYMAS" if l["shipping"] else l["key"])
            )[:128],
            prekes_pavadinimas=l["title"][:255],
            preke_paslauga=l["kind"],
            unit="vnt",
            quantity=sign * qty,
            price=((l["net"] + l["discount_net"]) / qty).quantize(Decimal("0.0001")),
            price_with_vat=((l["gross"] + l["discount"]) / qty).quantize(Decimal("0.0001")),
            subtotal=sign * l["net"],
            vat=sign * l["vat"],
            vat_percent=l["rate"],
            total=sign * l["gross"],
            discount_wo_vat=sign * l["discount_net"] if l["discount"] else None,
            discount_with_vat=sign * l["discount"] if l["discount"] else None,
            discount_percent=(
                (l["discount"] / (l["gross"] + l["discount"]) * 100).quantize(Decimal("0.0001"))
                if l["discount"] else None
            ),
            sort_order=i,
        )


def _finish(store, invoice, expected, strict=False):
    """Tie patys veiksmai kaip išrašant ranka (invoice_issue) ir galutinis sumos patikrinimas."""
    from ..services.accounting_transfer import create_je_for_invoice
    from ..services.counterparties import ensure_party_counterparty
    from ..utils.invoice_math import apply_invoice_totals

    invoice.assign_pvm_codes()
    invoice.buyer_counterparty = ensure_party_counterparty(
        store.company_profile_id, store.user, invoice, "buyer", role="buyer", source="israsymas",
    )
    invoice.save()
    apply_invoice_totals(invoice)
    invoice.refresh_from_db()
    if invoice.amount_with_vat != expected:
        raise Review(f"Sąskaitos suma {invoice.amount_with_vat:.2f} nesutampa su Shopify suma {expected:.2f}")

    try:
        with transaction.atomic():
            create_je_for_invoice(invoice)
    except Exception as e:
        if strict:
            raise
        logger.warning("[Shopify] JE failed for invoice %s: %s", invoice.id, e)

    # DK kūrimas perskaičiuoja antraštę
    invoice.refresh_from_db()
    if invoice.amount_with_vat != expected:
        raise Review(f"Sąskaitos suma {invoice.amount_with_vat:.2f} nesutampa su Shopify suma {expected:.2f}")


def _header(store, invoice_type, date, lines, sign):
    rates = {l["rate"] for l in lines}
    return {
        "user": store.user,
        "company_profile_id": store.company_profile_id,
        "invoice_type": invoice_type,
        "status": "issued",
        "invoice_date": date,
        "pirkimas_pardavimas": "pardavimas",
        "price_input_mode": "suma_su_pvm",
        "vat_percent": max(lines, key=lambda l: l["gross"])["rate"],
        "separate_vat": len(rates) > 1,
        "amount_wo_vat": sign * sum(l["net"] for l in lines),
        "vat_amount": sign * sum(l["vat"] for l in lines),
        "amount_with_vat": sign * sum(l["gross"] for l in lines),
        "debeto_saskaita": "2410",
        "public_link_enabled": False,
    }


def _vat_note(lines, ctx, language):
    if not ctx.is_payer or not any(l["rate"] == 0 for l in lines):
        return ""
    services = all(l["kind"] == mapper.PASLAUGA for l in lines)
    if ctx.country not in mapper.EU_COUNTRIES:
        return text("foreign_service" if services else "export", language)
    if ctx.buyer_vat_valid:
        return text("eu_service" if services else "eu_company", language)
    return ""


def compute_sale(store, order, date, lines=None, base=None):
    """Sąskaitos eilutės, PVM ir tipas pagal dabartinius nustatymus. None, jei sąskaitos nereikia."""
    if lines is None:
        lines = mapper.order_lines(order, store.invoice_language)
    if sum((l["gross"] for l in lines), Decimal("0")) == 0:
        return None

    is_payer, seller_vat = payer_status(store, date)
    ctx, vat_code, vat_status = vat_context(store, order, lines, is_payer)
    if Decimal(order.get("marketplaceTax") or 0) and (is_payer or ctx.oss) and ctx.country in mapper.EU_COUNTRIES:
        from .etsy import ETSY_VAT

        raise Review(ETSY_VAT)
    if not is_payer and ctx.oss:
        # Registruotis OSS gali ir ne PVM mokėtojas: tada PVM yra tik pardavimuose kitų ES šalių gyventojams
        if not ctx.country:
            raise Review("Užsakyme nėra pirkėjo šalies, todėl neaišku, ar taikyti OSS")
        if ctx.country in mapper.EU_COUNTRIES and ctx.country != "LT" and not ctx.buyer_vat_valid:
            is_payer = ctx.is_payer = True
            seller_vat = invoice_vat_code(store)
    lines = mapper.price_lines(lines, ctx)

    warnings, bad_vat_code = list(order.get("notes") or []), ""
    warnings += ctx.warnings
    if not is_payer and any(l["order_rate"] for l in lines):
        warnings.append(
            "Užsakyme yra PVM, nors įmonė ne PVM mokėtoja. Sąskaita išrašyta visai sumai be PVM - patikrinkite Shopify mokesčius"
        )
    if vat_code and not is_vat_format(vat_code):
        warnings.append(f"Pirkėjo PVM kodas {vat_code} neteisingo formato, todėl į sąskaitą neįrašytas")
        bad_vat_code, vat_code, vat_status = vat_code, "", ""
    elif vat_status == "invalid":
        warnings.append(f"Pirkėjo PVM kodas {vat_code} negalioja, pritaikytas įprastas tarifas")

    if is_payer:
        zero = [l for l in lines if l.get("shop_zero") and l["gross"]]
        if ctx.country == "LT" and zero:
            if vat_code and any(l.get("zero") == "zero" for l in zero):
                raise Review(
                    "Parduotuvė pritaikė 0 % PVM Lietuvos PVM mokėtojui. Jei tai atvirkštinis apmokestinimas "
                    "(96 straipsnis), sąskaitą išrašykite patys"
                )
            names = ", ".join(dict.fromkeys(l["title"] for l in zero))[:150]
            warnings.append(f"Be PVM (0 %), nes taip nurodyta parduotuvėje: {names}. Patikrinkite, ar tai teisinga")
        elif any(l.get("zero") == "zero" and l["rate"] for l in lines):
            if ctx.country != "LT":
                warnings.append("Parduotuvė PVM nepritaikė, bet galiojančio pirkėjo PVM kodo nėra, todėl PVM išskaičiuotas")
            elif vat_code:
                warnings.append(
                    "Parduotuvė pritaikė 0 % PVM Lietuvos PVM mokėtojui, o sąskaitoje PVM yra. "
                    "Patikrinkite, ar tai ne atvirkštinis apmokestinimas (96 straipsnis)"
                )
        if not ctx.use_shop_vat and any(l["order_rate"] and l["rate"] == 0 for l in lines):
            warnings.append("Parduotuvė iš pirkėjo paėmė PVM, o sąskaitoje pritaikytas 0 %")

    return {
        "lines": lines,
        "discount": document_discount(lines, mapper.order_discount_percent(order)),
        "warnings": warnings,
        "invoice_type": "pvm_saskaita" if is_payer else "saskaita",
        "pvm_tipas": "taikoma" if is_payer else "netaikoma",
        "seller_vat_code": seller_vat,
        "vat_code": vat_code,
        "vat_status": vat_status,
        "note": "\n".join(filter(None, [
            f"{text('addition', store.invoice_language)} {base.full_number}" if base else "",
            _vat_note(lines, ctx, store.invoice_language),
        ])),
        "language": store.invoice_language,
        "bad_vat_code": bad_vat_code,
    }


def create_invoice(store, order, lines=None, base=None):
    """
    (Invoice, eilutės, įspėjimai) arba (None, [], []), kai sąskaitos nereikia.
    lines ir base - tik papildomai sąskaitai: ką papildė ir kurią sąskaitą.
    """
    from ..serializers import _seller_from_profile

    date = local_date(paid_at(order))
    sale = compute_sale(store, order, date, lines, base)
    if sale is None:
        return None, [], []
    lines = sale["lines"]

    profile = store.company_profile
    seller = {**_seller_from_profile(profile), "seller_vat_code": sale["seller_vat_code"]}
    if not seller["seller_name"] or not seller["seller_id"]:
        raise Review("Užpildykite įmonės pavadinimą ir kodą nustatymuose")

    prefix, number = _allocate_number(store, sale["invoice_type"], store.sf_series)
    fields = buyer_fields(order, sale["vat_code"], sale["vat_status"], sale["language"])
    invoice = Invoice.objects.create(
        **_header(store, sale["invoice_type"], date, lines, 1),
        **sale["discount"],
        **seller,
        **fields,
        document_series=prefix,
        document_number=number,
        due_date=None,  # jau apmokėta Shopify, kitaip rytoj taptų „Vėluojanti“
        operation_date=date,
        order_number=order["name"][:100],
        currency=order["presentmentCurrencyCode"],
        language=sale["language"],
        pvm_tipas=sale["pvm_tipas"],
        seller_name_normalized=seller["seller_name"].strip().upper(),
        seller_country="Lietuva",
        seller_country_iso=profile.country_iso or "LT",
        seller_is_person=profile.entity_type == "iv",
        buyer_counterparty=_person_counterparty(store, fields) if fields["buyer_is_person"] else None,
        note=sale["note"],
    )
    _create_lines(invoice, lines, 1)
    _finish(store, invoice, sum(l["gross"] for l in lines))
    return invoice, lines, sale["warnings"]


def create_addition(store, order):
    """Sąskaita prekėms, kuriomis užsakymas papildytas po pirminės sąskaitos."""
    docs = sale_docs(store, legacy_id(order["id"]))
    base = next((d.invoice for d in docs if d.kind == "order"), None)
    if base is None or base.status == "cancelled":
        raise Review("Užsakymas papildytas, bet jo pirminės sąskaitos DokSkene nėra arba ji anuliuota")
    follow_address(order, next(d for d in docs if d.kind == "order"))
    invoiced = mapper.merge_lines(mapper.load_lines(d.lines) for d in docs)
    lines = mapper.addition_lines(order, invoiced, store.invoice_language)
    if not lines:
        return None, [], []
    return create_invoice(store, order, lines, base)


def sale_payments(order, invoice, is_addition):
    """Pirkėjo mokėjimai. Papildymui - tik naujausi, kiek jų reikia jo sumai."""
    if not is_addition:
        return order["transactions"]
    left, out = invoice.amount_with_vat, []
    paid = [t for t in order["transactions"] if t["kind"] in ("SALE", "CAPTURE") and t["status"] == "SUCCESS"]
    for t in sorted(paid, key=lambda t: t["processedAt"] or "", reverse=True):
        if left <= 0:
            break
        out.append(t)
        left -= mapper.money(t["amountSet"])
    return out


def credit_reference(invoices):
    """(numeriai, data) kreditinės pastabai."""
    *first, last = invoices
    return ", ".join([*(f"{i.full_number} ({i.invoice_date})" for i in first), last.full_number]), str(last.invoice_date)


def create_credit(store, order, refund):
    """(kreditinė, eilutės, įspėjimai) arba (None, [], []), kai kreditinės nereikia."""
    from ..utils.invoice_i18n import credit_note_text, get_lang

    all_docs = store.documents.filter(
        company_profile_id=store.company_profile_id, order_id=legacy_id(order["id"]),
    )
    if all_docs.filter(kind="order", status="skipped").exists():
        return None, [], []
    docs = sale_docs(store, legacy_id(order["id"]))
    if not any(d.kind == "order" and d.invoice for d in docs):
        raise Review("Šio užsakymo sąskaitos DokSkene nėra - pirma importuokite laikotarpį, kai jis apmokėtas")
    invoices, sold, credited = mapper.credit_basis(
        refund,
        [(d.invoice, mapper.load_lines(d.lines)) for d in docs if d.invoice],
        [
            (d.invoice.source_invoice_id if d.invoice else None, mapper.load_lines(d.lines))
            for d in all_docs.filter(kind="refund", status="created").select_related("invoice")
        ],
    )
    original = invoices[0]
    for i in invoices:
        if i.status == "cancelled":
            raise Review(f"Sąskaita {i.full_number} anuliuota")

    lines = mapper.refund_lines(refund, sold, credited, original.language)
    if not lines:
        return None, [], []

    date = local_date(refund["createdAt"])
    prefix, number = _allocate_number(store, "kreditine", store.credit_series)
    credit = Invoice.objects.create(
        **_header(store, "kreditine", date, lines, -1),
        **{f: getattr(original, f) for f in SELLER_COPY + BUYER_COPY},
        is_credit_invoice=True,
        source_invoice=original,
        document_series=prefix,
        document_number=number,
        # DK įrašo data imama iš operation_date: grąžinimas turi patekti į savo mėnesį
        operation_date=date,
        order_number=original.order_number,
        currency=original.currency,
        language=original.language,
        pvm_tipas=original.pvm_tipas,
        note=credit_note_text(get_lang(original), *credit_reference(invoices)),
    )
    _create_lines(credit, lines, -1)
    _finish(store, credit, -sum(l["gross"] for l in lines))
    return credit, lines, []


def _charge(store, order_name, invoice):
    user = CustomUser.objects.select_for_update().get(pk=store.user_id)
    if available_credits(user) < CREDIT_COST:
        raise NoCredits
    user.credits -= CREDIT_COST
    user.save(update_fields=["credits"])
    CreditUsageLog.objects.create(
        user=user, credits_used=CREDIT_COST,
        document_filename=store.branded(f"Shopify {order_name} - {invoice.full_number}"),
    )


def import_event(store, event, order):
    """Vienas dokumentas vienoje transakcijoje: arba sukurta ir nuskaičiuota, arba nieko."""
    key = {
        "store": store, "company_profile_id": store.company_profile_id,
        "kind": event["kind"], "shopify_id": event["id"],
    }
    base = {"order_id": event["order_id"], "order_name": event["order_name"]}

    try:
        with transaction.atomic():
            ShopifyStore.objects.select_for_update().get(pk=store.pk)
            if ShopifyDocument.objects.filter(**key, status__in=["created", "skipped"]).exists():
                return None

            if event["kind"] == "order":
                invoice, lines, warnings = create_invoice(store, order)
            elif event["kind"] == "edit":
                # Užsakymas pasikeitė dar kartą: ankstesnė neužbaigta būsena nebegalioja
                ShopifyDocument.objects.filter(
                    store=store, company_profile_id=store.company_profile_id, kind="edit",
                    order_id=event["order_id"], status="review",
                ).exclude(shopify_id=event["id"]).delete()
                invoice, lines, warnings = create_addition(store, order)
            else:
                refund = next((r for r in order["refunds"] if legacy_id(r["id"]) == event["id"]), None)
                if refund is None:
                    raise Review("Grąžinimas Shopify nerastas")
                if refund.get("review"):
                    raise Review(refund["review"])
                amount, pending = mapper.refund_money(refund)
                if pending:
                    doc, _ = ShopifyDocument.objects.update_or_create(
                        **key, defaults={**base, "status": "waiting", "reason": "Pinigai dar negrąžinti"},
                    )
                    return doc
                invoice, lines, warnings = create_credit(store, order, refund)

            if invoice is None:
                doc, _ = ShopifyDocument.objects.update_or_create(
                    **key, defaults={**base, "status": "skipped", "reason": "Nulinė suma arba dovanų kuponas"},
                )
                return doc

            paid = False
            try:
                with transaction.atomic():
                    if event["kind"] != "refund":
                        transactions = sale_payments(order, invoice, event["kind"] == "edit")
                        paid = create_payments(store, invoice, transactions, ("SALE", "CAPTURE"), VILNIUS)
                    else:
                        paid = create_payments(
                            store, invoice, refund["transactions"]["nodes"], ("REFUND",), VILNIUS,
                        )
            except Exception as e:
                logger.exception("[Shopify] payment JE failed for invoice %s: %s", invoice.id, e)
                invoice.refresh_from_db()
                warnings.append("Nepavyko sukurti mokėjimo DK įrašo - pažymėkite apmokėjimą rankiniu būdu")

            _charge(store, event["order_name"], invoice)
            warnings = [store.branded(w) for w in warnings]
            doc, _ = ShopifyDocument.objects.update_or_create(**key, defaults={
                **base, "status": "created", "reason": "", "warnings": warnings, "invoice": invoice,
                "lines": mapper.dump_lines(lines), "buyer": buyer_snapshot(invoice, order), "credits_used": CREDIT_COST,
            })
    except Review as e:
        doc, _ = ShopifyDocument.objects.update_or_create(
            **key, defaults={**base, "status": "review", "reason": store.branded(str(e))[:500]},
        )
        return doc

    if not paid:
        # Jei mokėjimas jau yra banko ar PayPal išraše - susiejam
        try:
            with transaction.atomic():
                if event["kind"] != "refund":
                    from ..utils.payment_invoice_matching import match_invoice_on_transfer
                    match_invoice_on_transfer(invoice)
                else:
                    from ..services.refund_matching import match_credit_invoice
                    match_credit_invoice(invoice)
        except Exception as e:
            logger.warning("[Shopify] payment match failed for invoice %s: %s", invoice.id, e)
    return doc


def run_sync(sync_id):
    sync = ShopifySync.objects.select_related("store__user", "store__company_profile").get(pk=sync_id)
    if sync.status != "queued":
        return
    store = sync.store
    started = timezone.now()
    sync.status = "processing"
    sync.save(update_fields=["status", "updated_at"])

    if sync.mode == "recalc":
        from .recalc import run_recalc

        run_recalc(sync)
        return

    try:
        if store.user_id is None or store.company_profile_id is None:
            raise ShopifyError("Parduotuvė nesusieta su DokSkeno įmone")
        sync.since = sync.date_from or store.import_from
        sync.credit_count = 0
        sync.existing_count = existing_count(store, sync.date_from, sync.date_to)
        sync.save(update_fields=["since", "credit_count", "existing_count", "updated_at"])
        events = discover(store, sync.date_from, sync.date_to)
        batch = events[:sync.max_documents] if sync.max_documents else events
        sync.total = len(batch)
        sync.save(update_fields=["total", "updated_at"])

        order, status = None, "done"
        loader = OrderLoader(store, [e["order_id"] for e in batch])
        for event in batch:
            if order is None or legacy_id(order["id"]) != event["order_id"]:
                order = loader.get(event["order_id"])
            try:
                doc = import_event(store, event, order)
            except NoCredits:
                status = "no_credits"
                break
            sync.processed += 1
            if doc and doc.status == "created":
                sync.created_count += 1
                sync.credit_count += doc.kind == "refund"
                sync.credits_used += doc.credits_used
                sync.details += [{"order_name": doc.order_name, "reason": w} for w in doc.warnings]
                sync.details = sync.details[:DETAILS_LIMIT]
            elif doc and doc.status == "review":
                sync.review_count += 1
            sync.save(update_fields=[
                "processed", "created_count", "credit_count", "review_count", "credits_used", "details", "updated_at",
            ])

        store.last_sync_at = timezone.now()
        fields = ["last_sync_at", "updated_at"]
        if status == "done" and len(batch) == len(events) and not sync.date_from and not sync.date_to:
            # Viskas apdorota: kitą kartą tikrinsim tik vėliau pasikeitusius
            store.scan_from = started - timedelta(minutes=10)
            fields.append("scan_from")
        store.save(update_fields=fields)
        sync.status = status
    except (ShopifyError, ShopifyAuthError) as e:
        sync.status, sync.error = "failed", str(e)
    except Exception as e:
        logger.exception("[Shopify] sync %s failed: %s", sync_id, e)
        sync.status, sync.error = "failed", "Įvyko klaida. Jau sukurtos sąskaitos išliko, bandykite dar kartą"
    sync.finished_at = timezone.now()
    sync.save()
