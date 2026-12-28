"""
Etsy pardavimai iš parsisiųstų failų. API neturime, todėl vartotojas įkelia CSV (arba juos išsaugotus XLSX):

    EtsySoldOrders      užsakymai: pirkėjas, adresas, nuolaidos, sumos, Adjusted Order Total po grąžinimo
    EtsySoldOrderItems  prekių eilutės
    etsy_statement      mėnesio ataskaita: grąžinimų datos (neprivaloma)

Užsakymas saugomas tokios pačios formos, kokią grąžina Shopify (queries.fetch_order), todėl PVM,
kreditinės, perskaičiavimas ir istorija veikia tuo pačiu kodu.
"""
import csv
import html
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from ..validators.vat_klas import EU_COUNTRIES
from .client import ShopifyError
from .mapper import CENT, ZERO, allocate, cents
from .models import EtsyOrder, ShopifyStore
from .texts import COUNTRIES

MAX_FILES = 24
MAX_SIZE = 15 * 1024 * 1024
MAX_ROWS = 100_000

KINDS = {
    # Tikrinama iš eilės
    "items": {"order id", "item name", "quantity", "price"},
    "orders": {"order id", "order value", "order total"},
    "statement": {"date", "type", "title", "info", "net"},
    # Etsy siūlo ir šiuos failus, bet sąskaitoms jų nereikia
    "payments": {"payment id", "order id", "gross amount"},
    "deposits": {"date", "amount", "bank account ending digits"},
}
US_TAX_LIMIT = Decimal("0.15")      # JAV pardavimo mokestis su vietiniais priedais būna iki ~12 %
NO_REFUND_DATE = "Nežinoma grąžinimo data. Įkelkite to mėnesio Etsy ataskaitą (etsy_statement) ir sukurkite sąskaitas dar kartą"
NO_REFUND_SUM = "Nežinoma grąžinta suma. Įkelkite naują to mėnesio, kai parduota, Orders failą ir sukurkite sąskaitas dar kartą"
ETSY_VAT = "PVM iš pirkėjo surinko Etsy, todėl sąskaitos automatiškai nekuriame. Dėl jos pasitarkite su buhalteriu"


class EtsyFileError(ShopifyError):
    pass


# ────────────────────────────────────────────────────────────
# Failo skaitymas
# ────────────────────────────────────────────────────────────

def _header(value):
    """JK paskyrose Etsy rašo „Delivery“ vietoj „Ship“ ar „Shipping“."""
    name = " ".join(str(value or "").replace("\ufeff", "").lower().split())
    if name in ("delivery", "delivery discount", "order delivery"):
        return name.replace("delivery", "shipping")
    name = re.sub(r"^delivery ", "ship ", name)
    return name.replace("postcode", "zipcode").replace("dispatched", "shipped")


def _decode(raw):
    for encoding in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _rows(name, raw):
    if raw[:2] == b"PK":
        from openpyxl import load_workbook

        try:
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception:
            raise EtsyFileError(f"{name}: nepavyko atidaryti Excel failo")
        rows = book.worksheets[0].iter_rows(values_only=True)
    else:
        text = _decode(raw)
        first = text.lstrip("\r\n").split("\n", 1)[0]
        delimiter = max(",;\t", key=first.count)
        rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        for i, row in enumerate(rows):
            if i > MAX_ROWS:
                raise EtsyFileError(f"{name}: failas per didelis")
            yield row
    except csv.Error:
        raise EtsyFileError(f"{name}: failas sugadintas")


def read_file(name, raw):
    """(rūšis, eilutės kaip žodynai)"""
    rows = _rows(name, raw)
    head = []
    for row in rows:
        if any(str(v or "").strip() for v in row):
            head = [_header(v) for v in row]
            break
    kind = next((k for k, need in KINDS.items() if need <= set(head)), None)
    if kind is None:
        raise EtsyFileError(
            f"{name}: tai ne Orders, Order Items ar mėnesio ataskaitos failas. "
            "Jei stulpeliai ne anglų kalba, prieš atsisiųsdami pakeiskite Etsy kalbą į anglų"
        )
    out = []
    for row in rows:
        item = {h: ("" if v is None else html.unescape(v).strip() if isinstance(v, str) else v) for h, v in zip(head, row) if h}
        if any(v != "" for v in item.values()):
            out.append(item)
    return kind, out


