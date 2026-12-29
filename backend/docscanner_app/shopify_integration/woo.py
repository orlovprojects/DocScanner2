"""
WooCommerce pardavimai per REST API (wc/v3). Raktai tik skaitymo, parduotuvėje nieko nekeičiame.

Užsakymas paverčiamas tokios pačios formos, kokią grąžina Shopify (queries.fetch_order), todėl PVM,
kreditinės, perskaičiavimas ir istorija veikia tuo pačiu kodu, kaip ir Etsy.

Adresą įveda vartotojas, todėl jungiamės tik prie viešų IP adresų ir prie to paties, kurį patikrinome.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import time
import unicodedata
from datetime import datetime, timedelta, time as day_time, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urljoin, urlsplit

import certifi
import urllib3
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from ..services.encryption import decrypt_value
from .buyer_vat import VAT_WORDS, _key_kind
from .client import ShopifyAuthError, ShopifyError
from .mapper import CENT, EU_STANDARD_RATES, LT_RATES, ZERO, allocate, cents

MAX_BODY = 30 * 1024 * 1024
MAX_REDIRECTS = 4
TIMEOUT = urllib3.Timeout(connect=10, read=45)
READ_LIMIT = 90                 # sek. vienam atsakymui
PREVIEW_LIMIT = 25              # sek. peržiūrai prieš kuriant sąskaitas
PAGE = 100
CHUNK = 40                      # tiek pilnų užsakymų vienoje užklausoje
UTC = "%Y-%m-%dT%H:%M:%S"

# Šios būsenos dar ne pardavimas (arba jau nebe)
NOT_SOLD = {"pending", "on-hold", "failed", "cancelled", "draft", "auto-draft", "checkout-draft", "trash"}
LIGHT_FIELDS = (
    "id,number,status,currency,total,total_tax,billing,shipping,refunds,payment_method,date_created_gmt,date_paid_gmt,date_completed_gmt,"
    "meta_data,documents"
)
# Sąskaitų įskiepiai, kurie numerį įrašo prie užsakymo
INVOICE_KEYS = ("_wcpdf_invoice_number", "_bewpi_invoice_number", "_invoice_number", "_wf_invoice_number", "wf_invoice_number")

NO_ACCESS = "WooCommerce raktai nebegalioja arba neturi skaitymo teisės. Atnaujinkite prieigą"


class WooError(ShopifyError):
    pass


class WooAuthError(WooError, ShopifyAuthError):
    pass


# ────────────────────────────────────────────────────────────
# Adresas ir saugus ryšys
# ────────────────────────────────────────────────────────────

def normalize_url(value):
    """„HTTPS://Shop.lt/parduotuve/“ -> „shop.lt/parduotuve“"""
    text = str(value or "").strip()
    if not re.match(r"[a-z][a-z0-9+.-]*://", text, re.I):
        text = f"https://{text}"
    bad = WooError("Neteisingas parduotuvės adresas. Įveskite, pvz., https://parduotuve.lt")
    try:
        parts = urlsplit(text)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise bad
    if parts.scheme.lower() not in ("http", "https") or parts.username or parts.password or port not in (None, 80, 443):
        raise bad
    try:
        host = host.rstrip(".").encode("idna").decode().lower()
    except UnicodeError:
        raise bad
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*", host):
        raise bad
    path = re.sub(r"/(wp-admin|wp-json|wp-login\.php)(/.*)?$", "", parts.path).strip("/")
    if path and (not re.fullmatch(r"[\w.~%/-]+", path) or ".." in path or "//" in path or "%2f" in path.lower()):
        raise bad
    return f"{host}/{path}" if path else host


def _public_ips(host):
    """Tik vieši adresai, kad per įvestą adresą nebūtų galima pasiekti vidinio tinklo."""
    try:
        found = {row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise WooError("Tokio adreso nėra. Patikrinkite, ar jis parašytas teisingai")
    out = []
    for raw in found:
        ip = ipaddress.ip_address(raw.split("%")[0])
        inner = [ip]
        if ip.version == 6:
            inner += [x for x in (ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())) if x]
            if ip in ipaddress.ip_network("64:ff9b::/96"):
                inner.append(ipaddress.ip_address(int(ip) & 0xFFFFFFFF))
        if not all(i.is_global and not i.is_multicast for i in inner):
            raise WooError("Šio adreso pasiekti negalima")
        out.append(ip)
    return [str(i) for i in sorted(out, key=lambda i: i.version)]


