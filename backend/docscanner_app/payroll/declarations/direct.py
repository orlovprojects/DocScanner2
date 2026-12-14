"""
Tiesioginis deklaracijų teikimas: Sodra EDAS (DataService) ir VMI EDS (žiniatinklio paslauga).
  submit(decl)     - išsiųsti: Sodra - nepasirašytas ruošinys + pasirašymo nuoroda; VMI - nepatvirtintas failas
  check(decl)      - būsena iš Sodros / VMI (fone - poll())
  cancel(decl)     - atšaukti siuntimą, kol nepasirašyta / nepatvirtinta (ruošinį EDAS / EDS ištrina pats naudotojas)
  sign_link(decl)  - galiojanti Sodros pasirašymo nuoroda
  test_connection(company, service) - „Patikrinti ryšį“
SDUP (JSON) - sendPayGapData: pateikiama iš karto, pasirašyti nereikia; kol Sodra metodo neįjungė - tik failu.
Apsaugos: vienas aktyvus siuntimas deklaracijai; nutrūkus ryšiui automatiškai nekartojama; atmestas slaptažodis -
užklausos stabdomos; limitai ir pauzės - guard.py.
"""
import json
import logging
import time
from datetime import timedelta

import requests
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from docscanner_app.models import PayrollDeclaration, PayrollSettings

from . import guard, sodra_ws, vmi_ws
from .guard import NAME, PREFIX, SETTINGS_HINT, DirectError
from .sodra_ws import SodraError
from .vmi_ws import VmiError

logger = logging.getLogger("docscanner_app")

SODRA_FORMS = ("SAM", "1-SD", "2-SD", "9-SD", "12-SD", "NP-SD2")       # SDUP - atskirai (sendPayGapData)
VMI_FORMS = ("GPM313", "GPM312")
WAIT = {"sodra": "Laukia pasirašymo Sodroje", "vmi": "Laukia patvirtinimo EDS"}
UNKNOWN_STATUS = "Siuntimo rezultatas nežinomas"
PORTAL = {"sodra": "EDAS", "vmi": "EDS"}

IN_FLIGHT = timedelta(minutes=5)             # tiek laikoma, kad siuntimas dar vykdomas (apsauga nuo dvigubo paspaudimo)
MANUAL_CHECK_EVERY = timedelta(seconds=20)   # „Tikrinti būseną“ dažniau į Sodrą / VMI nesikreipia
LINK_TTL = timedelta(minutes=10)             # tiek laiko naudojama ta pati pasirašymo nuoroda
POLL_MINUTES = (2, 5, 10, 20, 30, 60, 120, 240)   # foninio tikrinimo intervalai; toliau - kas 6 val.
POLL_DAYS = {"sodra": 30, "vmi": 14}         # po tiek dienų nuo išsiuntimo fone nebetikrinama


PAYGAP_KEY = "sodra:paygap_api"


def sdup_api_available():
    """Ar Sodra jau priima SDUP per sąsają (tikrinama WSDL, rezultatas laikomas: yra - 6 val., nėra - 1 val.)."""
    v = cache.get(PAYGAP_KEY)
    if v is None:
        try:
            v = sodra_ws.pay_gap_available()
        except Exception:  # noqa: BLE001 - nepasiekiama - teikiama failu
            logger.info("SDUP API: WSDL nepasiekiamas", exc_info=True)
            v = False
        cache.set(PAYGAP_KEY, v, 6 * 3600 if v else 3600)
    return v


def service_of(form):
    if form == "SDUP":
        return "sodra" if sdup_api_available() else None
    return "sodra" if form in SODRA_FORMS else "vmi" if form in VMI_FORMS else None


def _settings(company):
    return PayrollSettings.objects.get_or_create(company=company)[0]


