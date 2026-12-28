"""
Pirkėjo PVM kodo paieška visuose Shopify atsiųstuose užsakymo duomenyse.

Su šalies prefiksu (DE123456789) kodas atpažįstamas bet kuriame lauke. Be prefikso - tik lauke, kurio
pavadinimas reiškia PVM arba mokesčių kodą, kitaip juo palaikytume telefoną ar užsakymo numerį.
Ar kodas tikras, sprendžia VIES (importer.vat_context).
"""
import re
from dataclasses import dataclass

from ..validators.vat_validator import VAT_FORMAT_PATTERNS

MAX_CANDIDATES = 5
MIN_LENGTH = 6          # trumpesni (Rumunija) tekste per daug panašūs į paprastus skaičius
SEPARATORS = " .-/:_\u00a0"

# Laukas tikrai skirtas PVM kodui
VAT_WORDS = {
    "vat", "vatid", "vatin", "vatno", "vatnr", "vatnumber", "pvm", "pvmkodas", "tva", "iva", "piva",
    "ust", "ustid", "ustidnr", "mwst", "btw", "moms", "dph", "pvn", "alv",
}
# Mokesčių kodas, kuris gali būti ir asmens
TAX_WORDS = {"nip", "nif", "cif", "oib", "dic", "taxid", "taxnumber", "taxcode"}
TAX_PAIRS = {"id", "number", "no", "nr", "code", "credential", "registration"}


@dataclass(frozen=True)
class Candidate:
    code: str
    explicit: bool      # iš PVM kodui skirto lauko


def _vies_prefix(country):
    country = (country or "").upper()
    return "EL" if country == "GR" else country


def is_vat_format(code):
    """Ar kodas su šalies prefiksu ir tinkamo ilgio, pvz. LT + 9 arba 12 skaitmenų."""
    pattern = VAT_FORMAT_PATTERNS.get(_vies_prefix(code[:2]))
    return bool(pattern and re.fullmatch(pattern, code[2:]))


def _words(key):
    key = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key or "")
    return set(re.findall(r"[^\W\d_]+", key.lower()))


def _key_kind(key):
    words = _words(key)
    if words & VAT_WORDS:
        return "vat"
    if words & TAX_WORDS or ("tax" in words and words & TAX_PAIRS):
        return "tax"
    return ""


_PREFIX_RE = re.compile(rf"(?<![^\W_])({'|'.join([*VAT_FORMAT_PATTERNS, 'GR'])})")


def _prefixed(text):
    """Kodai su šalies prefiksu. Jei tinka keli ilgiai (LT 100 000 000 001), pirmas ilgiausias."""
    text = (text or "").upper()
    for m in _PREFIX_RE.finditer(text):
        prefix, number, found = _vies_prefix(m.group(1)), "", []
        for i in range(m.end(), len(text)):
            ch = text[i]
            if ch in SEPARATORS:
                continue
            if not (ch.isascii() and ch.isalnum()) or len(number) >= 14:
                break
            number += ch
            at_end = i + 1 == len(text) or not text[i + 1].isalnum()
            if at_end and len(number) >= MIN_LENGTH and re.fullmatch(VAT_FORMAT_PATTERNS[prefix], number):
                found.append(prefix + number)
        yield from reversed(found)


def _fields(order):
    """(lauko pavadinimas, reikšmė). Laisvo teksto laukų pavadinimas tuščias."""
    for a in order.get("customAttributes") or []:
        yield a["key"], a["value"]
    for item in order["lineItems"]["nodes"]:
        for a in item.get("customAttributes") or []:
            yield a["key"], a["value"]
    for f in (order.get("localizedFields") or {}).get("nodes") or []:
        yield f["key"], f["value"]

    customer = order.get("customer") or {}
    entity = order.get("purchasingEntity") or {}
    yield "vat", ((entity.get("location") or {}).get("taxSettings") or {}).get("taxRegistrationId")
    yield "vat", (customer.get("taxSettings") or {}).get("taxId")
    for owner in (order, customer):
        for f in (owner.get("metafields") or {}).get("nodes") or []:
            yield f["key"], f["value"]

    for address in (order.get("billingAddress"), order.get("shippingAddress")):
        for name in ("company", "address2", "address1", "name"):
            yield "", (address or {}).get(name)
    company = entity.get("company") or {}
    for value in (order.get("note"), order.get("poNumber"), customer.get("note"), company.get("name"), company.get("externalId")):
        yield "", value


def buyer_countries(order):
    out = []
    for address in (order.get("billingAddress"), order.get("shippingAddress")):
        prefix = _vies_prefix((address or {}).get("countryCodeV2"))
        if prefix and prefix not in out:
            out.append(prefix)
    return out


def find_candidates(order, own_codes=()):
    """Galimi pirkėjo PVM kodai, patikimiausi pirmi. own_codes - pardavėjo kodai, jie praleidžiami."""
    countries = buyer_countries(order)
    own = {re.sub(r"[^A-Z0-9]", "", c.upper()) for c in own_codes if c}
    found = {}

    for key, value in _fields(order):
        value = str(value or "")
        if not any(ch.isdigit() for ch in value):
            continue
        kind = _key_kind(key)
        codes = list(_prefixed(value))
        if kind and not codes:
            number = re.sub(r"[^A-Z0-9]", "", value.upper())
            codes = [
                c + number for c in countries
                if len(number) >= MIN_LENGTH and re.fullmatch(VAT_FORMAT_PATTERNS.get(c, "(?!)"), number)
            ]
            if not codes and kind == "vat" and MIN_LENGTH <= len(number) <= 16:
                codes = [number]    # neteisingas formatas - parodysim įspėjimą
        for code in codes:
            if code not in own:
                found[code] = found.get(code, False) or kind == "vat"

    out = [Candidate(code, explicit) for code, explicit in found.items()]
    out.sort(key=lambda c: (not c.explicit, c.code[:2] not in countries))
    return out[:MAX_CANDIDATES]