def _get(url, headers=None):
    """(būsena, antraštės, turinys). Nukreipimų neseka: raktai negali patekti kitam serveriui."""
    parts = urlsplit(url)
    host = parts.hostname
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    problem = None
    for ip in _public_ips(host)[:3]:
        pool = urllib3.HTTPSConnectionPool(
            ip, 443, server_hostname=host, assert_hostname=host, cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(),
            timeout=TIMEOUT, retries=False,
        )
        try:
            resp = pool.request(
                "GET", target, redirect=False, preload_content=False,
                headers={"Host": host, "Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": "DokSkenas/1.0 (+https://atlyginimoskaiciuokle.com)", **(headers or {})},
            )
            body, stop = bytearray(), time.monotonic() + READ_LIMIT
            for part in resp.stream(64 * 1024, decode_content=True):
                body += part
                if len(body) > MAX_BODY or time.monotonic() > stop:
                    raise WooError("Parduotuvė atsiunčia per daug duomenų arba per lėtai. Pasirinkite trumpesnį laikotarpį")
            return resp.status, resp.headers, bytes(body)
        except urllib3.exceptions.SSLError:
            raise WooError("Parduotuvės HTTPS sertifikatas negalioja. Dėl jo kreipkitės į parduotuvės prižiūrėtoją")
        except urllib3.exceptions.HTTPError as e:
            problem = e
        finally:
            pool.close()
    raise ConnectionError(str(problem))


def _json(body):
    try:
        return json.loads(body.decode("utf-8-sig"), parse_float=Decimal)
    except ValueError:
        return None


def find_store(value):
    """
    Tikras parduotuvės adresas pagal tai, ką įvedė vartotojas: seka nukreipimus (www, https) ir randa,
    kuriame kelyje įdiegtas WordPress. Raktų čia dar nėra, todėl sekti nukreipimus saugu.
    """
    base = normalize_url(value)
    host, _, path = base.partition("/")
    not_woo = None
    for start in dict.fromkeys([base, host]):
        current = start
        for _step in range(MAX_REDIRECTS):
            try:
                status, headers, body = _get(f"https://{current}/wp-json/?_fields=namespaces")
            except ConnectionError:
                raise WooError("Nepavyko prisijungti prie parduotuvės. Patikrinkite adresą ir ar svetainė veikia per https")
            if status in (301, 302, 303, 307, 308) and headers.get("Location"):
                new = urljoin(f"https://{current}/wp-json/", headers["Location"])
                clean = normalize_url(new.split("?")[0].split("#")[0])
                if "/wp-json" not in new:
                    clean = clean.split("/")[0]
                if clean == current:
                    break
                current = clean
                continue
            data = _json(body) if status == 200 else None
            if isinstance(data, dict) and isinstance(data.get("namespaces"), list):
                if "wc/v3" in data["namespaces"]:
                    return current
                not_woo = "Šioje svetainėje WooCommerce nerasta. Patikrinkite adresą"
            elif status in (401, 403):
                return current          # sąrašas uždarytas saugumo įskiepio, tikrins raktai
            break
    raise WooError(not_woo or (
        "Nepavyko rasti WooCommerce API. Patikrinkite adresą. Jei jis teisingas, WordPress skiltyje "
        "Settings → Permalinks pasirinkite bet kurį variantą, išskyrus „Plain“"
    ))


# ────────────────────────────────────────────────────────────
# API užklausos
# ────────────────────────────────────────────────────────────

def _enc(value):
    return quote(str(value), safe="~")


def _query(params):
    return "&".join(f"{_enc(k)}={_enc(v)}" for k, v in sorted(params.items()))


def _signed(url, params, key, secret):
    """OAuth 1.0a: slaptas raktas į adresą nepatenka, siunčiamas tik parašas."""
    params = {
        **params, "oauth_consumer_key": key, "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA256", "oauth_timestamp": int(time.time()),
    }
    text = "&".join(["GET", _enc(url), _enc(_query(params))])
    digest = hmac.new(f"{secret}&".encode(), text.encode(), hashlib.sha256).digest()
    return {**params, "oauth_signature": base64.b64encode(digest).decode()}