def credentials(settings, service):
    from ..crypto import decrypt
    if service == "sodra":
        user, pw = (settings.edas_username or "").strip(), decrypt(settings.edas_password)
        if not user or not pw:
            raise DirectError(f"Įveskite Sodros EDAS prisijungimą ({SETTINGS_HINT})", "state")
    else:
        user, pw = (settings.vmi_ws_username or "").strip(), decrypt(settings.vmi_ws_password)
        if not user or not pw:
            raise DirectError(f"Įveskite VMI EDS žiniatinklio paslaugos prisijungimą ({SETTINGS_HINT})", "state")
    return user, pw


def connection_status(settings, service):
    """none - neįvesta; unverified - įvesta, dar nepatikrinta; ok; auth_failed - slaptažodis atmestas."""
    p = PREFIX[service]
    if not (getattr(settings, f"{p}_username") or "").strip() or not getattr(settings, f"{p}_password"):
        return "none"
    return getattr(settings, f"{p}_status") or "unverified"


def services_ready(company):
    """{paslauga: ar galima siųsti} - prisijungimas įvestas ir neatmestas."""
    st = _settings(company)
    return {s: connection_status(st, s) in ("unverified", "ok") for s in PREFIX}


def _company_code(company):
    return next((str(v) for v in (getattr(company, n, None) for n in ("company_code", "code")) if v), "")


def _period(d):
    return f"{d.year}" + (f"-{d.month:02d}" if d.month else "") if d.year else ""


def _who(d):
    emp = d.contract.employee if d.contract_id else (d.absence_event.employee if d.absence_event_id else None)
    return emp.full_name if emp is not None else ""


def title_of(d):
    who = _who(d)
    return f"{d.form}: {who}" if who else f"{d.form} už {_period(d)}"


def _file_name(d):
    who = _who(d).replace(" ", "_")
    return f"{d.form}_{_period(d)}" + (f"_{who}" if who else "") + ".ffdata"


def state_json(d):
    """Papildomi deklaracijos laukai sąsajai (prie services._decl_json)."""
    return {"service": service_of(d.form), "sent_via_api": bool(d.external_id), "needs_signature": d.needs_signature,
            "send_unknown": d.send_unknown, "last_checked_at": d.last_checked_at}


def result_json(d):
    return {"id": d.id, "status": d.status, "status_label": d.get_status_display(),
            "external_status": d.external_status, "external_message": d.external_message,
            "sign_url": d.sign_url if d.needs_signature else "", **state_json(d)}


# ---------- klaidų apdorojimas ----------

def _failure(exc, service):
    """Išimtis -> (rūšis, kodas, tekstas, delivered). rūšis: auth | data | infra | unknown"""
    if isinstance(exc, SodraError):
        if exc.kind == "auth":
            return "auth", exc.code, exc.message, False
        if exc.kind in ("blocked", "network"):
            code = "BLOCKED" if exc.kind == "blocked" else "UNAVAILABLE" if exc.code == "UNAVAILABLE" else "NETWORK"
            return ("infra" if exc.delivered is False else "unknown"), code, exc.message, exc.delivered
        return ("data" if exc.delivered is False else "unknown"), exc.code, exc.message, exc.delivered
    if isinstance(exc, VmiError):
        return ("auth" if exc.is_auth else "data"), exc.code, exc.message or exc.code, False
    if isinstance(exc, requests.RequestException):          # VMI: ryšio klaida
        sent = not sodra_ws._not_sent(exc)
        return ("unknown" if sent else "infra"), "NETWORK", "Paslauga nepasiekiama", None if sent else False
    raise exc


def _fail(exc, decl, service, settings, op):
    """Įrašo nesėkmę (žurnalas, prisijungimo būsena) ir grąžina DirectError naudotojui. Deklaracijos nekeičia."""
    kind, code, text, _ = _failure(exc, service)
    name = NAME[service]
    guard.record(decl.company if decl is not None else settings.company, service, op, False, code, text, decl)
    if kind == "auth":
        guard.note_result(settings, service, ok=False, auth_failed=True)
        return DirectError(f"{name} atmetė prisijungimą: {text}. Patikrinkite naudotojo vardą ir slaptažodį "
                           f"({SETTINGS_HINT}).", "auth")
    if kind == "data":
        guard.note_result(settings, service, ok=False, rejected=True)
        return DirectError(f"{name}: {text}", "data")
    if kind == "infra" or op != "upload":      # „nežinomas rezultatas“ svarbus tik siunčiant failą
        return DirectError(f"{name} paslauga šiuo metu nepasiekiama – pabandykite vėliau.", "infra")
    return DirectError(f"Ryšys su {name} paslauga nutrūko – rezultatas nežinomas.", "unknown")