def number(value):
    """Suma arba None, jei langelis tuščias. Tinka 1,234.50, 43,90, -€3.20 ir --"""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return cents(Decimal(str(value)))
    text = str(value or "").replace("\u2212", "-")
    negative = "-" in text or text.strip().startswith("(")
    text = re.sub(r"[^\d.,]", "", text)
    if not re.search(r"\d", text):
        return None
    if "," in text and "." in text:
        text = text.replace("," if text.rfind(".") > text.rfind(",") else ".", "")
    if re.fullmatch(r"\d{1,3}(,\d{3})+", text):
        text = text.replace(",", "")
    try:
        amount = cents(Decimal(text.replace(",", ".")))
    except InvalidOperation:
        raise EtsyFileError(f"Neteisinga suma „{value}“")
    return -amount if negative else amount


def order_number(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value or "").strip().lstrip("#")
    if re.fullmatch(r"\d(?:[.,]\d+)?E\+?\d+", text, re.I):
        raise EtsyFileError("Excel sugadino užsakymų numerius. Įkelkite failą tokį, kokį atsisiuntėte iš Etsy")
    return text


_SHORT = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})$")
_TEXT_DATES = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B, %Y", "%d %b, %Y", "%d %B %Y", "%d %b %Y")


def date_reader(name, values):
    """
    Funkcija, kuri supranta šio failo datas. Etsy rašo mėnuo/diena/metai, bet perrašius failą kita
    programa tvarka gali apsiversti, todėl sprendžiame pagal visas failo datas ir mėnesį pavadinime.

    Lietuviškas Excel, atidaręs CSV, 12/11/20 paverčia lapkričio 12 d., o 12/17/20 palieka tekstu,
    nes 17 mėnesio nėra. Tokias datas reikia apversti atgal.
    """
    parts = [m.groups() for v in values if isinstance(v, str) and (m := _SHORT.match(v.strip()))]
    month_first = not any(int(a) > 12 for a, _b, _y in parts)
    if month_first and parts and not any(int(b) > 12 for _a, b, _y in parts):
        hint = re.search(r"20\d\d[-_](\d{1,2})(?!\d)", name)
        if hint and {int(b) for _a, b, _y in parts} == {int(hint[1])} != {int(a) for a, _b, _y in parts}:
            month_first = False
    if not month_first and any(int(b) > 12 for _a, b, _y in parts):
        raise EtsyFileError(f"{name}: faile sumaišyti datų formatai")

    cells = [v for v in values if isinstance(v, date)]
    swapped = bool(cells) and all(v.day <= 12 for v in cells) and (
        any(int(b) > 12 for _a, b, _y in parts) or len({v.day for v in cells}) < len({v.month for v in cells})
    )

    def read(value):
        if isinstance(value, date):
            day = value.date() if isinstance(value, datetime) else value
            return day.replace(month=day.day, day=day.month) if swapped else day
        text = str(value or "").strip()
        try:
            if m := _SHORT.match(text):
                a, b, year = (int(x) for x in m.groups())
                month, day = (a, b) if month_first else (b, a)
                return date(year + 2000 if year < 100 else year, month, day)
            for fmt in _TEXT_DATES:
                try:
                    return datetime.strptime(text, fmt).date()
                except ValueError:
                    continue
        except ValueError:
            pass
        raise EtsyFileError(f"{name}: nesuprantama data „{text}“")

    return read


# ────────────────────────────────────────────────────────────
# Šalys
# ────────────────────────────────────────────────────────────