class Api:
    """
    mode: "basic" - įprastas prisijungimas, "oauth" - kai serveris pašalina Authorization antraštę
    (dažna pigesniame talpinime).
    """

    def __init__(self, base, key, secret, mode="basic", store=None):
        self.base, self.key, self.secret, self.mode, self.store = base, key, secret, mode, store
        self.deadline = getattr(store, "deadline", None)

    @classmethod
    def for_store(cls, store):
        if not store.is_installed or not store.access_token_encrypted:
            raise WooAuthError(NO_ACCESS)
        return cls(
            store.shop_domain.removeprefix("woo:"), decrypt_value(store.access_token_encrypted),
            decrypt_value(store.refresh_token_encrypted), store.scopes or "basic", store,
        )

    def _once(self, path, params):
        url = f"https://{self.base}/wp-json/wc/v3/{path}"
        headers = {}
        if self.mode == "oauth":
            params = _signed(url, params, self.key, self.secret)
        else:
            headers["Authorization"] = "Basic " + base64.b64encode(f"{self.key}:{self.secret}".encode()).decode()
        return _get(f"{url}?{_query(params)}" if params else url, headers)

    def get(self, path, **params):
        """(duomenys, antraštės)"""
        for attempt in range(5):
            if self.deadline and time.monotonic() > self.deadline:
                raise WooError("Parduotuvė atsako per lėtai. Pasirinkite trumpesnį laikotarpį")
            wait = 2 ** attempt
            try:
                status, headers, body = self._once(path, params)
            except ConnectionError:
                status = 0
            if status == 429 or status == 0 or status >= 500:
                if status == 429 and str(headers.get("Retry-After") or "").isdigit():
                    wait = min(int(headers["Retry-After"]), 30)
                if attempt < 4:
                    time.sleep(wait)
                continue
            data = _json(body)
            if status == 401 and self.store and path == "orders":
                _lost_access(self.store)
            code = data.get("code", "") if isinstance(data, dict) else ""
            if status in (401, 403):
                if str(code).startswith("woocommerce_rest"):
                    raise WooAuthError(NO_ACCESS)
                raise WooError(
                    f"Parduotuvės apsauga neįleidžia DokSkeno ({status}). Paprašykite prižiūrėtojo leisti "
                    "užklausas į /wp-json/wc/v3/"
                )
            if status == 404:
                raise NotFound("Parduotuvėje nerasta")
            if status in (301, 302, 303, 307, 308):
                raise WooError("Pasikeitė parduotuvės adresas. Prijunkite ją iš naujo")
            if status != 200 or data is None:
                raise WooError("Parduotuvė grąžino klaidą. Bandykite vėliau arba kreipkitės į jos prižiūrėtoją")
            return data, headers
        raise WooError("Parduotuvė šiuo metu nepasiekiama, bandykite vėliau")


class NotFound(WooError):
    pass


def check_keys(base, key, secret):
    """Tinkamas prisijungimo būdas. Kelia WooAuthError, jei raktai netinka."""
    if not re.fullmatch(r"ck_[0-9a-zA-Z]{20,80}", key) or not re.fullmatch(r"cs_[0-9a-zA-Z]{20,80}", secret):
        raise WooAuthError("Neteisingi raktai: pirmasis prasideda ck_, antrasis cs_")
    for mode in ("basic", "oauth"):
        try:
            data, _headers = Api(base, key, secret, mode).get("orders", per_page=1, _fields="id")
        except WooAuthError:
            continue
        if isinstance(data, list):
            return mode
    raise WooAuthError("WooCommerce raktų nepriėmė. Patikrinkite, ar jie nukopijuoti visi ir turi skaitymo (Read) teisę")


# ────────────────────────────────────────────────────────────
# Užsakymas Shopify forma
# ────────────────────────────────────────────────────────────

def dec(value):
    try:
        return Decimal(str(value)) if value not in (None, "") else ZERO
    except InvalidOperation:
        return ZERO


def _bag(amount, currency):
    return {"presentmentMoney": {"amount": str(amount), "currencyCode": currency}}


def _at(value):
    """WooCommerce *_gmt laukai yra be laiko zonos."""
    return f"{value.rstrip('Z')}Z" if value else ""


def paid_at(raw):
    """Kada parduota. Tuščia, jei dar neapmokėta (pvz. grynaisiais kurjeriui) arba atšaukta."""
    status, refunds = raw["status"], raw.get("refunds")
    if status in NOT_SOLD and not (raw.get("date_paid_gmt") and refunds and status != "trash"):
        return ""
    paid = raw.get("date_paid_gmt")
    if not paid and status in ("completed", "refunded"):
        paid = raw.get("date_completed_gmt") or raw.get("date_created_gmt")
    return _at(paid)