def _notify(text):
    try:
        from ..notify import notify_admin
        notify_admin(text)
    except Exception:  # noqa: BLE001 - pranešimas neturi trukdyti
        logger.exception("direct: notify_admin")


# ---------- siuntimas ----------

def clear_external(d, save=True, keep_unknown=False):
    """
    Deklaracija paruošta iš naujo / siuntimas atšauktas - ankstesnio siuntimo duomenys nebegalioja.
    keep_unknown - ruošiant iš naujo žyma „siuntimo rezultatas nežinomas“ išlieka (kitaip atsirastų dublikatas).
    """
    if d.status in ("submitted", "accepted"):
        return d
    if not (d.external_id or d.external_status or d.needs_signature or d.send_unknown or d.sign_url or d.submitting_at):
        return d                               # tiesiogiai nesiųsta (pvz. pažymėta rankiniu būdu) - nieko nekeičiama
    fields = {"external_id": "", "external_status": "", "external_message": "", "sign_url": "", "sign_url_at": None,
              "needs_signature": False, "send_unknown": False, "submitting_at": None, "next_check_at": None,
              "check_count": 0, "last_checked_at": None, "submitted_at": None}
    if keep_unknown and (d.send_unknown or d.submitting_at):
        fields.update(send_unknown=True, external_status=UNKNOWN_STATUS)
    changed = [k for k, v in fields.items() if getattr(d, k) != v]
    for k in changed:
        setattr(d, k, fields[k])
    if changed and save:
        d.save(update_fields=changed + ["updated_at"])
    return d


def assert_can_regenerate(d):
    """Išsiųstos ir dar neapdorotos deklaracijos paruošti iš naujo negalima - kitaip atsirastų dublikatas."""
    if d is None:
        return
    if d.submitting_at and d.submitting_at > timezone.now() - IN_FLIGHT:
        raise DirectError("Deklaracija šiuo metu siunčiama – palaukite.", "state")
    if d.status == "submitted" and d.external_id:
        portal = PORTAL.get(service_of(d.form), "portale")
        raise DirectError(f"Deklaracija jau išsiųsta ({d.external_status or 'laukia'}). Jei reikia ją pataisyti – "
                          f"pirmiausia spauskite „Atšaukti siuntimą“ ir ištrinkite ruošinį {portal}.", "state")