def _plain(name):
    name = unicodedata.normalize("NFKD", str(name or "").replace("\u2019", "'")).encode("ascii", "ignore").decode().lower().replace("&", "and")
    return re.sub(r"[^a-z]+", " ", name).strip().removeprefix("the ")


_COUNTRY_CODES = {_plain(names[1]): code for code, names in COUNTRIES.items()}
_COUNTRY_CODES.update({
    "united states of america": "US", "usa": "US", "great britain": "GB", "uk": "GB", "czech republic": "CZ",
    "turkey": "TR", "macedonia": "MK", "hong kong": "HK", "macao": "MO", "macau": "MO", "korea republic of": "KR",
    "republic of korea": "KR", "russian federation": "RU", "viet nam": "VN", "taiwan province of china": "TW",
    "ivory coast": "CI", "swaziland": "SZ", "cape verde": "CV", "burma": "MM", "moldova republic of": "MD",
    "holland": "NL", "republic of ireland": "IE", "slovak republic": "SK", "vatican city": "VA",
})


def country_code(name):
    text = str(name or "").strip()
    if len(text) == 2 and text.upper() in COUNTRIES:
        return text.upper()
    return _COUNTRY_CODES.get(_plain(text), "")


# ────────────────────────────────────────────────────────────
# Užsakymas Shopify forma
# ────────────────────────────────────────────────────────────

def _bag(amount, currency):
    return {"presentmentMoney": {"amount": str(amount), "currencyCode": currency}}


def _at(day):
    return f"{day.isoformat()}T10:00:00Z"


def _refund_left(row):
    """
    Kiek užsakyme liko po grąžinimo (be Etsy surinkto mokesčio) arba None, jei grąžinimo nebuvo.

    Dalis Etsy failų Adjusted Order Total be grąžinimo palieka tuščią, kiti visur rašo 0. Todėl nulis
    reiškia pilną grąžinimą tik tada, kai faile yra ir tuščių langelių arba pardavėjui nieko neliko.
    """
    adjusted, net = number(row.get("adjusted order total")), number(row.get("order net"))
    if "cancel" in str(row.get("status") or "").lower() and not adjusted:
        return ZERO
    if adjusted is None:
        return None
    if adjusted <= 0:
        return ZERO if row.get("zero is refund") or (net is not None and net <= 0) else None
    if adjusted >= abs(number(row.get("order total")) or ZERO):
        return None
    adjusted_net = number(row.get("adjusted net order amount"))
    if adjusted_net:
        return adjusted_net + abs(number(row.get("adjusted card processing fees")) or ZERO)
    return adjusted


def _refunded(row, sold):
    left = _refund_left(row)
    if left is None:
        return ZERO
    total = abs(number(row.get("order total")) or ZERO)
    if left and not number(row.get("adjusted net order amount")) and total:
        left = cents(left * sold / total)       # Adjusted Order Total yra su mokesčiu
    return min(max(sold - left, ZERO), sold)