# WooCommerce mokėjimo būdo kodo dalis -> payments.GATEWAYS raktas
_GATEWAYS = {
    "montonio": "montonio", "paysera": "paysera", "stripe": "stripe", "opay": "opay", "woopayments": "woocommerce",
    "checkout": "checkout.com",
}


def gateway(raw):
    method = str(raw.get("payment_method") or "").lower()
    if method.startswith(("woocommerce_payments", "woopay")):
        return "woocommerce"
    words = re.split(r"[^a-z]+", method)
    return next((v for k, v in _GATEWAYS.items() if k in words), "")


def buyer_email(raw):
    """Kad sąskaitą būtų galima išsiųsti iš sąrašo. Patys jos nesiunčiame."""
    email = str((raw.get("billing") or {}).get("email") or "").strip()
    try:
        validate_email(email)
    except ValidationError:
        return ""
    return email if len(email) <= 254 else ""


def shop_invoice(raw):
    """Sąskaitos numeris, kurį jau suteikė parduotuvės įskiepis."""
    documents = raw.get("documents")
    number = ((documents.get("invoice") or {}) if isinstance(documents, dict) else {})
    number = number.get("number") if isinstance(number, dict) else ""
    if number:
        return str(number)[:50]
    meta = {m.get("key"): m.get("value") for m in raw.get("meta_data") or []}
    return next((str(meta[k])[:50] for k in INVOICE_KEYS if isinstance(meta.get(k), (str, int)) and meta[k]), "")


def light_order(raw, refunds):
    """Tik tai, ko reikia importer.discover()."""
    currency, total, paid = raw["currency"], cents(dec(raw["total"])), paid_at(raw)
    ship = _address(raw.get("shipping"))
    return {
        "id": f"gid://woo/Order/{raw['id']}", "name": f"#{raw['number']}", "test": False, "edited": True,
        "createdAt": _at(raw["date_created_gmt"]), "processedAt": paid,
        "displayFinancialStatus": "PAID" if paid and total > 0 else "PENDING",
        "totalReceivedSet": _bag(total, currency), "totalOutstandingSet": _bag(ZERO, currency),
        "transactions": [],
        "refunds": [
            {"id": f"gid://woo/Refund/{r['id']}", "createdAt": _at(r["date_created_gmt"]), "totalRefundedSet": _bag(cents(abs(dec(r["amount"]))), currency)}
            for r in refunds
        ],
        "shopInvoice": shop_invoice(raw),
        "shopTax": dec(raw.get("total_tax")) > 0,
        "billingAddress": _address(raw.get("billing")),
        "shippingAddress": ship if ship and (ship["address1"] or ship["city"]) else None,
    }


def _address(a):
    a = a or {}
    get = lambda name: " ".join(str(a.get(name) or "").split())
    out = {
        "name": f"{get('first_name')} {get('last_name')}".strip(), "company": get("company") or None,
        "address1": get("address_1"), "address2": get("address_2"), "city": get("city"),
        # Kitose šalyse tai vidinis WooCommerce regiono kodas, sąskaitoje jis nereikalingas
        "provinceCode": get("state") if get("country") in ("US", "CA", "AU") else "",
        "zip": get("postcode"), "country": get("country"), "countryCodeV2": get("country").upper(),
    }
    return out if out["address1"] or out["city"] or out["name"] or out["company"] else None


_PLACE = ("address1", "address2", "city", "zip", "countryCodeV2")


def _words(key):
    text = unicodedata.normalize("NFKD", str(key)).encode("ascii", "ignore").decode().lower()
    return set(re.findall(r"[a-z]+", text))


_COMPANY = {"company", "imones", "imone", "firmos", "firma", "im", "organization", "organisation", "juridinis", "business"}
_CODE = {"code", "kodas", "id", "number", "nr", "no", "reg", "registration"}