def submit(decl, force=False):
    """
    Išsiųsti paruoštą deklaraciją. force=True - naudotojas patvirtino, kad po nutrūkusio siuntimo portale ruošinio nėra.
    -> deklaracija (status=submitted, needs_signature=True). Klaida -> DirectError.
    """
    if decl.form == "SDUP":
        return submit_sdup(decl)
    service = service_of(decl.form)
    if service is None:
        raise DirectError("Šios formos tiesiogiai pateikti negalima – atsisiųskite failą ir įkelkite patys.", "state")
    name, settings = NAME[service], _settings(decl.company)
    user, pw = credentials(settings, service)
    now = timezone.now()
    with transaction.atomic():
        d = PayrollDeclaration.objects.select_for_update().get(pk=decl.pk)
        if d.status in ("submitted", "accepted"):
            raise DirectError("Ši deklaracija jau išsiųsta.", "state")
        if d.status != "ready" or not d.content:
            raise DirectError("Pirmiausia paruoškite deklaraciją be klaidų.", "state")
        if d.submitting_at and d.submitting_at > now - IN_FLIGHT:
            raise DirectError("Deklaracija šiuo metu siunčiama – palaukite.", "state")
        unknown = d.send_unknown or bool(d.submitting_at)      # senas žymeklis - siuntimas nutrūko nebaigtas
        if unknown and not force:
            if not d.send_unknown or d.submitting_at:
                d.send_unknown, d.external_status, d.submitting_at = True, UNKNOWN_STATUS, None
                d.save(update_fields=["send_unknown", "external_status", "submitting_at", "updated_at"])
        else:
            unknown = False
            guard.allow(d.company, service, "upload", settings)
            d.submitting_at = now
            d.save(update_fields=["submitting_at"])
    if unknown:
        raise DirectError(f"Ankstesnio siuntimo rezultatas nežinomas. Patikrinkite {PORTAL[service]} ruošinius: "
                          "jei deklaracija ten yra – ištrinkite ją ir siųskite dar kartą.", "unknown")

    content, file_name = d.content.encode("utf-8"), _file_name(d)
    try:
        if service == "sodra":
            ext_id, url = sodra_ws.upload_draft(content, file_name, user, pw)
            message = ""
        else:
            ext_id, message = vmi_ws.submit_file(content, file_name, user, pw, _company_code(d.company),
                                                 f"DokSkenas {d.form} {_period(d)}")
            url = ""
    except (SodraError, VmiError, requests.RequestException) as e:
        kind = _failure(e, service)[0]
        err = _fail(e, d, service, settings, "upload")
        d.submitting_at = None
        if kind == "unknown":                 # nežinia, ar failas nukeliavo - automatiškai NEKARTOJAMA
            d.send_unknown = True
            d.external_status = UNKNOWN_STATUS
            d.save(update_fields=["submitting_at", "send_unknown", "external_status", "updated_at"])
            raise DirectError(f"{err} Patikrinkite {PORTAL[service]} ruošinius: jei deklaracija ten yra – ištrinkite ją, "
                              "tada siųskite dar kartą.", "unknown")
        d.save(update_fields=["submitting_at"])
        if kind == "data":                    # Sodra / VMI atmetė patį failą - gali būti mūsų formato klaida
            _notify(f"⚠ DokSkenas: {name} nepriėmė {d.form} {_period(d)}\nĮmonė: {d.company} (id {d.company_id}), "
                    f"deklaracija {d.id}\n{err}")
        raise err

    guard.record(d.company, service, "upload", True, declaration=d)
    guard.note_result(settings, service, ok=True)
    d.external_id = ext_id
    d.status = "submitted"
    d.submitted_at = now
    d.needs_signature = True
    d.send_unknown = False
    d.submitting_at = None
    d.sign_url, d.sign_url_at = url, (now if url else None)
    d.external_status, d.external_message = WAIT[service], message or ""
    d.last_checked_at, d.check_count = None, 0
    d.next_check_at = now + timedelta(minutes=POLL_MINUTES[0])
    d.save(update_fields=["external_id", "status", "submitted_at", "needs_signature", "send_unknown", "submitting_at",
                          "sign_url", "sign_url_at", "external_status", "external_message", "last_checked_at",
                          "check_count", "next_check_at", "updated_at"])
    logger.info("Deklaracija išsiųsta: %s decl=%s -> %s", service, d.id, ext_id)
    return d


# ---------- SDUP (sendPayGapData) ----------

