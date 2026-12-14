"""
Sodros EDAS DataService (SOAP 1.2, WS-Security UsernameToken) - pranešimų teikimas per tinklinę sąsają.
  uploadEdasDraft      - įkelti NEPASIRAŠYTĄ ruošinį -> (docUID, pasirašymo nuoroda)
  getDocumentLink      - nauja pasirašymo nuoroda anksčiau įkeltam dokumentui
  getDocumentStatus    - būsena: DRF ruošinys, NST nepateiktas, PRC apdorojamas, FNS priimtas, ERR atmestas, ARC archyve
  getPossibleDocuments - priimamų formų kodai ir versijos (naudojama ryšio patikrai)
  sendPayGapData       - SDUP (JSON) pateikimas IŠ KARTO (pasirašyti nereikia); nauja redakcija pakeičia ankstesnę
  getPayGapDataStatus  - SDUP būsena: DRF ruošinys, ACT aktualus, EDT tikslinamas aktualus
Ribojimai: po 5 klaidingų slaptažodžių paslauga naudotojui IŠJUNGIAMA (įjungti iš naujo galima tik EDAS).
Į Sodros leidžiamų sąrašą įtrauktas tik serverio IPv4 adresas, todėl jungiamasi TIK per IPv4.
Schema be elementFormDefault: operacijos elementas - su vardų sritimi, jo vaikai (fileName, document, docUID) - be jos.
"""
import base64
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from xml.sax.saxutils import escape

import requests
from requests.adapters import HTTPAdapter

URL = "https://draudejai.sodra.lt/edas-external/services/DataService"
NS = "http://types.data.external.ws.edas.sodra.epr.lt"
SOAP = "http://www.w3.org/2003/05/soap-envelope"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
PW_TEXT = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordText"
USER_AGENT = "DokSkenas/1.0 (+https://atlyginimoskaiciuokle.com)"

PAYGAP_STATES = {"DRF": "Ruošinys", "ACT": "Aktualus", "EDT": "Tikslinamas aktualus"}
DOC_STATES = {"DRF": "Ruošinys", "NST": "Nepateiktas", "PRC": "Apdorojamas", "FNS": "Priimtas",
              "ERR": "Atmestas dėl klaidų", "ARC": "Archyve"}
# WSDATA-1 - nerastas naudotojas / neteisingi prisijungimo parametrai. ⚠ Kitų kodų reikšmės - iš errorMsg teksto.
AUTH_CODES = {"WSDATA-1", "WSDATA-2"}
AUTH_WORDS = ("naudotoj", "prisijungim", "autenti", "authenticat", "security")     # tik kai klaida be WSDATA kodo
PASSWORD_WORDS = ("slaptažod", "slaptazod", "password", "failedauthentication", "failedcheck")   # visada


class SodraError(Exception):
    """
    kind:      auth - atmestas prisijungimas; data / system - Sodros klaida (dataServiceFault);
               blocked - užklausa nepasiekė Sodros (Cloudflare); network - ryšio klaida.
    delivered: False - Sodra užklausos tikrai neįvykdė; None - nežinoma (nutrūko ryšys jau išsiuntus).
    """
    def __init__(self, code, message, kind="system", delivered=False, info=""):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.kind, self.delivered = code, message, kind, delivered
        self.info = info or ""          # errorInfo - pvz. SDUP WSDATA-10: {globalErrors, fieldErrors}

    @property
    def is_auth(self):
        return self.kind == "auth"


class _IPv4Adapter(HTTPAdapter):
    """IPv4 šaltinio adresas: IPv6 lizdo su juo susieti nepavyksta, todėl urllib3 jungiasi tik per IPv4."""
    def init_poolmanager(self, *args, **kwargs):
        kwargs["source_address"] = ("0.0.0.0", 0)
        return super().init_poolmanager(*args, **kwargs)


def _envelope(op, inner, username, password):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<soap:Envelope xmlns:soap="{SOAP}" xmlns:t="{NS}">'
            f'<soap:Header><wsse:Security soap:mustUnderstand="true" xmlns:wsse="{WSSE}"><wsse:UsernameToken>'
            f'<wsse:Username>{escape(username)}</wsse:Username>'
            f'<wsse:Password Type="{PW_TEXT}">{escape(password)}</wsse:Password>'
            '</wsse:UsernameToken></wsse:Security></soap:Header>'
            f'<soap:Body><t:{op}>{inner}</t:{op}></soap:Body></soap:Envelope>').encode("utf-8")


def _post(body, timeout):
    session = requests.Session()
    session.mount("https://", _IPv4Adapter(max_retries=0))      # jokių automatinių kartojimų - kad nebūtų dublikatų
    try:
        return session.post(URL, data=body, timeout=timeout, allow_redirects=False, headers={
            "Content-Type": "application/soap+xml; charset=utf-8", "User-Agent": USER_AGENT})
    finally:
        session.close()


def _not_sent(exc):
    """Ar ryšio klaida įvyko dar NEIŠSIUNTUS užklausos (nepavyko prisijungti)."""
    if isinstance(exc, (requests.exceptions.ConnectTimeout, requests.exceptions.SSLError,
                        requests.exceptions.ProxyError)):
        return True
    text = repr(exc)
    return any(w in text for w in ("NewConnectionError", "NameResolutionError", "ConnectTimeoutError",
                                   "Connection refused", "Name or service not known"))


def _local(el):
    return el.tag.rsplit("}", 1)[-1]


def _first(root, name):
    """Pirmas elementas pagal vietinį vardą (atsakymo vaikai gali būti be vardų srities)."""
    return next((el for el in root.iter() if _local(el) == name), None)


def _text(root, name):
    el = _first(root, name) if root is not None else None
    return (el.text or "").strip() if el is not None else ""