def buyer_meta(raw):
    """(laukai PVM kodo paieškai, įmonės kodas, įmonės pavadinimas) iš įskiepių pridėtų užsakymo laukų."""
    fields, code, company = [], "", ""
    for m in raw.get("meta_data") or []:
        key, value = str(m.get("key") or ""), m.get("value")
        if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip() or len(str(value)) > 200:
            continue
        value, words = str(value).strip(), _words(key)
        checkout = re.match(r"_?(billing|shipping|wc_billing|wc_shipping|wc_other)[_/]", key)
        if checkout or _key_kind(key):
            fields.append({"key": key, "value": value})
        if words & VAT_WORDS or not words & _COMPANY:
            continue
        if words & _CODE and not code and re.fullmatch(r"(?=.*\d)[0-9A-Za-z][0-9A-Za-z -]{4,18}", value):
            code = value.replace(" ", "")
        elif words & {"name", "pavadinimas"} and not company:
            company = value
    return fields, code, company


def _taxed(row, name="total"):
    """
    Eilutės suma su mokesčiu. total_tax suapvalintas iki cento, o total - ne, todėl mokestį imame iš taxes:
    kitaip 30,00 virsta 30,0034.
    """
    taxes = [dec(t.get(name)) for t in row.get("taxes") or [] if t.get(name) not in (None, "")]
    return dec(row.get(name)) + (sum(taxes, ZERO) if taxes else dec(row.get(f"{name}_tax")))


def _tax_lines(row, percents, currency):
    """Mokestis ir jo tarifas. Tarifą rašome tik tada, kai jis atitinka sumą."""
    net = dec(row.get("total"))
    parts = [(t.get("id"), dec(t.get("total"))) for t in row.get("taxes") or [] if dec(t.get("total"))]
    amount = sum((a for _i, a in parts), ZERO) if row.get("taxes") else dec(row.get("total_tax"))
    if not amount or not net:
        return []
    real = amount / net * 100
    percent = sum((percents.get(str(i)) or ZERO for i, _a in parts), ZERO)
    if not percent or abs(net * percent / 100 - amount) > Decimal("0.02"):
        # Senose WooCommerce versijose tarifo nėra: artimiausias žinomas arba apskaičiuotas
        known = min({*LT_RATES, *EU_STANDARD_RATES.values()}, key=lambda r: abs(r - real))
        percent = known if abs(net * known / 100 - amount) <= Decimal("0.02") else real.quantize(Decimal("0.1"))
    return [{"rate": str(percent / 100), "priceSet": _bag(abs(amount), currency)}]


def _zero(row, percents, exempt, status):
    """
    Kodėl eilutėje nėra PVM: "zero" - taip nustatyta parduotuvėje, "class" - prekei parinkta mokesčio klasė,
    bet jos tarifas neįrašytas, "" - parduotuvė PVM tiesiog neskaičiuoja.
    """
    if not dec(row.get("total")):
        return ""
    applied = [str(t.get("id")) for t in row.get("taxes") or [] if t.get("total") not in (None, "")]
    group = row.get("tax_class") or ""
    if exempt or group == "zero-rate" or status in ("none", "shipping") or any(percents.get(i) == 0 for i in applied):
        return "zero"
    return "class" if group and not applied else ""


def _coupon(raw, rows):
    """(ar nuolaida visam krepšeliui, procentas arba None)"""
    coupons = raw.get("coupon_lines") or []
    whole = bool(coupons) and all(c.get("discount_type") in ("percent", "fixed_cart") for c in coupons)
    if not whole or any(r["before"] > 0 and r["before"] == r["gross"] for r in rows if not r["fee"]):
        return False, None
    percent = dec(coupons[0].get("nominal_amount")) if len(coupons) == 1 and coupons[0]["discount_type"] == "percent" else None
    return True, percent or None