def _totals(row, items):
    """
    (nuolaida, pristatymas, pristatymo nuolaida, parduota suma, Etsy surinktas mokestis, pastaba)

    Order Total yra su mokesčiu, kurį Etsy surinko pati (JAV, JK ir pan.). Tai ne pardavėjo pajamos.
    JAV mokesčio stulpelyje Sales Tax dažnai nėra, bet Order Net su komisiniais jo neapima.
    """
    goods = sum((i["price"] * i["qty"] for i in items), ZERO)
    get = lambda name: abs(number(row.get(name)) or ZERO)
    discount, ship, ship_off = get("discount amount"), get("shipping"), get("shipping discount")
    tax, total = get("sales tax"), get("order total")
    vats = [i["vat"] for i in items]
    net, fees = number(row.get("order net")), get("card processing fees")
    hidden = total - net - fees if net is not None and total - net - fees > 0 else ZERO
    if _refund_left(row) is not None:
        hidden = ZERO       # po grąžinimo Order Net sumažėja ir mokesčio nebeparodo
        if country_code(row.get("ship country")) not in EU_COUNTRIES:
            hidden = max(total - (goods - discount + ship - min(ship_off, ship)), ZERO)
    taxes = list(dict.fromkeys([ZERO, tax, hidden, sum(vats, ZERO), max(vats, default=ZERO), tax + sum(vats, ZERO), tax + max(vats, default=ZERO)]))
    for off in dict.fromkeys([min(ship_off, ship), ZERO]):
        for collected in taxes:
            if goods - discount + ship - off == total - collected:
                return discount, ship, off, total - collected, collected, ""
    off = min(ship_off, ship)
    sold = goods - discount + ship - off
    if country_code(row.get("ship country")) == "US" and not tax and 0 < total - sold <= sold * US_TAX_LIMIT:
        # PayPal užsakymuose Etsy mokesčio neparodo niekur, jis matomas tik kaip didesnė Order Total
        note = f"Etsy suma didesnė {total - sold:.2f}: laikome, kad tai JAV mokestis, kurį surinko Etsy"
        return discount, ship, off, sold, total - sold, note
    # Nesutampa: užsakymas pateks prie „Reikia patikrinti“ su tiksliu skirtumu
    return discount, ship, off, total - tax, tax, ""


def build_order(order_id, row, items):
    currency = str(row.get("currency") or items[0]["currency"] or "EUR").upper()[:3]
    discount, ship, ship_off, sold, collected, note = _totals(row, items)
    first = items[0]
    country = str(row.get("ship country") or first["address"]["country"] or "").strip()
    name = str(row.get("full name") or first["address"]["name"] or "").strip()
    address = {
        "name": name, "company": None,
        "address1": str(row.get("street 1") or first["address"]["address1"]),
        "address2": str(row.get("street 2") or first["address"]["address2"]),
        "city": str(row.get("ship city") or first["address"]["city"]),
        "provinceCode": str(row.get("ship state") or first["address"]["state"]),
        "zip": str(row.get("ship zipcode") or first["address"]["zip"]),
        "country": country, "countryCodeV2": country_code(country),
    }
    digital = not country and not address["address1"]
    shares = allocate(discount, [i["price"] * i["qty"] for i in items])
    method = str(row.get("payment method") or "").lower()
    outside = any(w in method for w in ("paypal", "check", "cheque", "money order", "bank transfer", "other"))
    # Etsy užsakymus priima tik apmokėtus, todėl be mokėjimo datos tinka pardavimo
    paid = _at(first["paid"] or first["date"])
    return {
        "id": f"gid://etsy/Order/{order_id}",
        "name": f"#{order_id}",
        "createdAt": _at(first["date"]), "processedAt": paid,
        "test": False, "edited": False, "taxesIncluded": True, "displayFinancialStatus": "PAID",
        "presentmentCurrencyCode": currency,
        "totalPriceSet": _bag(sold, currency), "currentTotalPriceSet": _bag(sold, currency),
        "totalRefundedSet": _bag(ZERO, currency), "totalReceivedSet": _bag(sold, currency),
        "totalOutstandingSet": _bag(ZERO, currency),
        "totalTipReceivedSet": None, "originalTotalDutiesSet": None,
        "customAttributes": [], "billingAddress": address, "shippingAddress": None if digital else address,
        "transactions": [{
            "kind": "SALE", "status": "SUCCESS", "processedAt": paid,
            "gateway": method if outside else "etsy", "amountSet": _bag(sold, currency),
        }],
        "lineItems": {"nodes": [{
            "id": f"gid://etsy/LineItem/{i['id']}", "name": i["name"], "sku": i["sku"],
            "quantity": i["qty"], "currentQuantity": i["qty"], "requiresShipping": not digital,
            "isGiftCard": False, "taxable": True, "originalUnitPriceSet": _bag(i["price"], currency),
            "discountAllocations": [{
                "allocatedAmountSet": _bag(share, currency),
                "discountApplication": {"targetSelection": "ALL", "targetType": "LINE_ITEM", "value": {}},
            }] if share else [],
            "taxLines": [], "customAttributes": [],
        } for i, share in zip(items, shares)]},
        "shippingLines": {"nodes": [{
            "id": f"gid://etsy/Shipping/{order_id}-s", "title": "",
            "originalPriceSet": _bag(ship, currency), "discountedPriceSet": _bag(ship - ship_off, currency), "taxLines": [],
        }] if ship else []},
        "refunds": [],
        # Tik Etsy: iš šių laukų add_refunds sudeda grąžinimus
        "marketplaceTax": str(collected),
        "notes": [note] if note else [],
        "refundedTotal": str(_refunded(row, sold)),
        "refundRows": [],
    }