def submit_sdup(decl):
    """
    SDUP pateikimas per sąsają - iš karto pateiktas (status=accepted), pasirašyti nereikia.
    Patikslinimas - tas pats kvietimas: nauja redakcija pakeičia ankstesnę, todėl dublikato nebūna.
    """
    from ..sdup import sodra_errors, validate
    if not sdup_api_available():
        raise DirectError("Sodra dar neįjungė SDUP teikimo per sąsają – atsisiųskite JSON failą ir įkelkite jį į EDAS.",
                          "state")
    settings = _settings(decl.company)
    user, pw = credentials(settings, "sodra")
    now = timezone.now()
    problems = None
    with transaction.atomic():
        d = PayrollDeclaration.objects.select_for_update().get(pk=decl.pk)
        if d.status in ("submitted", "accepted"):
            raise DirectError("Šis SDUP jau pateiktas. Pataisius ir iš naujo patvirtinus DU, jis bus paruoštas iš naujo – "
                              "tada pateikite dar kartą.", "state")
        if d.status != "ready" or not d.content:
            raise DirectError("Pirmiausia paruoškite SDUP be klaidų.", "state")
        if d.submitting_at and d.submitting_at > now - IN_FLIGHT:
            raise DirectError("SDUP šiuo metu siunčiamas – palaukite.", "state")
        try:
            data = json.loads(d.content)
        except ValueError:
            data = None
        problems = validate(data) if data is not None else ["SDUP failas sugadintas"]
        if problems:
            d.status, d.errors = "error", problems
            d.save(update_fields=["status", "errors", "updated_at"])
        else:
            guard.allow(d.company, "sodra", "upload", settings)
            d.submitting_at = now
            d.save(update_fields=["submitting_at"])
    if problems:
        raise DirectError("SDUP neatitinka Sodros reikalavimų – klaidos parodytos prie deklaracijos. "
                          "Pataisykite duomenis ir paruoškite iš naujo.", "data")

    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    try:
        uid, warning = sodra_ws.send_pay_gap(body, user, pw)
    except (SodraError, requests.RequestException) as e:
        kind = _failure(e, "sodra")[0]
        err = _fail(e, d, "sodra", settings, "upload")
        d.submitting_at = None
        if kind == "data":                    # Sodra atmetė duomenis - klaidos prie deklaracijos
            msgs = sodra_errors(getattr(e, "info", ""), data, getattr(e, "message", "") or str(e))
            d.status, d.errors = "error", [f"Sodra: {m}" for m in msgs]
            d.save(update_fields=["submitting_at", "status", "errors", "updated_at"])
            _notify(f"⚠ DokSkenas: Sodra nepriėmė SDUP {_period(d)}\nĮmonė: {d.company} (id {d.company_id}), "
                    f"deklaracija {d.id}\n" + "\n".join(msgs[:10]))
            raise DirectError("Sodra nepriėmė SDUP – klaidos parodytos prie deklaracijos. "
                              "Pataisykite duomenis ir paruoškite iš naujo.", "data")
        d.save(update_fields=["submitting_at"])
        if kind == "unknown":                 # SDUP kartoti saugu - nauja redakcija pakeičia ankstesnę
            raise DirectError("Ryšys su Sodra nutrūko – nežinoma, ar SDUP pateiktas. Pateikite dar kartą: "
                              "nauja redakcija pakeis ankstesnę, dublikato nebus.", "unknown")
        raise err

    guard.record(d.company, "sodra", "upload", True, declaration=d)
    guard.note_result(settings, "sodra", ok=True)
    meta = dict(d.meta or {})
    meta.setdefault("sent", []).append({"uid": uid, "at": now.isoformat()})
    d.meta = meta
    d.external_id = uid
    d.status = "accepted"
    d.submitted_at = now
    d.needs_signature = False
    d.send_unknown = False
    d.submitting_at = None
    d.sign_url, d.sign_url_at = "", None
    d.external_status, d.external_message = "Pateikta Sodrai", warning or ""
    if warning:
        d.errors = list(d.errors or []) + [f"⚠ Sodra: {warning}"]
    d.last_checked_at, d.check_count, d.next_check_at = None, 0, None
    d.save()
    logger.info("SDUP pateiktas: decl=%s -> %s", d.id, uid)
    return d