def build_order(raw, refunds=(), products=None):
    """Pilnas užsakymas. products - {prekės numeris: (ar tai paslauga arba skaitmeninis produktas, PVM būsena)}"""
    products = products or {}
    exempt = any(m.get("key") == "is_vat_exempt" and m.get("value") == "yes" for m in raw.get("meta_data") or [])
    currency, order_id = raw["currency"], raw["id"]
    percents = {str(t.get("rate_id")): dec(t.get("rate_percent")) for t in raw.get("tax_lines") or []}
    bill, ship = _address(raw.get("billing")), _address(raw.get("shipping"))
    if ship and not (ship["address1"] or ship["city"]):
        ship = None
    if bill and ship and all(bill[k] == ship[k] for k in _PLACE):
        ship = bill
    has_tax = any(_tax_lines(r, percents, currency) for k in ("line_items", "shipping_lines", "fee_lines") for r in raw.get(k) or [])
    ships = bool(ship and (raw.get("shipping_lines") or ship is not bill))

    rows, minus = [], ZERO
    for i in raw.get("line_items") or []:
        qty = dec(i.get("quantity"))
        if qty <= 0:
            continue
        name = " ".join(str(i.get("name") or "").split()) or f"#{i.get('product_id')}"
        product = i.get("variation_id") or i.get("product_id")
        whole = qty == int(qty)
        rows.append({
            "raw": i, "fee": False, "qty": int(qty) if whole else 1,
            "name": name if whole else f"{name} × {str(qty.normalize()).replace('.', ',')}",
            # Be SKU naudojame prekės numerį, kad ta pati prekė visada turėtų tą patį kodą
            "sku": str(i.get("sku") or "").strip() or (f"WOO-{product}" if product else ""),
            "before": _taxed(i, "subtotal"), "gross": _taxed(i),
            # Jei prekė jau ištrinta, sprendžiame pagal tai, ar buvo pristatymas
            "ships": not products[i["product_id"]][0] if i.get("product_id") in products else ships,
        })
    for f in raw.get("fee_lines") or []:
        gross = _taxed(f)
        if gross < 0:
            minus -= gross              # neigiamas mokestis - nuolaida
        elif gross > 0:
            rows.append({
                "raw": f, "fee": True, "qty": 1, "name": str(f.get("name") or "Papildomas mokestis"), "sku": "MOKESTIS",
                "before": gross, "gross": gross, "ships": False,
            })
    shipping = [{"raw": s, "gross": cents(_taxed(s))} for s in raw.get("shipping_lines") or []]
    for r in rows:
        r["gross"] = cents(r["gross"])

    # WooCommerce mokestį apvalina visam užsakymui, todėl eilučių suma gali skirtis centu kitu
    total, minus = cents(dec(raw["total"])), cents(minus)
    lines = [r for r in rows + shipping if r["gross"] > 0]
    diff = total + minus - sum((r["gross"] for r in lines), ZERO)
    if lines and diff and abs(diff) <= CENT * max(len(lines), 2):
        max(lines, key=lambda r: r["gross"])["gross"] += diff

    whole_cart, percent = _coupon(raw, rows)
    goods = [r for r in rows if not r["fee"]]
    for r, share in zip(goods, allocate(minus, [r["gross"] for r in goods])):
        r["minus"] = share

    items = []
    for r in rows:
        before, extra = max(cents(r["before"]), r["gross"]), r.get("minus", ZERO)
        discount = before - r["gross"]
        if discount <= CENT and not whole_cart:
            before, discount = r["gross"], ZERO     # apvalinimas, o ne nuolaida
        parts = []
        if discount:
            parts.append((discount, whole_cart, percent))
        if extra:
            parts.append((extra, True, None))
        tax = _tax_lines(r["raw"], percents, currency)
        items.append({
            "id": f"gid://woo/LineItem/{r['raw']['id']}", "name": r["name"], "sku": r["sku"],
            "quantity": r["qty"], "currentQuantity": r["qty"], "requiresShipping": r["ships"], "isGiftCard": False,
            "taxable": bool(tax) or not has_tax or not r["gross"],
            "originalUnitPriceSet": _bag(before / r["qty"], currency),
            "discountAllocations": [{
                "allocatedAmountSet": _bag(amount, currency),
                "discountApplication": {
                    "targetSelection": "ALL" if everything else "ENTITLED", "targetType": "LINE_ITEM",
                    "value": {"percentage": str(pct)} if pct else {},
                },
            } for amount, everything, pct in parts],
            "taxLines": tax, "customAttributes": [],
            "zeroTax": "" if tax or r["fee"] else _zero(
                r["raw"], percents, exempt, products.get(r["raw"].get("product_id"), (False, ""))[1],
            ),
        })

    fields, code, company = buyer_meta(raw)
    if bill and company and not bill["company"]:
        bill = {**bill, "company": company}
        ship = bill if ship and all(bill[k] == ship[k] for k in _PLACE) else ship
    paid = paid_at(raw) or _at(raw["date_created_gmt"])
    out_refunds = [_refund(raw, r, rows, shipping, total, currency) for r in sorted(refunds, key=lambda r: (r["date_created_gmt"] or "", r["id"]))]
    returned = {}
    for r in out_refunds:
        for n in r["refundLineItems"]["nodes"]:
            returned[n["lineItem"]["id"]] = returned.get(n["lineItem"]["id"], 0) + n["quantity"]
    for i in items:
        i["currentQuantity"] = max(i["quantity"] - returned.get(i["id"], 0), 0)
    refunded = sum((dec(r["totalRefundedSet"]["presentmentMoney"]["amount"]) for r in out_refunds), ZERO)
    number = shop_invoice(raw)
    return {
        "id": f"gid://woo/Order/{order_id}", "name": f"#{raw['number']}",
        "createdAt": _at(raw["date_created_gmt"]), "processedAt": paid,
        # Parduotuvėje užsakymą galima papildyti ir po apmokėjimo
        "test": False, "edited": True, "taxesIncluded": True, "displayFinancialStatus": "PAID",
        "presentmentCurrencyCode": currency,
        "totalPriceSet": _bag(total, currency), "currentTotalPriceSet": _bag(total - refunded, currency),
        "totalRefundedSet": _bag(refunded, currency), "totalReceivedSet": _bag(total, currency),
        "totalOutstandingSet": _bag(ZERO, currency), "totalTipReceivedSet": None, "originalTotalDutiesSet": None,
        "customAttributes": fields, "note": raw.get("customer_note") or "",
        "billingAddress": bill, "shippingAddress": ship, "buyerCode": code, "buyerEmail": buyer_email(raw),
        "transactions": [{
            "kind": "SALE", "status": "SUCCESS", "processedAt": paid, "gateway": gateway(raw),
            "amountSet": _bag(total, currency),
        }],
        "lineItems": {"nodes": items},
        "shippingLines": {"nodes": [{
            "id": f"gid://woo/Shipping/{s['raw']['id']}", "title": " ".join(str(s["raw"].get("method_title") or "").split()),
            "originalPriceSet": _bag(s["gross"], currency), "discountedPriceSet": _bag(s["gross"], currency),
            "taxLines": _tax_lines(s["raw"], percents, currency),
        } for s in shipping]},
        "refunds": out_refunds,
        "notes": [f"Parduotuvėje šis užsakymas jau turi sąskaitą {number}"] if number else [],
    }