def _refund(order, key, day, amount, full, review=""):
    currency = order["presentmentCurrencyCode"]
    at = _at(day) if day else order["processedAt"]
    return {
        "id": f"gid://etsy/Refund/{legacy(order)}-{key}", "createdAt": at,
        "totalRefundedSet": _bag(amount, currency),
        "transactions": {"nodes": [{
            "kind": "REFUND", "status": "SUCCESS", "processedAt": at,
            "gateway": order["transactions"][0]["gateway"], "amountSet": _bag(amount, currency),
        }]},
        "refundShippingLines": {"nodes": [{"id": "s"}] if full else []},
        "refundLineItems": {"nodes": [
            {"quantity": i["quantity"], "subtotalSet": None, "lineItem": {"id": i["id"], "isGiftCard": False}}
            for i in order["lineItems"]["nodes"]
        ] if full else []},
        "review": review,
    }


def legacy(order):
    return order["id"].rsplit("/", 1)[-1]


def add_refunds(order):
    """
    Grąžinimai iš ataskaitos eilučių (data, suma) ir Adjusted Order Total (tik bendra suma).
    Kas ataskaitoje dar nerasta, lieka be datos ir laukia patikrinimo.
    """
    sold = Decimal(order["totalPriceSet"]["presentmentMoney"]["amount"])
    known_total = Decimal(order["refundedTotal"])
    currency = order["presentmentCurrencyCode"]
    rows = sorted(order["refundRows"], key=lambda r: r["date"])

    amounts = [Decimal(r["amount"]) if r["amount"] and r["currency"] == currency else None for r in rows]
    unknown = [i for i, a in enumerate(amounts) if a is None]
    if len(unknown) == 1:
        others = sum((a for a in amounts if a is not None), ZERO)
        if not rows[unknown[0]]["partial"]:
            amounts[unknown[0]] = sold - others
        elif known_total > others:
            amounts[unknown[0]] = known_total - others

    out, done, days = [], ZERO, {}
    for r, amount in zip(rows, amounts):
        day = date.fromisoformat(r["date"])
        days[day] = days.get(day, 0) + 1
        key = f"{day:%Y%m%d}" + (f"-{days[day]}" if days[day] > 1 else "")
        if amount is None:
            out.append(_refund(order, key, day, sold, False, NO_REFUND_SUM))
            continue
        # Ataskaitoje suma gali būti su mokesčiu, kurį Etsy grąžina pati
        amount = min(amount, sold - done)
        if amount <= 0:
            continue
        out.append(_refund(order, key, day, amount, done == 0 and amount == sold))
        done += amount
    if None not in amounts:
        left = min(known_total, sold) - done
        if left > CENT:
            out.append(_refund(order, "x", None, left, left == sold, NO_REFUND_DATE))
    order["refunds"] = out
    return order


# ────────────────────────────────────────────────────────────
# Įkėlimas
# ────────────────────────────────────────────────────────────