def check_sdup(decl):
    """SDUP būsena Sodroje (ACT / EDT / DRF). Nauja redakcija pateikta EDAS -> senas uid neberandamas."""
    if decl.form != "SDUP" or not decl.external_id:
        return decl
    settings = _settings(decl.company)
    user, pw = credentials(settings, "sodra")
    guard.allow(decl.company, "sodra", "status", settings)
    try:
        code, desc = sodra_ws.pay_gap_status(decl.external_id, user, pw)
    except (SodraError, requests.RequestException) as e:
        if isinstance(e, SodraError) and e.code == "WSDATA-8":
            decl.external_status = "Sodroje pateikta naujesnė redakcija"
            decl.save(update_fields=["external_status", "updated_at"])
            return decl
        raise _fail(e, decl, "sodra", settings, "status")
    guard.record(decl.company, "sodra", "status", True, declaration=decl)
    decl.external_status = sodra_ws.PAYGAP_STATES.get(code, code)
    decl.external_message = (desc or "").strip()
    decl.last_checked_at = timezone.now()
    decl.save(update_fields=["external_status", "external_message", "last_checked_at", "updated_at"])
    return decl


# ---------- būsena ----------

def _schedule(d, service, now):
    """Kitas foninis tikrinimas: pradžioje dažnai, vėliau kas 6 val.; galutinė būsena ar per sena - nebetikrinama."""
    d.check_count = (d.check_count or 0) + 1
    too_old = d.submitted_at and now - d.submitted_at > timedelta(days=POLL_DAYS[service])
    if d.status != "submitted" or too_old:
        d.next_check_at = None
    else:
        i = d.check_count
        d.next_check_at = now + timedelta(minutes=POLL_MINUTES[i] if i < len(POLL_MINUTES) else 360)


def _apply_sodra(d, code, desc):
    desc = (desc or "").strip()
    d.external_message = desc
    if code == "FNS":
        d.status, d.needs_signature, d.external_status = "accepted", False, "Priimta Sodroje"
    elif code == "ERR":
        d.status, d.needs_signature, d.external_status = "rejected", False, "Atmesta Sodroje"
        d.errors = list(d.errors or []) + [f"Sodra: {desc or 'atmesta dėl klaidų'}"]
        _notify(f"⚠ DokSkenas: {d.form} {_period(d)} - Sodra atmetė (ERR)\nĮmonė: {d.company} (id {d.company_id}), "
                f"deklaracija {d.id}\n{desc}")
    elif code == "PRC":
        d.needs_signature, d.external_status = False, "Apdorojama Sodroje"
    elif code == "ARC":
        d.needs_signature, d.external_status = False, "Sodroje – archyve"
    elif code == "NST":
        d.needs_signature, d.external_status = True, "Nepateikta – pasirašykite EDAS"
    else:                                     # DRF - ruošinys
        d.needs_signature, d.external_status = True, WAIT["sodra"]
    return code == "ARC"                      # archyve - fone nebetikrinama


def _apply_vmi(d, s):
    if s.decl_state in vmi_ws.DECL_ACCEPTED:
        d.status, d.needs_signature = "accepted", False
        d.external_status = s.decl_state_name or "Priimta"
        if s.decl_state == 22:
            d.errors = list(d.errors or []) + ["VMI: priimta su klaidomis - patikrinkite EDS"]
    elif s.decl_state in vmi_ws.DECL_REJECTED:
        d.status, d.needs_signature = "rejected", False
        d.external_status = s.decl_state_name or "Atmesta"
        d.errors = list(d.errors or []) + [f"VMI: {s.decl_state_name}"]
        _notify(f"⚠ DokSkenas: {d.form} {_period(d)} - VMI būsena „{s.decl_state_name}“\n"
                f"Įmonė: {d.company} (id {d.company_id}), deklaracija {d.id}")
    elif s.file_state in (30, 40):            # failas pašalintas / nebetvirtinamas
        d.status, d.needs_signature = "error", False
        d.errors = ["Failas nebuvo patvirtintas EDS laiku. Paruoškite ir pateikite iš naujo."]
        clear_external(d, save=False)
    elif s.decl_state is None and s.file_state == 20:
        d.needs_signature, d.external_status = True, WAIT["vmi"]
    else:
        d.needs_signature = False
        d.external_status = s.decl_state_name or s.file_state_name or d.external_status