def _refund(raw, refund, rows, shipping, total, currency):
    amount = cents(abs(dec(refund["amount"])))
    sold = {str(r["raw"]["id"]): r for r in rows + shipping}
    nodes = []
    for kind in ("line_items", "fee_lines", "shipping_lines"):
        for l in refund.get(kind) or []:
            source = next((str(m.get("value")) for m in l.get("meta_data") or [] if m.get("key") == "_refunded_item_id"), "")
            gross = cents(abs(_taxed(l)))
            row = sold.get(source)
            if row is None or not gross:
                continue
            qty = abs(dec(l.get("quantity"))) if kind == "line_items" else ZERO
            if kind != "line_items" or dec(row["raw"].get("quantity")) != row["qty"] or qty != int(qty):
                qty = 1 if gross >= row["gross"] else 0
            nodes.append({
                "quantity": int(qty), "subtotalSet": None, "gross": str(gross),
                "lineItem": {"id": f"gid://woo/LineItem/{source}", "isGiftCard": False},
            })
    if not nodes and amount == total and len(raw.get("refunds") or []) == 1:
        # Būsena pakeista į „Refunded“: grąžinta viskas, bet prekių sąrašo nėra
        nodes = [{
            "quantity": r.get("qty", 1), "subtotalSet": None, "gross": str(r["gross"]),
            "lineItem": {"id": f"gid://woo/LineItem/{r['raw']['id']}", "isGiftCard": False},
        } for r in rows + shipping if r["gross"]]
    at = _at(refund["date_created_gmt"])
    return {
        "id": f"gid://woo/Refund/{refund['id']}", "createdAt": at, "totalRefundedSet": _bag(amount, currency),
        "transactions": {"nodes": [{
            "kind": "REFUND", "status": "SUCCESS", "processedAt": at, "amountSet": _bag(amount, currency),
            # Pažymėta ranka: tarpininkas pinigų nenuskaitė, juos grąžins pats pardavėjas
            "gateway": gateway(raw) if refund.get("refunded_payment") else "",
        }]},
        "refundShippingLines": {"nodes": []},
        "refundLineItems": {"nodes": nodes},
    }


# ────────────────────────────────────────────────────────────
# Užsakymų gavimas
# ────────────────────────────────────────────────────────────