def _title(row, order_id):
    """Prekė su pasirinktu variantu: „Pagalvėlė (Color: White)“."""
    name = str(row.get("item name") or "").strip() or f"Etsy {order_id}"
    variant = re.sub(r"\s*:\s*", ": ", re.sub(r"\s*,\s*", ", ", str(row.get("variations") or "").strip()))
    return f"{name[:252 - len(variant)]} ({variant})" if variant and len(variant) < 150 else name


def _read_items(name, rows, out):
    read = date_reader(name, [r.get("sale date") for r in rows] + [r.get("date paid") for r in rows])
    # Užsakymo eilutės viename faile keičia ankstesnę to paties užsakymo versiją, o ne prisideda prie jos
    found = {}
    for r in rows:
        order_id = order_number(r.get("order id"))
        price, qty = number(r.get("price")), number(r.get("quantity"))
        if not order_id or price is None or not qty:
            continue
        if qty != int(qty):
            raise EtsyFileError(f"{name}: neteisingas kiekis užsakyme {order_id}")
        lines = found.setdefault(order_id, [])
        lines.append({
            "id": f"{order_id}-{len(lines) + 1}",
            "name": _title(r, order_id),
            # Be SKU naudojame skelbimo numerį, kad ta pati prekė visada turėtų tą patį kodą
            "sku": str(r.get("sku") or "").strip() or order_number(r.get("listing id")),
            "qty": int(qty), "price": abs(price), "vat": abs(number(r.get("vat paid by buyer")) or ZERO),
            "currency": r.get("currency") or "",
            "date": read(r.get("sale date")),
            "paid": read(r["date paid"]) if r.get("date paid") else None,
            "address": {
                "name": r.get("ship name") or "", "address1": r.get("ship address1") or "",
                "address2": r.get("ship address2") or "", "city": r.get("ship city") or "",
                "state": r.get("ship state") or "", "zip": r.get("ship zipcode") or "",
                "country": r.get("ship country") or "",
            },
        })
    out.update(found)


def _read_statement(name, rows, out):
    rows = [r for r in rows if str(r.get("type") or "").strip().lower() == "refund"]
    read = date_reader(name, [r.get("date") for r in rows])
    found = {}
    for r in rows:
        title = f"{r.get('title') or ''} {r.get('info') or ''}"
        m = re.search(r"#\s*(\d+)", title)
        if not m:
            continue
        amount = number(r.get("amount"))
        found.setdefault(m[1], []).append({
            "date": read(r.get("date")).isoformat(), "partial": "partial" in title.lower(),
            "amount": str(abs(amount)) if amount else "", "currency": str(r.get("currency") or "").upper(),
        })
    for order_id, refunds in found.items():
        _merge_rows(out.setdefault(order_id, []), refunds)


def _merge_rows(old, new):
    """Prideda tik dar neturimas eilutes. Du vienodi grąžinimai tame pačiame faile lieka du."""
    for r in new:
        if old.count(r) < new.count(r):
            old.append(r)