def check(decl, manual=False, force=False):
    """
    Atnaujinti būseną iš Sodros / VMI. manual - naudotojo paspaudimas (dažniau nei kas 20 s nesikreipiama);
    force - visada kreiptis (atšaukiant siuntimą). Klaida -> DirectError.
    """
    if decl.form == "SDUP":
        now = timezone.now()
        if manual and decl.last_checked_at and now - decl.last_checked_at < MANUAL_CHECK_EVERY:
            return decl
        return check_sdup(decl) if manual else decl
    service = service_of(decl.form)
    if service is None or not decl.external_id or decl.status != "submitted":
        return decl
    now = timezone.now()
    if manual and not force and decl.last_checked_at and now - decl.last_checked_at < MANUAL_CHECK_EVERY:
        return decl
    settings = _settings(decl.company)
    user, pw = credentials(settings, service)
    guard.allow(decl.company, service, "status", settings, background=not manual)
    try:
        if service == "sodra":
            code, desc = sodra_ws.document_status(decl.external_id, user, pw)
        else:
            state = vmi_ws.check_file_state(decl.external_id, user, pw)
    except (SodraError, VmiError, requests.RequestException) as e:
        kind = _failure(e, service)[0]
        err = _fail(e, decl, service, settings, "status")
        decl.last_checked_at = now
        if kind == "data":                    # pvz. dokumentas ištrintas portale - fone nebetikrinama
            decl.external_status = f"{NAME[service]}: {_failure(e, service)[2]}"[:100]
            decl.check_count, decl.next_check_at = (decl.check_count or 0) + 1, None
        else:
            _schedule(decl, service, now)
        decl.save(update_fields=["last_checked_at", "external_status", "check_count", "next_check_at", "updated_at"])
        raise err
    guard.record(decl.company, service, "status", True, declaration=decl)
    guard.note_result(settings, service, ok=True)
    decl.last_checked_at = now
    stop = _apply_sodra(decl, code, desc) if service == "sodra" else _apply_vmi(decl, state)
    _schedule(decl, service, now)
    if stop:
        decl.next_check_at = None
    decl.save()
    return decl


def poll(limit=80):
    """Celery: išsiųstų deklaracijų būsenos. Užklausos - po vieną, su pauze; įmonė su klaida šiame cikle praleidžiama."""
    now = timezone.now()
    todo = list(PayrollDeclaration.objects.filter(status="submitted", form__in=SODRA_FORMS + VMI_FORMS)
                .exclude(external_id="")
                .filter(Q(next_check_at__lte=now) | Q(next_check_at__isnull=True, check_count=0))
                .select_related("company").order_by("next_check_at")[:limit])
    skip, paused, done = set(), set(), 0
    for d in todo:
        service = service_of(d.form)
        if service in paused or (d.company_id, service) in skip:
            continue
        try:
            check(d)
            done += 1
        except DirectError as e:
            if e.kind in ("paused", "infra", "unknown"):
                paused.add(service)
            else:
                skip.add((d.company_id, service))
            logger.info("poll: decl=%s %s: %s", d.id, e.kind, e)
        except Exception:  # noqa: BLE001 - viena deklaracija neturi stabdyti kitų
            logger.exception("poll: decl=%s", d.id)
            skip.add((d.company_id, service))
        time.sleep(1)
    return done


# ---------- atšaukimas, nuoroda, patikra ----------

