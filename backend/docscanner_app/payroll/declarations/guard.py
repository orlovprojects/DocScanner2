"""
Išorinių užklausų (Sodra EDAS / VMI EDS) apsauga - kad naudotojai neužverstų paslaugų ir mūsų neužblokuotų.
  allow(...)  - ar užklausą galima siųsti (limitai, pauzė, atmestas slaptažodis); negalima -> DirectError
  record(...) - užklausos rezultatas į žurnalą (DeclarationCall); iš jo skaičiuojami limitai ir pauzė
Limitai skaičiuojami iš DB žurnalo, todėl galioja visiems procesams (web ir Celery).
"""
import logging
from datetime import timedelta

from django.utils import timezone

logger = logging.getLogger("docscanner_app")

PREFIX = {"sodra": "edas", "vmi": "vmi_ws"}                # PayrollSettings laukų pradžia
NAME = {"sodra": "Sodros", "vmi": "VMI"}
SETTINGS_HINT = "DU nustatymai → Integracijos"

COMPANY_PER_MINUTE = 8          # vienos įmonės užklausos per minutę (į vieną paslaugą)
COMPANY_UPLOADS_PER_DAY = 40    # vienos įmonės siuntimai per parą (VMI riba - 200 failų naudotojui)
GLOBAL_PER_MINUTE = 40          # visų įmonių užklausos per minutę
MAX_REJECTS = 4                 # iš eilės atmestos užklausos -> stabdoma, kol neįvesti nauji prisijungimo duomenys
MAX_REJECTS_BACKGROUND = 2      # foninis tikrinimas stabdomas anksčiau
PAUSE_AFTER = 3                 # tiek ryšio / blokavimo klaidų iš eilės -> pauzė visiems
PAUSE_MINUTES = 30
INFRA_CODES = ("BLOCKED", "NETWORK", "UNAVAILABLE")


class DirectError(ValueError):
    """
    Tiesioginio teikimo klaida su naudotojui skirtu tekstu.
    kind: auth | locked | limit | paused | infra | data | unknown | state
    """
    def __init__(self, message, kind="state"):
        super().__init__(message)
        self.kind = kind


def _calls():
    from docscanner_app.models import DeclarationCall
    return DeclarationCall.objects


def is_paused(service, now=None):
    """Paskutinės PAUSE_AFTER užklausų per PAUSE_MINUTES - visos ryšio / blokavimo klaidos."""
    now = now or timezone.now()
    last = list(_calls().filter(service=service, created_at__gte=now - timedelta(minutes=PAUSE_MINUTES))
                .order_by("-created_at").values_list("ok", "code")[:PAUSE_AFTER])
    return len(last) == PAUSE_AFTER and all(not ok and code in INFRA_CODES for ok, code in last)


def allow(company, service, op, settings, background=False):
    """Prieš kiekvieną užklausą. op: upload | status | link | test"""
    p, name = PREFIX[service], NAME[service]
    now = timezone.now()
    if getattr(settings, f"{p}_status") == "auth_failed":
        raise DirectError(f"{name} prisijungimas atmestas. Įveskite slaptažodį iš naujo ({SETTINGS_HINT}) – "
                          "kol jis nepakeistas, užklausos nesiunčiamos, kad naudotojas nebūtų užblokuotas.", "auth")
    rejects = getattr(settings, f"{p}_fail_count") or 0
    if op != "test" and rejects >= (MAX_REJECTS_BACKGROUND if background else MAX_REJECTS):
        raise DirectError(f"{name} paslauga kelis kartus iš eilės atmetė užklausas. Patikrinkite prisijungimą: "
                          f"{SETTINGS_HINT} → įveskite slaptažodį iš naujo ir spauskite „Patikrinti ryšį“.", "locked")
    if is_paused(service, now):
        raise DirectError(f"{name} paslauga laikinai nepasiekiama. Bandykite po {PAUSE_MINUTES} min.", "paused")
    minute = now - timedelta(minutes=1)
    if _calls().filter(company=company, service=service, created_at__gte=minute).count() >= COMPANY_PER_MINUTE:
        raise DirectError("Per daug užklausų iš eilės – palaukite minutę ir bandykite dar kartą.", "limit")
    if _calls().filter(service=service, created_at__gte=minute).count() >= GLOBAL_PER_MINUTE:
        raise DirectError(f"{name} paslauga šiuo metu apkrauta – bandykite po minutės.", "limit")
    if op == "upload" and _calls().filter(company=company, service=service, op="upload",
                                          created_at__gte=now - timedelta(days=1)).count() >= COMPANY_UPLOADS_PER_DAY:
        raise DirectError("Pasiektas paros siuntimų limitas. Bandykite rytoj arba parašykite mums.", "limit")


def record(company, service, op, ok, code="", message="", declaration=None):
    """Įrašo užklausos rezultatą. Trečia ryšio / blokavimo klaida iš eilės -> Telegram administratoriui."""
    _calls().create(company=company, declaration=declaration, service=service, op=op, ok=ok,
                    code=(code or "")[:40], message=(message or "")[:300])
    if not ok and code in INFRA_CODES and is_paused(service):
        try:
            from ..notify import notify_admin
            notify_admin(f"⛔ DokSkenas: {NAME[service]} paslauga nepasiekiama ({code}) – {PAUSE_AFTER} klaidos iš eilės, "
                         f"siuntimas sustabdytas {PAUSE_MINUTES} min.\nPaskutinė: {message}")
        except Exception:  # noqa: BLE001 - pranešimas neturi trukdyti
            logger.exception("guard.record: notify_admin")


def note_result(settings, service, ok=True, auth_failed=False, rejected=False):
    """Prisijungimo būsena įmonės nustatymuose: sėkmė - „ok“, atmestas slaptažodis - „auth_failed“, atmetimų skaitiklis."""
    p = PREFIX[service]
    if ok:
        setattr(settings, f"{p}_status", "ok")
        setattr(settings, f"{p}_fail_count", 0)
    elif auth_failed:
        setattr(settings, f"{p}_status", "auth_failed")
    elif rejected:
        setattr(settings, f"{p}_fail_count", (getattr(settings, f"{p}_fail_count") or 0) + 1)
    else:
        return
    setattr(settings, f"{p}_checked_at", timezone.now())
    settings.save(update_fields=[f"{p}_status", f"{p}_fail_count", f"{p}_checked_at"])