def _fault(root):
    fault = _first(root, "Fault")
    if fault is None:
        return None
    detail = _first(fault, "dataServiceFault")
    code, etype, msg = _text(detail, "errorCode"), _text(detail, "errorType"), _text(detail, "errorMsg")
    reason = _text(_first(fault, "Reason"), "Text") or _text(fault, "faultstring")
    values = " ".join((el.text or "") for el in fault.iter() if _local(el) == "Value")
    low = f"{msg} {reason} {values}".lower()
    if code in AUTH_CODES or (not code and any(w in low for w in AUTH_WORDS)) \
            or any(w in low for w in PASSWORD_WORDS):
        kind = "auth"
    else:
        kind = "data" if etype == "DATA" else "system"
    return SodraError(code or "SOAP_FAULT", msg or reason or "Nežinoma Sodros klaida", kind, delivered=False,
                      info=_text(detail, "errorInfo"))


def parse_response(status_code, content, headers=None):
    """-> ET šaknis. Klaida -> SodraError."""
    headers = headers or {}
    head = (content or b"")[:400].lstrip().lower()
    if headers.get("cf-mitigated") or (status_code in (403, 429) and (head.startswith(b"<!doctype html")
                                                                       or head.startswith(b"<html"))):
        raise SodraError("BLOCKED", f"Užklausa užblokuota (HTTP {status_code})", "blocked", delivered=False)
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        root = None
    err = _fault(root) if root is not None else None
    if err is not None:
        raise err
    if status_code >= 500:        # šliuzo klaida ir pan. (be SOAP Fault) - nežinoma, ar Sodra užklausą gavo
        raise SodraError("UNAVAILABLE", f"Sodros paslauga nepasiekiama (HTTP {status_code})", "network", delivered=None)
    if root is None or status_code >= 400:
        raise SodraError(f"HTTP_{status_code}", "Netikėtas Sodros atsakymas", "system", delivered=False)
    return root


def _call(op, inner, username, password, timeout=(10, 30)):
    try:
        r = _post(_envelope(op, inner, username, password), timeout)
    except requests.RequestException as e:
        raise SodraError("NETWORK", "Sodros paslauga nepasiekiama", "network",
                         delivered=False if _not_sent(e) else None)
    return parse_response(r.status_code, r.content, r.headers)


def _sodra_url(url):
    """Pasirašymo nuoroda turi vesti į Sodros svetainę (https)."""
    p = urlparse(url or "")
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not (host == "sodra.lt" or host.endswith(".sodra.lt")):
        raise SodraError("BAD_URL", "Sodra grąžino netinkamą pasirašymo nuorodą", "system", delivered=False)
    return url


def upload_draft(content, file_name, username, password):
    """Įkelia nepasirašytą .ffdata ruošinį. -> (docUID, pasirašymo nuoroda). Klaida -> SodraError."""
    inner = (f"<fileName>{escape(file_name)}</fileName>"
             f"<document>{base64.b64encode(content).decode()}</document>")
    root = _call("uploadEdasDraft", inner, username, password, timeout=(10, 90))
    doc_uid, url = _text(root, "docUID"), _text(root, "signingURL")
    if not doc_uid:
        raise SodraError("NO_DOC_UID", "Sodra negrąžino dokumento numerio", "system", delivered=None)
    try:
        url = _sodra_url(url)
    except SodraError:        # ruošinys įkeltas - nuoroda bus gauta vėliau per getDocumentLink
        url = ""
    return doc_uid, url


def document_status(doc_uid, username, password):
    """-> (kodas, aprašymas); kodai - DOC_STATES."""
    root = _call("getDocumentStatus", f"<docUID>{escape(doc_uid)}</docUID>", username, password)
    return _text(root, "docStatus"), _text(root, "docStatusDescription")


def document_link(doc_uid, username, password):
    root = _call("getDocumentLink", f"<docUID>{escape(doc_uid)}</docUID>", username, password)
    return _sodra_url(_text(root, "documentURL"))


def possible_documents(username, password):
    """-> [(formos kodas, versija)] - formos, kurias Sodra šiuo metu priima."""
    root = _call("getPossibleDocuments", "", username, password)
    return [(_text(f, "code"), _text(f, "version")) for f in root.iter() if _local(f) == "forms"]


def send_pay_gap(json_text, username, password):
    """SDUP JSON -> (uid, perspėjimas). Pateikiama iš karto (būsena „Aktualus“). Klaida -> SodraError (WSDATA-10 - .info)."""
    root = _call("sendPayGapData", f"<json>{escape(json_text)}</json>", username, password, timeout=(10, 90))
    uid = _text(root, "uid")
    if not uid:
        raise SodraError("NO_UID", "Sodra negrąžino pateikimo numerio", "system", delivered=None)
    return uid, _text(root, "warning")


def pay_gap_status(uid, username, password):
    """-> (DRF | ACT | EDT, aprašymas). Pateikus naują redakciją sena uid neberandama (WSDATA-8)."""
    root = _call("getPayGapDataStatus", f"<uid>{escape(uid)}</uid>", username, password)
    return _text(root, "status"), _text(root, "statusDescription")


def pay_gap_available(timeout=(3, 6)):
    """Ar Sodra jau įjungė SDUP teikimą per sąsają (WSDL turi sendPayGapData). Be prisijungimo."""
    session = requests.Session()
    session.mount("https://", _IPv4Adapter(max_retries=0))
    try:
        r = session.get(f"{URL}?wsdl", timeout=timeout, allow_redirects=False, headers={"User-Agent": USER_AGENT})
    finally:
        session.close()
    return r.status_code == 200 and b"sendPayGapData" in r.content