def cancel(decl):
    """Atšaukti siuntimą: galima tik kol nepasirašyta / nepatvirtinta. Ruošinį portale ištrina pats naudotojas."""
    d = PayrollDeclaration.objects.select_related("company").get(pk=decl.pk)
    if d.status == "ready" and d.send_unknown:          # naudotojas patikrino portalą po nutrūkusio siuntimo
        return clear_external(d)
    if d.status != "submitted" or not d.external_id:
        raise DirectError("Šios deklaracijos siuntimo atšaukti negalima.", "state")
    try:
        check(d, manual=True, force=True)
    except DirectError as e:
        if e.kind != "data":                            # „data“ - portale dokumento nebėra (jau ištrintas)
            raise
    d.refresh_from_db()
    if d.status != "submitted":
        raise DirectError(f"Deklaracijos būsena pasikeitė: {d.get_status_display()}.", "state")
    if not d.needs_signature:
        raise DirectError("Deklaracija jau pasirašyta ir apdorojama – siuntimo atšaukti nebegalima.", "state")
    meta = dict(d.meta or {})
    meta.setdefault("cancelled", []).append({"external_id": d.external_id, "at": timezone.now().isoformat()})
    d.meta, d.status = meta, "ready"
    clear_external(d, save=False)
    d.save()
    logger.info("Deklaracijos siuntimas atšauktas: decl=%s", d.id)
    return d


def sign_link(decl):
    """Galiojanti Sodros pasirašymo nuoroda (nuoroda galioja ribotą laiką - senesnė atnaujinama)."""
    if service_of(decl.form) != "sodra" or decl.status != "submitted" or not decl.external_id:
        raise DirectError("Ši deklaracija nelaukia pasirašymo Sodroje.", "state")
    now = timezone.now()
    if decl.sign_url and decl.sign_url_at and now - decl.sign_url_at < LINK_TTL:
        return decl.sign_url
    settings = _settings(decl.company)
    user, pw = credentials(settings, "sodra")
    guard.allow(decl.company, "sodra", "link", settings)
    try:
        url = sodra_ws.document_link(decl.external_id, user, pw)
    except (SodraError, requests.RequestException) as e:
        raise _fail(e, decl, "sodra", settings, "link")
    guard.record(decl.company, "sodra", "link", True, declaration=decl)
    guard.note_result(settings, "sodra", ok=True)
    decl.sign_url, decl.sign_url_at = url, now
    decl.save(update_fields=["sign_url", "sign_url_at", "updated_at"])
    return url


def test_connection(company, service):
    """„Patikrinti ryšį“ (išsaugotais duomenimis). -> {ok, message, status}"""
    settings = _settings(company)

    def out(ok, message):
        return {"ok": ok, "message": message, "status": connection_status(settings, service)}

    try:
        user, pw = credentials(settings, service)
        guard.allow(company, service, "test", settings)
    except DirectError as e:
        return out(False, str(e))
    try:
        if service == "sodra":
            sodra_ws.possible_documents(user, pw)
        else:
            try:
                vmi_ws.check_file_state("00000000-0000-0000-0000-000000000000", user, pw)
            except VmiError as e:             # neegzistuojantis failas - prisijungimas geras
                if e.code not in ("612_NO_FILE_FOUND", "610_FILE_ID_EMPTY"):
                    raise
    except (SodraError, VmiError, requests.RequestException) as e:
        err = _fail(e, None, service, settings, "test")
        if err.kind in ("infra", "unknown"):
            return out(False, f"{NAME[service]} paslauga šiuo metu nepasiekiama – pabandykite vėliau.")
        return out(False, str(err))
    guard.record(company, service, "test", True)
    guard.note_result(settings, service, ok=True)
    return out(True, "Prisijungimas sėkmingas")


def pending(company):
    """Išsiųstos, bet dar nepasirašytos (Sodra) / nepatvirtintos (VMI) deklaracijos - priminimui."""
    qs = (PayrollDeclaration.objects.filter(company=company, status="submitted", needs_signature=True)
          .exclude(external_id="").select_related("contract__employee", "absence_event__employee")
          .order_by("deadline", "id"))
    return [{"id": d.id, "form": d.form, "service": service_of(d.form), "title": title_of(d), "period": _period(d),
             "year": d.year, "month": d.month, "deadline": d.deadline, "submitted_at": d.submitted_at,
             "external_status": d.external_status, "external_message": d.external_message} for d in qs]