def _refunds(api, order_id):
    out, page = [], 1
    while True:
        data, _headers = api.get(f"orders/{order_id}/refunds", per_page=PAGE, page=page, dp=6)
        out += data
        if len(data) < PAGE:
            return out
        page += 1


def _pages(api, **params):
    """Visi užsakymai po vieną. Jei skaitant sąrašas pasislinko, perskaitoma dar kartą."""
    seen = set()
    for _attempt in range(3):
        page, count = 1, 0
        while True:
            data, headers = api.get("orders", per_page=PAGE, page=page, orderby="id", order="asc", status="any", dp=6, _fields=LIGHT_FIELDS, **params)
            if not isinstance(data, list):
                raise WooError("Parduotuvė grąžino klaidą. Bandykite vėliau arba kreipkitės į jos prižiūrėtoją")
            fresh = [o for o in data if o["id"] not in seen]
            seen.update(o["id"] for o in fresh)
            yield from fresh
            count = int(headers.get("X-WP-Total") or 0)
            pages = int(headers.get("X-WP-TotalPages") or 0)
            # Be antraščių stabdo tuščias arba pasikartojantis puslapis
            if not data or (page >= pages if pages else not fresh):
                break
            page += 1
        if len(seen) >= count:
            return


def _lost_access(store):
    """Raktai atšaukti: puslapyje rodome mygtuką „Atnaujinti prieigą“."""
    type(store).objects.filter(pk=store.pk).update(is_installed=False)
    store.is_installed = False


def load_orders(store, date_from=None, date_to=None):
    """Pasikeitę nuo pradžios ir sukurti iki pabaigos. Tikslias datas atrenka importer.discover()."""
    from .importer import VILNIUS

    api = Api.for_store(store)
    known = set(store.documents.filter(
        company_profile_id=store.company_profile_id, kind="refund", status__in=["created", "skipped"],
    ).values_list("shopify_id", flat=True))
    params = {}
    since = None if date_from else store.scan_from
    if since is None and (start := date_from or store.import_from):
        since = datetime.combine(start, day_time.min, VILNIUS)
    # Paros atsarga: senos WooCommerce versijos datas supranta svetainės, o ne UTC laiku
    if since:
        params["modified_after"] = (since - timedelta(days=1)).astimezone(dt_timezone.utc).strftime(UTC)
    if date_to:
        params["before"] = (datetime.combine(date_to, day_time.min, VILNIUS) + timedelta(days=2)).astimezone(dt_timezone.utc).strftime(UTC)

    def light(raw):
        new = [r for r in raw.get("refunds") or [] if str(r["id"]) not in known]
        refunds = [r for r in _refunds(api, raw["id"]) if str(r["id"]) not in known] if new and paid_at(raw) else []
        return light_order(raw, refunds)

    seen = set()
    for raw in _pages(api, dates_are_gmt="true", **params):
        seen.add(str(raw["id"]))
        yield light(raw)

    # Anksčiau neužbaigti: tikrinami visada, net jei užsakymas nepasikeitė
    waiting = sorted(set(store.documents.filter(
        company_profile_id=store.company_profile_id, status__in=["review", "waiting"],
    ).values_list("order_id", flat=True)) - seen)
    for i in range(0, len(waiting), PAGE):
        for raw in _pages(api, include=",".join(waiting[i:i + PAGE])):
            yield light(raw)


def _products(api, orders):
    """{prekės numeris: (ar jos nereikia siųsti, PVM būsena)}"""
    ids = sorted({i["product_id"] for o in orders for i in o.get("line_items") or [] if i.get("product_id")})
    out = {}
    try:
        for i in range(0, len(ids), PAGE):
            data, _headers = api.get("products", include=",".join(map(str, ids[i:i + PAGE])), per_page=PAGE, status="any", _fields="id,virtual,tax_status")
            out.update((p["id"], (bool(p.get("virtual")), p.get("tax_status") or "")) for p in data)
    except WooAuthError:
        pass        # raktas gali neturėti teisės į prekes, tada laikome prekėmis
    return out


def fetch_orders(store, ids):
    """{užsakymo numeris: pilnas užsakymas}. Nerastų nėra."""
    api, out = Api.for_store(store), {}
    data, _headers = api.get("orders", include=",".join(ids), per_page=PAGE, status="any", dp=6)
    products = _products(api, data)
    for raw in data:
        refunds = _refunds(api, raw["id"]) if raw.get("refunds") else []
        out[str(raw["id"])] = build_order(raw, refunds, products)
    return out