def load_files(store, files):
    """files: [(pavadinimas, baitai)]. Išsaugo užsakymus ir grąžina, kas rasta."""
    if not files:
        raise EtsyFileError("Pasirinkite failus")
    if len(files) > MAX_FILES:
        raise EtsyFileError(f"Vienu metu galima įkelti iki {MAX_FILES} failų")

    orders, items, refunds, report = {}, {}, {}, []
    for name, raw in files:
        kind, rows = read_file(name, raw)
        report.append({"name": name, "kind": kind, "rows": len(rows)})
        if kind == "items":
            _read_items(name, rows, items)
        elif kind == "statement":
            _read_statement(name, rows, refunds)
        elif kind == "orders":
            rows = [r for r in rows if order_number(r.get("order id"))]
            zero = any(number(r.get("adjusted order total")) is None for r in rows)
            orders.update({order_number(r["order id"]): {**r, "zero is refund": zero} for r in rows})

    ids = {*orders, *items, *refunds}
    with transaction.atomic():
        ShopifyStore.objects.select_for_update().get(pk=store.pk)
        saved = {}
        id_list = sorted(ids)
        for i in range(0, len(id_list), 500):
            saved.update({o.order_id: o for o in store.etsy_orders.filter(order_id__in=id_list[i:i + 500])})
        new, changed, no_items, no_order, unknown = [], [], 0, 0, set()
        for order_id in id_list:
            obj, row, lines = saved.get(order_id), orders.get(order_id), items.get(order_id)
            if row and lines:
                data = build_order(order_id, row, lines)
                if obj:
                    data["refundRows"] = obj.data["refundRows"]
                    if Decimal(data["refundedTotal"]) < Decimal(obj.data["refundedTotal"]):
                        data["refundedTotal"] = obj.data["refundedTotal"]     # įkeltas senesnis failas
            elif obj:
                data = {**obj.data, "refundRows": list(obj.data["refundRows"])}
                if row:
                    # Tik Orders failas: prekės jau žinomos, gali būti naujas grąžinimas
                    data["refundedTotal"] = _refunded_again(row, data)
            else:
                no_items += bool(row)
                no_order += bool(lines)
                continue
            _merge_rows(data["refundRows"], refunds.get(order_id, []))
            add_refunds(data)
            address = data["billingAddress"]
            if address["country"] and not address["countryCodeV2"]:
                unknown.add(address["country"])
            if obj is None:
                new.append(EtsyOrder(store=store, order_id=order_id, data=data))
            elif obj.data != data:
                obj.data, obj.updated_at = data, timezone.now()
                changed.append(obj)
        EtsyOrder.objects.bulk_create(new, batch_size=500)
        EtsyOrder.objects.bulk_update(changed, ["data", "updated_at"], batch_size=200)
        _drop_old_reviews(store, changed)

    if not new and not changed and not saved:
        if no_items:
            raise EtsyFileError("Trūksta Order Items failo. Įkelkite jį kartu su Orders failu")
        if no_order:
            raise EtsyFileError("Trūksta Orders failo. Įkelkite jį kartu su Order Items failu")
        raise EtsyFileError("Failuose nerasta užsakymų")

    warnings = []
    extra = [f["name"] for f in report if f["kind"] in ("payments", "deposits")]
    if extra:
        warnings.append(f"Šių failų sąskaitoms nereikia, juos praleidome: {', '.join(extra)}")
    if no_items:
        warnings.append(f"Užsakymų be prekių: {no_items}. Įkelkite to paties laikotarpio Order Items failą")
    if no_order:
        warnings.append(f"Prekių be užsakymo: {no_order}. Įkelkite to paties laikotarpio Orders failą")
    if unknown:
        warnings.append(f"Neatpažintos šalys: {', '.join(sorted(unknown)[:10])}")
    undated = sum(any(r["review"] == NO_REFUND_DATE for r in o.data["refunds"]) for o in [*new, *changed])
    if undated:
        warnings.append(f"Grąžinimų be datos: {undated}. Įkelkite to mėnesio ataskaitą (etsy_statement)")
    return {"files": report, "new": len(new), "changed": len(changed), "known": len(saved) - len(changed), "warnings": warnings}


def _refunded_again(row, data):
    sold = Decimal(data["totalPriceSet"]["presentmentMoney"]["amount"])
    return str(max(Decimal(data["refundedTotal"]), _refunded(row, sold)))


def _drop_old_reviews(store, orders):
    """Grąžinimas be datos gavo datą ir naują numerį, todėl senas įrašas prie „Reikia patikrinti“ nebereikalingas."""
    for i in range(0, len(orders), 200):
        part = orders[i:i + 200]
        store.documents.filter(
            kind="refund", status="review", order_id__in=[o.order_id for o in part],
        ).exclude(shopify_id__in=[r["id"].rsplit("/", 1)[-1] for o in part for r in o.data["refunds"]]).delete()


def load_orders(store):
    for data in store.etsy_orders.order_by("id").values_list("data", flat=True).iterator(chunk_size=500):
        yield data
