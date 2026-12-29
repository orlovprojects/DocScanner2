"""
Shopify užsakymas -> sąskaitos eilutės. Be duomenų bazės, tik skaičiavimai.

Pagrindas visada yra suma su PVM, kurią sumokėjo pirkėjas: iš jos išskaičiuojamas PVM,
todėl sąskaita iki cento sutampa su Shopify.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from ..validators.vat_klas import EU_COUNTRIES

from .texts import text

ZERO = Decimal("0")
CENT = Decimal("0.01")
PREKE, PASLAUGA = "1", "2"
PAID_STATUSES = {"PAID", "PARTIALLY_REFUNDED", "REFUNDED"}

LT_STANDARD_RATE = Decimal("21")
LT_RATES = {Decimal("21"), Decimal("12"), Decimal("9"), Decimal("5")}

# Standartiniai ES tarifai (2026 m.). Pasikeitus tarifui, keisti čia.
EU_STANDARD_RATES = {
    k: Decimal(v) for k, v in {
        "AT": "20", "BE": "21", "BG": "20", "HR": "25", "CY": "19", "CZ": "21", "DK": "25",
        "EE": "24", "FI": "25.5", "FR": "20", "DE": "19", "GR": "24", "HU": "27", "IE": "23",
        "IT": "22", "LV": "21", "LT": "21", "LU": "17", "MT": "18", "NL": "21", "PL": "23",
        "PT": "23", "RO": "21", "SK": "23", "SI": "22", "ES": "21", "SE": "25",
    }.items()
}


class Review(Exception):
    """Dokumento automatiškai kurti negalima, priežastis rodoma vartotojui."""


@dataclass
class VatContext:
    is_payer: bool
    country: str                      # šalis, pagal kurią taikomas PVM
    oss: bool = False
    buyer_vat_valid: bool = False     # patvirtinta VIES
    default_rate: Decimal = Decimal("21")
    product_rates: dict = field(default_factory=dict)   # sku -> tarifas iš katalogo
    product_kinds: dict = field(default_factory=dict)   # sku -> "1" / "2"
    order_has_tax: bool = False
    use_shop_vat: bool = True         # ar imti tarifus iš užsakymo
    warnings: list = field(default_factory=list)

    def warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)


def money(bag):
    """Suma pirkėjo mokėta valiuta."""
    return Decimal(str(bag["presentmentMoney"]["amount"])) if bag else ZERO


def cents(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def split_vat(gross, rate):
    net = cents(gross / (1 + Decimal(rate) / 100))
    return net, gross - net


def allocate(total, weights):
    """Paskirsto sumą proporcingai be centų paklaidos (didžiausių liekanų metodas)."""
    base = sum(weights, ZERO)
    if not weights or base == 0:
        return [ZERO for _ in weights]
    raw = [total * w / base for w in weights]
    out = [r.quantize(CENT, rounding="ROUND_DOWN") for r in raw]
    left = int((total - sum(out, ZERO)) / CENT)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)
    for i in order[:left]:
        out[i] += CENT
    return out


def _nodes(value):
    return value["nodes"] if isinstance(value, dict) else (value or [])


def _tax(lines):
    """(PVM suma, tarifas procentais arba None)"""
    amount = sum((money(t["priceSet"]) for t in lines or []), ZERO)
    if amount == 0:
        return ZERO, None
    rate = sum((Decimal(str(t["rate"] or 0)) for t in lines), ZERO) * 100
    return amount, rate.normalize()


def _is_order_discount(allocation):
    """Nuolaida visam užsakymui, o ne pasirinktoms prekėms."""
    app = allocation["discountApplication"]
    return app["targetType"] == "LINE_ITEM" and app["targetSelection"] == "ALL"


def order_discount_percent(order):
    """Viso užsakymo nuolaidos procentas, jei tokia nuolaida viena."""
    values = {
        (a["discountApplication"].get("value") or {}).get("percentage")
        for i in _nodes(order["lineItems"]) for a in i["discountAllocations"] if _is_order_discount(a)
    }
    return Decimal(str(values.pop())) if len(values) == 1 and None not in values else None


def _raw_line(item, tax_included, qty):
    """Eilutė qty vienetų: suma su PVM po visų nuolaidų."""
    ordered = item["quantity"]
    share = Decimal(qty) / Decimal(ordered) if ordered else ZERO
    tax, rate = _tax(item["taxLines"])
    before = money(item["originalUnitPriceSet"]) * qty
    discount = sum((money(a["allocatedAmountSet"]) for a in item["discountAllocations"]), ZERO) * share
    order_discount = sum(
        (money(a["allocatedAmountSet"]) for a in item["discountAllocations"] if _is_order_discount(a)), ZERO,
    ) * share
    gross = before - discount
    if not tax_included:
        gross += tax * share
        discount *= 1 + (rate or ZERO) / 100
        order_discount *= 1 + (rate or ZERO) / 100
    return {
        "key": item["id"].rsplit("/", 1)[-1],
        "sku": (item.get("sku") or "").strip(),
        "title": item["name"],
        "kind": PREKE if item["requiresShipping"] else PASLAUGA,
        "shipping": False,
        "gift_card": item["isGiftCard"],
        "taxable": item["taxable"],
        "zero": item.get("zeroTax") or "",
        "qty": qty,
        "gross": cents(gross),
        "discount": cents(discount),
        "order_discount": cents(order_discount),    # dalis, tenkanti viso užsakymo nuolaidai
        "order_rate": rate,
    }


def _shipping_line(ship, tax_included, language):
    tax, rate = _tax(ship["taxLines"])
    gross = money(ship["discountedPriceSet"])
    discount = money(ship["originalPriceSet"]) - gross
    if not tax_included:
        gross += tax
        discount *= 1 + (rate or ZERO) / 100
    title = text("shipping", language)
    return {
        "key": ship["id"].rsplit("/", 1)[-1],
        "sku": "",
        "title": f"{title}: {ship['title']}" if ship.get("title") else title,
        "kind": PASLAUGA,
        "shipping": True,
        "gift_card": False,
        "taxable": True,
        "qty": 1,
        "gross": cents(gross),
        "discount": cents(discount),
        "order_discount": ZERO,
        "order_rate": rate,
    }


def refund_money(refund):
    """(grąžinta suma, ar dar laukiama)"""
    done, pending = ZERO, False
    for t in _nodes(refund["transactions"]):
        if t["kind"] != "REFUND":
            continue
        if t["status"] == "SUCCESS":
            done += money(t["amountSet"])
        elif t["status"] in ("PENDING", "AWAITING_RESPONSE", "UNKNOWN"):
            pending = True
    return done, pending


def order_lines(order, language="lt"):
    """
    Užsakymo eilutės su sumomis. Dovanų kuponai neįtraukiami: jų pardavimas dar nėra pajamos.
    Jei suma nesutampa su Shopify, keliama Review.
    """
    items = _nodes(order["lineItems"])
    tax_included = order["taxesIncluded"]
    shipping = [_shipping_line(s, tax_included, language) for s in _nodes(order["shippingLines"])]
    lines = [_raw_line(i, tax_included, i["quantity"]) for i in items] + shipping
    total = money(order["totalPriceSet"])

    if sum((l["gross"] for l in lines), ZERO) != total and order["edited"]:
        # Redaguotas užsakymas: pašalintos prekės nėra pardavimas, o grąžintos už pinigus - yra
        returned = {}
        for r in order["refunds"]:
            if refund_money(r)[0] > 0:
                for rl in _nodes(r["refundLineItems"]):
                    returned[rl["lineItem"]["id"]] = returned.get(rl["lineItem"]["id"], 0) + rl["quantity"]
        lines = [
            _raw_line(i, tax_included, i["currentQuantity"] + returned.get(i["id"], 0)) for i in items
        ] + shipping
        total = money(order["currentTotalPriceSet"]) + money(order["totalRefundedSet"])

    diff = total - sum((l["gross"] for l in lines), ZERO)
    if diff:
        extra = []
        if money(order["totalTipReceivedSet"]):
            extra.append("arbatpinigiai")
        if money(order["originalTotalDutiesSet"]):
            extra.append("muitas")
        raise Review(
            f"Eilučių suma nesutampa su Shopify suma, skirtumas {diff:.2f}"
            + (f" ({', '.join(extra)})" if extra else "")
        )
    return [l for l in lines if not l["gift_card"] and l["qty"] and (l["gross"] or l["discount"])]


def take(raw, qty, gross):
    """Dalis užsakymo eilutės: qty vienetų už gross. Nuolaidos dalis lieka tokia pati."""
    before = cents((raw["gross"] + raw["discount"]) * qty / raw["qty"])
    discount = max(before - gross, ZERO)
    share = raw["order_discount"] / raw["discount"] if raw["discount"] else ZERO
    return {**raw, "qty": qty, "gross": gross, "discount": discount, "order_discount": cents(discount * share)}


def invoiced_lines(order, saved, language="lt"):
    """Jau išrašytos sąskaitos eilutės su dabartiniais užsakymo duomenimis. Kiekiai ir sumos nesikeičia."""
    raw = {l["key"]: l for l in order_lines(order, language)}
    return [
        take(raw[l["key"]], l["qty"], l["gross"]) if l["key"] in raw
        else {**l, "gift_card": False, "taxable": True, "discount": ZERO, "order_discount": ZERO, "order_rate": None}
        for l in saved
    ]


def merge_lines(groups, same_rate=False):
    """Kelių sąskaitų to paties užsakymo eilutės kartu."""
    out = {}
    for l in (l for lines in groups for l in lines):
        old = out.get(l["key"])
        if old is None:
            out[l["key"]] = dict(l)
            continue
        if same_rate and old["rate"] != l["rate"]:
            raise Review("Ta pati prekė sąskaitose yra su skirtingu PVM tarifu")
        for name in ("qty", "gross", "order_discount"):
            old[name] += l[name]
    return list(out.values())


def addition_lines(order, invoiced, language="lt"):
    """
    Kuo užsakymas papildytas po sąskaitos išrašymo. Tuščia, jei papildomai parduota nieko.

    invoiced - visų ankstesnių šio užsakymo sąskaitų eilutės (merge_lines)
    """
    lines = order_lines(order, language)
    before = {l["key"]: l for l in invoiced}
    total = sum((l["gross"] for l in lines), ZERO) - sum((l["gross"] for l in invoiced), ZERO)
    if total <= 0:
        return []

    now = {l["key"]: l["qty"] for l in lines}
    if any(now.get(k, 0) < l["qty"] for k, l in before.items() if not k.startswith("correction")):
        raise Review("Užsakyme pakeistos prekės, kurios jau yra sąskaitoje. Išrašykite kreditinę ir naują sąskaitą patys")

    added = []
    for l in lines:
        old = before.get(l["key"])
        if old is None:
            added.append(l)
        elif l["qty"] > old["qty"]:
            added.append(take(l, l["qty"] - old["qty"], max(l["gross"] - old["gross"], ZERO)))

    found = sum((l["gross"] for l in added), ZERO)
    if not found:
        main = max(lines, key=lambda l: l["gross"])
        return [{
            **main, "key": f"correction-{total}", "sku": "", "title": text("correction", language), "shipping": False,
            "qty": 1, "gross": total, "discount": ZERO, "order_discount": ZERO,
        }]
    if found != total:
        # Redaguojant Shopify persiskirsto nuolaidą ir tarp senų eilučių
        added = [l for l in added if l["gross"]]
        added = [take(l, l["qty"], g) for l, g in zip(added, allocate(total, [l["gross"] for l in added]))]
    return added


def credit_basis(refund, bases, credits):
    """
    Kurias sąskaitas tikslina grąžinimas: (sąskaitos, jų eilutės, jau grąžintos eilutės).

    bases   - [(sąskaita, eilutės)] pirminė ir papildomos
    credits - [(tikslinamos sąskaitos id, eilutės)]
    """
    everything = [l for _src, lines in credits for l in lines]
    if len(bases) == 1:
        return [bases[0][0]], bases[0][1], everything

    amount, _pending = refund_money(refund)
    want = {}
    for rl in _nodes(refund["refundLineItems"]):
        if not rl["lineItem"]["isGiftCard"]:
            key = rl["lineItem"]["id"].rsplit("/", 1)[-1]
            want[key] = want.get(key, 0) + rl["quantity"]

    fits, mixed = None, False
    for invoice, lines in bases:
        own = [l for src, ls in credits if src == invoice.id for l in ls]
        left = {l["key"]: l["qty"] for l in lines}
        for l in own:
            if not l["key"].startswith("correction"):
                left[l["key"]] = left.get(l["key"], 0) - l["qty"]
        rest = sum((l["gross"] for l in lines), ZERO) - sum((l["gross"] for l in own), ZERO)
        if rest < 0 or any(q < 0 for q in left.values()):
            mixed = True    # ankstesnė kreditinė jau apėmė kelias sąskaitas
        elif fits is None and rest >= amount and all(left.get(k, 0) >= q for k, q in want.items()):
            fits = ([invoice], lines, own)
    if fits and not mixed:
        return fits
    used = [inv for inv, lines in bases if any(l["key"] in want for l in lines)]
    return used or [inv for inv, _lines in bases], merge_lines((lines for _inv, lines in bases), same_rate=True), everything


def vat_country(order, source):
    """Šalis PVM: pagal nustatymą, o jei to adreso nėra - pagal kitą."""
    ship, bill = order.get("shippingAddress") or {}, order.get("billingAddress") or {}
    first, second = (ship, bill) if source == "shipping" else (bill, ship)
    return (first.get("countryCodeV2") or second.get("countryCodeV2") or "").upper()


def _own_rate(line, ctx):
    """Tarifas, kurį parenkame patys, nežiūrėdami į parduotuvės PVM."""
    country, known = ctx.country, ctx.product_rates.get(line["sku"])
    if country not in EU_COUNTRIES or (country != "LT" and ctx.buyer_vat_valid):
        return ZERO
    if country != "LT" and ctx.oss:
        if known is not None and known != LT_STANDARD_RATE:
            ctx.warn(
                f"Prekei „{line['title']}“ Lietuvoje taikomas {known:f} % PVM, o į {country} pritaikytas "
                f"standartinis {EU_STANDARD_RATES[country]:f} %. Patikrinkite, ar ten nėra lengvatos"
            )
        return EU_STANDARD_RATES[country]
    return ctx.default_rate if known is None else known


def _line_rate(line, ctx):
    """Pirmiausia parduotuvės tarifas, o jei jo nėra arba jis netinka - mūsų parinktas."""
    rate, country = line["order_rate"] if ctx.use_shop_vat else None, ctx.country
    if rate:
        if country not in EU_COUNTRIES:
            raise Review(f"Užsakyme į {country} pritaikytas {rate:f} % mokestis - patikrinkite Shopify mokesčius")
        if country != "LT" and not ctx.oss and rate not in LT_RATES:
            raise Review(f"Užsakyme į {country} pritaikytas {rate:f} % PVM, o OSS neįjungta")
        foreign = country != "LT" and ctx.oss
        if foreign and rate in LT_RATES and rate != EU_STANDARD_RATES[country] and rate == ctx.default_rate:
            if ctx.buyer_vat_valid:
                raise Review(f"OSS įjungta, bet užsakyme į {country} pritaikytas lietuviškas {rate:f} % PVM")
        elif foreign or rate in LT_RATES:
            return rate
        own = _own_rate(line, ctx)
        ctx.warn(f"Užsakyme į {country} nurodytas netinkamas {rate:f} % PVM tarifas, todėl pritaikytas {own:f} %")
        return own

    if ctx.use_shop_vat:
        # 0 % nustatė pati parduotuvė arba kitos eilutės su PVM, o ši pažymėta kaip neapmokestinama
        if (country == "LT" and line.get("zero") == "zero") or (ctx.order_has_tax and not line["taxable"]):
            line["shop_zero"] = True
            return ZERO
        if country == "LT" and line.get("zero") == "class" and line["sku"] not in ctx.product_rates:
            ctx.warn(
                f"Prekei „{line['title']}“ parduotuvėje parinkta mokesčio klasė be PVM tarifo, "
                f"todėl pritaikytas {ctx.default_rate:f} %"
            )
    return _own_rate(line, ctx)


def price_lines(lines, ctx):
    """Prideda tarifą, sumą be PVM, PVM ir vieneto kainą."""
    if ctx.is_payer and not ctx.country:
        raise Review("Užsakyme nėra pirkėjo šalies, todėl neaišku, kokį PVM taikyti")
    ctx.order_has_tax = any(l["order_rate"] for l in lines)

    out = []
    for l in lines:
        l = dict(l)
        l["kind"] = ctx.product_kinds.get(l["sku"], l["kind"]) if l["sku"] else l["kind"]
        l["rate"] = _line_rate(l, ctx) if ctx.is_payer and not l["shipping"] else ZERO
        out.append(l)

    if ctx.is_payer:
        # Pristatymo PVM: iš užsakymo, o jei nenurodytas - toks kaip didžiausios prekės eilutės
        goods = [l for l in out if not l["shipping"]]
        main = max(goods, key=lambda l: l["gross"], default=None)
        for l in out:
            if l["shipping"]:
                l["rate"] = _line_rate(l, ctx) if (l["order_rate"] and ctx.use_shop_vat) or main is None else main["rate"]

    for l in out:
        finish_line(l)
    return out


def finish_line(l):
    l["net"], l["vat"] = split_vat(l["gross"], l["rate"])
    l["discount_net"] = split_vat(l["discount"], l["rate"])[0]
    return l


def refund_lines(refund, sold, credited, language="lt"):
    """
    Kreditinės eilutės. Suma visada lygi realiai grąžintiems pinigams:
      - grąžinta mažiau nei prekių vertė (pvz. išskaičiuotas mokestis) - eilutės mažinamos proporcingai
      - grąžinta daugiau - likutis eina pristatymui arba į „Kainos korekcija“

    sold     - pradinės SF eilutės
    credited - ankstesnių kreditinių eilutės
    """
    amount, _pending = refund_money(refund)
    by_key = {l["key"]: l for l in sold}

    done_qty, done_gross = {}, {}
    for l in credited:
        key = l["key"].split("-", 2)
        if key[0] == "correction" and len(key) == 3:
            done_gross[key[2]] = done_gross.get(key[2], ZERO) + l["gross"]     # grąžinta dalis tos eilutės sumos
            continue
        done_qty[l["key"]] = done_qty.get(l["key"], 0) + l["qty"]
        done_gross[l["key"]] = done_gross.get(l["key"], ZERO) + l["gross"]

    def left_gross(l):
        return max(l["gross"] - done_gross.get(l["key"], ZERO), ZERO)

    sold_total = sum((l["gross"] for l in sold), ZERO)
    credited_total = sum((l["gross"] for l in credited), ZERO)

    lines = []
    for rl in _nodes(refund["refundLineItems"]):
        item = rl["lineItem"]
        if item["isGiftCard"]:
            amount -= money(rl["subtotalSet"])
            continue
        src = by_key.get(item["id"].rsplit("/", 1)[-1])
        if src is None:
            continue
        if rl.get("gross") and not rl["quantity"]:
            # WooCommerce: grąžinta dalis eilutės sumos, bet ne pati prekė
            lines.append({
                **src, "key": f"correction-{src['rate']:f}-{src['key']}", "sku": "", "title": text("correction", language),
                "qty": 1, "gross": min(Decimal(rl["gross"]), left_gross(src)),
            })
            continue
        if not rl["quantity"]:
            continue
        left_qty = src["qty"] - done_qty.get(src["key"], 0)
        qty = rl["quantity"]
        if qty > left_qty:
            raise Review("Grąžinta daugiau vienetų, nei yra sąskaitoje")
        gross = min(Decimal(rl["gross"]), left_gross(src)) if rl.get("gross") else cents(left_gross(src) * qty / left_qty)
        lines.append({**src, "qty": qty, "gross": gross})

    if amount <= 0:
        return []
    if amount > sold_total - credited_total:
        raise Review("Grąžinta suma didesnė už likusią sąskaitos sumą")

    items_total = sum((l["gross"] for l in lines), ZERO)
    rest = amount - items_total
    if 0 < rest <= CENT * sum(l["qty"] for l in lines):
        # Vieneto kainos apvalinimas
        for l in lines:
            src = by_key.get(l["key"])
            part = min(rest, left_gross(src) - l["gross"]) if src else ZERO
            if part > 0:
                l["gross"] += part
                rest -= part
    if rest < 0:
        for l, part in zip(lines, allocate(amount, [l["gross"] for l in lines])):
            l["gross"] = part
    elif rest > 0:
        if _nodes(refund["refundShippingLines"]):
            for src in sold:
                part = min(rest, left_gross(src)) if src["shipping"] else ZERO
                if part > 0:
                    lines.append({**src, "gross": part})
                    rest -= part
        if rest > 0:
            # Grąžinimas be prekės: dalijama pagal sąskaitos PVM tarifus
            groups = {}
            for src in sold:
                groups.setdefault(src["rate"], []).append(src)
            weights = [sum((s["gross"] for s in g), ZERO) for g in groups.values()]
            for (rate, group), part in zip(groups.items(), allocate(rest, weights)):
                if part > 0:
                    main = max(group, key=lambda s: s["gross"])
                    lines.append({
                        "key": f"correction-{rate:f}", "sku": "", "title": text("correction", language),
                        "kind": main["kind"], "shipping": main["shipping"], "qty": 1,
                        "gross": part, "rate": rate,
                    })

    lines = [l for l in lines if l["gross"] > 0]
    for l in lines:
        l["discount"] = l["order_discount"] = ZERO
        finish_line(l)
    return lines


def dump_lines(lines):
    """Eilutės saugojimui JSON lauke."""
    keys = ("key", "sku", "title", "kind", "shipping", "qty", "gross", "rate", "order_discount")
    return [{k: str(l[k]) if isinstance(l[k], Decimal) else l[k] for k in keys} for l in lines]


def load_lines(data):
    return [{
        **l, "gross": Decimal(l["gross"]), "rate": Decimal(l["rate"]),
        "order_discount": Decimal(l.get("order_discount") or 0),
    } for l in data]
