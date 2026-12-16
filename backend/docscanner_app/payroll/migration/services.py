"""
DU perėjimas iš kitos programos (Django dalis).

Analizė:   įkelti .ffdata -> reconstruct.build -> PayrollMigrationEmployee (išsaugant rankinius pakeitimus)
Tvirtinimas: darbuotojai + sutartys, PayrollHistoryMonth, atostogų likučiai, neišmokėtos sumos (įsipareigojimai),
           DK: tarpiniai mėnesiai (jei apskaita DokSkenas anksčiau), 4480 perskirstymas arba pradinis DU įrašas.
"""
import hashlib
import re
import logging
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_DOWN

from django.db import transaction
from django.utils import timezone

from . import ffparse
from .reconstruct import build

logger = logging.getLogger("docscanner_app")
ZERO = Decimal("0")
DK_ENABLED = False                       # DK įrašai perėjimui (tarpiniai mėnesiai, 4480 likučiai) - kai bus pilna apskaita
EMPLOYEE_RATE = Decimal("19.50")         # 2026: VSD 12,52 + PSD 6,98 (darbuotojo dalis)
PENSION_RATE = Decimal("3.00")
EDITABLE = ("lpk_code", "position_name", "base_amount", "vacation_balance", "unpaid_amount", "include",
            "npd_mode", "pension", "start_date", "end_date", "contract_type", "employed", "pay_form", "weekly_hours",
            "annual_leave_days", "work_regime", "single_parent", "iban", "email", "phone", "first_name", "last_name",
            "work_time_mode", "lpk4", "has_disability", "vdu_override", "children", "summed_period_months",
            "summed_period_start", "summed_worked_hours", "summed_absence_hours", "summed_paid_overtime",
            "transition_state", "transition_until", "vacation_prepaid_amount", "pay_once_a_month", "advance_amount",
            "gpm_ytd", "transition_from", "week_hours", "birth_date", "gender", "day_rules", "vdu_months", "grindys_exempt_reason")
DECIMAL_FIELDS = ("base_amount", "vacation_balance", "unpaid_amount", "weekly_hours", "vdu_override",
                  "summed_worked_hours", "summed_absence_hours", "summed_paid_overtime", "vacation_prepaid_amount",
                  "advance_amount", "gpm_ytd")
DATE_FIELDS = ("start_date", "end_date", "summed_period_start", "transition_until", "transition_from", "birth_date")
SD_RE = re.compile(r"^([A-Z]{2})\s?(\d{7})$")          # užsieniečio Sodros socialinio draudimo numeris, pvz. AB1234567


def foreign_key(sd):
    """Užsieniečio identifikatorius perėjime (vietoj asmens kodo): „SD“ + SD numeris (11 simbolių)."""
    mm = SD_RE.match(str(sd or "").strip().upper())
    return f"SD{mm.group(1)}{mm.group(2)}" if mm else None


def is_foreign_key(code):
    return str(code or "").startswith("SD")


EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def check_email(v):
    v = str(v or "").strip().lower()
    if v and not EMAIL_RE.match(v):
        raise ValueError(f"Neteisingas el. pašto adresas „{v}“")
    return v


def check_phone(v):
    v = re.sub(r"[\s\-()]", "", str(v or ""))
    if v and not re.match(r"^\+?\d{8,15}$", v):
        raise ValueError(f"Neteisingas telefono numeris „{v}“")
    return v


def _clean_week(v):
    """[7 skaičiai] -> [Decimal x7] arba None."""
    if v in (None, "", []):
        return None
    if isinstance(v, str):
        v = re.split(r"[;,\s]+", v.strip())
    vals = [Decimal(str(x).replace(",", ".")) if str(x).strip() not in ("", "None") else Decimal("0") for x in v]
    if len(vals) != 7 or any(x < 0 or x > 24 for x in vals):
        raise ValueError("Savaitės grafikas: 7 dienų valandos (Pr–S), kiekviena 0–24")
    return vals if sum(vals) > 0 else None


def _q(v):
    return Decimal(v).quantize(Decimal("0.01"))


def _month_add(y, m, k):
    i = y * 12 + (m - 1) + k
    return i // 12, i % 12 + 1


def get_or_create(company, user=None):
    from docscanner_app.models import OpeningBalanceBatch, PayrollMigration
    m = PayrollMigration.objects.filter(company=company).first()
    if m:
        return m
    acct = OpeningBalanceBatch.objects.filter(company_profile=company).first()
    start = acct.cutover_date.replace(day=1) if acct else timezone.localdate().replace(day=1)
    return PayrollMigration.objects.create(company=company, du_start=start, created_by=user, mode="full")


def _editable(m):
    if m.status == "confirmed":
        raise ValueError("Perėjimas jau patvirtintas - pirmiausia atšaukite")


def set_mode(m, mode):
    """"sdup" - tik SDUP / DAS pasiruošimas; "full" - pilnas DU perėjimas (duomenys išlieka)."""
    if mode not in ("sdup", "full"):
        raise ValueError("Neteisingas režimas")
    if m.status == "confirmed":
        raise ValueError("Pilnas DU perėjimas jau patvirtintas")
    m.mode = mode
    if m.status == "sdup_ready" and mode == "full":
        m.status = "draft"                       # tęsiama toliau - darbuotojai ir grupės jau sukurti
    m.save(update_fields=["mode", "status", "updated_at"])
    return analyze(m)


@transaction.atomic
def confirm_sdup(m, user):
    """SDUP / DAS pasiruošimas: darbuotojai, sutartys, pareigos, pareigybių grupės ir algų ribos (be istorijos, be DK)."""
    from ..services import auto_create_groups, refresh_auto_ranges
    if m.status == "confirmed":
        raise ValueError("Pilnas DU perėjimas jau patvirtintas")
    people = list(m.people.filter(include=True, employed=True))
    if not people:
        raise ValueError("Nėra dirbančių darbuotojų - įkelkite Sodros S29 ir S50")
    missing = [f"{p.first_name} {p.last_name}" for p in people if not (p.person_code and p.first_name and p.last_name)]
    if missing:
        raise ValueError("Trūksta vardo, pavardės ar asmens kodo: " + ", ".join(missing[:10]))
    if m.mode == "sdup":
        no_prof = [f"{p.first_name} {p.last_name}" for p in people if not p.lpk_code]
        if no_prof:
            raise ValueError("Pasirinkite profesiją: " + ", ".join(no_prof[:10]))
    r = _reconstruct(m)
    added = []
    for p in people:
        is_new = p.employee_id is None
        p.employee = _employee_for(m, p)
        p.save(update_fields=["employee"])
        if is_new:
            added.append(p.employee_id)
    # išėję (nebėra naujausiame S29) - atleidžiami
    gone_on = r.s29_date or timezone.localdate()
    dismissed = []
    for p in m.people.filter(employed=False, employee__isnull=False, employee__status="active").select_related("employee"):
        e = p.employee
        e.status = "dismissed"
        e.save(update_fields=["status", "updated_at"])
        e.contracts.filter(status="active").update(status="terminated", termination_date=p.end_date or gone_on)
        dismissed.append(e.full_name)
    created = auto_create_groups(m.company)
    refresh_auto_ranges(m.company)
    m.status = "sdup_ready"
    summ = dict(m.summary or {})
    summ["last_update"] = {"added": added, "dismissed": dismissed, "at": timezone.now().isoformat()}
    m.summary = summ
    m.save(update_fields=["status", "summary", "updated_at"])
    return created


def sodra_entries(m, only_new=True):
    """Ką įvesti Sodros EDAS SDUP formoje: grupė, darbo laiko norma, režimas (D1-D3)."""
    from docscanner_app.models import Employee
    ids = (m.summary or {}).get("last_update", {}).get("added", []) if only_new else \
        list(m.people.filter(employed=True, employee__isnull=False).values_list("employee_id", flat=True))
    out = []
    for e in Employee.objects.filter(id__in=ids).prefetch_related("contracts__terms__position__group"):
        info = _sdup_terms(e)
        info.pop("contract", None)
        out.append({"employee": e.full_name, **info})
    return sorted(out, key=lambda x: x["employee"])


def _sdup_terms(e, on=None):
    from ..services import terms_week
    c = next((c for c in e.contracts.all() if c.status == "active"), None) or next(iter(e.contracts.all()), None)
    terms = max(list(c.terms.all()), key=lambda t: t.valid_from, default=None) if c else None
    weekly = (sum(terms_week(terms), Decimal("0")) * terms.workload) if terms else Decimal("40")
    group = terms.position.group.code if terms and terms.position and terms.position.group else ""
    mode = (c.work_time_mode if c and c.work_time_mode else "01")
    if terms and terms.work_regime == "summed":
        mode = "02"
    return {"group": group, "weekly_hours": str(weekly.quantize(Decimal("0.01"))), "work_time_mode": mode,
            "contract": c}


# ============================================================
# Tik SDUP: mėnesio SDUP iš S50 (+ S15 / S5) su bukalterio patikrinimu
# ============================================================

def _workdays(a, b):
    from ..work_calendar import is_holiday
    n, d = 0, a
    while d <= b:
        if d.weekday() < 5 and not is_holiday(d):
            n += 1
        d += timedelta(days=1)
    return n


def sdup_month_rows(m, y, mo):
    """Mėnesio eilutės: D4 iš S50, D5 = 0, D6 = norma - liga (S15) - nedraudžiamieji (S5). + įspėjimai"""
    from ..services import month_bounds
    r = _reconstruct(m)
    first, last = month_bounds(y, mo)
    rows = []
    for p in m.people.filter(include=True, employee__isnull=False).select_related("employee"):
        e = p.employee
        end_date = p.end_date
        if m.mode == "sdup" and p.employed:
            end_date = None                     # dirba (pažymėta 2 žingsnyje) - seni atleidimai neįskaitomi
        if m.mode == "sdup" and not p.employed and not (end_date and end_date >= first):
            continue
        start = max(first, p.start_date or first)
        end = min(last, end_date or last)
        if end < start:
            continue
        info = _sdup_terms(e)
        info.pop("contract", None)
        hist = r.employees.get(p.person_code)
        income = hist.income.get((y, mo)) if hist else None
        weekly = Decimal(info["weekly_hours"])
        per_day = weekly / 5
        work = _workdays(start, end)
        off = 0
        for c in r.s15:
            if c["person"].code == p.person_code:
                off += _workdays(max(c["start"], start), min(c["end"], end)) if c["end"] >= start and c["start"] <= end else 0
        for (form, a, b, _) in (hist.absences if hist else []):
            if form == "12-SD" and a and b and b >= start and a <= end:
                off += _workdays(max(a, start), min(b, end))
        hours = max(Decimal("0"), per_day * (work - off)).quantize(Decimal("0.01"))
        flags = []
        if income is None:
            flags.append("Nėra S50 duomenų už šį mėnesį – įkelkite naujesnį S50 arba įveskite bruto")
        if hist and (y, mo) in hist.sd2_months:
            flags.append("Atleidimo mėnuo – iš bruto atimkite kompensaciją už nepanaudotas atostogas ir išeitinę")
        prev = [v for (yy, mm), v in sorted(hist.income.items()) if (yy, mm) < (y, mo) and v > 0][-3:] if hist else []
        if income and prev:
            med = sorted(prev)[len(prev) // 2]
            if med and abs(income - med) / med > Decimal("0.25"):
                flags.append(f"Suma skiriasi nuo įprastos ({med} €) – jei buvo premija ar viršvalandžiai, įrašykite juos į papildomą DU; "
                             "jei materialinė pašalpa ar kompensacija – atimkite iš bruto")
        if off:
            flags.append(f"Atimta {off} d. ligos / nedraudžiamųjų laikotarpių")
        rows.append({
            "employee_id": e.id, "employee": e.full_name, "group": info["group"], "weekly_hours": info["weekly_hours"],
            "work_time_mode": info["work_time_mode"], "brutto": str(income) if income is not None else "",
            "extra": "0.00", "hours": str(hours), "flags": flags,
        })
    return sorted(rows, key=lambda x: x["employee"]), r.insurer_code


@transaction.atomic
def sdup_month_build(m, y, mo):
    """Paruošia (arba perskaičiuoja) mėnesio eilutes ir išsaugo SDUP deklaracijos juodraštyje."""
    from docscanner_app.models import PayrollDeclaration
    from ..services import sdup_deadline
    rows, insurer = sdup_month_rows(m, y, mo)
    d, _ = PayrollDeclaration.objects.update_or_create(
        company=m.company, form="SDUP", year=y, month=mo, contract=None,
        defaults={"status": "draft", "deadline": sdup_deadline(y, mo), "errors": [], "content": "",
                  "meta": {"source": "s50", "rows": rows, "insurer": insurer}})
    return d


def sdup_month_save(m, y, mo, rows_patch):
    """Bukalterio pataisos: [{employee_id, brutto?, extra?, hours?}]"""
    from docscanner_app.models import PayrollDeclaration
    d = PayrollDeclaration.objects.get(company=m.company, form="SDUP", year=y, month=mo)
    meta = dict(d.meta or {})
    by_id = {r["employee_id"]: r for r in meta.get("rows", [])}
    for patch in rows_patch or []:
        row = by_id.get(int(patch.get("employee_id", 0)))
        if row:
            for k in ("brutto", "extra", "hours"):
                if k in patch:
                    row[k] = str(patch[k]).replace(",", ".")
    meta["rows"] = list(by_id.values())
    d.meta, d.status, d.content = meta, "draft", ""
    d.save(update_fields=["meta", "status", "content", "updated_at"])
    return d


def sdup_month_generate(m, y, mo):
    """JSON iš patikrintų eilučių (validuojama pagal Sodros schemą)."""
    import json
    from docscanner_app.models import Employee, PayrollDeclaration
    from ..sdup import SdupRow, build_sdup, ssn
    from ..services import _settings
    d = PayrollDeclaration.objects.get(company=m.company, form="SDUP", year=y, month=mo)
    meta = d.meta or {}
    emps = {e.id: e for e in Employee.objects.filter(id__in=[r["employee_id"] for r in meta.get("rows", [])])}
    rows, errors = [], []
    for r in meta.get("rows", []):
        e = emps.get(r["employee_id"])
        if e is None:
            continue
        if r.get("brutto") in ("", None):
            errors.append(f"{e.full_name}: nenurodytas bruto DU")
            continue
        rows.append(SdupRow(
            first_name=e.first_name, last_name=e.last_name,
            person_code="" if e.is_foreigner else e.personal_code,
            ssn=ssn(e.sd_series, e.sd_number) if e.is_foreigner else "",
            iltu=e.foreign_code if e.is_foreigner else "",
            birth_date=e.birth_date.isoformat() if e.birth_date else "", gender=e.gender,
            group_code=r["group"], weekly_hours=Decimal(r["weekly_hours"]), work_time_mode=r["work_time_mode"],
            brutto=Decimal(r["brutto"]), extra=Decimal(r.get("extra") or "0"), paid_hours=Decimal(r.get("hours") or "0")))
    insurer = _settings(m.company).sodra_insurer_code or meta.get("insurer", "")
    data, errs = build_sdup(insurer, y, mo, rows)
    errors += errs
    blocking = [x for x in errors if not x.startswith("⚠")]
    d.content = "" if blocking else json.dumps(data, ensure_ascii=False, indent=1)
    d.errors = errors
    d.status = "error" if blocking else "ready"
    d.save(update_fields=["content", "errors", "status", "updated_at"])
    return d


def set_start(m, d, gap_mode=None):
    _editable(m)
    if _kind(m) == "resume":
        dok = _dok_months(m.company)
        if dok and (d.year, d.month) <= max(dok):
            y, mo = _month_add(*max(dok), 1)
            raise ValueError(f"Nauja pradžia turi būti ne anksčiau nei {y}-{mo:02d} (paskutinis patvirtintas mėnuo DokSkene)")
    if m.du_start and m.du_start != d.replace(day=1):
        # kitas laikotarpis (pvz. grįžo po kelių mėnesių) - sutikrinimai galiojo senam laikotarpiui
        s = dict(m.summary or {})
        ch = dict(s.get("choices") or {})
        ch["checked"] = {k: v for k, v in (ch.get("checked") or {}).items() if k not in ("gpm", "unpaid", "vacation")}
        ch.pop("last_month", None)
        ch.pop("seen", None)
        ch.pop("stale_keep", None)
        s["choices"] = ch
        if m.people.exists():                           # atostogų likučiai buvo įvesti senai datai
            ch["start_moved"] = {"from": m.du_start.isoformat(), "to": d.replace(day=1).isoformat()}
        m.summary = s
        m.save(update_fields=["summary"])
        # senam laikotarpiui įvestos sumos nebetinka: neišmokėta (kito mėnesio) ir GPM nuo sausio (kito laikotarpio)
        for p in m.people.all():
            ed = set(p.edited or [])
            if not ed & {"unpaid_amount", "gpm_ytd"}:
                continue
            if "unpaid_amount" in ed:
                p.unpaid_amount = None
            if "gpm_ytd" in ed:
                p.gpm_ytd = None
            p.edited = sorted(ed - {"unpaid_amount", "gpm_ytd"})
            p.save(update_fields=["unpaid_amount", "gpm_ytd", "edited"])
    m.du_start = d.replace(day=1)
    if gap_mode in ("auto", "manual"):
        m.gap_mode = gap_mode
    m.save(update_fields=["du_start", "gap_mode", "updated_at"])
    return analyze_async(m)


def _ym(y, mo):
    return f"{y}-{mo:02d}"


def draft_stale(m, today=None):
    """
    Nepatvirtintas perėjimas, kurio pradžia pasenusi: pradžios mėnuo M, o jau baigėsi ir M+1 - M (ir vėlesnius) DU
    greičiausiai suskaičiavo ankstesnė programa. -> None | {old, months, new_start, started}
    Dar nieko neįkelta - pradžia perkeliama tyliai (klausti nėra ko).
    """
    if m is None or m.status == "confirmed" or m.mode != "full" or not m.du_start:
        return None
    today = today or timezone.localdate()
    y, mo = m.du_start.year, m.du_start.month
    if today < date(*_month_add(*_month_add(y, mo, 1), 1), 1):
        return None                                     # M+1 dar nesibaigė - gal tik vėluoja
    if (((m.summary or {}).get("choices") or {}).get("stale_keep")) == _ym(y, mo):
        return None                                     # vartotojas: „skaičiuosiu nuo M DokSkene“
    new = today.replace(day=1)
    if _kind(m) == "resume":                            # po pertraukos - ne anksčiau nei po paskutinio DokSkeno mėnesio
        dok = _dok_months(m.company)
        if dok and (new.year, new.month) <= max(dok):
            return None
    if not m.files.exists():
        set_start(m, new)                               # dar nepradėta - tiesiog perkeliam
        return None
    months, cy, cm = [], y, mo
    while (cy, cm) < (new.year, new.month):
        months.append(_ym(cy, cm))
        cy, cm = _month_add(cy, cm, 1)
    return {"old": _ym(y, mo), "months": months, "new_start": new.isoformat(), "started": True}


def stale_move(m):
    """„Perkelti pradžią“ - DU DokSkene nuo einamojo mėnesio; įvesti duomenys lieka, sutikrinimai - iš naujo."""
    st = draft_stale(m)
    if not st:
        raise ValueError("Perėjimo pradžia nepasenusi")
    set_start(m, date.fromisoformat(st["new_start"]))


def stale_keep(m):
    """„Ne, nuo M skaičiuosiu DokSkene“ - daugiau neklausiame (iki kitos pradžios)."""
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    ch["stale_keep"] = _ym(m.du_start.year, m.du_start.month)
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])


def todo_items(company, today=None):
    """
    DU Apžvalgai („Ką reikia padaryti“): ką daryti su perėjimu.
    -> [{status: late|warn, title, sub, action, key}] (nuoroda - perėjimo puslapis)
    """
    from docscanner_app.models import PayrollMigration
    out = []
    m = PayrollMigration.objects.filter(company=company).order_by("-updated_at").first()
    if m is None or m.mode != "full":
        return out
    if m.status != "confirmed":
        st = draft_stale(m, today)
        if st:
            out.append({"status": "late", "key": "migration-stale", "action": "Atnaujinti",
                        "title": f"Atnaujinti DU perėjimą – pradžia {st['old']} pasenusi",
                        "sub": f"{', '.join(st['months'])} DU greičiausiai skaičiuotas ankstesnėje programoje – "
                               f"perkelkite pradžią į {st['new_start'][:7]}"})
        elif m.files.exists():
            out.append({"status": "warn", "key": "migration-draft", "action": "Tęsti",
                        "title": "Užbaigti DU perėjimą",
                        "sub": f"DU DokSkene nuo {m.du_start:%Y-%m} · pradėta {m.created_at:%Y-%m-%d}"
                        if getattr(m, "created_at", None) else f"DU DokSkene nuo {m.du_start:%Y-%m}"})
        return out
    gap = gap_state(company, today)
    if gap:
        out.append({"status": "late", "key": "migration-gap", "action": "Spręsti",
                    "title": f"{', '.join(gap['months'])} DU DokSkene nepaskaičiuotas",
                    "sub": f"Skaičiavote kita programa? Atnaujinkite perėjimą nuo {gap['new_start'][:7]}"
                           + (" (patvirtinti mėnesiai nesikeis)" if gap["mode"] == "resume" else "")})
    items = ((m.summary or {}).get("recomputed") or {}).get("review") or []
    if items:
        must = any(x.get("code") in ("gpm_check", "last_check", "sick_pay") for x in items)
        ly, lm = _month_add(m.du_start.year, m.du_start.month, -1)
        short = {"gpm_check": "GPM nuo sausio (be jo – nepateiksite GPM312)",
                 "last_check": f"{MONTHS_NOM_LT[lm - 1]} DU (be jo – nepateiksite GPM313)",
                 "sick_pay": "kam išmokėta daugiau nei Sodroje (GPM312)", "advance": "avansas", "lag": "kada mokamas DU",
                 "estimated": "apytikslės sumos", "people": "darbuotojų sąrašas", "unassigned": "nepriskirtos sumos",
                 "missing": "trūksta ataskaitų", "garnish": "išskaitos"}
        out.append({"status": "late" if must else "warn", "key": "migration-review", "action": "Patikslinti",
                    "title": f"Patikslinti DU perėjimą ({len(items)})",
                    "sub": " · ".join(short.get(x.get("code"), "patikrinti") for x in items)})
    return out


MONTHS_NOM_LT = ["Sausio", "Vasario", "Kovo", "Balandžio", "Gegužės", "Birželio", "Liepos", "Rugpjūčio", "Rugsėjo",
                 "Spalio", "Lapkričio", "Gruodžio"]


# ============================================================
# Naujas perėjimas po pertraukos (DU kurį laiką skaičiuotas kitoje programoje)
# ============================================================

def _kind(m):
    return getattr(m, "kind", "initial") or "initial"


def _dok_months(company):
    """Mėnesiai, kurių DU patvirtinti DokSkene."""
    from docscanner_app.models import PayrollRun
    from ..services import CLOSED_STATUSES
    return {(y, mo) for y, mo in PayrollRun.objects.filter(company=company, kind="regular", status__in=CLOSED_STATUSES)
            .values_list("year", "month")}


def resume_gap(m):
    """Pertraukos mėnesiai: po paskutinio DokSkenas mėnesio iki naujos pradžios (skaičiuoti kitoje programoje)."""
    dok = _dok_months(m.company)
    prev = (getattr(m, "history", None) or [{}])[-1].get("du_start")
    if dok:
        y, mo = _month_add(*max(dok), 1)
    elif prev:
        d = date.fromisoformat(prev)
        y, mo = d.year, d.month
    else:
        return []
    out = []
    while (y, mo) < (m.du_start.year, m.du_start.month):
        if (y, mo) not in dok:
            out.append((y, mo))
        y, mo = _month_add(y, mo, 1)
    return out


@transaction.atomic
def start_resume(m, d):
    """
    Naujas perėjimas nuo `d`: ankstesnis patvirtintas perėjimas išsaugomas (history), vedlys pradedamas iš naujo.
    Darbuotojai, sutartys ir patvirtinti DokSkenas mėnesiai lieka.
    """
    if m.status != "confirmed":
        raise ValueError("Naują perėjimą galima pradėti tik patvirtinus ankstesnį")
    d = d.replace(day=1)
    dok = _dok_months(m.company)
    if not dok:
        raise ValueError("DokSkene dar nėra patvirtintų atlyginimų – tiesiog atšaukite perėjimą ir pakeiskite pradžios datą")
    last = max(dok)
    if (d.year, d.month) <= last or d <= m.du_start:
        y, mo = _month_add(*last, 1)
        raise ValueError(f"Nauja pradžia turi būti vėlesnė nei paskutinis patvirtintas mėnuo – ne anksčiau nei {y}-{mo:02d}")
    hist = list(getattr(m, "history", None) or [])
    hist.append({"du_start": m.du_start.isoformat(), "kind": _kind(m),
                 "confirmed_at": m.confirmed_at.isoformat() if m.confirmed_at else None,
                 "journal_entry_ids": m.journal_entry_ids or [], "gap": (m.summary or {}).get("resume_gap") or [],
                 "summary": {k: v for k, v in (m.summary or {}).items() if k not in ("vdu_inputs",)}})
    m.files.all().delete()
    m.people.all().delete()                       # tik perėjimo sąrašas - darbuotojai DokSkene lieka
    m.other_payments.all().delete()
    m.history, m.kind = hist, "resume"
    m.status, m.mode, m.du_start, m.confirmed_at, m.journal_entry_ids, m.summary = "draft", "full", d, None, [], {}
    m.save(update_fields=["history", "kind", "status", "mode", "du_start", "confirmed_at", "journal_entry_ids",
                          "summary", "updated_at"])
    return analyze(m)


@transaction.atomic
def cancel_resume(m):
    """Atšaukti naują (dar nepatvirtintą) perėjimą - grįžti prie ankstesnio patvirtinto."""
    if _kind(m) != "resume" or m.status == "confirmed" or not getattr(m, "history", None):
        raise ValueError("Nėra ką atšaukti")
    hist = list(m.history)
    prev = hist.pop()
    m.files.all().delete()
    m.people.all().delete()
    m.other_payments.all().delete()
    m.history, m.kind = hist, prev.get("kind") or "initial"
    m.du_start = date.fromisoformat(prev["du_start"])
    m.status, m.journal_entry_ids = "confirmed", prev.get("journal_entry_ids") or []
    m.confirmed_at = timezone.datetime.fromisoformat(prev["confirmed_at"]) if prev.get("confirmed_at") else timezone.now()
    m.summary = dict(prev.get("summary") or {}, resume_gap=prev.get("gap") or [])
    m.save(update_fields=["history", "kind", "du_start", "status", "journal_entry_ids", "confirmed_at", "summary",
                          "updated_at"])
    return m


def _dok_prefill(e, on):
    """Esamo DokSkenas darbuotojo duomenys naujam perėjimui (sutarties sąlygos dieną prieš naują pradžią)."""
    c = (e.contracts.exclude(status="draft").filter(start_date__lt=on).order_by("-start_date").first()
         or e.contracts.exclude(status="draft").order_by("-start_date").first())
    out = {"employee": e, "npd_mode": e.npd_mode, "pension": e.pension_accumulation, "iban": e.iban or "",
           "email": e.email or "", "phone": e.phone or "", "single_parent": e.single_parent,
           "has_disability": e.has_disability}
    if not c:
        return out
    t = c.terms.filter(valid_from__lt=on).order_by("-valid_from").first() or c.terms.order_by("-valid_from").first()
    out.update(start_date=c.start_date, contract_type=c.sodra_contract_type or "01",
               work_time_mode=c.work_time_mode or "01", annual_leave_days=c.annual_leave_days or 20)
    if t:
        hours = (Decimal(str(t.workload or 1)) * Decimal(str(t.full_time_hours or 40))).quantize(Decimal("0.01"))
        out.update(base_amount=t.base_amount, pay_form=t.pay_form or "monthly", weekly_hours=hours,
                   day_rules=getattr(t, "day_rules", None), week_hours=getattr(t, "week_hours", None) or None)
        if t.position_id:
            out.update(lpk_code=t.position.lpk_code or "", position_name=t.position.name)
    return out


def _resume_apply(m, p, e):
    """Esamam darbuotojui: atleidimas per pertrauką, priėmimas iš naujo arba naujos sąlygos nuo naujos pradžios."""
    from docscanner_app.models import ContractTerms, Position
    s = m.du_start
    c = e.contracts.filter(status="active").order_by("-start_date").first()
    if not p.employed:
        if c and p.end_date and p.end_date < s:
            c.status, c.termination_date = "terminated", p.end_date
            c.save(update_fields=["status", "termination_date"])
            if not e.contracts.filter(status="active").exists():
                e.status = "dismissed"
                e.save(update_fields=["status", "updated_at"])
        return
    if c is None:                                     # priimtas iš naujo per pertrauką
        _create_contract(m, p, e)
        if e.status != "active":
            e.status = "active"
            e.save(update_fields=["status", "updated_at"])
        return
    cur = c.terms.filter(valid_from__lte=s).order_by("-valid_from").first()
    if cur is None:
        return
    workload = ((p.weekly_hours or Decimal("40")) / Decimal("40")).quantize(Decimal("0.0001"))
    pos = cur.position
    name = (p.position_name or "").strip()
    if name and (pos is None or pos.name != name[:150]):
        pos, _ = Position.objects.get_or_create(company=m.company, name=name[:150],
                                                defaults={"lpk_code": (p.lpk_code or "")[:6]})
    new = {"base_amount": p.base_amount or cur.base_amount, "pay_form": p.pay_form or cur.pay_form,
           "workload": workload, "position": pos}
    if all(getattr(cur, k) == v for k, v in new.items()):
        return
    if cur.valid_from == s:
        for k, v in new.items():
            setattr(cur, k, v)
        cur.save()
        return
    keep = {f.name: getattr(cur, f.name) for f in ContractTerms._meta.concrete_fields
            if f.name not in ("id", "contract", "valid_from", "created_at", "updated_at")}
    keep.update(new)
    ContractTerms.objects.create(contract=c, valid_from=s, **keep)


def _company_code(m):
    """Įmonės kodas: iš įmonės kortelės, kitaip - dažniausias jau įkeltuose failuose."""
    code = "".join(ch for ch in str(getattr(m.company, "company_code", "") or "") if ch.isdigit())
    if code:
        return code
    codes = [c for c in (ffparse.company_code(f.content) for f in m.files.all()) if c]
    return max(set(codes), key=codes.count) if codes else ""


def add_files(m, uploads):
    """uploads: [(vardas, bytes)] -> (priimta, praleista[vardas, priežastis])"""
    from docscanner_app.models import PayrollMigrationFile
    _editable(m)
    ok, skipped = 0, []
    want = _company_code(m)
    for name, content in uploads:
        p = ffparse.parse(content, name)
        if p is not None and p.company_code and not want:
            want = p.company_code                       # pirmas failas nustato įmonę
        if p is not None and p.company_code and want and p.company_code != want:
            skipped.append((name, f"Kitos įmonės ataskaita (įmonės kodas {p.company_code}, o rekvizituose {want}) - "
                                     + ("Sodroje (EDAS) tikriausiai pasirinkta kita įmonė: perjunkite įmonę ir suformuokite iš naujo"
                                        if p.form.startswith(("S", "SAM")) else "jei rekvizituose klaida, pataisykite juos")))
            continue
        if p is None:
            text = content[:3000].decode("utf-8", "ignore") if isinstance(content, bytes) else content[:3000]
            reason = ("Šios ataskaitos nereikia" if "<Ataskaita " in text else
                      "Nepalaikoma forma (tinka: Sodros S50, S31, S29, S4, S5; SAM, 1-SD, 2-SD, 9-SD, 12-SD; GPM313, GPM312)")
            skipped.append((name, reason))
            continue
        sha = hashlib.sha1(content if isinstance(content, bytes) else content.encode()).hexdigest()
        _, created = PayrollMigrationFile.objects.get_or_create(
            migration=m, sha1=sha,
            defaults={"file_name": name[:255], "form": p.form, "year": p.year, "month": p.month,
                      "content": content.decode("utf-8", errors="ignore") if isinstance(content, bytes) else content})
        if created:
            ok += 1
        else:
            skipped.append((name, "Toks failas jau įkeltas"))
    return ok, skipped


def remove_file(m, file_id):
    _editable(m)
    m.files.filter(id=file_id).delete()


def _reconstruct(m):
    want = _company_code(m)
    files = list(m.files.all())
    parsed = [ffparse.parse(f.content, f.file_name) for f in files]
    m._parsed = {f.id: p for f, p in zip(files, parsed)}    # analyze() nebeskaito failų antrą kartą
    foreign = [p for p in parsed if p and want and p.company_code and p.company_code != want]
    ch = (m.summary or {}).get("choices") or {}
    from .reconstruct import EmpHistory
    known = {p.person_code: EmpHistory(
        code=p.person_code, first_name=p.first_name, last_name=p.last_name, sd_series=p.sd_series or "",
        sd_number=p.sd_number or "", start=p.start_date, end=p.end_date, lpk4=p.lpk4 or "",
        contract_reason=p.contract_type or "", pension=bool(p.pension))
        for p in m.people.filter(source="manual")}          # ranka pridėti (be ataskaitų)
    r = build([p for p in parsed if p not in foreign], force_lag=ch.get("lag"), manual=ch.get("manual"), known=known)
    coded = [p for p in parsed if p and p.company_code]
    if foreign and len(foreign) == len(coded) and len({p.company_code for p in foreign}) == 1:
        r.warnings.insert(0, f"Visos ataskaitos yra įmonės {foreign[0].company_code}, o įmonės rekvizituose nurodytas kodas {want}. "
                          "Jei įmonės kodas rekvizituose neteisingas - pataisykite jį nustatymuose, kitaip įkelkite savo įmonės ataskaitas")
    elif foreign:                                   # anksčiau įkelti kitos įmonės failai - neskaičiuojami
        r.warnings.insert(0, "Neįtraukta kitos įmonės ataskaitų (įmonės kodas "
                          + ", ".join(sorted({p.company_code for p in foreign})) + "): "
                          + ", ".join(p.file_name for p in foreign[:10]) + " - pašalinkite jas")
    _sick_warning(r, m)
    return r


SICK_WARN = "GPM313 išmokėta daugiau nei Sodros pajamose"
TOL_SICK = Decimal("0.02")
EMPLOYER_SICK_REASONS = {"1", "2", "3", "7"}          # liga / trauma - pirmas 2 dienas moka darbdavys (sick_import)


def _employer_sick_days(r):
    """S15 -> [(kodas, diena)] - darbo dienos, už kurias moka darbdavys (2 pirmos ligos dienos, ne tęsinys)."""
    out, last = [], {}
    for c in sorted(r.s15, key=lambda c: (c["person"].code, c["start"])):
        code = c["person"].code
        prev = last.get(code)
        cont = bool(prev and prev[0] == c.get("kind") and c["start"] <= prev[1] + timedelta(days=1))
        last[code] = (c.get("kind"), max(c["end"], prev[1]) if prev else c["end"])
        if cont or c.get("kind") != "NEDP" or str(c.get("reason") or "") not in EMPLOYER_SICK_REASONS:
            continue
        for k in range(2):
            d = c["start"] + timedelta(days=k)
            if d <= c["end"] and _workdays(d, d):
                out.append((code, d))
    return out


_OWNER_FORMS = (                                   # įmonės teisinė forma -> kas joje dirba be darbo sutarties
    ("IĮ savininkas", re.compile(r"^\W*(IĮ|I\.\s*Į\.)(\W|$)|\W(IĮ|I\.\s*Į\.)\W*$|individuali įmonė", re.I)),
    ("MB narys", re.compile(r"^\W*MB(\W|$)|\WMB\W*$|mažoji bendrija", re.I)),
    ("ŪB narys", re.compile(r"^\W*(TŪB|KŪB|ŪB)(\W|$)|\W(TŪB|KŪB|ŪB)\W*$|ūkinė bendrija", re.I)),
)


def _owner_role(r, m):
    """'IĮ savininkas' / 'MB narys' / 'ŪB narys' arba None - pagal įmonės pavadinimą."""
    names = [getattr(r, "insurer_name", "") or "", getattr(m.company, "name", "") or ""]
    for role, rx in _OWNER_FORMS:
        if any(rx.search(n) for n in names):
            return role
    return None


def _same_person(name, applicant):
    norm = lambda x: sorted(re.sub(r"[^\w ]", " ", (x or "").upper()).split())
    return bool(applicant) and norm(name) == norm(applicant)


DU_312_CODES = ("01", "03")                           # GPM312 kodai, patenkantys į GPM313 5 laukelį (DU, darbdavio ligos)


def _gpm312_check(r, m):
    """
    GPM312 už einamuosius metus iš ankstesnės programos (suformuota iki perėjimo, nepateikta) - tikslios pajamos ir GPM
    pagal darbuotojus. Sutikrinama su GPM313: GPM312 DU eilučių (01, 03) suma turi sutapti su GPM313 5 ir 6+7 laukelių
    suma nuo sausio iki kurio nors mėnesio - taip nustatome, už kurį laikotarpį ji suformuota.
    -> None (neįkelta) | {status: ok | mismatch | unverified, until, amount, gpm, g313_amount, g313_gpm, months, people, other}
    """
    s = m.du_start
    rows = r.gpm312.get(s.year) if s.month > 1 else None
    if not rows:
        return None
    du = [x for x in rows if str(x.get("klass") or "A").upper() == "A" and x["income_code"] in DU_312_CODES]
    amount, gpm = sum((x["amount"] for x in du), ZERO), sum((x["gpm"] for x in du), ZERO)
    cum, ca, cg = [], ZERO, ZERO
    for k in sorted(k for k in r.gpm313 if k[0] == s.year and k <= (s.year, s.month)):
        g = r.gpm313[k]
        ca, cg = ca + g["G5"], cg + g["G6"] + g["G7"]
        cum.append((k, ca, cg))

    def close(a, b):
        return abs(a - b) <= max(Decimal("1"), abs(b) * Decimal("0.0005"))

    hit = next((c for c in cum if close(c[1], amount) and close(c[2], gpm)), None)
    late_included = False
    paid = _paid_month_fn(r)
    if not hit and cum and (s.year, s.month) not in r.gpm313:
        # sena programa perėjimo mėnesį jau išmokėjo praėjusio mėnesio DU (GPM313 už šį mėnesį dar nėra):
        # GPM312 = GPM313 iki praėjusio mėnesio + tos išmokos (Sodros pajamos), GPM - ne daugiau 32 % jų
        late_amt = sum((v for code, e in r.employees.items() for (y, mo), v in e.income.items()
                        if paid(e, y, mo) == (s.year, s.month)), ZERO)
        k, ca, cg = cum[-1]
        if late_amt > 0 and k == _month_add(s.year, s.month, -1) and close(ca + late_amt, amount) \
                and cg - Decimal("1") <= gpm <= cg + late_amt * Decimal("0.32"):
            hit, late_included = ((s.year, s.month), ca + late_amt, gpm), True
    if not cum:
        status, best = "unverified", (_month_add(s.year, s.month, -1), None, None)
    elif hit:
        status, best = "ok", hit
    else:
        status, best = "mismatch", min(cum, key=lambda c: abs(c[1] - amount))
    until = tuple(best[0])
    # pagal darbuotojus: GPM312 DU (01) ir Sodros pajamos, išmokėtos iki tos pačios datos - skirtumai informacijai
    sodra = defaultdict(lambda: ZERO)
    for code, e in r.employees.items():
        for (y, mo), v in e.income.items():
            k = paid(e, y, mo)
            if k[0] == s.year and k <= until:
                sodra[code] += v
    per, names = defaultdict(lambda: [ZERO, ZERO]), {}
    for x in du:
        per[x["code"]][0 if x["income_code"] == "01" else 1] += x["amount"]
        names[x["code"]] = x.get("name") or ""
    people = []
    for code in set(per) | {c for c, v in sodra.items() if v}:
        e = r.employees.get(code)
        d = per[code][0] - sodra[code] if code in per else -sodra[code]
        if abs(d) > 1:
            people.append({"code": code, "name": (f"{e.first_name} {e.last_name}" if e else names.get(code, code)),
                           "gpm312": str(per[code][0]) if code in per else None, "sodra": str(sodra[code]), "diff": str(d),
                           "sick": str(per[code][1])})
    people.sort(key=lambda x: -abs(Decimal(x["diff"])))
    return {"status": status, "until": f"{until[0]}-{until[1]:02d}", "amount": str(amount), "gpm": str(gpm),
            "late_included": late_included,
            "persons": len({x["code"] for x in du}), "sick": str(sum((x["amount"] for x in du if x["income_code"] == "03"), ZERO)),
            "g313_amount": str(best[1]) if best[1] is not None else None, "g313_gpm": str(best[2]) if best[2] is not None else None,
            "months": [{"ym": f"{k[0]}-{k[1]:02d}", "amount": str(a), "gpm": str(g)} for k, a, g in cum],
            "people": people[:15],
            "other": [{"name": x.get("name") or x["code"], "income_code": x["income_code"], "amount": str(x["amount"])}
                      for x in rows if x not in du][:20]}


def _gpm312_cover(r, m):
    """-> (patikra, iki kurio išmokėjimo mėnesio (y, mėn.) imama GPM312 | None - nenaudojama)."""
    if m is None or not getattr(m, "du_start", None):
        return None, None
    try:
        check = _gpm312_check(r, m)
    except Exception:                                   # noqa: BLE001
        logger.exception("GPM312 patikra")
        return None, None
    if not check:
        return None, None
    choice = (((m.summary or {}).get("choices") or {}).get("gpm312_use"))
    # klausiama tik kai nesutampa; sutampa - naudojama visada (ir jei anksčiau, kol nesutapo, buvo pasirinkta „ne“)
    use = choice is True if check["status"] == "mismatch" else True if check["status"] == "ok" else choice is not False
    return check, ((int(check["until"][:4]), int(check["until"][5:7])) if use else None)


def set_gpm312_use(m, use):
    """GPM312 iš ankstesnės programos: naudoti (True) ar skaičiuoti iš GPM313 (False)."""
    _editable(m)
    s = dict(m.summary or {})
    s["choices"] = dict(s.get("choices") or {}, gpm312_use=bool(use))
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    return analyze_async(m)


def _sick_pay_items(r, m):
    """
    GPM313 > Sodra (darbdavio apmokėtos ligos dienos - Sodroje jų nėra): kam priklauso skirtumas (GPM312 pajamoms).
    S15: vienas sirgęs tą mėnesį -> jam visa suma; keli - pagal dienas x dienos uždarbį, jei tarifas tikėtinas
    (62,06–100 % VDU) - vartotojas patvirtina; kitaip / be S15 - nurodo pats.
    -> [{ym, paid, diff, auto: {kodas: suma} | None, how: single | split | None, cand: [{code, days}]}]
    """
    if not r.sick_suspect:
        return []
    days = _employer_sick_days(r)
    incs = sorted(md["inc"] for md in r.month_diffs if md.get("inc") and md["inc"] > 0)
    typical = incs[len(incs) // 2] if incs else ZERO
    out = []
    for md in r.month_diffs:
        src = md.get("src")
        if not md.get("sick") or not src or md.get("sick_diff", md["diff"]) <= TOL_SICK:
            continue
        a = date(src[0], src[1], 1)
        b = date(*_month_add(src[0], src[1], 1), 1) - timedelta(days=1)
        per = defaultdict(int)
        for code, d in days:
            if a <= d <= b and code in r.employees:
                per[code] += 1
        diff, auto, how = md.get("sick_diff", md["diff"]), None, None
        dips = {} if per else _income_dips(r, src, diff)
        if dips:                                        # S15 be pažymų: kieno tą mėnesį pajamos mažesnės nei įprastai
            if len(dips) == 1:
                auto, how = {next(iter(dips)): diff}, "dip"
        elif per:
            wd = _workdays(a, b) or 21
            w = {}
            for code, n in per.items():                 # tikėtina darbdavio išmoka: dienos x dienos uždarbis
                e = r.employees[code]
                inc = e.income.get(tuple(_month_add(src[0], src[1], -1))) or e.income.get(src) or ZERO
                w[code] = Decimal(n) * inc / wd
            tot = sum(w.values(), ZERO)
            # tarifas 62,06–100 % VDU (su atsarga); kitaip skirtumas - ne (vien) ligos išmoka -> nurodo vartotojas
            if tot > 0 and Decimal("0.55") <= diff / tot <= Decimal("1.1"):
                auto, left = {}, diff
                for i, (code, x) in enumerate(sorted(w.items())):
                    v = left if i == len(w) - 1 else _q(diff * x / tot)
                    auto[code], left = v, left - v
                how = "single" if len(per) == 1 else "split"
        # ligos dienos: Sodroje tą mėnesį yra pajamų ir skirtumas ne didesnis nei ~2 dienos visiems (20 % mėn. DU)
        likely = "sick" if md.get("inc") and md["inc"] > 0 and diff <= typical * Decimal("0.2") else "other"
        out.append({"ym": f"{src[0]}-{src[1]:02d}", "paid": f"{md['ym'][0]}-{md['ym'][1]:02d}", "diff": str(diff), "likely": likely,
                    "auto": {c: str(v) for c, v in auto.items()} if auto else None, "how": how,
                    "cand": [{"code": c, "days": n} for c, n in sorted(per.items())]
                    + [{"code": c, "days": None, "dip": str(v)} for c, v in sorted(dips.items())]})
    if getattr(m, "du_start", None):                    # ankstesnių metų GPM312 jau pateikta ankstesnėje programoje
        out = [x for x in out if int(x["paid"][:4]) >= m.du_start.year]
    cov = _gpm312_cover(r, m)[1]                        # GPM312 iš ankstesnės programos - šie mėnesiai jau paskirstyti
    if cov:
        out = [x for x in out if (int(x["paid"][:4]), int(x["paid"][5:7])) > cov]
    return out


def _income_dips(r, src, diff):
    """
    Ligos pažymų nėra (S15 per trumpas): kam tą mėnesį Sodros pajamos mažesnės nei įprastai (bent pusė skirtumo),
    o mėnuo - ne darbo pradžios / pabaigos. -> {kodas: kiek mažiau}
    """
    out = {}
    for code, e in r.employees.items():
        inc = e.income.get(tuple(src))
        if not inc or inc <= 0:
            continue
        if (e.start and (e.start.year, e.start.month) == tuple(src)) or (e.end and (e.end.year, e.end.month) == tuple(src)):
            continue
        other = sorted(v for k, v in e.income.items() if k != tuple(src) and v > 0
                       and k >= tuple(_month_add(src[0], src[1], -6)) and k <= tuple(_month_add(src[0], src[1], 6)))
        if len(other) < 2:
            continue
        typical = other[len(other) // 2]
        if typical - inc >= diff * Decimal("0.5"):
            out[code] = _q(typical - inc)
    return out


# kas tai per išmoka (vartotojas pasirenka): priskiriama darbuotojams (GPM312) tik tai, ko Sodros pajamose nėra
EXTRA_KINDS = {
    "sick": "Darbdavio apmokėtos ligos dienos",
    "prev_year": "Praėjusių metų DU (skola), išmokėta šiais metais",
    "other": "Kita išmoka (premija, kompensacija ir pan.), Sodroje nematoma",
    "late": "Šių metų DU, išmokėtas vėliau",           # jau įskaičiuota - nepriskiriama
    "advance": "Avansas už kitą mėnesį",               # kito mėnesio DU dalis - nepriskiriama
}
EXTRA_ASSIGN = {"sick", "prev_year", "other"}


def _extra_choice(v):
    """Senas formatas {kodas: suma} -> {kind, split}; naujas {rows: [...]} -> pirmos eilutės rūšis ir priskyrimas."""
    if isinstance(v, dict) and "rows" in v:
        rows = _extra_rows(v)
        split = defaultdict(lambda: ZERO)
        for k, c, a in rows:
            if k in EXTRA_ASSIGN and c:
                split[c] += a
        return (rows[0][0] if rows else ""), {c: str(a) for c, a in split.items()}
    if isinstance(v, dict) and ("split" in v or "kind" in v):
        return v.get("kind") or "", v.get("split") or {}
    return "sick", v or {}


def _extra_rows(v):
    """Vartotojo nurodymas -> [(rūšis, kodas, suma)]: vienas mėnuo gali būti kelios išmokos ir keli darbuotojai."""
    if isinstance(v, dict) and "rows" in v:
        return [(x.get("kind") or "", x.get("code") or "", Decimal(str(x.get("amount") or 0))) for x in v["rows"]]
    kind, split = _extra_choice(v)
    if kind in EXTRA_ASSIGN:
        return [(kind, c, Decimal(str(a))) for c, a in split.items()]
    return [(kind, "", ZERO)]


def sick_pay_rows(m, items=None):
    """Galutinis priskyrimas {ym: [(kodas, rūšis, Decimal)]}: vartotojo nurodytas, kitaip - automatinis (S15 / pajamos)."""
    items = items if items is not None else ((m.summary or {}).get("sick_pay") or [])
    manual = (((m.summary or {}).get("choices") or {}).get("sick_pay") or {})
    out = {}
    for it in items:
        if it["ym"] in manual:
            rows = [(c, k, a) for k, c, a in _extra_rows(manual[it["ym"]]) if k in EXTRA_ASSIGN and c and a > 0]
        else:
            rows = [(c, "sick", Decimal(str(v))) for c, v in (it.get("auto") or {}).items() if Decimal(str(v)) > 0]
        if rows:
            out[it["ym"]] = rows
    return out


def sick_pay_split(m, items=None):
    """{ym: {kodas: Decimal}} - visos priskirtos sumos (bet kokios rūšies)."""
    out = {}
    for ym, rows in sick_pay_rows(m, items).items():
        d = defaultdict(lambda: ZERO)
        for c, _, a in rows:
            d[c] += a
        out[ym] = dict(d)
    return out


def set_sick_pay(m, ym, split, kind="sick", user=None, rows=None):
    """
    Vartotojas nurodė, kas tai per išmoka (GPM313 > Sodra) ir kam ji priklauso.
    rows: [{kind, code, amount}] - kelios išmokos / keli darbuotojai; senas būdas - kind + split {kodas: suma}.
    """
    items = {it["ym"]: it for it in (m.summary or {}).get("sick_pay") or []}
    if ym not in items:
        raise ValueError("Neteisingas mėnuo")
    if rows is not None:
        codes = {p.person_code for p in m.people.all()}
        clean, total = [], ZERO
        for x in rows:
            k = x.get("kind") or ""
            if k not in EXTRA_KINDS:
                raise ValueError("Neteisinga išmokos rūšis")
            d = _dec_in(x.get("amount"))
            if d is None or d <= 0:
                continue
            c = x.get("code") or ""
            if k in EXTRA_ASSIGN and c not in codes:
                raise ValueError("Nurodykite darbuotoją")
            clean.append({"kind": k, "code": c if k in EXTRA_ASSIGN else "", "amount": str(_q(d))})
            total += _q(d)
        if total > Decimal(items[ym]["diff"]) + Decimal("0.01"):
            raise ValueError(f"Suma viršija skirtumą ({items[ym]['diff']} €)")
        return _save_sick_choice(m, ym, items, {"rows": clean}, user)
    kind = kind or ""
    if kind and kind not in EXTRA_KINDS:
        raise ValueError("Neteisinga išmokos rūšis")
    if kind not in EXTRA_ASSIGN:
        split = {}
    codes = {p.person_code for p in m.people.all()}
    clean, total = {}, ZERO
    for code, v in (split or {}).items():
        d = _dec_in(v)
        if d is None or d == 0:
            continue
        if code not in codes or d < 0:
            raise ValueError("Neteisinga suma arba darbuotojas")
        clean[code], total = str(_q(d)), total + _q(d)
    if total > Decimal(items[ym]["diff"]) + Decimal("0.01"):
        raise ValueError(f"Suma viršija skirtumą ({items[ym]['diff']} €)")
    return _save_sick_choice(m, ym, items, {"kind": kind, "split": clean}, user)


def _save_sick_choice(m, ym, items, value, user):
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    if m.status == "confirmed":
        bl = recompute_blockers(m)
        if bl:
            raise ValueError("Pakeisti nebegalima (" + "; ".join(bl) + ")")
    ch["sick_pay"] = dict(ch.get("sick_pay") or {}, **{ym: value})
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    if m.status == "confirmed":                         # patvirtintame - perskaičiuojama (GPM312 pajamos)
        res = recompute_confirmed(m, apply=True, user=user)
        if res["status"] != "ok":
            raise ValueError(f"Nepavyko perskaičiuoti: {res.get('reason')}")
        _regen_declaration(m.company, "GPM312", int(items[ym]["paid"][:4]), None)


def _sick_warning(r, m):
    """
    Darbdavio apmokėtos ligos dienos (GPM313 > Sodra) svarbios tik VDU: įspėjame, kai toks mėnuo patenka į VDU
    laikotarpį (3 mėn. iki DU pradžios) ir ligos dienų nežinome (nėra S15). Ankstesni mėnesiai VDU neturi įtakos.
    """
    i = next((k for k, w in enumerate(r.warnings) if w.startswith(SICK_WARN)), None)
    if i is None:
        return
    a, b = _vdu_window(m)
    in_vdu = [(y, mo) for y, mo in r.sick_suspect if a <= date(y, mo, 1) <= b]
    if not in_vdu or r.s15:
        del r.warnings[i]
        return
    diffs = dict(re.findall(r"(\d{4}-\d{2}) \(\+([\d.]+) €\)", r.warnings[i]))      # iš reconstruct teksto
    months = ", ".join(f"{y}-{mo:02d}" + (f" (+{diffs[f'{y}-{mo:02d}']} €)" if f"{y}-{mo:02d}" in diffs else "")
                       for y, mo in in_vdu)
    r.warnings[i] = (f"{SICK_WARN} už {months} – tikėtina darbdavio apmokėtos ligos dienos. Mėnuo patenka į VDU "
                     f"laikotarpį: " + ("įkelta S15 neturi ligos pažymų – suformuokite S15 nuo "
                                         if r.s15_loaded else "įkelkite S15 nuo ")
                     + f"{a:%Y-%m-%d}, kad ligos dienos nebūtų įskaičiuotos į VDU")


def _gap_drafts(m, gap):
    from docscanner_app.models import PayrollRun
    g = set(gap)
    return [r for r in PayrollRun.objects.filter(company=m.company, status="draft").order_by("year", "month")
            if (r.year, r.month) in g]


def _required_months(m, company_start=None, mode=None):
    """
    Kurių mėnesių duomenų reikia (iki paskutinio pilno mėnesio):
      pilnas DU - nuo praeitų metų spalio (VDU ir metinės sumos), GPM313 - nuo sausio;
      tik SDUP - paskutiniai 3 pilni mėnesiai (algų riboms ir mėnesio SDUP).
    Įmonė (pirmas darbuotojas) pradėjo vėliau - tik nuo jos pradžios.
    """
    if (mode or m.mode) == "sdup":
        today = timezone.localdate()
        end = (today.year, today.month)                     # neįskaitant einamojo mėnesio
        y, mo = _month_add(today.year, today.month, -3)
    else:
        end = (m.du_start.year, m.du_start.month)
        y, mo = (m.du_start.year - 1, 10)
    if company_start and (company_start.year, company_start.month) > (y, mo):
        y, mo = company_start.year, company_start.month
    sam, g313 = [], []
    cy, cm = y, mo
    while (cy, cm) < end:
        sam.append((cy, cm))
        cy, cm = _month_add(cy, cm, 1)
    gy, gm = max((end[0], 1), (y, mo))
    while (gy, gm) < end:
        g313.append((gy, gm))
        gy, gm = _month_add(gy, gm, 1)
    return sam, g313


# ============================================================
# NPD pagal darbuotojus (GPM313) ir Sodros minimalių įmokų išimtis (S50)
# ============================================================

def _paid_month_fn(r):
    """(darbuotojo istorija, y, m) -> išmokėjimo mėnuo (kaip confirm)."""
    lag = r.lag if r.lag is not None else 1

    def paid(hist_e, y, mo):
        if (y, mo) in r.paid_same_month:
            return y, mo
        if lag and not (hist_e and r.final_same_by.get(hist_e.code, r.final_same_month) and hist_e.end
                        and (hist_e.end.year, hist_e.end.month) == (y, mo)):
            return _month_add(y, mo, lag)
        return y, mo
    return paid


def _params(on):
    """DU parametrai mėnesiui arba None (seniems metams parametrų gali nebūti)."""
    try:
        from ..parameters import get_params
        return get_params(on)
    except Exception:                                   # noqa: BLE001
        return None


def _mva(on):
    try:
        from ..parameters import get_params
        return get_params(on).mva
    except Exception:                                   # noqa: BLE001
        return Decimal("7.05")


def _gpm_std(inc, P):
    from ..taxes import calc_npd
    npd = min(calc_npd(inc, P), inc)
    return _q((inc - npd) * Decimal("0.20"))


NPD_MAX_PEOPLE = 40                                   # iš jų su NPD > 0 - ne daugiau 14 (2^14 derinių)


def _npd_detect(r):
    """
    Kuriems darbuotojams NPD netaikytas: kiekvienam išmokėjimo mėnesiui ieškome vienintelio derinio, kai
    sum(GPM su NPD / be NPD) = GPM313 G6+G7 (±0,02 €). Nepavyksta ar keli deriniai - mėnuo nenustatytas.
    -> ({kodas: {ym: True(netaikytas)/False}}, {(py, pm): {kodas: gpm}})
    """
    paid = _paid_month_fn(r)
    by_paid = defaultdict(dict)                       # (py, pm) -> {kodas: (pajamos, pajamų mėnesių skaičius)}
    for code, e in r.employees.items():
        for (y, mo), inc in e.income.items():
            if inc <= 0:
                continue
            k = paid(e, y, mo)
            prev = by_paid[k].get(code)
            by_paid[k][code] = (inc + (prev[0] if prev else ZERO), (prev[1] if prev else 0) + 1, (y, mo))
    sick = set(r.sick_suspect or [])
    status, exact = defaultdict(dict), {}
    for k, g in r.gpm313.items():
        people = by_paid.get(k) or {}
        if not people or len(people) > NPD_MAX_PEOPLE or any(n > 1 for _, n, _ in people.values()):
            continue
        if any(src in sick for _, _, src in people.values()):
            continue                                  # darbdavio ligos išmoka GPM313, bet ne S50
        target = g["G6"] + g["G7"]
        codes = list(people)
        std, none = [], []
        Ps = {c: _params(date(*people[c][2], 1)) for c in codes}
        if any(P is None for P in Ps.values()):
            continue
        for c in codes:
            inc, _, (y, mo) = people[c]
            P = Ps[c]
            std.append(_gpm_std(inc, P))
            none.append(_q(inc * Decimal("0.20")))
        base = sum(std, ZERO)
        diffs = [n - st for n, st in zip(none, std)]
        # NPD = 0 (didelės pajamos) - GPM vienodas su NPD ir be jo: tokie nekeičia sumos, todėl ir nedaro derinių dviprasmiškų
        var = [i for i in range(len(codes)) if diffs[i] > Decimal("0.005")]
        if len(var) > 14:
            continue
        hits = []
        for mask in range(1 << len(var)):
            tot = base + sum((diffs[var[j]] for j in range(len(var)) if mask >> j & 1), ZERO)
            if abs(tot - target) <= Decimal("0.02"):
                hits.append(mask)
                if len(hits) > 1:
                    break
        if len(hits) != 1:
            continue
        on = {var[j] for j in range(len(var)) if hits[0] >> j & 1}
        ym = f"{k[0]}-{k[1]:02d}"
        exact[k] = {}
        for i, c in enumerate(codes):
            off = i in on
            if i in var:                              # NPD = 0 - taikytas ar ne, nežinoma (GPM tas pats)
                status[c][ym] = off
            exact[k][c] = none[i] if off else std[i]
    return dict(status), exact


def _npd_verdict(months):
    """{ym: netaikytas} -> (npd_mode | None, pastaba)"""
    if not months:
        return None, ""
    seq = [months[k] for k in sorted(months)]
    mode = "none" if seq[-1] else "standard"
    if len(set(seq)) > 1:
        on = [k for k in sorted(months) if not months[k]]
        off = [k for k in sorted(months) if months[k]]
        return mode, (f"NPD taikytas ne visus mėnesius (taikytas: {', '.join(on[-3:])}; netaikytas: {', '.join(off[-3:])}) – "
                      f"paimtas paskutinio mėnesio")
    return mode, ""


def _grindys_detect(e, s):
    """
    Sodros minimalių įmokų (nuo MMA) išimtis: visą mėnesį dirbo, pajamos < MMA, o S50 nėra papildomų pajamų iki MMA
    (PapilUzm = 0) - išimtis taikyta. -> "exempt" | "applies" | None (nežinoma)
    """
    extra = getattr(e, "extra", None)
    if extra is None:
        return None                                   # senas analizatorius - PapilUzm neskaitomas
    low = []
    for (y, mo), inc in sorted(e.income.items()):
        if (y, mo) >= (s.year, s.month) or inc <= 0 or (y, mo) not in e.contrib:
            continue
        first = date(y, mo, 1)
        last = date(*_month_add(y, mo, 1), 1) - timedelta(days=1)
        if (e.start and e.start > first) or (e.end and e.end < last):
            continue                                  # ne visas mėnuo - MMA proporcinga, nelyginam
        P = _params(first)
        if P is not None and inc < P.mma:
            low.append(extra.get((y, mo), ZERO))
    low = low[-6:]
    if not low:
        return None
    if any(x > 0 for x in low):
        return "applies"
    return "exempt" if len(low) >= 2 else None


def _grindys_reason_guess(code, on):
    """Iš asmens kodo: jaunesnis nei 24 m. / pensinio amžiaus; kitaip - dirba pas kitą darbdavį."""
    try:
        c = str(code)
        century = {"1": 1800, "2": 1800, "3": 1900, "4": 1900, "5": 2000, "6": 2000}[c[0]]
        born = date(century + int(c[1:3]), int(c[3:5]), int(c[5:7]))
    except (KeyError, ValueError, IndexError):
        return "other_employer"
    age = on.year - born.year - ((on.month, on.day) < (born.month, born.day))
    if age < 24:
        return "under_24"
    if age >= 65:
        return "pension"
    return "other_employer"


def _net_estimate(income, pension, npd_none):
    rate = EMPLOYEE_RATE + (PENSION_RATE if pension else ZERO)
    gpm = _q(income * Decimal("0.20")) if npd_none else None
    sodra = _q(income * rate / 100)
    return (_q(income - sodra - gpm) if gpm is not None else None), gpm


def _safe(fn, default):
    try:
        return fn()
    except Exception:                                   # noqa: BLE001 - pasiūlymas, analizė neturi lūžti
        logger.warning("Perėjimo analizės pasiūlymas nepavyko", exc_info=True)
        return default


ANALYZE_VERSION = 26                                   # pakeitus analizę - neužbaigti perėjimai perskaičiuojami (views)


def _net_full(inc, pension, npd_none, on):
    """Mėnesio DU į rankas (apytiksliai): - darbuotojo Sodra - GPM (NPD pagal DU parametrus, jei taikomas)."""
    rate = EMPLOYEE_RATE + (PENSION_RATE if pension else ZERO)
    P = None if npd_none else _params(on)
    gpm = _gpm_std(inc, P) if P is not None else _q(inc * Decimal("0.20"))
    return _q(inc - _q(inc * rate / 100) - gpm)


def _spread(total, weights, whole=False):
    """total paskirstoma pagal svorius, suma sutampa iki cento (didžiausių liekanų metodas); whole - sveikais eurais."""
    unit = Decimal("1") if whole else Decimal("0.01")
    tw = sum(weights.values(), ZERO)
    if total <= 0 or tw <= 0:
        return {k: ZERO for k in weights}
    raw = {k: total * w / tw for k, w in weights.items()}
    out = {k: (v // unit) * unit for k, v in raw.items()}
    left = total - sum(out.values(), ZERO)
    for k in sorted(raw, key=lambda k: (raw[k] - out[k], weights[k]), reverse=True):
        if left < unit:
            break
        out[k] += unit
        left -= unit
    if left > 0:                                      # centai (kai skirstoma eurais) - didžiausiam
        out[max(weights, key=lambda k: weights[k])] += left
    return out


def _subset_match(amounts, target, prefer=None, tol=Decimal("0.02"), limit=16):
    """Darbuotojų rinkinys, kurių sumos sudaro target (±tol). Keli tinka - pirmenybė tiems, kam jau skolinga
    (prefer), tada mažesniam rinkiniui. Per daug darbuotojų / nėra - None."""
    items = [(c, v) for c, v in amounts.items() if v > 0]
    if not items or len(items) > limit:
        return None
    best, best_key = None, None
    for mask in range(1, 1 << len(items)):
        tot = sum((items[i][1] for i in range(len(items)) if mask >> i & 1), ZERO)
        if abs(tot - target) > tol:
            continue
        sub = [items[i][0] for i in range(len(items)) if mask >> i & 1]
        bases = [str(c).split("|x")[0] for c in sub]
        if len(bases) != len(set(bases)):               # visa alga ir jos priedas kartu - negalima
            continue
        owed_people = {str(c).split("|")[0] for c in sub if (prefer or {}).get(c, ZERO) > 0}
        key = (-len(owed_people), sum(1 for c in sub if str(c).endswith("|x")), len(sub))   # priedai - tik jei reikia
        if best_key is None or key < best_key:
            best, best_key = sub, key
    return best


UNASSIGNED = "_unassigned"                      # skola, nepriskirta darbuotojui


def _owed_by_person(diffs, lag=1, skipped=None):
    """Mėnesių skirtumai -> kam neišmokėta (bruto) ir išmokėta iš anksto (avansų fondas).
    Trūksta (-): pirmiausia sunaudojama, kas išmokėta iš anksto; likusiam ieškome darbuotojų, kurių tą mėnesį priklausantis DU sudaro trūkumą; nerandame - pagal priklausantį DU.
    Daugiau (+): pirmiausia grąžinamos skolos (tikslus atitikmuo arba proporcingai), likutis - išmokėta iš anksto.
    Iš anksto išmokėta sunaudojama nuo naujausio (atostoginiai -> kitas mėnuo). Nesunaudotas ligos mėnesio
    perteklius - darbdavio apmokėtos ligos dienos (ne Sodroje), ne avansas - neskaičiuojamas."""
    owed = defaultdict(lambda: ZERO)
    lots = []                                         # [[mėnuo, suma, liga]] - išmokėta iš anksto
    months = defaultdict(list)                        # {kodas: [[DU mėnuo, neišmokėta bruto], ...]} - seniausi pirmi
    for d in sorted(diffs, key=lambda d: d["ym"]):
        diff = d["diff"]
        src = _month_add(*d["ym"], -1) if lag else tuple(d["ym"])
        if abs(diff) <= Decimal("0.02"):
            continue
        per = {c: Decimal(str(v)) for c, v in (d.get("per") or {}).items()}
        if diff < 0:
            items = {k: Decimal(str(v)) for k, v in (d.get("per_items") or {}).items()}
            if items and any(x[2] for x in lots) and sum((x[1] for x in lots), ZERO) + Decimal("0.02") < -diff:
                # permoka trūkumo nepadengia, o visas trūkumas tiksliai sutampa su darbuotojo DU - tai neišmokėta jam
                # (ligos dienų permoka nesunaudojama, kitaip tikslaus atitikmens nebelieka ir skola išskirstoma visiems)
                sub = _subset_match(items, -diff, prefer={k: owed.get(k.split("|")[0], ZERO) for k in items})
                if sub:
                    for k in sub:
                        c, ym_s = k.split("|")[:2]
                        owed[c] += items[k]
                        months[c].append([tuple(int(x) for x in ym_s.split("-")), items[k]])
                    continue
            for lot in reversed(lots):                # anksčiau išmokėta iš anksto (atostoginiai, avansai) - sunaudojama
                take = min(lot[1], -diff)
                lot[1], diff = lot[1] - take, diff + take
            lots = [x for x in lots if x[1] > 0]
            if diff >= -Decimal("0.02"):
                continue
            # tikslus atitikmuo - pagal darbuotoją ir DU mėnesį (praeito mėn. DU ir galutinis atsiskaitymas - atskirai)
            items = {k: Decimal(str(v)) for k, v in (d.get("per_items") or {}).items()}
            sub = _subset_match(items, -diff, prefer={k: owed.get(k.split("|")[0], ZERO) for k in items}) if items else None
            if sub:
                for k in sub:
                    c, ym_s = k.split("|")[:2]
                    owed[c] += items[k]
                    months[c].append([tuple(int(x) for x in ym_s.split("-")), items[k]])
                continue
            sub = _subset_match(per, -diff, prefer=owed)
            if not sub and d.get("inc") and -diff < Decimal(str(d["inc"])) * Decimal("0.05"):
                # nedidelis trūkumas, nesutampantis su jokiu darbuotoju - ne skola (išskaitos, apvalinimai, ne Sodros
                # pajamos): neskirstomas visiems po kelis eurus, tik parodomas
                if skipped is not None:
                    skipped.append((d["ym"], -diff))
                continue
            # nesutampa su jokiu darbuotoju - nepriskiriame (vartotojas pats nurodo, kam neišmokėta)
            add = {c: per[c] for c in sub} if sub else {UNASSIGNED: -diff}
            for c, v in add.items():
                if v > 0:
                    owed[c] += v
                    months[c].append([src, v])
            continue
        debt = {c: v for c, v in owed.items() if v > 0}
        if debt:
            sub = _subset_match(debt, diff)
            back = {c: debt[c] for c in sub} if sub else _spread(min(diff, sum(debt.values(), ZERO)), debt)
            for c, v in back.items():
                owed[c] -= v
                for item in months[c]:                # grąžinta - seniausi mėnesiai pirmi
                    x = min(v, item[1])
                    item[1], v = item[1] - x, v - x
                months[c] = [i for i in months[c] if i[1] > 0]
            diff -= sum(back.values(), ZERO)
        if diff > 0:
            lots.append([d["ym"], diff, bool(d.get("sick"))])
    pool = sum((x[1] for x in lots if not x[2]), ZERO)
    owed = {c: v for c, v in owed.items() if v > 0}
    return owed, pool, {c: months[c] for c in owed}


def _unpaid_calc(r, m, s, npd_status):
    """
    Neišmokėta perėjimo dienai = paskutinio mėnesio DU (jei mokamas kitą mėnesį) - jau išmokėta daugiau nei pagal
    Sodrą (avansai) + neišmokėta anksčiau. Skirtumas = GPM313 G5 - pagal Sodrą per visus įkeltus mėnesius
    (be darbdavio ligos mėnesių). Avansai skirstomi sveikais eurais pagal atlyginimą į rankas.
    -> {"people": {kodas: {income, net, advance, unpaid}}, "paid_ahead", "guessed", "total", "months"}
    """
    out = {"people": {}, "paid_ahead": "0", "guessed": bool(getattr(r, "lag_guessed", False)), "total": "0",
           "months": [], "lag_ambiguous": bool(getattr(r, "lag_ambiguous", False)),
           "lag_reason": getattr(r, "lag_reason", "equal"),
           "lag_choice": ((m.summary or {}).get("choices") or {}).get("lag") if m is not None else None}
    if r.lag is None:
        return out
    last_y, last_m = _month_add(s.year, s.month, -1)
    first_last = date(last_y, last_m, 1)
    all_diffs = getattr(r, "month_diffs", None) or []
    diffs = [d for d in all_diffs if d["ym"] < (s.year, s.month)]   # išmokėta iki perėjimo
    # įkeltas ir DU pradžios mėnesio GPM313 (sena programa dar išmokėjo paskutinio mėnesio DU) - jau išmokėta
    d_start = next((d for d in all_diffs if d["ym"] == (s.year, s.month) and d["known"] and r.lag == 1), None)
    out["months"] = [{"ym": f"{d['ym'][0]}-{d['ym'][1]:02d}", "g5": str(d["g5"]), "inc": str(d["inc"]),
                      "src": "%d-%02d" % _month_add(d["ym"][0], d["ym"][1], -r.lag),   # už kurio mėn. DU išmokėta
                      "diff": str(d["diff"]), "sick": d["sick"] and d.get("sick_diff", d["diff"]) > TOL_SICK,
                      "sick_diff": str(d.get("sick_diff", d["diff"])), "late": str(d.get("late_paid") or ZERO)}
                     for d in diffs + ([d_start] if d_start else [])]
    # tik einamųjų metų priskaitymai: sausio išmokos už praėjusių metų gruodį (dalis išmokėta dar gruodį) - nevertinamos
    same = getattr(r, "paid_same_month", None) or set()
    cur = [d for d in diffs if d["known"] and (_month_add(d["ym"][0], d["ym"][1], -r.lag)[0] >= s.year
                                               or _month_add(d["ym"][0], d["ym"][1], -r.lag) in same)]
    # sausį iš anksto išmokėti šių metų pinigai (atostoginiai, avansas), kuriuos vasaris „grąžina“ - pora, ne skola
    if r.lag == 1 and cur and cur[0]["ym"] == (s.year, 2) and cur[0]["diff"] < 0:
        jan = next((d for d in diffs if d["known"] and d["ym"] == (s.year, 1) and d not in cur and d["diff"] > 0), None)
        if jan:
            cur.insert(0, dict(jan, diff=min(jan["diff"], -cur[0]["diff"]), sick=False))
    ahead = sum((d["diff"] for d in cur if not d["sick"]), ZERO)   # >0 - išmokėta iš anksto
    if abs(ahead) <= Decimal("0.02"):
        ahead = ZERO
    # skirtumų suma teisinga tik be spragų: GPM313 ir Sodros pajamos už kiekvieną mėnesį nuo sausio (ar įmonės pradžios)
    # iki paskutinio prieš perėjimą. Trūksta bent vieno - avansų nevertiname (neišmokėta = visa paskutinio mėn. alga)
    starts = [ym for e in r.employees.values() for ym, v in e.income.items() if v > 0]
    y0, m0 = max((s.year, 1), min(starts)) if starts else (s.year, 1)
    if r.lag == 1 and starts and min(starts) >= (s.year, 1):   # pirmas DU išmokamas mėnesiu vėliau
        y0, m0 = _month_add(y0, m0, 1)
    have = {d["ym"] for d in diffs if d["known"]}
    missing, y, mo = [], y0, m0
    while (y, mo) <= (last_y, last_m):
        if (y, mo) not in have:
            missing.append(f"{y}-{mo:02d}")
        y, mo = _month_add(y, mo, 1)
    # DU mokamas kitą mėnesį, o paskutinio mėnesio Sodros pajamų dar nėra (mėnesio ataskaita nepateikta) -
    # neišmokėtos sumos nežinome: vartotojas įveda ranka
    if r.lag == 1 and not d_start and (last_y, last_m) not in r.income_months:
        out["last_missing"] = f"{last_y}-{last_m:02d}"       # atskirai nuo GPM313 spragų (missing - išmokėjimo mėnesiai)
    # DU kitą mėnesį: sausio GPM313 (praėjusių metų gruodžio DU) einamųjų metų skaičiavime nedalyvauja -
    # jos trūkumas avansų / skolų vertinimo neblokuoja (GPM312 jos vis tiek reikia - rodo kontrolinis sąrašas)
    if r.lag == 1 and f"{s.year}-01" in missing and s.month > 1:
        missing.remove(f"{s.year}-01")
    out["missing"] = missing
    if missing:
        ahead = ZERO
    # paskutinį mėnesį išmokėta daugiau nei pagal Sodrą: liga ar avansas? - klausiame vartotojo (kai nesutampa su liga)
    adv_ans = (((m.summary or {}).get("choices") or {}).get("advance") or {}) if m is not None else {}
    dl = next((d for d in cur if d["ym"] == (last_y, last_m) and d["known"]), None)
    if (dl and dl["sick"] and not missing and dl["diff"] > max(Decimal("20"), Decimal(str(dl["inc"] or 0)) * Decimal("0.02"))):
        key = f"{last_y}-{last_m:02d}"
        out["advance_q"] = {"ym": key, "amount": str(_q(dl["diff"])), "answer": adv_ans.get(key)}
        if adv_ans.get(key) == "yes":                 # avansas - ne ligos dienos
            cur = [dict(d, sick=False) if d is dl else d for d in cur]
    skipped = []
    owed, pool, owed_months = (_owed_by_person(cur, r.lag, skipped)
                               if not missing else ({}, ZERO, {}))
    if d_start and not missing:                       # paskutinio mėn. DU išmokėtas po perėjimo - neišmokėta tik trūkumas
        skipped = []
        owed, _, owed_months = _owed_by_person(cur + [d_start], r.lag, skipped)
        out["paid_last"] = f"{s.year}-{s.month:02d}"
    if skipped:
        out["short_small"] = [{"ym": f"{y}-{mo:02d}", "gross": str(v)} for (y, mo), v in skipped]
    if owed.get(UNASSIGNED):                          # skola, kurios negalime priskirti darbuotojams
        out["arrears_unassigned"] = {"gross": str(_q(owed.pop(UNASSIGNED))),
                                     "months": sorted({f"{y}-{mo:02d}" for (y, mo), _ in owed_months.pop(UNASSIGNED, [])})}
    nets, incomes, leavers = {}, {}, []
    for code, e in r.employees.items():
        inc = e.income.get((last_y, last_m)) or ZERO
        if e.end and e.end < first_last:
            continue                                  # išėjo anksčiau - atsiskaityta
        mode, _ = _npd_verdict(npd_status.get(code) or {})
        net = _net_full(inc, e.pension, e.npd_none or mode == "none", first_last) if inc > 0 else ZERO
        if e.end and e.end < s:
            leavers.append((code, inc, net))         # išėjo paskutinį mėnesį - galutinis atsiskaitymas
            continue
        if r.lag == 1 and inc > 0:
            nets[code], incomes[code] = net, inc
    # išėjusiems paskutinį mėnesį: jei išmokėta daugiau nei pagal Sodrą - laikome, kad atsiskaityta tą patį mėnesį
    for code, inc, net in sorted(leavers, key=lambda x: -x[1]):
        fs = getattr(r, "final_same_by", {}).get(code, r.final_same_month)
        if r.lag == 1 and not fs and inc > 0 and pool + Decimal("0.02") < inc:
            nets[code], incomes[code] = net, inc
        elif not fs and r.lag == 1 and inc > 0:
            pool -= inc
    # išmokėta iš anksto (avansai, atostoginiai): priskiriame tik tiksliai sutampančius (darbuotojo visas DU);
    # kitaip - vartotojas paskirsto pats (stulpelis „Jau išmokėta“), automatiškai visiems nedaliname
    adv = {k: ZERO for k in nets}
    if pool > Decimal("0.02"):
        sub = _subset_match(nets, pool) or _subset_match(incomes, pool)
        if sub:
            for k in sub:
                adv[k] = nets[k]
        else:
            out["advance_unassigned"] = str(_q(pool))
    for _ in range(3):                                # avansas ne didesnis už atlyginimą - perteklius kitiems
        over = {k: adv[k] - nets[k] for k in nets if adv[k] > nets[k]}
        if not over:
            break
        extra = sum(over.values(), ZERO)
        for k in over:
            adv[k] = nets[k]
        rest = {k: nets[k] - adv[k] for k in nets if nets[k] > adv[k]}
        add = _spread(extra, rest, whole=True)
        for k, v in add.items():
            adv[k] += v
    # skola be paskutinio mėn. pajamų: išėję šiais metais (pvz. neišmokėtas galutinis atsiskaitymas) ir dirbantys, kurių
    # paskutinio mėn. pajamų nėra (DU tą patį mėnesį, Sodroje dar nėra, visą mėnesį sirgo) - skola lieka, moka DokSkenas
    ratio_of = {}
    for code, g in owed.items():
        e = r.employees.get(code)
        if code in nets or g <= 0 or not e or (e.end and e.end.year < s.year):
            continue
        inc = (e.income.get((e.end.year, e.end.month), ZERO) if e.end else ZERO) or next(
            (v for _, v in sorted(e.income.items(), reverse=True) if v > 0), ZERO)
        mode, _ = _npd_verdict(npd_status.get(code) or {})
        ratio_of[code] = (_net_full(inc, e.pension, e.npd_none or mode == "none", first_last) / inc
                          if inc > 0 else Decimal("0.7"))
        nets[code], incomes[code] = ZERO, ZERO
    arrears = {}                                      # anksčiau neišmokėta (bruto -> į rankas pagal paskutinį mėn.)
    for code in nets:
        g = owed.get(code, ZERO)
        if g > 0:
            ratio = ratio_of.get(code) or (nets[code] / incomes[code] if incomes.get(code) else Decimal("0.7"))
            arrears[code] = _q(g * ratio)
    out["arrears_gross"] = str(sum((owed.get(c, ZERO) for c in nets), ZERO))
    total = ZERO
    prepaid = dict(adv)                               # išmokėta dar iki perėjimo (į paskutinio mėn. GPM313 nepatenka)
    if out.get("paid_last"):
        adv = dict(nets)                              # visas paskutinio mėn. DU jau išmokėtas
    for code in nets:
        unpaid = max(ZERO, nets[code] - adv.get(code, ZERO) + arrears.get(code, ZERO))
        out["people"][code] = {"owed_months": [{"ym": f"{y}-{mo:02d}", "gross": str(v)}
                                               for (y, mo), v in owed_months.get(code, [])],
                               "income": str(incomes.get(code, ZERO)), "net": str(nets[code]),
                               "advance": str(adv.get(code, ZERO)), "arrears": str(arrears.get(code, ZERO)),
                               "unpaid": str(unpaid), "prepaid": str(prepaid.get(code, ZERO)),
                               "advance_src": "diff" if adv.get(code, ZERO) > 0 else ""}
        total += unpaid
    un_g = Decimal((out.get("arrears_unassigned") or {}).get("gross") or "0")
    net_ahead = (ZERO if out.get("paid_last") else pool) - sum(owed.values(), ZERO) - un_g   # >0 avansai, <0 skola
    out["paid_ahead"], out["total"], out["advance_pool"] = str(net_ahead), str(total), str(pool)
    return out


def _advance_from_settings(m, calc):
    """Sumos sutampa (skirtumas 0) - avansų iš ataskaitų nematyti. Jei DU nustatymuose avansas įjungtas,
    paskutinio mėn. avansas = % nuo grynojo (kaip create_advances), sveikais eurais."""
    if Decimal(calc.get("paid_ahead") or "0") != 0 or calc.get("paid_last"):
        return
    from ..services import _settings
    st = _settings(m.company)
    if not getattr(st, "advance_enabled", False):
        return
    pct = Decimal(str(getattr(st, "advance_percent", None) or 50))
    total = ZERO
    for x in calc["people"].values():
        net = Decimal(x["net"])
        if Decimal(x["advance"]) == 0 and net > 0:
            a = min(net, (net * pct / 100).quantize(Decimal("1"), ROUND_DOWN))
            x["advance"], x["advance_src"] = str(a), "settings"
            x["unpaid"] = str(max(ZERO, net - a + Decimal(x.get("arrears") or "0")))
        total += Decimal(x["unpaid"])
    calc["total"], calc["advance_pct"] = str(total), str(pct)


def _settled(p, s):
    """Nebedirba, bet išėjo po DU pradžios - galutinai atsiskaitė ankstesnė programa (neišmokėtos nėra)."""
    return not p.employed and p.end_date is not None and p.end_date >= s


def _estimate_x(p, s, recent=None):
    """
    Paskutinio mėn. Sodros pajamų dar nėra - DU į rankas apytiksliai (vartotojas tikrina): paskutinių mėnesių pajamų
    mediana, jei jos ne mažesnės už algą (priedai, priemokos kas mėnesį), kitaip - mėnesinė alga.
    """
    base = p.base_amount or ZERO
    if (p.pay_form or "monthly") != "monthly" or base <= 0:
        # valandinis / be algos - paskutinių mėnesių pajamų mediana (be jos neišmokėta liktų 0, o DU kitą mėn. mokamas)
        rec = sorted(Decimal(str(v)) for v in (recent or []) if Decimal(str(v)) > 0)
        if not rec:
            return None
        base = rec[len(rec) // 2]
    else:
        full = sorted(Decimal(str(v)) for v in (recent or []) if Decimal(str(v)) >= base * Decimal("0.9"))
        if full:
            base = full[len(full) // 2]
    ly, lm = _month_add(s.year, s.month, -1)
    m0 = date(ly, lm, 1)
    if p.start_date and p.start_date > m0:            # pradėjo paskutinį mėnesį - pagal darbo dienas (pr.-pn.)
        if p.start_date >= s:
            return None
        try:
            from ..work_calendar import is_holiday
        except Exception:                               # noqa: BLE001 - be kalendoriaus - tik savaitgaliai
            is_holiday = lambda d: False                # noqa: E731
        days = [m0 + timedelta(days=i) for i in range((s - m0).days)]
        work = [d for d in days if d.weekday() < 5 and not is_holiday(d)]
        base = _q(base * Decimal(sum(1 for d in work if d >= p.start_date)) / Decimal(len(work) or 1))
    net = _net_full(base, bool(p.pension), p.npd_mode == "none", m0)
    return {"income": str(base), "net": str(net), "advance": "0", "arrears": "0", "unpaid": str(net), "prepaid": "0",
            "advance_src": "", "owed_months": [], "estimated": True, "recent": [str(v) for v in recent or []]}


def _unpaid_of(p, x, edited=None):
    """Neišmokėta = paskutinio mėn. į rankas - jau išmokėta iš anksto + neišmokėta anksčiau.
    Išmokėta iš anksto: kortelėje ranka įvestas avansas, kitaip - pagal GPM313 skirtumą / DU nustatymus."""
    net, arr = Decimal(x["net"]), Decimal(x.get("arrears") or "0")
    edited = set(p.edited or []) if edited is None else edited
    if p.pay_once_a_month and "pay_once_a_month" in edited:
        adv = ZERO
    elif p.advance_amount is not None and "advance_amount" in edited:
        adv = p.advance_amount
    else:
        adv = Decimal(x.get("advance") or "0")
    return _q(max(ZERO, net - min(adv, net) + arr))


def _late_months(r, calc):
    """Visi neišmokėti mėnesiai pagal skirtumus: {(kodas, metai, mėn.)} - į GPM313 dar nepateko."""
    out = set()
    for code, x in ((calc or {}).get("people") or {}).items():
        hist = r.employees.get(code)
        for om in x.get("owed_months") or []:
            y, mo = int(om["ym"][:4]), int(om["ym"][5:7])
            inc = (hist.income.get((y, mo)) if hist else None) or ZERO
            if inc > 0 and Decimal(om["gross"]) >= inc - Decimal("0.02"):
                out.add((code, y, mo))
    return out


def _gpm_alloc(r, paid, npd_none, late=frozenset(), extra=None):
    """
    GPM313 (G6+G7) -> darbuotojų mėnesiai {(kodas, y, mėn.): GPM}. Tikslus derinys (_npd_detect) - tikslus; NPD netaikytas -
    20 %; kitiems - likutis pagal GPM su NPD (mažesnėms pajamoms NPD didesnis, todėl GPM mažesnis, ne proporcingai pajamoms).
    extra {išmokėjimo mėn.: (suma, GPM)} - išmokos be Sodros (ligos dienos ir pan.). Tik mėnesiai su GPM313.
    """
    try:
        _, exact = _npd_detect(r)
    except Exception:                                   # noqa: BLE001
        exact = {}
    by_paid = {k: g["G6"] + g["G7"] for k, g in r.gpm313.items()}
    out, fixed, pool_w, inc_tot = {}, defaultdict(lambda: ZERO), defaultdict(dict), defaultdict(lambda: ZERO)
    for code, e in r.employees.items():
        none = npd_none(code)
        for (y, mo), inc in e.income.items():
            if inc <= 0 or (code, y, mo) in late:
                continue
            k = paid(e, y, mo)
            if k not in by_paid:
                continue
            inc_tot[k] += inc
            if code in exact.get(k, {}):
                out[(code, y, mo)] = exact[k][code]
                fixed[k] += exact[k][code]
            elif none:
                out[(code, y, mo)] = _q(inc * Decimal("0.20"))
                fixed[k] += out[(code, y, mo)]
            else:
                P = _params(date(y, mo, 1))
                pool_w[k][(code, y, mo)] = (_gpm_std(inc, P) if P is not None else inc * Decimal("0.20"), inc)
    for k, (amt, gpm) in (extra or {}).items():
        if k in by_paid:
            fixed[k] += gpm
            inc_tot[k] += amt
    for k, ws in pool_w.items():
        pool, tw = by_paid[k] - fixed[k], sum((w for w, _ in ws.values()), ZERO)
        for key, (w, inc) in ws.items():
            if tw > 0 and pool >= 0:
                out[key] = _q(pool * w / tw)
            else:                                       # nesueina (pvz. NPD netaikytas, bet nežinoma kam) - pagal pajamas
                out[key] = _q(by_paid[k] * inc / inc_tot[k]) if inc_tot[k] else ZERO
    return out


def _extra_rate(m, ym):
    """GPM tarifas išmokai be Sodros: ligos išmokoms - 15 %, kitoms - 20 %."""
    manual = (((m.summary or {}).get("choices") or {}).get("sick_pay") or {})
    kind = _extra_choice(manual[ym])[0] if ym in manual else "sick"
    return Decimal("0.15") if kind == "sick" else Decimal("0.20")


def _sick_extra(r, m, items=None):
    """Priskirtos išmokos be Sodros -> ({išmokėjimo mėn.: [suma, GPM]}, {(kodas, išmokėjimo mėn.): GPM})."""
    items = items if items is not None else _sick_pay_items(r, m)
    paid = {it["ym"]: (int(it["paid"][:4]), int(it["paid"][5:7])) for it in items}
    by_k, by_person = {}, defaultdict(lambda: ZERO)
    for ym, rows in sick_pay_rows(m, items).items():
        for code, kind, amt in rows:
            g = _q(amt * (Decimal("0.15") if kind == "sick" else Decimal("0.20")))
            a = by_k.setdefault(paid[ym], [ZERO, ZERO])
            a[0] += amt
            a[1] += g
            by_person[(code, paid[ym])] += g
    return {k: tuple(v) for k, v in by_k.items()}, by_person


def _gpm_ytd_calc(r, s, npd_status, late=frozenset(), m=None):
    """GPM nuo sausio iki perėjimo pagal darbuotojus - kaip patvirtinant (rodoma lauke kaip apskaičiuota reikšmė)."""
    none = {c for c, e in r.employees.items() if e.npd_none or _npd_verdict(npd_status.get(c) or {})[0] == "none"}
    by_k, by_person = _sick_extra(r, m) if m is not None else ({}, {})
    alloc = _gpm_alloc(r, _paid_month_fn(r), lambda c: c in none, late, by_k)
    out = defaultdict(lambda: ZERO)
    paid = _paid_month_fn(r)
    for (code, y, mo), g in alloc.items():
        if (code, y, mo) in late:
            continue                                      # neišmokėta perėjimo dieną - GPM išskaičiuos DokSkenas
        k = paid(r.employees.get(code), y, mo)
        if k[0] == s.year and k < (s.year, s.month):    # kaip GPM312 / _apply_gpm_ytd - išmokėta nuo sausio iki perėjimo
            out[code] += g
    for (code, k), g in by_person.items():
        if k[0] == s.year:
            out[code] += g
    if m is not None and _gpm312_cover(r, m)[1]:       # GPM312 iš ankstesnės programos - tikslus GPM
        draft = defaultdict(lambda: ZERO)
        for x in r.gpm312.get(s.year) or []:
            if x["income_code"] in DU_312_CODES:
                draft[x["code"]] += x["gpm"]
        out.update(draft)
    return {c: str(_q(v)) for c, v in out.items() if v}


# Profesijos (LPK 4 ženklai), kuriose dažnai taikoma suminė darbo laiko apskaita (pamainos, budėjimai)
SHIFT_LPK = {
    "8322": "lengvųjų automobilių vairuotojai", "8331": "autobusų vairuotojai", "8332": "sunkiasvorių transporto vairuotojai",
    "8311": "mašinistai", "5411": "ugniagesiai", "5413": "pataisos įstaigų prižiūrėtojai", "5414": "apsaugos darbuotojai",
    "2211": "gydytojai", "2212": "gydytojai specialistai", "2221": "slaugytojai", "3221": "slaugytojai",
    "3258": "greitosios pagalbos darbuotojai", "5321": "slaugytojų padėjėjai", "5322": "slaugos darbuotojai namuose",
    "5120": "virėjai", "5131": "padavėjai", "5132": "barmenai", "5111": "kelionių palydovai", "3153": "pilotai",
    "4321": "sandėlio darbuotojai", "9333": "krovikai", "5153": "pastatų prižiūrėtojai", "8160": "maisto pramonės operatoriai",
    "8189": "stacionarių įrenginių operatoriai", "8219": "surinkėjai", "3131": "elektrinių operatoriai",
    "3139": "procesų valdymo technikai", "5152": "namų ūkio prižiūrėtojai", "5329": "sveikatos priežiūros darbuotojai",
}


DRIVER_LPK = {"8331": "autobusų vairuotojai", "8332": "sunkiasvorių transporto vairuotojai"}


def _income_extras(e, s):
    """Kiek iš paskutinių (iki 12) mėnesių pajamos 3-30 % didesnės už medianą (naktiniai, šventės, viršvalandžiai)."""
    vals = [v for ym, v in sorted(e.income.items()) if ym < (s.year, s.month) and v > 0][-12:]
    if len(vals) < 6:
        return 0, len(vals)
    base = sorted(vals)[len(vals) // 2]
    return sum(1 for v in vals if base * Decimal("1.03") < v <= base * Decimal("1.30")), len(vals)


def _summed_auto(e, s):
    """
    Suminė parenkama automatiškai (buhalteris gali perjungti):
    - autobusų ir sunkiasvorių transporto vairuotojai (LPK 8331, 8332) - vairavimo ir poilsio laiko režimas;
    - pamaininė profesija + bent 3 mėn. su priedais prie pastovios algos (abu požymiai kartu).
    Vien pajamų svyravimas - tik užuomina (_summed_hint).
    """
    if e.lpk4 in DRIVER_LPK:
        return f"profesija ({DRIVER_LPK[e.lpk4]})"
    extra, n = _income_extras(e, s)
    if e.lpk4 in SHIFT_LPK and extra >= 3:
        return f"profesija ({SHIFT_LPK[e.lpk4]}) ir {extra} iš {n} mėn. su priedais"
    return ""


def _summed_hint(e, s):
    """Užuomina, kad gali būti suminė apskaita: pamaininė profesija ar reguliarūs priedai prie pastovios algos."""
    why = []
    if e.lpk4 in SHIFT_LPK:
        why.append(f"profesija ({SHIFT_LPK[e.lpk4]}) dažnai dirba pamainomis")
    vals = [v for ym, v in sorted(e.income.items()) if ym < (s.year, s.month) and v > 0][-12:]
    if len(vals) >= 6:
        base = sorted(vals)[len(vals) // 2]
        extra = sum(1 for v in vals if base * Decimal("1.03") < v <= base * Decimal("1.30"))
        if extra >= 3:
            why.append(f"{extra} iš {len(vals)} mėn. pajamos šiek tiek didesnės už įprastas – būdinga naktinio, "
                       f"švenčių ar viršvalandžių darbo priedams")
    return "; ".join(why)


@transaction.atomic
def analyze(m):
    """Perskaito visus failus, atnaujina darbuotojų sąrašą (nekeičia rankinių pakeitimų), grąžina suvestinę."""
    from docscanner_app.models import PayrollMigrationEmployee
    r = _reconstruct(m)
    s = m.du_start
    last_y, last_m = _month_add(s.year, s.month, -1)
    existing = {p.person_code: p for p in m.people.all()}
    # neišmokėta „pakeista ranka“, bet lygi anksčiau apskaičiuotai (dialogas išsaugojo nepakeistą) - ne rankinis pakeitimas:
    # perskaičiuojant (pvz. po klaidos taisymo) imama nauja apskaičiuota suma
    old_calc = ((m.summary or {}).get("unpaid_calc") or {}).get("people") or {}
    for code, p in existing.items():
        ox = old_calc.get(code)
        if "unpaid_amount" in (p.edited or []) and ox and p.unpaid_amount is not None:
            try:
                same = abs(Decimal(str(ox.get("unpaid"))) - p.unpaid_amount) <= Decimal("0.01")
            except (InvalidOperation, ValueError, TypeError):
                same = False
            if same:
                p.edited = [k for k in p.edited if k != "unpaid_amount"]
    resume = _kind(m) == "resume"
    gap = resume_gap(m) if resume else []
    dok = _dok_months(m.company) if resume else set()
    salary_check = {}                                   # {asmens kodas: {reason, suggested}} - pasiūlyta alga gali būti netiksli
    not_employees = []                                  # S31 be pabaigos, bet nėra S29 ir pajamų (pvz. MB nariai)
    owners = {}                                         # {asmens kodas: {role, applicant}} - IĮ savininkas / MB, ŪB narys
    owner_role = _owner_role(r, m)
    summed_hint = {}                                    # {asmens kodas: priežastis} - galbūt suminė apskaita (tik užuomina)
    summed_auto = {}                                    # {asmens kodas: priežastis} - suminė parinkta automatiškai
    vacation_auto = {}                                  # {asmens kodas: paaiškinimas} - atostogų likutis apskaičiuotas
    try:
        npd_status, _ = _npd_detect(r)
    except Exception:                                   # noqa: BLE001 - užuomina, ne būtina
        logger.warning("NPD nustatymas pagal GPM313 nepavyko", exc_info=True)
        npd_status = {}
    npd_check, grindys_check = {}, {}
    try:
        unpaid_calc = _unpaid_calc(r, m, s, npd_status)
        _advance_from_settings(m, unpaid_calc)
    except Exception:                                   # noqa: BLE001 - pasiūlymas, ne būtina
        logger.warning("Neišmokėtos sumos skaičiavimas nepavyko", exc_info=True)
        unpaid_calc = {"people": {}, "paid_ahead": "0", "guessed": False, "total": "0", "months": []}
    for code, e in r.employees.items():
        p = existing.get(code) or PayrollMigrationEmployee(migration=m, person_code=code)
        auto = {
            "first_name": e.first_name, "last_name": e.last_name, "start_date": e.start, "end_date": e.end,
            "sd_series": e.sd_series, "sd_number": e.sd_number, "is_foreigner": is_foreign_key(code),
            "lpk4": e.lpk4, "contract_type": e.contract_reason or "01", "pension": e.pension,
            "npd_mode": "none" if e.npd_none else "standard",
            **({"grindys_exempt_reason": None} if not getattr(e, "extra", None) is None else {}),
            "include": not (e.end and e.end < date(s.year - (1 if s.month <= 3 else 0), 1, 1)),
            "employed": not (e.end and e.end < s),
        }
        # nebuvimas perėjimo dieną (S4 / S5 / 12-SD / 9-SD): pasiūlymas
        for form, a, b, reason in (e.absences or []):
            if a and b and a < s <= b:
                auto["transition_state"] = "childcare" if form == "9-SD" and reason != "06" else \
                    "paternity" if form == "9-SD" else "unpaid"
                auto["transition_until"] = b
        for c in r.s15:
            if c["person"].code == code and c["start"] < s <= c["end"]:
                auto["transition_state"] = "maternity" if c.get("kind") == "NESP" else "sick"
                auto["transition_until"] = c["end"]
                auto["transition_from"] = c["start"]          # ligos pradžia - 2-os dienos apmokėjimui
        if (m.mode != "sdup" and r.s29_codes and code not in r.s29_codes and not e.end
                and not any(v > 0 for v in e.income.values()) and (not e.start or e.start <= r.s29_date)):
            auto["employed"] = auto["include"] = False
            if owner_role:
                owners[code] = {"role": owner_role,
                                "applicant": _same_person(f"{e.first_name} {e.last_name}", getattr(r, "applicant", ""))}
            else:
                not_employees.append(f"{e.first_name} {e.last_name}")
        if (m.mode != "sdup" and e.end and e.end >= s and r.s29_codes and code not in r.s29_codes
                and r.s29_date and e.end <= r.s29_date):
            auto["employed"] = False                    # išėjo po DU pradžios, 2-SD pateikė sena programa
        if m.mode == "sdup":
            # tik SDUP: sprendžia bukalteris (2 žingsnis); seni S31 / 2-SD atleidimai sąrašo nekeičia
            if r.s29_codes and code in r.s29_codes:
                auto["employed"], auto["include"] = True, True
            elif p.pk:
                auto.pop("employed", None)               # buvęs darbuotojas, kurio nebėra S29 - pažymima, nekeičiama
            else:
                auto["employed"] = auto["include"] = bool(r.s29_codes and code in r.s29_codes) or not r.s29_codes
        last_income = e.income.get((last_y, last_m))
        recent_items = [(ym, v) for ym, v in sorted(e.income.items()) if ym < (s.year, s.month) and v > 0][-3:]
        recent = [v for _, v in recent_items]
        if recent:
            med = sorted(recent)[len(recent) // 2]          # mediana - vienkartinė premija nepakeičia
            nxt = e.income.get((s.year, s.month))           # DU pradžios mėnuo (jei S50 jau yra)
            changed = (len(recent) >= 2 and med and nxt and abs(recent[-1] - med) / med > Decimal("0.2")
                       and abs(nxt - recent[-1]) / recent[-1] <= Decimal("0.1"))
            if changed:
                med = recent[-1]                            # alga pasikeitė paskutinį mėnesį - patvirtina kitas mėnuo
            auto["base_amount"] = med
            why = ["alga pasikeitė paskutinį mėnesį"] if changed else []
            if len(recent) < 3:
                why.append("mažiau nei 3 mėn. duomenų")
            elif not changed and med and (max(recent) - min(recent)) / med > Decimal("0.05"):
                why.append("mėnesių sumos skiriasi (premijos, viršvalandžiai, liga ar atostogos)")
            if e.start and e.start.day > 1 and (e.start.year, e.start.month) in [ym for ym, _ in recent_items]:
                why.append("pirmas mėnuo nepilnas")
            if why and not (e.end and e.end < s):
                salary_check[code] = {"reason": "; ".join(why), "suggested": str(med)}
        hint = _summed_hint(e, s)
        why_sum = _summed_auto(e, s)
        if why_sum and not (e.end and e.end < s):
            auto["work_time_mode"] = "02"
            summed_auto[code] = why_sum
        elif hint and not (e.end and e.end < s):
            summed_hint[code] = hint
        # dirba mažiau nei metus: atostogų likutis = sukauptos dienos nuo darbo pradžios (jei atostogų dar neturėjo)
        if e.start and s - timedelta(days=365) < e.start < s and not (e.end and e.end < s):
            days = (s - e.start).days
            auto["vacation_balance"] = _q(Decimal(p.annual_leave_days or 20) * days / 365)
            vacation_auto[code] = f"Apskaičiuota nuo darbo pradžios {e.start.isoformat()} ({days} d.), jei atostogų dar " \
                                  "neturėjo – jei turėjo, atimkite panaudotas dienas"
        mode, note = _npd_verdict(npd_status.get(code) or {})
        if mode and not e.npd_none:
            auto["npd_mode"] = mode
            npd_check[code] = {"mode": mode, "note": note, "months": npd_status.get(code)}
        gr = _grindys_detect(e, s)
        if gr == "exempt":
            auto["grindys_exempt_reason"] = _grindys_reason_guess(code, s)
        if gr:
            grindys_check[code] = gr
        if resume:                                      # esamas DokSkenas darbuotojas - duomenys iš DokSkenas
            from docscanner_app.models import Employee
            emp = (Employee.objects.filter(company=m.company, sd_series=e.sd_series, sd_number=e.sd_number).first()
                   if is_foreign_key(code) else Employee.objects.filter(company=m.company, personal_code=code).first())
            if emp:
                pre = _dok_prefill(emp, s)
                if not emp.contracts.filter(status="active").exists():
                    pre.pop("start_date", None)         # priimtas iš naujo - pradžia iš Sodros
                med = auto.get("base_amount")
                auto.update({k: v for k, v in pre.items() if v not in (None, "")})
                base = pre.get("base_amount")
                salary_check.pop(code, None)
                if base and med and (pre.get("pay_form") or "monthly") == "monthly" and auto.get("employed") \
                        and abs(Decimal(str(med)) - Decimal(str(base))) / Decimal(str(base)) > Decimal("0.05"):
                    salary_check[code] = {"reason": f"DokSkene alga {base} €, o pagal Sodrą (paskutiniai mėn.) – {med} €. "
                                                    "Ar pasikeitė alga?", "suggested": str(med)}
        x = unpaid_calc["people"].get(code)
        if x:                                           # paskutinio mėn. DU - avansai (+ neišmokėta anksčiau)
            # išmokėta iš anksto pagal skirtumą - ne kortelės avansas (gali būti atostoginiai): kortelėje neįrašome
            if "advance_amount" not in auto and "advance_amount" not in (p.edited or []):
                auto["advance_amount"] = None
            auto["unpaid_amount"] = Decimal(x["unpaid"])
        elif last_income is not None or r.lag is not None:
            auto["unpaid_amount"] = None
        for k, v in auto.items():
            if k not in (p.edited or []):
                setattr(p, k, v)
        if not x and unpaid_calc.get("last_missing") and p.include and p.employed and not _settled(p, s) \
                and not (p.end_date and p.end_date < s):
            recent = [v for ym, v in sorted(e.income.items()) if ym < (s.year, s.month) and v > 0][-3:]
            x = _estimate_x(p, s, recent)                # paskutinio mėn. Sodroje dar nėra - pagal algą / pajamas
            if x:
                unpaid_calc["people"][code] = x
        if x and "unpaid_amount" not in (p.edited or []):
            p.unpaid_amount = ZERO if _settled(p, s) else _unpaid_of(p, x)   # avansas įvestas ranka - neišmokėta pagal jį
        p.save()

    # užsienietis, anksčiau rastas tik su SD numeriu, dabar sujungtas su asmens kodu - senos eilutės nebereikia
    for p in m.people.filter(person_code__startswith="SD", employee__isnull=True).exclude(source__in=("manual", "excel")):
        if p.person_code in r.employees:
            continue
        twin = m.people.filter(sd_series=p.sd_series, sd_number=p.sd_number).exclude(pk=p.pk).first()
        if twin is None:
            continue
        moved = [k for k in (p.edited or []) if k not in (twin.edited or []) and k not in ("person_code", "is_foreigner")]
        for k in moved:
            setattr(twin, k, getattr(p, k))
        if moved:
            twin.edited = list(twin.edited or []) + moved
            twin.save()
        p.delete()

    gpm_calc_all = _safe(lambda: _gpm_ytd_calc(r, s, npd_status, _late_months(r, unpaid_calc), m), {})
    starts = [e.start for e in r.employees.values() if e.start]
    company_start = min(starts) if starts else None
    sam_need, g313_need = _required_months(m, company_start, "full")      # DU: istorija nuo praeitų metų spalio
    if resume:                                          # po pertraukos - tik pertraukos mėnesiai
        sam_need = [x for x in sam_need if x in set(gap)]
        g313_need = [x for x in g313_need if x not in dok]
    sdup_need, _ = _required_months(m, company_start, "sdup")             # SDUP: paskutiniai 3 pilni mėnesiai
    have_sam = set(r.income_months)
    want = _company_code(m)
    have_313 = {(f.year, f.month) for f in m.files.filter(form="GPM313")
                if not (want and ffparse.company_code(f.content) not in ("", want))}   # kitos įmonės - neskaičiuojam
    have_313 |= getattr(r, "manual_months", {}).get("gpm313", set())         # įvesta ranka
    active = [p for p in m.people.all() if p.include and p.employed]
    s29 = m.files.filter(form__in=("S29", "S31", "1-SD")).exists()
    today = timezone.localdate()
    s29_fresh = bool(r.s29_date and (today - r.s29_date).days <= 31)
    sdup_check = {
        "employees_file": s29,
        "s29_date": r.s29_date.isoformat() if r.s29_date else None,
        "s29_fresh": s29_fresh,
        "income_months": sum(1 for x in sdup_need if x in have_sam),
        "income_needed": len(sdup_need),
        "income_from": f"{sdup_need[0][0]}-{sdup_need[0][1]:02d}-01" if sdup_need else None,
        "company_start": company_start.isoformat() if company_start else None,
    }
    # failų laikotarpiai (senų ataskaitų atpažinimui)
    file_periods = {}
    cache = getattr(m, "_parsed", None)
    if cache is None:
        cache = {f.id: ffparse.parse(f.content, f.file_name) for f in m.files.all()}
    for fid, fp in cache.items():
        if fp is not None and fp.period[1]:
            file_periods[fid] = [fp.period[0].isoformat() if fp.period[0] else None, fp.period[1].isoformat()]
    people_all = list(m.people.all())
    s29_missing = [p.id for p in people_all if r.s29_codes and p.person_code not in r.s29_codes
                   and p.source != "manual"]
    sdup_diff = {
        "new": [f"{p.first_name} {p.last_name}" for p in people_all if p.employed and p.include and not p.employee_id],
        "gone": [f"{p.first_name} {p.last_name}" for p in people_all if not p.employed and p.employee_id
                 and p.employee.status == "active"],
        "s29_date": r.s29_date.isoformat() if r.s29_date else None,
    }
    # GPM pagal darbuotojus iki perėjimo - tik GPM313 sumos padalijimas, jei dirbo keli ir NPD ne visiems netaikytas
    earners = {code for code, e in r.employees.items()
               if any(v > 0 for (y, mo), v in e.income.items() if y == s.year and (y, mo) < (s.year, s.month))}
    gpm_split_estimated = len(earners) > 1 and not all(r.employees[c].npd_none for c in earners)
    summary = {
        "mode": m.mode, "sdup_check": sdup_check, "sdup_diff": sdup_diff, "insurer_code": r.insurer_code,
        "salary_check": salary_check, "gpm_split_estimated": gpm_split_estimated,
        "vdu_inputs": _vdu_inputs(r, m),
        "summed_hint": summed_hint,
        "summed_auto": summed_auto,
        "vacation_auto": vacation_auto,
        "npd_check": npd_check, "grindys_check": grindys_check,
        "mva": str(_mva(s)),
        # S15 rekomenduojamas: GPM313 rodo darbdavio apmokėtas ligos dienas, o S15 neįkeltas
        "sick_suspect": [f"{y}-{mo:02d}" for y, mo in r.sick_suspect] if not r.s15 else [],
        "sick_pay": _safe(lambda: _sick_pay_items(r, m), []),
        "vacation_date": (s - timedelta(days=1)).isoformat(),
        "s29_missing": s29_missing,
        "du_start": s.isoformat(), "gap_mode": m.gap_mode, "lag": r.lag,
        "lag_guessed": bool(getattr(r, "lag_guessed", False)), "unpaid_calc": unpaid_calc,
        "gpm_ytd_calc": gpm_calc_all,
        "gpm_check": _safe(lambda: _gpm_check(r, m, npd_status, dict(gpm_calc_all, _src="gpm312" if _gpm312_cover(r, m)[1]
                                                                    else "calc"), _late_months(r, unpaid_calc)),
                           {"needed": False}),
        "last_month": _safe(lambda: _last_month_rows(r, m, npd_status, unpaid_calc) if r.lag == 1 else {}, {}),
        # GPM nuo sausio skaičiuojamas iš įkeltų GPM313: iki kurio mėnesio ir kurių šių metų dar trūksta
        "gpm313_until": (lambda ks: f"{ks[-1][0]}-{ks[-1][1]:02d}" if ks else None)(
            sorted(k for k in r.gpm313 if k[0] == s.year and k < (s.year, s.month))),
        "gpm313_missing": [f"{s.year}-{mo:02d}" for mo in range(1, s.month) if (s.year, mo) not in r.gpm313],
        "analyze_v": ANALYZE_VERSION,
        "choices": _fresh_summary(m).get("choices") or {},     # vartotojo pasirinkimai - išlieka (ir pakeisti analizės metu)
        "resume": ({"prev_start": (m.history or [{}])[-1].get("du_start"),
                    "last_dok": f"{max(dok)[0]}-{max(dok)[1]:02d}" if dok else None,
                    "gap": [f"{y}-{mo:02d}" for y, mo in gap],
                    "drafts": [f"{r_.year}-{r_.month:02d}" for r_ in _gap_drafts(m, gap)]} if resume else None),
        "files": [{"id": f.id, "name": f.file_name, "form": f.form, "year": f.year, "month": f.month,
                   "period": file_periods.get(f.id)} for f in m.files.all()],
        "history_from": f"{sam_need[0][0]}-{sam_need[0][1]:02d}-01" if sam_need else None,
        "checklist": {
            "income": [{"ym": f"{y}-{mo:02d}", "ok": (y, mo) in have_sam,
                        "manual": (y, mo) in getattr(r, "manual_months", {}).get("income", set()),
                        "pending": (y, mo) in (getattr(r, "income_pending", None) or [])} for y, mo in sam_need],
            "gpm313": [{"ym": f"{y}-{mo:02d}", "ok": (y, mo) in have_313,
                        "manual": (y, mo) in getattr(r, "manual_months", {}).get("gpm313", set()),
                        # paskutinio mėnesio GPM313 dar gali būti nepateikta (iki kito mėn. 15 d.)
                        "pending": (y, mo) == (last_y, last_m) and today <= date(s.year, s.month, 15)}
                       for y, mo in g313_need],
            "start_missing": [f"{p.first_name} {p.last_name}" for p in active if not p.start_date],
            "has_s31": m.files.filter(form__in=("S31", "S29")).exists(),
            # S31 nereikia, jei S29 yra ir visi Sodros pajamas gavę asmenys tebedirba (nėra atleistų be datos)
            "s31_needed": not r.s29_codes or any(
                code not in r.s29_codes and not e.end and any(v > 0 for v in e.income.values())
                for code, e in r.employees.items()),
            "has_absences": m.files.filter(form__in=("S4", "S5", "9-SD", "12-SD")).exists(),
        },
        "checks": [{"ym": f"{y}-{mo:02d}", "gpm313_income": str(g5), "sam_income": str(inc), "gpm": str(gpm), "ok": ok}
                   for (y, mo), g5, inc, gpm, ok in r.checks],
        "warnings": ([f"S50 neturi {', '.join(f'{y}-{mo:02d}' for y, mo in pend)} duomenų – tikriausiai mėnesio ataskaita "
                      "Sodrai dar nepateikta (teikiama iki kito mėn. 15 d.). Įkelkite S50 po jos pateikimo (arba SAM už tą "
                      "mėnesį), kitaip neišmokėta suma ir VDU bus netikslūs"]
                     if (pend := [ym for ym in sorted(getattr(r, "income_pending", []) or []) if ym < (s.year, s.month)])
                     else [])
                    + r.warnings + (["Nepavyko nustatyti, kada mokamas DU (trūksta GPM313 arba SAM) - "
                                   "neišmokėtas sumas įveskite patys"] if r.lag is None and not r.lag_ambiguous else [])
                    + ([f"DU pradžios mėnuo ({s.year}-{s.month:02d}) jau baigėsi: jei ankstesnė programa jau išmokėjo "
                        f"{_month_add(s.year, s.month, -1)[0]}-{_month_add(s.year, s.month, -1)[1]:02d} DU ir pateikė "
                        f"{s.year}-{s.month:02d} GPM313 – įkelkite jį, kad to DU neišmokėtume antrą kartą"]
                       if r.lag == 1 and (s.year, s.month) not in r.gpm313
                       and date.today() >= date(*_month_add(s.year, s.month, 1), 1) else [])
                    + ([f"{', '.join(not_employees)}: yra S31, bet nėra S29 ir Sodros pajamų – greičiausiai MB nariai "
                        f"ar nebedirbantys. Į DU neįtraukti (jei dirba – pažymėkite „Dirba“)"] if not_employees else []),
        "owners": owners,
        "gpm312_prev_years": sorted(y for y in r.gpm312 if y < s.year or s.month == 1),
        "gpm312_check": _safe(lambda: dict(_gpm312_check(r, m) or {}, use=bool(_gpm312_cover(r, m)[1])), {}) or None,
        "other_codes": sorted({row["income_code"] for yr, rows in r.gpm312.items() if yr < s.year for row in rows
                               if row["income_code"] not in ("01", "03", "05", "07", "08")}),
        "accounting": _accounting_info(m),
    }
    if resume:                                          # dirba DokSkene, bet naujose ataskaitose nerastas
        from docscanner_app.models import Employee
        found = set(r.employees)
        lost = [f"{x.first_name} {x.last_name}" for x in Employee.objects.filter(company=m.company, status="active")
                if (x.personal_code or foreign_key(f"{x.sd_series or ''}{x.sd_number or ''}")) not in found]
        if lost:
            summary["warnings"].append(f"{', '.join(lost[:8])}: dirba DokSkene, bet naujose ataskaitose nerasti – "
                                       "įkelkite S31 / S29 (gal atleisti per pertrauką?) arba pridėkite ranka")
    fresh_job = _fresh_summary(m).get("job") or {}
    if fresh_job.get("rerun"):                          # analizės metu pakeista - fone bus paleista dar kartą
        summary["job"] = fresh_job
    _recheck(summary)
    m.summary = summary
    m.save(update_fields=["summary", "updated_at"])
    return summary


JOB_STALE_SECONDS = 600


def _fresh_summary(m):
    """summary iš DB (analizės metu vartotojas galėjo pakeisti pasirinkimus)."""
    from docscanner_app.models import PayrollMigration
    if not m.pk:
        return m.summary or {}
    return PayrollMigration.objects.filter(pk=m.pk).values_list("summary", flat=True).first() or m.summary or {}


def job_running(m):
    """Fone vykdoma analizė (įkėlus failus). Pakibusi (> 10 min.) - laikoma nebevykdoma."""
    j = (m.summary or {}).get("job") or {}
    if j.get("state") != "running":
        return False
    try:
        from datetime import datetime
        return (timezone.now() - datetime.fromisoformat(j["since"])).total_seconds() < JOB_STALE_SECONDS
    except (KeyError, ValueError, TypeError):
        return False


def analyze_async(m):
    """
    Analizė fone (Celery): didelės įmonės ataskaitos neužlaiko užklausos ir naršyklės.
    Kol vyksta - summary.job = {state: running}; analyze() perrašo summary (job dingsta), klaida - {state: error}.
    Celery nepasiekiamas - analizuojama iš karto.
    """
    if job_running(m):                                  # jau vyksta - po jos paleisime dar kartą (nauji pakeitimai)
        s = dict(m.summary or {})
        s["job"] = dict(s.get("job") or {}, rerun=True)
        m.summary = s
        m.save(update_fields=["summary", "updated_at"])
        return s
    s = dict(m.summary or {})
    s["job"] = {"state": "running", "since": timezone.now().isoformat(timespec="seconds")}
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])

    def _send():
        try:
            from docscanner_app.tasks import analyze_migration_task
            analyze_migration_task.delay(m.id)
        except Exception:                               # noqa: BLE001 - nėra brokerio (pvz. lokaliai) - sinchroniškai
            logger.warning("Perėjimo analizė fone nepaleista - vykdoma iš karto", exc_info=True)
            run_analyze_job(m.id)
    transaction.on_commit(_send)
    return s


def run_analyze_job(migration_id):
    """Celery užduoties turinys (docscanner_app/tasks.py -> analyze_migration_task)."""
    from docscanner_app.models import PayrollMigration
    m = PayrollMigration.objects.filter(id=migration_id).first()
    if not m:
        return
    try:
        for _ in range(3):                              # analizės metu vartotojas kažką pakeitė - dar kartą
            analyze(m)
            m.refresh_from_db()
            if not ((m.summary or {}).get("job") or {}).get("rerun"):
                break
            s = dict(m.summary or {})
            s.pop("job", None)
            m.summary = s
            m.save(update_fields=["summary", "updated_at"])
    except Exception as e:                              # noqa: BLE001 - klaidą parodome vartotojui
        logger.exception("Perėjimo analizė nepavyko: migration=%s", migration_id)
        m.refresh_from_db()
        s = dict(m.summary or {})
        s["job"] = {"state": "error", "error": str(e)[:300] or e.__class__.__name__}
        m.summary = s
        m.save(update_fields=["summary", "updated_at"])


def _accounting_info(m):
    from docscanner_app.models import OpeningBalanceBatch
    acct = OpeningBalanceBatch.objects.filter(company_profile=m.company).first()
    if not acct:
        return {"mode": "none"}
    if acct.cutover_date.replace(day=1) < m.du_start:
        y, mo = acct.cutover_date.year, acct.cutover_date.month
        gap = []
        while (y, mo) < (m.du_start.year, m.du_start.month):
            gap.append(f"{y}-{mo:02d}")
            y, mo = _month_add(y, mo, 1)
        return {"mode": "gap", "cutover": acct.cutover_date.isoformat(), "gap_months": gap,
                "accounting_confirmed": acct.status == "confirmed"}
    return {"mode": "same", "cutover": acct.cutover_date.isoformat(), "accounting_confirmed": acct.status == "confirmed"}


def add_person(m, data):
    """Rankiniu būdu pridėtas darbuotojas."""
    from docscanner_app.models import PayrollMigrationEmployee
    from ..personal_code import parse as parse_code
    _editable(m)
    foreign = bool(data.get("is_foreigner"))
    if foreign:
        code = foreign_key(data.get("sd_number"))
        if not code:
            raise ValueError("Socialinio draudimo numeris: 2 raidės ir 7 skaitmenys, pvz. AB1234567")
        if not data.get("birth_date") or data.get("gender") not in ("M", "F"):
            raise ValueError("Užsieniečiui nurodykite gimimo datą ir lytį")
    else:
        code = re.sub(r"\D", "", str(data.get("person_code") or ""))
        if not parse_code(code).valid:
            raise ValueError("Neteisingas asmens kodas")
    if m.people.filter(person_code=code).exists():
        p = m.people.get(person_code=code)
        p.include, p.employed = True, True
        p.save(update_fields=["include", "employed"])
        return p
    lpk = re.sub(r"\D", "", str(data.get("lpk_code") or ""))
    return PayrollMigrationEmployee.objects.create(
        migration=m, person_code=code, first_name=(data.get("first_name") or "").strip().title(),
        last_name=(data.get("last_name") or "").strip().title(), lpk_code=lpk[:6], lpk4=lpk[:4],
        weekly_hours=Decimal(str(data.get("weekly_hours") or "40").replace(",", ".")),
        work_time_mode=data.get("work_time_mode") or "01", source="manual", include=True, employed=True,
        is_foreigner=foreign, sd_series=code[2:4] if foreign else "", sd_number=code[4:] if foreign else "",
        birth_date=date.fromisoformat(str(data["birth_date"])[:10]) if foreign else None,
        gender=data.get("gender", "") if foreign else "",
        edited=["first_name", "last_name", "lpk_code", "weekly_hours", "work_time_mode", "include", "employed"]
        + (["is_foreigner", "sd_series", "sd_number", "birth_date", "gender"] if foreign else []))


def remove_person(m, pid):
    """Pašalinti iš sąrašo: rankiniu būdu pridėtas - ištrinamas, kitas - nebeįtraukiamas (nedirba)."""
    _editable(m)
    p = m.people.get(id=pid)
    if p.source == "manual" and p.employee_id is None:
        p.delete()
        return None
    p.include, p.employed = False, False
    p.edited = sorted(set(p.edited or []) | {"include", "employed"})
    p.save(update_fields=["include", "employed", "edited"])
    return p


def set_lag(m, lag):
    """Kada išmokamas DU (kai iš ataskaitų nenustatoma): 0 - tą patį mėnesį (paskutinis jau išmokėtas), 1 - kitą."""
    _editable(m)
    s = dict(m.summary or {})
    s["choices"] = dict(s.get("choices") or {}, lag=int(lag))
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    for p in m.people.all():                          # rankiniai neišmokėtų pakeitimai - pagal naują pasirinkimą
        if "unpaid_amount" in (p.edited or []):
            p.edited = [k for k in p.edited if k != "unpaid_amount"]
            p.save(update_fields=["edited"])
    return analyze_async(m)


def set_unpaid(m, items):
    """Neišmokėtos sumos perėjimo dienai (dialogas): {id: suma | null | {advance, unpaid}}.
    Kortelės avanso nekeičia; neišmokėta pažymima ranka tik jei skiriasi nuo apskaičiuotos."""
    _editable(m)
    _set_unpaid(m, items)


def _set_unpaid(m, items):
    calc = ((m.summary or {}).get("unpaid_calc") or {}).get("people") or {}
    dec = lambda v: _q(Decimal(str(v).replace(",", "."))) if v not in (None, "") else None   # noqa: E731
    for pid, v in (items or {}).items():
        p = m.people.filter(id=int(pid)).first()
        if p is None:
            continue
        edited = set(p.edited or [])
        if isinstance(v, dict):
            v = v.get("unpaid")
        p.unpaid_amount = dec(v)
        x = calc.get(p.person_code)
        if x and p.unpaid_amount is not None and p.unpaid_amount == _unpaid_of(p, x):
            edited.discard("unpaid_amount")             # sutampa su skaičiavimu - keičiant avansą persiskaičiuos
        else:
            edited.add("unpaid_amount")
        p.edited = sorted(edited)
        p.save(update_fields=["unpaid_amount", "edited"])


def reset_unpaid(m):
    """Grąžinti apskaičiuotas neišmokėtas sumas (ranka įvestos pamirštamos)."""
    _editable(m)
    calc = ((m.summary or {}).get("unpaid_calc") or {}).get("people") or {}
    for p in m.people.all():
        x = calc.get(p.person_code)
        p.edited = [k for k in (p.edited or []) if k != "unpaid_amount"]
        p.unpaid_amount = (ZERO if _settled(p, m.du_start) else _unpaid_of(p, x)) if x else None
        p.save(update_fields=["unpaid_amount", "edited"])


def update_person(m, pid, data):
    _editable(m)
    p = m.people.get(id=pid)
    edited = set(p.edited or [])
    for k in EDITABLE:
        if k in data:
            v = data[k]
            if k in DECIMAL_FIELDS:
                v = Decimal(str(v).replace(",", ".")) if v not in (None, "") else (Decimal("40") if k == "weekly_hours" else None)
            if k in DATE_FIELDS:
                v = date.fromisoformat(str(v)[:10]) if v else None
            if k == "annual_leave_days":
                v = int(v or 20)
            if k == "summed_period_months":
                v = int(v) if v not in (None, "") else None
            if k == "summed_paid_overtime" and v is None:
                v = Decimal("0")
            if k == "week_hours":
                v = _clean_week(v)
                if v:
                    p.weekly_hours = sum(v, ZERO)
                    edited.add("weekly_hours")
                v = [str(x) for x in v] if v else None
                if v:
                    p.day_rules = None                      # savaitės grafikas vietoj mėnesio dienų
            if k == "day_rules":
                from ..day_rules import clean, weekly_hours
                v = clean(v)
                if v:
                    p.weekly_hours = weekly_hours(v)         # mėn. valandos x 12 / 52
                    p.week_hours = None
                    edited.add("weekly_hours")
            if k == "vdu_months":
                v = _clean_vdu_months(v)
            if k == "grindys_exempt_reason":
                v = v or None
                if v not in (None, "other_employer", "pension", "under_24", "participation", "childcare"):
                    raise ValueError("Neteisinga minimalių įmokų išimties priežastis")
            if k == "gender" and v not in ("M", "F"):
                v = ""
            if k == "email":
                v = check_email(v)
            if k == "phone":
                v = check_phone(v)
            setattr(p, k, v)
            edited.add(k)
    if "weekly_hours" in data and "week_hours" not in data and "day_rules" not in data and (p.week_hours or p.day_rules):
        p.week_hours = None                          # pakeista savaitės norma -> tolygiai Pr–Pn
        p.day_rules = None
    if p.npd_mode in ("d30_55", "d0_25") and not p.has_disability:   # NPD su dalyvumo lygiu -> dalyvumo lygis nustatytas
        p.has_disability = True
        edited.add("has_disability")
    if "lpk_code" in data and data["lpk_code"] and not data.get("position_name"):
        from ..lpk import get, short_title
        prof = get(data["lpk_code"])
        if prof:
            p.position_name = short_title(prof["name"])
            p.lpk4 = data["lpk_code"][:4]
    calc = (m.summary or {}).get("unpaid_calc") or {}
    if calc.get("last_missing") and {"base_amount", "pay_form", "npd_mode", "pension", "employed"} & set(data):
        x = (calc.get("people") or {}).get(p.person_code)
        if not x or x.get("estimated"):                 # apytikslė neišmokėta - pagal naują algą
            nx = _estimate_x(p, m.du_start, (x or {}).get("recent")) if p.employed else None
            calc.setdefault("people", {})
            if nx:
                calc["people"][p.person_code] = nx
            else:
                calc["people"].pop(p.person_code, None)
            m.save(update_fields=["summary", "updated_at"])
            if "unpaid_amount" not in edited:
                p.unpaid_amount = _unpaid_of(p, nx, edited) if nx else None
    if {"advance_amount", "pay_once_a_month", "employed"} & set(data) and "unpaid_amount" not in edited:
        x = (((m.summary or {}).get("unpaid_calc") or {}).get("people") or {}).get(p.person_code)
        if x:                                       # pakeistas avansas / išėjo -> neišmokėta perėjimo dienai
            p.unpaid_amount = ZERO if _settled(p, m.du_start) else _unpaid_of(p, x, edited)
    p.edited = sorted(edited)
    p.save()
    if p.employee_id:
        sync_employee(m, p, set(data))
    return p


@transaction.atomic
def sync_employee(m, p, fields):
    """Vienas duomenų šaltinis: pakeitimai perėjime iškart įrašomi į darbuotojo kortelę ir sutartį (DU modulis)."""
    from docscanner_app.models import Position
    from ..services import ensure_position_group, refresh_auto_ranges
    e = p.employee
    if fields & {"first_name", "last_name"}:
        e.first_name, e.last_name = p.first_name or e.first_name, p.last_name or e.last_name
        e.save(update_fields=["first_name", "last_name", "updated_at"])
    if "employed" in fields or "include" in fields:
        working = p.employed and p.include
        if not working and e.status == "active":
            e.status = "dismissed"
            e.save(update_fields=["status", "updated_at"])
            e.contracts.filter(status="active").update(status="terminated",
                                                       termination_date=p.end_date or timezone.localdate())
        elif working and e.status != "active":
            e.status = "active"
            e.save(update_fields=["status", "updated_at"])
            c = e.contracts.order_by("-start_date").first()
            if c:
                c.status, c.termination_date = "active", None
                c.save(update_fields=["status", "termination_date"])
    c = e.contracts.filter(status="active").order_by("-start_date").first()
    if c is None:
        return
    t = max(list(c.terms.all()), key=lambda x: x.valid_from, default=None)
    if "work_time_mode" in fields:
        c.work_time_mode = p.work_time_mode or "01"
        c.save(update_fields=["work_time_mode"])
    if t is None:
        return
    changed = []
    if "work_time_mode" in fields:
        t.work_regime = "summed" if p.work_time_mode == "02" else "standard"
        changed.append("work_regime")
    if fields & {"weekly_hours", "week_hours", "day_rules"}:
        t.workload = ((p.weekly_hours or Decimal("40")) / (t.full_time_hours or Decimal("40"))).quantize(Decimal("0.0001"))
        changed.append("workload")
    if fields & {"weekly_hours", "week_hours", "day_rules", "work_time_mode"} and hasattr(t, "day_rules"):
        summed = p.work_time_mode == "02"
        t.day_rules = None if summed else (p.day_rules or None)
        t.week_hours = None if summed or p.day_rules else ([float(x) for x in p.week_hours] if p.week_hours else None)
        changed += ["day_rules", "week_hours"]
    if fields & {"lpk_code", "lpk4", "position_name"} and (p.lpk_code or p.position_name):
        pos, _ = Position.objects.get_or_create(company=m.company, name=(p.position_name or p.lpk_code)[:150],
                                                defaults={"lpk_code": (p.lpk_code or p.lpk4)[:6]})
        t.position = pos
        changed.append("position")
    if changed:
        t.save(update_fields=changed)
        ensure_position_group(t)
    if "base_amount" in fields and p.base_amount:
        t.base_amount = p.base_amount
        t.save(update_fields=["base_amount"])
        refresh_auto_ranges(m.company)


@transaction.atomic
def reset(m):
    """Pradėti iš naujo: ataskaitos, sąrašas ir šio perėjimo sukurti darbuotojai be DU skaičiavimų."""
    from docscanner_app.models import (Employee, PayrollDeclaration, PayrollEmployeeResult, PayrollHistoryMonth,
                                       Position, PositionGroup)
    if m.status == "confirmed":
        raise ValueError("Pilnas DU perėjimas patvirtintas - pirmiausia atšaukite")
    if _kind(m) == "resume":                          # po pertraukos: darbuotojai jau DokSkene - jų netrinam
        m.files.all().delete()
        m.people.all().delete()
        m.other_payments.all().delete()
        m.summary = {}
        m.save(update_fields=["summary", "updated_at"])
        return m
    ids = [i for i in m.people.values_list("employee_id", flat=True) if i]
    used = set(PayrollEmployeeResult.objects.filter(employee_id__in=ids).values_list("employee_id", flat=True))
    PayrollHistoryMonth.objects.filter(employee_id__in=ids).exclude(employee_id__in=used).delete()
    Employee.objects.filter(id__in=[i for i in ids if i not in used]).delete()
    Position.objects.filter(company=m.company, contractterms__isnull=True).delete()
    PositionGroup.objects.filter(company=m.company, positions__isnull=True).delete()
    PayrollDeclaration.objects.filter(company=m.company, form="SDUP", meta__source="s50").delete()
    m.files.all().delete()
    m.people.all().delete()
    m.other_payments.all().delete()
    m.status, m.summary = "draft", {}
    m.save(update_fields=["status", "summary", "updated_at"])
    return m


# ============================================================
# Patvirtinimas
# ============================================================

# ============================================================
# VDU iš Sodros duomenų (kai VDU iš senos programos neįvestas)
# ============================================================

VDU_HIGH, VDU_LOW = Decimal("1.01"), Decimal("0.99")   # mėnesio pajamos vs alga (pagal dirbtą dalį mėnesio) - net mažas skirtumas
VDU_HIGH_NOBASE, VDU_LOW_NOBASE = Decimal("1.05"), Decimal("0.95")   # be algos - lyginama su kitų mėnesių vidurkiu
MONTHS_GEN = ("sausio", "vasario", "kovo", "balandžio", "gegužės", "birželio", "liepos", "rugpjūčio", "rugsėjo",
              "spalio", "lapkričio", "gruodžio")


def _clean_vdu_months(v):
    """
    VDU pagal mėnesius - buhalterio įvesti duomenys vietoj apskaičiuotų iš Sodros:
    {"2026-09": {"income": "1540", "days": "22"}} - uždarbis ir dirbtos dienos (valandos) iš senos programos;
    {"2026-09": {"rate": "79,50"}} - senas formatas (mėnesio VDU €/d.); {"2026-08": {"ok": true}} - patikrinta, tinka.
    """
    if not isinstance(v, dict):
        return None
    out = {}
    for ym, row in v.items():
        if not re.match(r"^\d{4}-\d{2}$", str(ym)) or not isinstance(row, dict):
            continue
        clean = {}
        x = row.get("rate")
        if x not in (None, ""):
            try:
                d = Decimal(str(x).replace(",", ".").replace(" ", ""))
            except ArithmeticError:
                raise ValueError(f"{ym}: neteisingas skaičius „{x}“")
            if d <= 0 or d > Decimal("9999"):
                raise ValueError(f"{ym}: neteisingas VDU „{x}“")
            clean["rate"] = str(d.quantize(Decimal("0.01")))
        for key, top in (("income", Decimal("999999")), ("days", Decimal("31")), ("hours", Decimal("744"))):
            x = row.get(key)
            if x in (None, ""):
                continue
            try:
                d = Decimal(str(x).replace(",", ".").replace(" ", ""))
            except ArithmeticError:
                raise ValueError(f"{ym}: neteisingas skaičius „{x}“")
            if d < 0 or d > top:
                raise ValueError(f"{ym}: neteisinga reikšmė „{x}“")
            clean[key] = str(d.quantize(Decimal("0.01")))
        if "income" in clean:
            clean.pop("rate", None)                       # uždarbis + dienos pakeičia seną €/d. įrašą
        if row.get("ok"):
            clean["ok"] = True
        if clean:
            out[str(ym)] = clean
    return out or None


def _vdu_window(m):
    """VDU laikotarpis: 3 kalendoriniai mėnesiai iki DU pradžios DokSkene."""
    s = m.du_start
    y, mo = _month_add(s.year, s.month, -3)
    return date(y, mo, 1), s - timedelta(days=1)


def _vdu_inputs(r, m):
    """Analizės metu: kiekvienam darbuotojui - VDU laikotarpio pajamos (S50/SAM), nebuvimai (S4/9-SD/12-SD), liga (S15)."""
    a, b = _vdu_window(m)
    out = {}
    for code, e in r.employees.items():
        codes = {code}
        if e.sd_series and e.sd_number:
            codes.add(f"SD{e.sd_series}{e.sd_number}")             # užsienietis - S15 gali būti su SD numeriu
        out[code] = {
            "income": {f"{y}-{mo:02d}": str(v) for (y, mo), v in e.income.items() if a <= date(y, mo, 1) <= b},
            "off": [[x[1].isoformat(), x[2].isoformat(), x[0]] for x in (e.absences or [])
                    if x[1] and x[2] and x[2] >= a and x[1] <= b],
            "sick": sorted([c["start"].isoformat(), c["end"].isoformat(), c.get("kind") or "", c.get("reason") or ""]
                           for c in r.s15 if c["person"].code in codes
                           and c["end"] >= a - timedelta(days=31) and c["start"] <= b),
        }
    return out


def _person_week(p):
    """Darbo valandos Pr..Sk: pagal įvestą savaitės grafiką arba tolygiai Pr–Pn (arba mėnesio dienų taisyklės)."""
    if getattr(p, "day_rules", None) and getattr(p, "work_time_mode", "01") != "02":
        from ..day_rules import RuleWeek
        return RuleWeek(p.day_rules)
    try:
        w = _clean_week(getattr(p, "week_hours", None))
    except ValueError:
        w = None
    if w:
        return w
    per_day = (Decimal(str(p.weekly_hours)) / 5) if p.weekly_hours else Decimal("8")
    return [per_day] * 5 + [ZERO, ZERO]


def _dates(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def vdu_auto(m, p):
    """
    VDU iš Sodros duomenų: pajamos (S50) / darbo dienos (val.) pagal grafiką, neįskaitant ligos (S15) ir
    nebuvimų (S4 / 9-SD / 12-SD). Darbdavio mokama ligos išmoka už 2 d. į S50 nepatenka (Sodros įmokomis
    neapmokestinama) - atimti nereikia.
    Grąžina {value, unit, status: ok|check, months, flags} arba None (VDU nereikia arba nėra duomenų).
    """
    from ..work_calendar import is_holiday, is_pre_holiday
    data = ((m.summary or {}).get("vdu_inputs") or {}).get(p.person_code)
    a, b = _vdu_window(m)
    if data is None or (p.start_date and p.start_date > b) or (p.end_date and p.end_date < m.du_start):
        return None
    hourly = getattr(p, "work_time_mode", "01") == "02" or p.pay_form == "hourly"
    week = _person_week(p)

    from ..work_calendar import base_hours, scheduled_hours

    def day_units(d):
        # savaitės grafikas arba mėnesio dienos; šventė - 0, prieššventinė - 1 val. trumpiau
        if base_hours(week, d) <= 0 or (is_holiday(d) and not hasattr(week, "hours_on")):
            return ZERO
        return scheduled_hours(d, week) if hourly else Decimal("1")

    off, sick = {}, {}
    for s_, e_, kind in data.get("off") or []:
        for d in _dates(date.fromisoformat(s_), date.fromisoformat(e_)):
            off[d] = "vaiko priežiūros atostogos" if kind == "9-SD" else "nemokamos atostogos / nebuvimas"
    for s_, e_, kind, _reason in data.get("sick") or []:
        for d in _dates(date.fromisoformat(s_), date.fromisoformat(e_)):
            sick[d] = "nėštumo ir gimdymo atostogos" if kind == "NESP" else "liga"

    months, missing = [], []
    y, mo = a.year, a.month
    while date(y, mo, 1) <= b:
        first = date(y, mo, 1)
        last = date(*_month_add(y, mo, 1), 1) - timedelta(days=1)
        lo, hi = max(first, p.start_date or first), min(last, p.end_date or last)
        ym = f"{y}-{mo:02d}"
        if lo <= hi:
            units, norm, excluded, reasons = ZERO, ZERO, 0, {}
            days_n, hours_n = 0, ZERO                       # abu vienetai - DokSkenui (dienos ir valandinis VDU)
            for d in _dates(first, last):
                u = day_units(d)
                if u <= 0:
                    continue
                norm += u
                if not (lo <= d <= hi):
                    continue
                why = sick.get(d) or off.get(d)
                if why:
                    excluded += 1
                    reasons[why] = reasons.get(why, 0) + 1
                    continue
                units += u
                days_n += 1
                hours_n += scheduled_hours(d, week)
            inc = data["income"].get(ym)
            income = Decimal(inc) if inc is not None else None
            if income is None and units > 0:                # dirbo, bet pajamų nėra - trūksta S50 / SAM
                missing.append(ym)
            elif income is not None and income <= 0 and units > 0:
                # Sodroje 0 € - tą mėnesį nedirbo (nemokamos atostogos, nedarbingumas be S15 ir pan.):
                # dirbtų dienų nėra, į VDU mėnuo neįeina (ne 0 € / 22 d.)
                why = "pajamų Sodroje nėra – nedirbo"
                excluded += days_n
                reasons[why] = reasons.get(why, 0) + days_n
                units, days_n, hours_n = ZERO, 0, ZERO
            months.append({"ym": ym, "y": y, "mo": mo, "income": income,
                           "units": units, "norm": norm, "excluded": excluded, "reasons": reasons,
                           "days": days_n, "hours": hours_n, "partial": (lo, hi) != (first, last)})
        y, mo = _month_add(y, mo, 1)

    used = [x for x in months if x["income"] is not None and x["units"] > 0]
    total_units = sum((x["units"] for x in used), ZERO)
    for x in used:
        x["adj"] = x["income"]
        x["rate"] = x["adj"] / x["units"]

    base = Decimal(str(p.base_amount)) if p.base_amount not in (None, "") else None
    unit_word = "val." if hourly else "d."

    def months_out():
        return [{"ym": x["ym"], "income": str(x["income"]) if x["income"] is not None else None,
                 "units": str(_q(x["units"]) if hourly else int(x["units"])), "unit": unit_word,
                 "days": x["days"], "hours": str(_q(x["hours"])), "excluded": x["excluded"],
                 "flag": x.get("flag"),
                 "rate": str(_q(x["rate"])) if "rate" in x else None} for x in months]
    flags, notes = [], []

    # palyginimo bazė: alga, jei ją įvedė bukalteris; kitaip - pilnų (be nebuvimų) mėnesių pajamų mediana,
    # nes pasiūlyta alga gali būti paimta iš nepilnų mėnesių
    ref_base = base
    if "base_amount" not in (getattr(p, "edited", None) or []) and p.pay_form != "hourly":
        full = sorted(x["income"] for x in used if not x["excluded"] and not x["partial"])
        ref_base = full[len(full) // 2] if full else None
    elif "base_amount" not in (getattr(p, "edited", None) or []):
        ref_base = None                                  # valandinis įkainis nežinomas - lyginama su kitais mėnesiais

    def ratio(x, median):
        """Mėnesio pajamos / tikėtinos pajamos: alga x dirbta mėnesio dalis (val. įkainis x val.) arba kitų mėn. vidurkis."""
        if ref_base and ref_base > 0:
            if p.pay_form == "hourly":
                exp = ref_base * x["units"] if hourly else None
            else:
                exp = ref_base * x["units"] / x["norm"] if x["norm"] else None
            if exp:
                return x["adj"] / exp, VDU_HIGH, VDU_LOW
        return (x["rate"] / median if median else Decimal("1")), VDU_HIGH_NOBASE, VDU_LOW_NOBASE

    if used:
        value = _q(sum((x["adj"] for x in used), ZERO) / total_units)
        rates = sorted(x["rate"] for x in used)
        median = rates[len(rates) // 2]
        full_inc = [x["income"] for x in used if not x["excluded"] and not x["partial"]]
        # visi pilni mėnesiai su vienodomis pajamomis - nebuvimų nebuvo; skirtumas nuo algos = algos pakeitimas
        # (pvz. įvesta nauja alga nuo perėjimo), ne VDU klaida
        stable = len(full_inc) >= 2 and max(full_inc) - min(full_inc) <= max(full_inc) * Decimal("0.01")
        for x in used:
            if hourly:
                # valandinis atlygis / suminė: Sodroje tik pajamos, dirbtų valandų nėra - kalendoriaus norma tik spėjimas
                # (pvz. 1153 € / 176 val. = 6,55, nors dirbo 151 val. po 7,61) - valandas būtina patikrinti
                x["flag"] = (f"dirbtų valandų Sodroje nėra – paėmėme pagal kalendorių ({_q(x['units'])} val.). "
                             "Įrašykite faktiškai dirbtas valandas iš senos programos")
                flags.append(f"{x['ym']}: {x['flag']}")
                continue
            if stable and x["income"] in full_inc:
                continue
            k, hi_k, lo_k = ratio(x, median)
            pct = int(((k - 1) * 100).quantize(Decimal("1")))
            if k > hi_k:
                x["flag"] = (f"pajamos {pct:+d} % didesnės nei įprastai – premija, viršvalandžiai ar atostoginiai? "
                             "Patikrinkite šio mėnesio VDU senoje programoje")
            elif k < lo_k:
                x["flag"] = (f"pajamos {pct:+d} % mažesnės nei įprastai – nemokamos atostogos, prastova ar pravaikštos? "
                             "Patikrinkite šio mėnesio VDU senoje programoje")
            if x.get("flag"):
                flags.append(f"{x['ym']}: {x['flag']}")

    else:
        # 3 mėn. nedirbo (liga, vaiko priežiūra) - VDU pagal pareiginę algą
        last_norm = months[-1]["norm"] if months else ZERO
        if base is None:
            return {"value": None, "unit": "hour" if hourly else "day", "status": "check", "months": months_out(),
                    "flags": ["Nėra duomenų VDU apskaičiuoti iš Sodros ataskaitų"], "notes": []}
        value = _q(base if p.pay_form == "hourly" else (base / last_norm if last_norm else ZERO))
        notes.append("Per 3 mėnesius nedirbo – VDU apskaičiuotas pagal pareiginę algą")
    last_ym = f"{b.year}-{b.month:02d}"
    for x in months:
        if x["reasons"]:
            notes.append(f"{MONTHS_GEN[x['mo'] - 1].capitalize()} neįskaičiuota: "
                         + ", ".join(f"{k} {v} d." for k, v in x["reasons"].items()))
    for ym in missing:
        if ym == last_ym and used:
            notes.append(f"{ym}: Sodroje dar nėra (SAM teikiamas iki kito mėn. 15 d.) – VDU apskaičiuotas iš ankstesnių "
                         f"mėnesių. Įkėlus naują S50 – perskaičiuosime")
        else:
            flags.append(f"{ym}: nėra pajamų duomenų (S50 ar SAM)")
        for x in months:
            if x["ym"] == ym:
                x["flag"] = "Sodroje šio mėnesio pajamų nėra – įveskite uždarbį iš senos programos"
    if p.start_date and p.start_date > a:
        notes.append(f"Dirba nuo {p.start_date} – VDU už dirbtą laiką")
    return {
        "value": str(value), "unit": "hour" if hourly else "day", "status": "check" if flags else "ok",
        "flags": flags, "notes": notes,
        "months": months_out(),
    }


def vdu_state(m, p):
    """
    VDU perėjimui pagal mėnesius: kiekvieno iš 3 mėn. VDU (€/d. arba €/val.) - apskaičiuotas iš Sodros
    (pajamos / darbo dienos pagal kalendorių, be ligos ir nebuvimų) arba įvestas buhalterio (vdu_months).
    Dienos (valandos) imamos automatiškai - jos reikalingos tik mėnesiams sujungti (pirmi 3 mėn. DokSkene).
    Neaiškus mėnuo pažymimas - prašome patikrinti, bet perėjimo neblokuojame.
    Grąžina vdu_auto + {rows, effective, effective_unit, check, check_count, reasons} arba None (VDU nereikia).
    """
    a = vdu_auto(m, p)
    if a is None:
        return None
    edits = getattr(p, "vdu_months", None) or {}
    unit = a["unit"]
    hourly_pay = p.pay_form == "hourly" or getattr(p, "work_time_mode", "01") == "02"
    reasons = []
    if p.pay_form == "hourly":
        reasons.append("Valandinis atlygis – Sodra nemato, kiek valandų dirbta. Patikrinkite kiekvieno mėnesio VDU senoje programoje")
    elif getattr(p, "work_time_mode", "01") == "02":
        reasons.append("Suminė apskaita – Sodra nemato faktiškai dirbtų valandų. Patikrinkite kiekvieno mėnesio VDU senoje programoje")
    else:
        hint = ((m.summary or {}).get("summed_hint") or {}).get(p.person_code)
        if hint:
            reasons.append(f"Galbūt suminė apskaita: {hint}. Jei taip – perjunkite į suminę")

    rows, tot_inc, tot_units, check_count = [], ZERO, ZERO, 0
    gap = {f"{y}-{mo:02d}" for y, mo in resume_gap(m)} if _kind(m) == "resume" else None
    if gap is not None and any(x["ym"] not in gap for x in a["months"]):
        a = dict(a, notes=list(a.get("notes") or []) + ["Kiti VDU mėnesiai – iš DokSkenas skaičiavimų"])
    for x in a["months"]:
        if gap is not None and x["ym"] not in gap:
            continue                                  # DokSkenas mėnuo - VDU iš DokSkenas
        e = edits.get(x["ym"]) or {}
        a_days, a_hours = Decimal(x["days"]), Decimal(x["hours"])
        a_units = a_hours if unit == "hour" else a_days
        days = Decimal(e["days"]) if "days" in e else a_days
        if "hours" in e:
            hours = Decimal(e["hours"])
        elif "days" in e and a_days > 0:
            hours = _q(a_hours * days / a_days)          # pakeistos tik dienos - valandos proporcingai
        else:
            hours = a_hours
        units = hours if unit == "hour" else days
        sodra_rate = (Decimal(x["income"]) / a_units) if x["income"] is not None and a_units > 0 else None
        if "income" in e:
            rate = (Decimal(e["income"]) / units) if units > 0 else None
        elif "rate" in e:
            rate = Decimal(e["rate"])
        elif ("days" in e or "hours" in e) and x["income"] is not None:
            rate = (Decimal(x["income"]) / units) if units > 0 else None
        else:
            rate = sodra_rate
        edited = any(k in e for k in ("rate", "income", "days", "hours"))
        touched = bool(e.get("ok") or edited)
        flag = None
        if not touched and units > 0:
            if x.get("flag"):
                flag = x["flag"]
            elif x["income"] is None:
                flag = "Sodroje šio mėnesio pajamų nėra – įveskite mėnesio bruto (be atostoginių ir ligos) ir dirbtas dienas iš senos programos"
            elif hourly_pay:
                flag = "VDU apskaičiuotas pagal valandas be viršvalandžių – patikrinkite senoje programoje"
        auto_flag = x.get("flag") or ("Sodroje šio mėnesio pajamų nėra" if x["income"] is None and units > 0 else None)
        if flag:
            check_count += 1
        inc = rate * units if rate is not None else None
        rows.append({"ym": x["ym"], "rate": str(_q(rate)) if rate is not None else None,
                     "sodra_rate": str(_q(sodra_rate)) if sodra_rate is not None else None,
                     "sodra_income": x["income"], "units": str(_q(units)), "days": str(days), "hours": str(_q(hours)),
                     "income": str(_q(inc)) if inc is not None else None, "excluded": x["excluded"],
                     "auto_days": str(a_days), "auto_hours": str(_q(a_hours)),
                     "edited": edited, "ok": bool(e.get("ok")), "flag": flag, "auto_flag": auto_flag})
        if inc is not None and units > 0:
            tot_inc += inc
            tot_units += units

    eff = (tot_inc / tot_units) if tot_units > 0 else None
    legacy = getattr(p, "vdu_override", None)               # įvesta Excel šablone (VDU iš senos programos)
    if legacy not in (None, "") and not edits:
        eff = Decimal(str(legacy))
    if eff is None and a.get("value"):
        eff = Decimal(a["value"])
    return dict(a, rows=rows, effective=str(_q(eff)) if eff else None, effective_unit=unit,
                legacy=str(legacy) if legacy not in (None, "") and not edits else None,
                check=bool(check_count), check_count=check_count, reasons=reasons)


def _worked(y, mo, workload=Decimal("1")):
    from ..work_calendar import STANDARD_WEEK, month_norm
    n = month_norm(y, mo, STANDARD_WEEK, workload)
    return n.work_days, n.hours


def _worked_from(y, mo, start=None, end=None):
    """Darbo dienos / valandos pagal standartinį kalendorių - tik ta mėnesio dalis, kai darbuotojas dirbo."""
    from ..services import month_bounds
    first, last = month_bounds(y, mo)
    a = max(first, start) if start else first
    b = min(last, end) if end else last
    if (a, b) == (first, last):
        return _worked(y, mo)
    days = _workdays(a, b) if a <= b else 0
    return days, Decimal(days * 8)


def _apply_vdu_months(m, p, e):
    """
    VDU pagal mėnesius (Sodros duomenys arba buhalterio įvesti) -> PayrollHistoryMonth.vdu_*:
    pirmus 3 mėn. DokSkene VDU skaičiuojamas iš tikrų mėnesių sumų (ne „vienas VDU x dienos“).
    Įvestas vienas VDU iš senos programos (vdu_override) - paliekama kaip buvo.
    """
    from docscanner_app.models import PayrollHistoryMonth
    st = vdu_state(m, p)
    if not st or st["legacy"] or not hasattr(PayrollHistoryMonth, "vdu_income"):
        return                                        # vienas VDU iš Excel (senos programos) - VDU x dienos (kaip buvo)
    gap = {f"{y}-{mo:02d}" for y, mo in resume_gap(m)} if _kind(m) == "resume" else None
    for x in st["rows"]:
        if gap is not None and x["ym"] not in gap:
            continue                                  # DokSkenas mėnuo - VDU iš DokSkenas skaičiavimų
        units = Decimal(x["units"])
        if x.get("income") is None or units <= 0:
            continue
        y, mo = int(x["ym"][:4]), int(x["ym"][5:7])
        vals = {"vdu_income": Decimal(x["income"]), "vdu_days": int(Decimal(x["days"])), "vdu_hours": Decimal(x["hours"])}
        if hasattr(PayrollHistoryMonth, "vdu_meta"):         # kortelei: iš kur VDU ir ar buvo įspėjimas
            vals["vdu_meta"] = {k: v for k, v in (("manual", x["rate"] if x["edited"] else None),
                                                  ("flag", x["auto_flag"]), ("ok", x["ok"] or None)) if v}
        n = PayrollHistoryMonth.objects.filter(employee=e, year=y, month=mo).update(**vals)
        if not n:                                     # Sodroje mėnesio nėra, uždarbis įvestas ranka
            wd, wh = _worked_from(y, mo, p.start_date, p.end_date)
            PayrollHistoryMonth.objects.create(employee=e, company=m.company, year=y, month=mo, income=ZERO,
                                               paid_year=y, paid_month=mo, worked_days=wd, worked_hours=wh,
                                               source="vdu", **vals)


def _extra_for(m, code, year, before):
    """Šiam darbuotojui priskirtos išmokos be Sodros (ligos dienos ir kt.), išmokėtos year m. iki before -> (suma, GPM).
    GPM312 jos eina atskiromis eilutėmis (03 / 01), todėl į istorijos mėnesių GPM nedalinamos."""
    items = (m.summary or {}).get("sick_pay") or []
    paid = {it["ym"]: (int(it["paid"][:4]), int(it["paid"][5:7])) for it in items}
    amt = gpm = ZERO
    for ym, rows in sick_pay_rows(m, items).items():
        k = paid.get(ym)
        if not k or k[0] != year or k >= before:
            continue
        for c, kind, a in rows:
            if c == code:
                amt += a
                gpm += _q(a * (Decimal("0.15") if kind == "sick" else Decimal("0.20")))
    return amt, gpm


def _apply_gpm_ytd(m, p, e, late=frozenset()):
    """
    GPM iš senos programos (išmokėta nuo sausio 1 d. iki perėjimo, kaip GPM312) - paskirstomas pagal pajamas.
    Pagal IŠMOKĖJIMO mėnesį: sausį išmokėtas praėjusių metų gruodžio DU įeina, gruodį išmokamas lapkričio - ne.
    """
    from docscanner_app.models import PayrollHistoryMonth
    total = getattr(p, "gpm_ytd", None)
    if total is None:
        return
    s = m.du_start
    rows = [h for h in PayrollHistoryMonth.objects.filter(employee=e).order_by("year", "month")
            if (getattr(h, "paid_year", None) or h.year) == s.year
            and ((getattr(h, "paid_year", None) or h.year), (getattr(h, "paid_month", None) or h.month)) < (s.year, s.month)]
    if _kind(m) == "resume":                          # po pertraukos - tik pertraukos mėnesiai
        g = set(resume_gap(m))
        rows = [h for h in rows if (h.year, h.month) in g]
    rows = [h for h in rows if (h.year, h.month) not in late]   # neišmokėti - GPM bus išskaičiuotas DokSkene
    income = sum((h.income for h in rows), ZERO)
    if not income:
        return
    # įvestas GPM nuo sausio apima ir priskirtas išmokas be Sodros - jų GPM GPM312 eina atskirai, todėl atimamas
    total = max(Decimal(total) - _extra_for(m, p.person_code, s.year, (s.year, s.month))[1], ZERO)
    left = Decimal(total)
    for i, h in enumerate(rows):
        g = left if i == len(rows) - 1 else _q(Decimal(total) * h.income / income)
        left -= g
        h.gpm = g
        h.save(update_fields=["gpm"])


def _employee_for(m, p):
    from docscanner_app.models import ContractTerms, Employee, EmploymentContract, Position
    gone = not p.employed
    foreign = is_foreign_key(p.person_code)
    emp_fields = {f.name for f in Employee._meta.get_fields()}
    if foreign:
        e = Employee.objects.filter(company=m.company, sd_series=p.sd_series, sd_number=p.sd_number).first()
    else:
        e = Employee.objects.filter(company=m.company, personal_code=p.person_code).first()
    if e is None:
        extra = {}
        if foreign:
            extra = {k: v for k, v in (("is_foreigner", True), ("birth_date", p.birth_date), ("gender", p.gender))
                     if k in emp_fields}
        e = Employee.objects.create(
            company=m.company, first_name=p.first_name, last_name=p.last_name, personal_code="" if foreign else p.person_code,
            **extra,
            sd_series=p.sd_series, sd_number=p.sd_number, npd_mode=p.npd_mode, pension_accumulation=p.pension,
            single_parent=p.single_parent, iban=p.iban, email=p.email, phone=p.phone,
            has_disability=getattr(p, "has_disability", False), status="dismissed" if gone else "active",
            pay_once_a_month=getattr(p, "pay_once_a_month", False),
            advance_amount=None if getattr(p, "pay_once_a_month", False) else getattr(p, "advance_amount", None))
    _apply_opening(m, p, e)
    if hasattr(p, "grindys_exempt_reason") and getattr(p, "grindys_exempt_reason", None) != e.grindys_exempt_reason \
            and (getattr(p, "grindys_exempt_reason", None) or "grindys_exempt_reason" in (p.edited or [])):
        e.grindys_exempt_reason = p.grindys_exempt_reason or None   # Sodros minimalių įmokų išimtis
        e.save(update_fields=["grindys_exempt_reason", "updated_at"])
    if e.contracts.exists() and getattr(p, "work_time_mode", "") and m.mode == "sdup":
        e.contracts.filter(status="active").update(work_time_mode=p.work_time_mode)
    if e.contracts.exists():
        c0 = e.contracts.filter(status="active").order_by("-start_date").first()
        if c0:
            _apply_summed(m, p, c0)
    if _kind(m) == "resume" and e.contracts.exists():
        _resume_apply(m, p, e)
    if not e.contracts.exists():
        _create_contract(m, p, e)
    return e


def _create_contract(m, p, e):
    from docscanner_app.models import ContractTerms, EmploymentContract, Position
    gone = not p.employed
    if True:
        start = p.start_date or date(m.du_start.year, 1, 1)
        c = EmploymentContract.objects.create(
            employee=e, start_date=start, signed_date=start, sodra_contract_type=p.contract_type or "01",
            work_time_mode=getattr(p, "work_time_mode", "") or ("02" if p.work_regime == "summed" else "01"),
            annual_leave_days=p.annual_leave_days or 20, status="terminated" if gone else "active",
            termination_date=(p.end_date or m.du_start - timedelta(days=1)) if gone else None)
        pos = None
        code, name = p.lpk_code, p.position_name
        if not (code or name) and p.lpk4:
            # tik profesijų grupė (S29 / 1-SD): pareigos = LPK grupės pavadinimas, kodas 4 skaitmenų
            from ..lpk import all_professions
            code = p.lpk4
            name = next((x["group_name"] for x in all_professions() if x["group_code"] == p.lpk4), p.lpk4)
        if code and not name:
            from ..lpk import get, short_title
            prof = get(code)
            name = short_title(prof["name"]) if prof else code
        if code or name:
            pos, _ = Position.objects.get_or_create(company=m.company, name=name[:150], defaults={"lpk_code": code[:6]})
        hours = p.weekly_hours or Decimal("40")
        _apply_summed(m, p, c)
        summed = getattr(p, "work_time_mode", "") == "02"
        week = {}
        if getattr(p, "day_rules", None) and not summed:
            week = {"day_rules": p.day_rules}                                  # tam tikromis mėnesio dienomis
        elif p.week_hours and not summed and "week_hours" in {f.name for f in ContractTerms._meta.get_fields()}:
            week = {"week_hours": [float(x) for x in p.week_hours]}          # faktinės valandos Pr–S (kaip kortelėje)
        ContractTerms.objects.create(contract=c, valid_from=start, position=pos, pay_form=p.pay_form or "monthly",
                                     base_amount=p.base_amount or ZERO, workload=(hours / Decimal("40")).quantize(Decimal("0.0001")),
                                     full_time_hours=Decimal("40"), **week,
                                     work_regime="summed" if summed else (p.work_regime or "standard"))
    return c


def _apply_opening(m, p, e):
    """VDU iš senos programos, dalyvumas, vaikai (perėjimo metu)."""
    from docscanner_app.models import EmployeeChild
    changed = []
    if getattr(p, "has_disability", False) != e.has_disability:
        e.has_disability = p.has_disability
        changed.append("has_disability")
    st = vdu_state(m, p)                              # Sodros / senos programos / pagal mėnesius
    vdu = Decimal(st["effective"]) if st and st.get("effective") else None
    if vdu:
        mode = getattr(p, "work_time_mode", "01")
        e.opening_vdu = vdu
        e.opening_vdu_unit = "hour" if (mode == "02" or p.pay_form == "hourly") else "day"
        y, mo = _month_add(m.du_start.year, m.du_start.month, 3)
        e.opening_vdu_until = date(y, mo, 1)
        changed += ["opening_vdu", "opening_vdu_unit", "opening_vdu_until"]
    if changed:
        e.save(update_fields=changed + ["updated_at"])
    for ch in getattr(p, "children", None) or []:
        try:
            bd = date.fromisoformat(str(ch.get("birth_date"))[:10])
        except (TypeError, ValueError):
            continue
        EmployeeChild.objects.get_or_create(employee=e, birth_date=bd,
                                            defaults={"first_name": (ch.get("first_name") or "")[:68]})


def summed_default_start(m):
    """Įmonės apskaitinio laikotarpio, į kurį patenka DU pradžia, pirmoji diena."""
    from ..roster.period import period_bounds
    from ..services import _settings
    st = _settings(m.company)
    (y, mo), _ = period_bounds(m.du_start.year, m.du_start.month, st.summed_period_months or 3, st.summed_period_anchor or 1)
    return date(y, mo, 1)


TRANSITION_KINDS = {"vacation": "vacation_prepaid", "sick": "sick", "childcare": "childcare", "maternity": "maternity",
                    "paternity": "paternity", "unpaid": "unpaid"}


def _transition_absence(m, p, e):
    """Nebuvimas, kuris tęsiasi perėjimo dieną: įrašomas nuo DU pradžios, jau apmokėtas ankstesnėje programoje."""
    from docscanner_app.models import AbsenceEvent
    kind = TRANSITION_KINDS.get(getattr(p, "transition_state", "work") or "work")
    until = getattr(p, "transition_until", None)
    if not kind or not until or until < m.du_start or not p.employed:
        return
    if AbsenceEvent.objects.filter(employee=e, start_date__lte=until, end_date__gte=m.du_start).exists():
        return
    note = "Perkelta iš ankstesnės programos"
    start, employer = m.du_start, False
    since = getattr(p, "transition_from", None)
    if since:
        note += f"; prasidėjo {since.isoformat()}"
    if kind == "vacation_prepaid" and p.vacation_prepaid_amount:
        note += f"; atostoginiai už šias dienas jau išmokėti ({p.vacation_prepaid_amount} €)"
    if kind == "sick" and since and since <= m.du_start:
        # liga įrašoma nuo tikrosios pradžios: jei 2-a ligos diena = DU pradžia, ją apmoka DokSkenas (LIG),
        # o NP-SD2 pranešime nurodoma ir ankstesnėje programoje išmokėta suma
        start, employer = since, True
        if p.vacation_prepaid_amount:
            note += f"; ligos išmoka iš darbdavio lėšų ankstesnėje programoje {p.vacation_prepaid_amount} €"
    AbsenceEvent.objects.create(
        employee=e, kind=kind, start_date=start, end_date=until, status="approved", source="manual",
        employer_pays_first_days=employer, comment=note[:255],
        prepaid_amount=p.vacation_prepaid_amount if kind in ("vacation_prepaid", "sick") else None)


def _apply_summed(m, p, c):
    """Suminė apskaita: darbuotojo laikotarpis ir perkeltas einamojo laikotarpio likutis."""
    if getattr(p, "work_time_mode", "01") != "02":
        return
    months = p.summed_period_months or None
    start = p.summed_period_start or summed_default_start(m)
    changed = []
    if months:
        c.summed_period_months = months
        changed.append("summed_period_months")
    if p.summed_period_start:
        c.summed_period_anchor = start.month
        changed.append("summed_period_anchor")
    if start and start < m.du_start and (p.summed_worked_hours is not None or p.summed_absence_hours is not None):
        c.summed_opening = {"start": start.isoformat(), "until": m.du_start.isoformat(),
                            "worked": str(p.summed_worked_hours or 0), "absence": str(p.summed_absence_hours or 0),
                            "paid_ot": str(p.summed_paid_overtime or 0)}
        changed.append("summed_opening")
    if changed:
        c.save(update_fields=changed)


def _je(m, user, entry_date, number, desc, lines):
    """lines: [(side, account, amount, employee_id)]"""
    from docscanner_app.models import JournalEntry, JournalEntryLine
    from docscanner_app.utils.journal_generators import finalize_journal_entry
    from ..services import ACCOUNT_NAMES
    lines = [l for l in lines if l[2] and l[2] > 0]
    if not lines:
        return None
    je = JournalEntry.objects.create(
        user=user, company_profile=m.company, source_type=JournalEntry.SOURCE_PAYROLL, entry_date=entry_date,
        period=entry_date.replace(day=1), document_number=number, description=desc, currency="EUR",
        status=JournalEntry.STATUS_POSTED)
    JournalEntryLine.objects.bulk_create([
        JournalEntryLine(entry=je, side=side, account_code=acc, account_name=ACCOUNT_NAMES.get(acc, ""),
                         amount=_q(amt), description=desc[:255], sort_order=i, employee_id=emp)
        for i, (side, acc, amt, emp) in enumerate(lines)])
    finalize_journal_entry(je)
    return je


@transaction.atomic
def confirm(m, user, strict=True):
    from docscanner_app.models import JournalEntryLine, PayrollHistoryMonth
    from ..payments import _create
    from ..services import _settings, set_vacation_balance
    _editable(m)
    r = _reconstruct(m)
    if not m.people.filter(include=True).exists():
        raise ValueError("Nėra darbuotojų - įkelkite ataskaitas, Excel šabloną arba pridėkite rankiniu būdu")
    problems = []
    for p in (m.people.filter(include=True, employed=True) if strict else []):   # perskaičiuojant - darbuotojai jau sukurti
        mid = (p.work_time_mode == "02" and (p.summed_period_start or summed_default_start(m)) < m.du_start)
        foreign = is_foreign_key(p.person_code)
        miss = [n for n, ok in (("profesija", p.lpk_code), ("darbo pradžia", p.start_date), ("alga", p.base_amount),
                                ("atostogų likutis", p.vacation_balance is not None),
                                ("gimimo data", not foreign or p.birth_date), ("lytis", not foreign or p.gender),
                                ("ligos pradžia", (p.transition_state or "work") != "sick"
                                 or (p.transition_from and p.transition_from <= m.du_start)),
                                ("suminės apskaitos dirbtos val.", not mid or p.summed_worked_hours is not None)) if not ok]
        if miss:
            problems.append(f"{p.first_name} {p.last_name}: {', '.join(miss)}")
    if problems:
        raise ValueError("Trūksta duomenų – " + "; ".join(problems[:8]))
    summ = m.summary or {}
    chk = (summ.get("choices") or {}).get("checked") or {}
    gc = summ.get("gpm_check") or {}
    if strict and gc.get("needed") and not gc.get("auto_ok") and not chk.get("gpm"):
        raise ValueError("Sutikrinkite „GPM nuo sausio“ su ankstesne programa (Ką reikia padaryti)")
    if strict and summ.get("last_month") and m.people.filter(include=True, employed=True).exists() and not chk.get("unpaid"):
        raise ValueError("Sutikrinkite paskutinio mėnesio DU su ankstesnės programos žiniaraščiu (Ką reikia padaryti)")
    last_over = (summ.get("choices") or {}).get("last_month") or {}
    s = m.du_start
    last_y, last_m = _month_add(s.year, s.month, -1)
    lag = r.lag if r.lag is not None else 1
    st = _settings(m.company)
    m.summary = dict(m.summary or {}, vdu_inputs=_vdu_inputs(r, m))     # VDU įvertinimui - pagal dabartinius failus

    # GPM pagal mėnesius: NPD netaikytas -> 20 %; kitaip - GPM313 suma proporcingai pajamoms
    gpm_by_paid = {ym: g["G6"] + g["G7"] for ym, g in r.gpm313.items()}
    try:
        _, gpm_exact = _npd_detect(r)                   # mėnesiai, kai GPM313 išsiskaido tiksliai pagal darbuotojus
    except Exception:                                   # noqa: BLE001
        gpm_exact = {}

    def paid_month(hist_e, y, mo):
        """Išmokėjimo mėnuo: pagal poslinkį, bet atleidimo mėnesio DU (galutinis atsiskaitymas) - tą patį mėnesį."""
        if (y, mo) in r.paid_same_month:
            return y, mo
        if lag and not (hist_e and r.final_same_by.get(hist_e.code, r.final_same_month) and hist_e.end
                        and (hist_e.end.year, hist_e.end.month) == (y, mo)):
            return _month_add(y, mo, lag)
        return y, mo

    people = {p.person_code: p for p in m.people.filter(include=True)}
    # neišmokėti ankstesni mėnesiai (skola, išmokama DokSkene) - išmokėjimo mėnuo = DU pradžia: į jo GPM313 ir GPM312
    calc_people = ((m.summary or {}).get("unpaid_calc") or {}).get("people") or {}
    ok = {c for c, p in people.items() if c in calc_people and not _settled(p, s) and p.unpaid_amount is not None
          and p.unpaid_amount > Decimal(calc_people[c]["net"])}   # skolą patvirtino (neišmokėta > mėnesio DU)
    moved = {k for k in _late_months(r, {"people": calc_people}) if k[0] in ok}

    paid_total = defaultdict(lambda: ZERO)              # išmokėta per mėnesį (GPM313 G5 atitikmuo)
    for code, e in r.employees.items():
        for (y, mo), v in e.income.items():
            if (code, y, mo) not in moved:
                paid_total[paid_month(e, y, mo)] += v
    # darbdavio apmokėtos ligos dienos (Sodroje nėra): kam priklauso - į GPM paskirstymą ir GPM312 (ne į VDU)
    sick_items = _safe(lambda: _sick_pay_items(r, m), [])
    sick_split = sick_pay_split(m, sick_items)
    sick_paid = {it["ym"]: (int(it["paid"][:4]), int(it["paid"][5:7])) for it in sick_items}
    for ym, split in sick_split.items():
        paid_total[sick_paid[ym]] += sum(split.values(), ZERO)

    sick_extra = _safe(lambda: _sick_extra(r, m, sick_items)[0], {})
    gpm_alloc = _safe(lambda: _gpm_alloc(
        r, paid_month, lambda c: (people[c].npd_mode == "none") if c in people else bool(r.employees[c].npd_none),
        moved, sick_extra), {})

    resume = _kind(m) == "resume"
    gap = set(resume_gap(m)) if resume else set()
    if resume:
        for run in _gap_drafts(m, gap):                 # pertraukos juodraščiai - skaičiuota kitoje programoje
            run.delete()
    # paskutinio mėnesio DU dalis, išmokėta dar ankstesnėje programoje (avansai) - GPM313 neįtraukiama dar kartą
    calc = ((m.summary or {}).get("unpaid_calc") or {}).get("people") or {}
    calc_paid_last = bool(((m.summary or {}).get("unpaid_calc") or {}).get("paid_last"))
    early_by_code = {}
    for code, p in people.items():
        x = calc.get(code)
        if not x:
            continue
        pre = Decimal(x.get("prepaid") or x.get("advance") or "0")
        early = (pre if _settled(p, s) or p.unpaid_amount is None or calc_paid_last
                 else Decimal(x["net"]) - p.unpaid_amount)  # išėjęs po DU pradžios / išmokėta po perėjimo - sena programa
        if early > 0:
            early_by_code[code] = _q(early)
    # neišmokėta perėjimo dieną (bus išmokėta DokSkene): istorijos mėnesio dalis -> GPM313 / GPM312 pagal FAKTINĘ išmokėjimo
    # datą (susietas išmokėjimas), ne pagal numatytą mėnesį
    hist_fields = {f.name for f in PayrollHistoryMonth._meta.get_fields()}
    track_unpaid = {"unpaid_income", "unpaid_gpm", "payment"} <= hist_fields
    owes = {c for c, p in people.items() if p.unpaid_amount and not _settled(p, s)}
    owed_gross = {}                                     # {(kodas, metai, mėn.): neišmokėta bruto}
    for c in ok:
        for om in (calc_people.get(c) or {}).get("owed_months") or []:
            owed_gross[(c, int(om["ym"][:4]), int(om["ym"][5:7]))] = Decimal(om["gross"])
    emp_objs = {}
    for code, p in people.items():
        e = _employee_for(m, p)
        p.employee = e
        p.save(update_fields=["employee"])
        emp_objs[code] = e
        hist = r.employees.get(code)
        # išėjo jau po DU pradžios, o galutinis atsiskaitymas (2-SD) - ankstesnėje programoje: tie mėnesiai irgi
        # į istoriją (išmokėta tą patį mėnesį) - DokSkene neskaičiuojami, bet patenka į GPM313 ir GPM312
        tail_until = (hist.end.year, hist.end.month) if (hist and hist.end and hist.end >= s and not p.employed) else None
        for (y, mo), inc in sorted((hist.income if hist else {}).items()):
            tail = tail_until is not None and (s.year, s.month) <= (y, mo) <= tail_until
            if ((y, mo) >= (s.year, s.month) and not tail) or (resume and (y, mo) not in gap):
                continue
            late = (code, y, mo) in moved
            py, pm = (s.year, s.month) if late and not track_unpaid else (y, mo) if tail else paid_month(hist, y, mo)
            if late:                                    # bus išmokėta DokSkene - GPM pagal NPD išmokant
                P = None if p.npd_mode == "none" else _params(date(y, mo, 1))
                gpm = _gpm_std(inc, P) if P is not None else _q(inc * Decimal("0.20"))
            elif code in gpm_exact.get((py, pm), {}):
                gpm = gpm_exact[(py, pm)][code]
            elif p.npd_mode == "none":
                gpm = _q(inc * Decimal("0.20"))
            elif (py, pm) not in gpm_by_paid:
                # išmokėjimo mėnesio GPM313 dar nėra (pvz. lapkričio DU, išmokamas gruodį - perėjimo mėnesį): GPM pagal
                # NPD formulę, ne GPM313 dalis (kitaip 0 € ir gruodžio GPM313 / GPM312 be šio GPM).
                # Tos pačios pajamos kaip praėjusį mėnesį - tas pats GPM, kaip skaičiavo ankstesnė programa (jos NPD).
                pv = _month_add(y, mo, -1)
                if hist and hist.income.get(pv) == inc and (code, *pv) in gpm_alloc and p.npd_mode != "none":
                    gpm = gpm_alloc[(code, *pv)]
                else:
                    P = None if p.npd_mode == "none" else _params(date(y, mo, 1))
                    gpm = _gpm_std(inc, P) if P is not None else _q(inc * Decimal("0.20"))
            elif (code, y, mo) in gpm_alloc and (py, pm) == paid_month(hist, y, mo):
                gpm = gpm_alloc[(code, y, mo)]          # likutis pagal GPM su NPD
            else:
                total = paid_total[(py, pm)]
                gpm = _q(gpm_by_paid.get((py, pm), ZERO) * inc / total) if total else ZERO
            lmo = last_over.get(code) if (y, mo) == (last_y, last_m) and lag == 1 else None
            if lmo:                                     # paskutinis mėnuo - kaip ankstesnės programos žiniaraštyje
                inc = Decimal(lmo["gross"]) if lmo.get("gross") else inc
                gpm = Decimal(lmo["gpm"]) if lmo.get("gpm") else gpm
            wd, wh = _worked_from(y, mo, p.start_date, p.end_date)
            defaults = {"company": m.company, "income": inc, "gpm": gpm, "paid_year": py, "paid_month": pm,
                        "worked_days": wd, "worked_hours": wh, "source": "sam"}
            if track_unpaid:
                un = ZERO
                if code in owes and not tail:
                    if late or (code, y, mo) in owed_gross:
                        un = min(inc, owed_gross.get((code, y, mo), inc))      # anksčiau neišmokėta (skola)
                    elif lag == 1 and (y, mo) == (last_y, last_m):
                        un = max(inc - early_by_code.get(code, ZERO), ZERO)      # paskutinio mėn. DU
                defaults.update(unpaid_income=_q(un), unpaid_gpm=_q(gpm * un / inc) if inc > 0 and un > 0 else ZERO,
                                payment=None)
            PayrollHistoryMonth.objects.update_or_create(employee=e, year=y, month=mo, defaults=defaults)
        _apply_gpm_ytd(m, p, e, {(y, mo) for c, y, mo in moved if c == code})
        _apply_vdu_months(m, p, e)
        if p.vacation_balance is not None and p.employed:
            set_vacation_balance(e, s - timedelta(days=1), p.vacation_balance, "Perkelta iš ankstesnės programos")
        _transition_absence(m, p, e)

    sick_applied = []
    for ym, rows in sick_pay_rows(m, sick_items).items():
        py, pm = sick_paid[ym]
        total = paid_total[(py, pm)]
        for code, kind, amt in rows:
            if code in emp_objs:
                gpm = _q(amt * (Decimal("0.15") if kind == "sick" else Decimal("0.20")))   # kaip _gpm_alloc
                sick_applied.append({"employee": emp_objs[code].id, "ym": ym, "kind": kind, "paid_year": py, "paid_month": pm,
                                     "amount": str(_q(amt)), "gpm": str(gpm)})
    m.summary = dict(m.summary or {}, sick_pay_applied=sick_applied)
    _, cov312 = _gpm312_cover(r, m)
    sm = dict(m.summary)
    sm.pop("gpm312_draft", None)
    if cov312:                                          # GPM312 už sausį–cov iš ankstesnės programos - imama kaip yra
        sm["gpm312_draft"] = {"year": s.year, "until": f"{cov312[0]}-{cov312[1]:02d}", "rows": [
            {"code": x["code"], "name": x.get("name") or "", "klass": x.get("klass") or "", "income_code": x["income_code"],
             "natura": x.get("natura") or "", "amount": str(x["amount"]), "rate": str(x.get("rate") or ZERO),
             "gpm": str(x["gpm"]), "employee": emp_objs[x["code"]].id if x["code"] in emp_objs else None}
            for x in r.gpm312.get(s.year) or []]}
    m.summary = sm

    # su susietu išmokėjimu GPM313 skaičiuoja neišmokėtą dalį pati - paid_before reikia tik senam būdui
    paid_before = {} if track_unpaid else {str(emp_objs[c].id): str(v) for c, v in early_by_code.items() if c in emp_objs}
    m.summary = dict(m.summary or {}, paid_before=paid_before,
                     paid_late=sorted(f"{c}:{y}-{mo:02d}" for c, y, mo in moved))

    # neišmokėtos sumos -> įsipareigojimai (bankas susies automatiškai)
    unpaid_total, gpm_total, sodra_total, est_gpm = ZERO, ZERO, ZERO, ZERO
    obligations = []
    from docscanner_app.models import GarnishmentOrder, PayrollPayment
    pay_fields = {f.name for f in PayrollPayment._meta.get_fields()}
    # išskaitos (atsakė perėjime): dokumentai nuo DU pradžios; paskutinio mėn. išskaita - atskiras išmokėjimas gavėjui
    g_items = {}
    gch = ((m.summary or {}).get("choices") or {}).get("garnish") or {}
    for it in (gch.get("items") or []) if gch.get("answer") == "yes" else []:
        e = emp_objs.get(it.get("person_code"))
        if e is None:
            continue
        GarnishmentOrder.objects.create(
            employee=e, kind=it["kind"], method=it["method"], percent=_dec_in(it.get("percent")),
            amount=_dec_in(it.get("amount")), total_debt=_dec_in(it.get("total_debt")),
            recipient_name=it.get("recipient_name") or "", recipient_iban=it.get("recipient_iban") or "",
            bailiff=(it.get("recipient_name") or "") if it["kind"] != "voluntary" else "", case_no=it.get("case_no") or "",
            valid_from=s, note=GARNISH_NOTE)
        g_items.setdefault(it["person_code"], []).append(it)
    for code, p in people.items():
        if not p.unpaid_amount or _settled(p, s):
            continue
        e = emp_objs[code]
        due = date(s.year, s.month, min(st.salary_day or 10, 28))
        # apytikslė suma (paskutinio mėn. Sodros pajamų nėra -> istorijos eilutės nėra): bruto ir GPM - išmokėjime,
        # kad išmokėjus patektų į GPM313 / GPM312 (kitaip deklaracijose jų nebūtų)
        extra = {}
        x = calc_people.get(code) or {}
        if track_unpaid and x.get("estimated") and {"declare_gross", "declare_gpm"} <= pay_fields \
                and not PayrollHistoryMonth.objects.filter(employee=e, unpaid_income__gt=0).exists():
            inc, net = Decimal(x.get("income") or 0), Decimal(x.get("net") or 0)
            lmo = last_over.get(code) or {}                 # kaip ankstesnės programos žiniaraštyje
            inc = Decimal(lmo["gross"]) if lmo.get("gross") else inc
            net = Decimal(lmo["net"]) if lmo.get("net") else net
            if inc > 0 and net > 0:
                P = None if p.npd_mode == "none" else _params(date(last_y, last_m, 1))
                g_full = _gpm_std(inc, P) if P is not None else _q(inc * Decimal("0.20"))
                g_full = Decimal(lmo["gpm"]) if lmo.get("gpm") else g_full
                k = p.unpaid_amount / net
                extra = {"declare_gross": _q(inc * k), "declare_gpm": _q(g_full * k)}
                est_gpm += extra["declare_gpm"]
        # paskutinio mėn. išskaita - ne darbuotojui, o gavėjui (antstoliui ir pan.)
        deds, left = [], p.unpaid_amount
        for it in g_items.get(code, []):
            amt = min(_dec_in(it.get("last_amount")) or ZERO, left)
            if amt > 0:
                deds.append((it, amt))
                left -= amt
        # mėnuo - DU pradžia: mokama tada ir matoma „Išmokėjimai“ (ankstesni mėnesiai DokSkene nerodomi)
        if left > 0:
            obligations.append(_create(m.company, None, "employee", s.year, s.month, left, employee=e,
                                       recipient_name=e.full_name, recipient_iban=e.iban or "", due_date=due,
                                       purpose=f"Darbo užmokestis už {last_y}-{last_m:02d}",
                                       breakdown={"4480": str(left)}, **extra))
        for it, amt in deds:
            _create(m.company, None, "deduction", s.year, s.month, amt, employee=e,
                    recipient_name=(it.get("recipient_name") or "Išskaita")[:255], recipient_iban=it.get("recipient_iban") or "",
                    purpose=(f"Išskaita iš {e.full_name} DU už {last_y}-{last_m:02d}"
                             + (f", byla {it['case_no']}" if it.get("case_no") else ""))[:140],
                    breakdown={"4494": str(amt)}, due_date=due)
        if left <= 0:
            unpaid_total += p.unpaid_amount
            continue
        if track_unpaid:                                # GPM313 / GPM312 - kai šis išmokėjimas bus faktiškai apmokėtas
            PayrollHistoryMonth.objects.filter(employee=e, unpaid_income__gt=0).update(payment=obligations[-1])
        unpaid_total += p.unpaid_amount
    if lag == 1 and unpaid_total:
        hist_last = PayrollHistoryMonth.objects.filter(company=m.company, year=last_y, month=last_m)
        gpm_total = sum((h.gpm for h in hist_last), ZERO) + est_gpm
        sam_last = next((f for f in m.files.filter(form="SAM", year=last_y, month=last_m)), None)
        if sam_last:
            sodra_total = sum((row["contrib"] for row in ffparse.parse(sam_last.content).rows), ZERO)
        if gpm_total:
            _create(m.company, None, "gpm", s.year, s.month, gpm_total, recipient_name="Valstybinė mokesčių inspekcija",
                    imokos_kodas="1311", purpose=f"GPM už {last_y}-{last_m:02d}", breakdown={"4481": str(gpm_total)},
                    due_date=date(s.year, s.month, 15))
        if sodra_total:
            _create(m.company, None, "sodra", s.year, s.month, sodra_total, recipient_name="Sodra", imokos_kodas="252",
                    purpose=f"Sodros įmokos už {last_y}-{last_m:02d}", breakdown={"4482": str(sodra_total)},
                    due_date=date(s.year, s.month, 15))

    # DK (kol nėra pilnos apskaitos - neįrašoma)
    acct = _accounting_info(m) if DK_ENABLED and not resume else {"mode": "none"}
    je_ids = []
    on = s - timedelta(days=1)
    if acct["mode"] == "gap" and m.gap_mode == "auto":
        for ym in acct["gap_months"]:
            y, mo = map(int, ym.split("-"))
            je = _gap_entry(m, user, y, mo, emp_objs, people, r)
            if je:
                je_ids.append(je.id)
    reclass = (acct["mode"] == "gap" or (acct["mode"] == "same" and acct.get("accounting_confirmed")))
    if reclass and acct.get("accounting_confirmed") and unpaid_total:
        # apskaita jau turi 4480 sumą iš balanso - tik išskaidom pagal darbuotojus
        lines = [("D", "4480", unpaid_total, None)]
        lines += [("K", "4480", p.unpaid_amount, emp_objs[c].id) for c, p in people.items() if p.unpaid_amount]
        je = _je(m, user, on, "DU-PERK", "DU perėjimas: neišmokėtas DU pagal darbuotojus", lines)
        if je:
            je_ids.append(je.id)
    elif acct["mode"] == "same" and not acct.get("accounting_confirmed") and (unpaid_total or gpm_total or sodra_total):
        # apskaitos likučiai dar nepatvirtinti - DU įrašo atlyginimų sąskaitas, apskaita jas tik sutikrins
        lines = [("K", "4480", p.unpaid_amount, emp_objs[c].id) for c, p in people.items() if p.unpaid_amount]
        lines += [("K", "4481", gpm_total, None), ("K", "4482", sodra_total, None)]
        lines.append(("D", "999", unpaid_total + gpm_total + sodra_total, None))
        je = _je(m, user, on, "PRAD-DU", "Pradiniai likučiai: darbo užmokestis", lines)
        if je:
            je_ids.append(je.id)

    from ..services import auto_create_groups
    auto_create_groups(m.company)                 # SDUP: pareigybių grupės ir algų ribos - automatiškai
    m.status, m.confirmed_at, m.journal_entry_ids = "confirmed", timezone.now(), je_ids
    if resume:
        m.summary = dict(m.summary or {}, resume_gap=[f"{y}-{mo:02d}" for y, mo in sorted(gap)])
    m.save(update_fields=["status", "confirmed_at", "journal_entry_ids", "summary", "updated_at"])
    if not resume:
        st = _settings(m.company)             # DU DokSkenas pradžia = perėjimo mėnuo (lieka ir atidarius perėjimą iš naujo)
        st.du_start = m.du_start.replace(day=1)
        st.save(update_fields=["du_start"])
    logger.info("[Payroll migration] company=%s confirmed: %s employees, JE %s", m.company_id, len(people), je_ids)
    return m


def _gap_entry(m, user, y, mo, emp_objs, people, r):
    """Tarpinio mėnesio DU įrašas iš SAM: D 6304 + D 6305 / K 4480 (pagal darbuotojus), 4481, 4482."""
    from ..services import month_bounds
    sam = m.files.filter(form="SAM", year=y, month=mo).first()
    if not sam:
        return None
    rows = ffparse.parse(sam.content).rows
    gross = contrib = employee_part = gpm_sum = ZERO
    lines = []
    for row in rows:
        code = row["person"].code
        if code not in emp_objs:
            continue
        p = people[code]
        inc = row["income"]
        emp_rate = EMPLOYEE_RATE + (PENSION_RATE if p.pension else ZERO)
        e_sodra = _q(inc * emp_rate / 100)
        gpm = _q(inc * Decimal("0.20")) if p.npd_mode == "none" else ZERO
        if p.npd_mode != "none":
            from docscanner_app.models import PayrollHistoryMonth
            h = PayrollHistoryMonth.objects.filter(employee=emp_objs[code], year=y, month=mo).first()
            gpm = h.gpm if h else ZERO
        lines.append(("K", "4480", inc - e_sodra - gpm, emp_objs[code].id))
        gross += inc
        contrib += row["contrib"]
        employee_part += e_sodra
        gpm_sum += gpm
    if not gross:
        return None
    from ..services import _settings
    expense = _settings(m.company).default_expense_account or "6304"
    lines = [("D", expense, gross + contrib - employee_part, None)] + lines
    lines += [("K", "4481", gpm_sum, None), ("K", "4482", contrib, None)]
    _, last = month_bounds(y, mo)
    return _je(m, user, last, f"DU {y}-{mo:02d} (perk.)", f"Darbo užmokestis {y}-{mo:02d} (iš deklaracijų)", lines)


@transaction.atomic
def reopen(m):
    from docscanner_app.models import JournalEntry, PayrollHistoryMonth, PayrollPayment, PayrollRun
    if _kind(m) == "resume":
        s = m.du_start
        if any((y, mo) >= (s.year, s.month) for y, mo in _dok_months(m.company)):
            raise ValueError("Po naujo perėjimo jau yra patvirtintų DU - perėjimo atšaukti negalima")
        gap = [tuple(map(int, x.split("-"))) for x in (m.summary or {}).get("resume_gap") or []]
        for y, mo in gap:                              # tik šio perėjimo įrašyta istorija
            PayrollHistoryMonth.objects.filter(company=m.company, year=y, month=mo).delete()
        ly, lm = _month_add(s.year, s.month, -1)
        for y_, m_ in ((ly, lm), (s.year, s.month)):   # anksčiau - paskutinio mėnesio, dabar - DU pradžios mėnesio
            PayrollPayment.objects.filter(company=m.company, run__isnull=True, year=y_, month=m_,
                                          kind__in=("employee", "gpm", "sodra"), allocations__isnull=True,
                                          purpose__endswith=f"{ly}-{lm:02d}").delete()
            PayrollPayment.objects.filter(company=m.company, run__isnull=True, year=y_, month=m_, kind="deduction",
                                          allocations__isnull=True, purpose__contains=f"DU už {ly}-{lm:02d}").delete()
        _drop_migration_garnishments(m.company)
        m.status, m.confirmed_at = "draft", None
        m.save(update_fields=["status", "confirmed_at", "updated_at"])
        return m
    if PayrollRun.objects.filter(company=m.company, status__in=("approved", "paid", "closed")).exists():
        raise ValueError("Jau yra patvirtintų DU DokSkenas - perėjimo atšaukti negalima")
    PayrollPayment.objects.filter(company=m.company, run__isnull=True,
                                  kind__in=("employee", "gpm", "sodra", "deduction"), allocations__isnull=True).delete()
    _drop_migration_garnishments(m.company)
    PayrollHistoryMonth.objects.filter(company=m.company).delete()
    JournalEntry.objects.filter(id__in=m.journal_entry_ids or []).delete()
    m.status, m.confirmed_at, m.journal_entry_ids = "draft", None, []
    m.save(update_fields=["status", "confirmed_at", "journal_entry_ids", "updated_at"])
    return m


def _drop_migration_garnishments(company):
    """Perėjimo sukurti išskaitų dokumentai, pagal kuriuos DokSkene dar nieko neišskaičiuota."""
    from docscanner_app.models import GarnishmentOrder, PayrollLine
    qs = GarnishmentOrder.objects.filter(employee__company=company, note=GARNISH_NOTE)
    used = set(PayrollLine.objects.filter(garnishment__in=qs).values_list("garnishment_id", flat=True))
    qs.exclude(id__in=used).delete()


PAYROLL_CONTROL_ACCOUNTS = ("4480", "4484", "4481", "4482", "4486")


def payroll_control_amounts(company):
    """
    Pradiniams likučiams (tą pačią dieną): atlyginimų sąskaitų sumos iš DU perėjimo įrašo (PRAD-DU).
    -> {sąskaita: suma kreditu} arba None, jei DU šių sąskaitų neįrašė.
    """
    from docscanner_app.models import JournalEntryLine, PayrollMigration
    m = PayrollMigration.objects.filter(company=company, status="confirmed").first()
    if not m or not m.journal_entry_ids:
        return None
    out = {}
    for l in JournalEntryLine.objects.filter(entry_id__in=m.journal_entry_ids, entry__document_number="PRAD-DU",
                                             account_code__in=PAYROLL_CONTROL_ACCOUNTS):
        out[l.account_code] = out.get(l.account_code, ZERO) + (l.amount if l.side == "K" else -l.amount)
    return out or None


# ============================================================
# Excel šablonas
# ============================================================

def excel_kind(m):
    """„short“ - įkeltos Sodros ataskaitos (tik patikslinimai), „full“ - be ataskaitų (viskas Excel)."""
    if m.mode == "sdup":
        return "full"
    forms = set(m.files.values_list("form", flat=True))
    return "short" if forms & {"S29", "S50", "SAM"} else "full"


def export_excel(m, kind=None):
    """Šablone - tik dirbantys (nebedirbantys perkeliami automatiškai iš ataskaitų)."""
    from .excel import export, export_short
    people = [p for p in m.people.all() if p.include and p.employed]
    summ = m.summary or {}
    if (kind or excel_kind(m)) == "short":
        calc = (summ.get("unpaid_calc") or {}).get("people") or {}
        sc = summ.get("salary_check") or {}
        gpm_calc = summ.get("gpm_ytd_calc") or {}
        use312 = bool((summ.get("gpm312_check") or {}).get("use"))
        rows, yms = [], set()
        for p in people:
            chk = sc.get(p.person_code)
            hint = (chk["reason"] if chk and p.base_amount is not None and "base_amount" not in (p.edited or [])
                    and _q(p.base_amount) == _q(Decimal(str(chk.get("suggested") or 0))) else None)
            v = _safe(lambda: vdu_state(m, p), None)
            vdu = None
            if v:
                vdu = {"unit": v.get("effective_unit"), "months": {}}
                for x in v.get("rows") or []:
                    vdu["months"][x["ym"]] = {"income": x["income"], "days": x["days"], "hours": x["hours"],
                                              "flag": x.get("flag")}
                    yms.add(x["ym"])
            rows.append({"p": p, "salary_hint": hint,
                         "unpaid_estimated": bool((calc.get(p.person_code) or {}).get("estimated"))
                                             and "unpaid_amount" not in (p.edited or []),
                         "vdu": vdu,
                         "gpm": gpm_calc.get(p.person_code), "gpm_estimated": bool(summ.get("gpm_split_estimated"))})
        lm, lov = summ.get("last_month") or {}, (summ.get("choices") or {}).get("last_month") or {}
        last_ym = None
        if lm and summ.get("lag") == 1:
            ly, lmo = _month_add(m.du_start.year, m.du_start.month, -1)
            last_ym = f"{ly}-{lmo:02d}"
            for x in rows:
                code = x["p"].person_code
                if code in lm:
                    v = dict(lm[code], **{k: w for k, w in (lov.get(code) or {}).items() if w})
                    g, gp, so = (Decimal(str(v.get(k) or 0)) for k in ("gross", "gpm", "sodra"))
                    x["last"] = {"gross": v["gross"], "gpm": v["gpm"], "sodra": v["sodra"],
                                 "net": v.get("net") or str(g - so - gp), "est": lm[code].get("gross_src") == "estimated"}
        return export_short(rows, du_start=m.du_start, with_gpm=not use312 and bool(gpm_calc), vdu_yms=sorted(yms),
                            last_ym=last_ym)
    return export(people, m.mode, du_start=m.du_start, salary_check=summ.get("salary_check") or {},
                  summed_start=summed_default_start(m) if m.mode != "sdup" else None)


@transaction.atomic
def import_excel(m, file_obj):
    """Atnaujina esamus (pagal asmens kodą) ir prideda naujus darbuotojus. -> (atnaujinta, pridėta, klaidos)"""
    from docscanner_app.models import PayrollMigrationEmployee
    from .excel import parse
    _editable(m)
    rows, errors = parse(file_obj)
    upd = new = 0
    last_items = {}
    existing = {p.person_code: p for p in m.people.all()}
    for rec in rows:
        code = rec.pop("person_code")
        p = existing.get(code)
        if p is None and set(rec) <= {"children"}:
            continue                                   # vaikai darbuotojui, kurio sąraše nėra
        if p is None:
            p = PayrollMigrationEmployee(migration=m, person_code=code, source="excel")
            new += 1
        else:
            upd += 1
        edited = set(p.edited or [])
        vin = rec.pop("vdu_in", None)
        lin = rec.pop("last_in", None)
        if lin:
            last_items[code] = lin
        calc_g = ((m.summary or {}).get("gpm_ytd_calc") or {}).get(code)
        if rec.get("gpm_ytd") is not None and calc_g not in (None, "") and "gpm_ytd" not in edited \
                and abs(Decimal(str(rec["gpm_ytd"])) - Decimal(str(calc_g))) < Decimal("0.01"):
            rec.pop("gpm_ytd")                          # palikta apskaičiuota - nežymime kaip įvestos
        if rec.get("lpk_code"):
            rec["lpk4"] = rec["lpk_code"][:4]
        for k, v in rec.items():
            setattr(p, k, v)
            edited.add(k)
        if vin and p.pk:
            try:
                if _apply_vdu_excel(m, p, vin):
                    edited.add("vdu_months")
            except ValueError as e:
                errors.append(f"{p.first_name} {p.last_name}: {e}")
        p.edited = sorted(edited)
        p.save()
    if last_items and (m.summary or {}).get("last_month"):  # paskutinio mėn. žiniaraštis - sutikrinti dar reikės dialoge
        lm = m.summary["last_month"]
        items = {}
        for c, x in last_items.items():
            if c not in lm:
                continue
            v = dict(lm[c], **x)
            g, gp, so = (Decimal(str(v.get(k) or 0)) for k in ("gross", "gpm", "sodra"))
            if x.get("net") and abs(Decimal(x["net"]) - (g - so - gp)) < Decimal("0.01"):
                x = {k: w for k, w in x.items() if k != "net"}     # į rankas = bruto - Sodra - GPM - nežymime ranka
            items[c] = x
        _set_last_month(m, items)
    return upd, new, errors


def _apply_vdu_excel(m, p, vin):
    """
    Excel VDU pagal mėnesius {ym: {income, days, hours}} -> p.vdu_months (uždarbis ir dirbtas laikas).
    Įrašoma tik tai, kas skiriasi nuo šiuo metu naudojamų reikšmių (nepakeistus mėnesius paliekame automatinius).
    """
    st = vdu_state(m, p)
    if not st:
        return False
    months = dict(getattr(p, "vdu_months", None) or {})
    changed = False
    for row in st.get("rows") or []:
        x = vin.get(row["ym"])
        if not x:
            continue
        cur = {"income": row.get("income"), "days": row.get("days"), "hours": row.get("hours")}
        new = {}
        for k in ("income", "days", "hours"):
            if x.get(k) is None:
                continue
            if cur[k] is None or abs(Decimal(str(x[k])) - Decimal(str(cur[k]))) >= Decimal("0.01"):
                new[k] = str(x[k])
        if not new:
            continue
        rec = {k: v for k, v in (months.get(row["ym"]) or {}).items() if k != "rate"}
        rec.update(new)
        if "income" not in rec and row.get("income") is not None and ("days" in new or "hours" in new):
            rec["income"] = str(row["income"])            # pakeistas tik dirbtas laikas - uždarbis kaip buvo
        months[row["ym"]] = rec
        changed = True
    if changed:
        p.vdu_months = _clean_vdu_months(months)
    return changed


# ============================================================
# Patvirtintų perėjimų perskaičiavimas dabartine analize
# ============================================================

RECOMPUTE_KEEP = ("include", "employed", "lpk_code", "position_name", "start_date", "end_date", "base_amount", "pay_form",
                  "weekly_hours", "vacation_balance", "work_time_mode", "summed_period_months", "summed_period_start",
                  "summed_worked_hours", "summed_absence_hours", "summed_paid_overtime", "transition_state",
                  "transition_from")


def _recompute_snapshot(m):
    from docscanner_app.models import PayrollPayment
    people = {p.person_code: p for p in m.people.all()}
    obl = PayrollPayment.objects.filter(company=m.company, run__isnull=True, kind__in=("employee", "gpm", "sodra"))
    return {
        "unpaid_total": str(sum((p.unpaid_amount or ZERO for p in people.values() if p.include), ZERO)),
        "obligations": obl.count(),
        "analyze_v": (m.summary or {}).get("analyze_v"),
        "people": {c: {"name": f"{p.first_name} {p.last_name}", "include": p.include, "employed": p.employed,
                       "base": str(p.base_amount) if p.base_amount is not None else None,
                       "unpaid": str(p.unpaid_amount) if p.unpaid_amount is not None else None}
                   for c, p in people.items()},
    }


def _last_check_open(m):
    """Paskutinio mėn. DU sutikrinimas dar prasmingas: pirma GPM313 (perėjimo mėn.) nepateikta ir jos terminas nepraėjo
    (praėjus terminui ji jau pateikta kitur - nebeklausiame ir neblokuojame)."""
    y, mo = _month_add(m.du_start.year, m.du_start.month, 1)
    if timezone.localdate() > date(y, mo, 15):
        return False
    return not _declared(m.company, "GPM313", m.du_start.year, m.du_start.month)


def _declared(company, form, year, month):
    """Ar deklaracija jau pateikta DokSkene."""
    from docscanner_app.models import PayrollDeclaration
    return PayrollDeclaration.objects.filter(company=company, form=form, year=year, month=month,
                                             status__in=("submitted", "accepted")).exists()


def recompute_blockers(m):
    """Kodėl patvirtinto perėjimo negalima perskaičiuoti automatiškai (tuščia - galima)."""
    from docscanner_app.models import PayrollPayment, PayrollRun
    if m.status != "confirmed":
        return ["perėjimas nepatvirtintas"]
    out = []
    if _kind(m) == "resume":
        out.append("perėjimas po pertraukos")
    if m.mode != "full":
        out.append("tik SDUP režimas")
    if not m.people.filter(include=True).exists():
        out.append("perėjime nėra įtrauktų darbuotojų")
    if PayrollRun.objects.filter(company=m.company, status__in=("approved", "paid", "closed")).exists():
        out.append("DokSkene jau yra patvirtintų DU")
    if PayrollPayment.objects.filter(company=m.company, run__isnull=True, kind__in=("employee", "gpm", "sodra"),
                                     allocations__isnull=False).exists():
        out.append("perėjimo išmokėjimai jau susieti su mokėjimais")
    return out


def recompute_confirmed(m, apply=False, user=None):
    """
    Patvirtintą perėjimą perskaičiuoti dabartine analize (senos versijos neskaičiavo neišmokėtos ir kt.):
    atšaukiama -> analizuojama -> patvirtinama iš naujo vienoje transakcijoje. Vartotojo pakeitimai lieka,
    darbuotojai, sutartys ir DAS nekeičiami. apply=False - tik parodo, kas pasikeistų (transakcija atmetama).
    Jei reikia vartotojo sprendimo (pvz. kada mokamas DU) - patvirtinama su numatytuoju ir pažymima
    summary["recomputed"]["review"] (Apžvalgoje - „Perėjime reikia patikslinti“).
    -> {"status": "ok" | "skip" | "error", "reason", "before", "after", "review", "changes"}
    """
    blockers = recompute_blockers(m)
    if blockers:
        return {"status": "skip", "reason": "; ".join(blockers)}
    before = _recompute_snapshot(m)
    # darbuotojų duomenys (dirba / neįtrauktas, profesija, suminė, alga...) lieka kaip patvirtinta - DokSkene pagal juos
    # jau sukurti darbuotojai ir sutartys; perskaičiuojama tik istorija ir neišmokėta
    keep_f = [f for f in RECOMPUTE_KEEP if any(x.name == f for x in m.people.model._meta.get_fields())]
    keep = {p.person_code: {f: getattr(p, f) for f in keep_f} for p in m.people.all()}
    old_v = (m.summary or {}).get("analyze_v")
    out = {"status": "ok", "before": before}
    try:
        with transaction.atomic():
            reopen(m)
            analyze(m)
            m.refresh_from_db()
            calc = (m.summary or {}).get("unpaid_calc") or {}
            review, changes = [], []
            ppl = {"working": [], "gone": [], "new": [], "base": []}     # vartotojui - sąrašais
            for p in m.people.all():
                old = keep.get(p.person_code)
                name = f"{p.first_name} {p.last_name}"
                if old is None:                         # naujas asmuo ataskaitose - neįtraukiamas, tik pranešama
                    if p.include and p.employed:
                        changes.append(f"{name}: pagal ataskaitas dirba, bet perėjime jo nebuvo – neįtrauktas")
                        ppl["new"].append(name)
                    p.include = False
                    p.save(update_fields=["include"])
                    continue
                now_on = p.include and p.employed
                was_on = old.get("include") and old.get("employed")
                if now_on != was_on:
                    changes.append(f"{name}: pagal ataskaitas {'dirba' if now_on else 'nebedirba'}, perėjime – "
                                   f"{'dirba' if was_on else 'nedirba / neįtrauktas'} (palikta kaip perėjime)")
                    ppl["working" if now_on else "gone"].append(name)
                elif now_on and old.get("base_amount") is not None and p.base_amount is not None \
                        and old["base_amount"] != p.base_amount:
                    changes.append(f"{name}: pagal Sodrą alga {p.base_amount}, perėjime – {old['base_amount']} (palikta)")
                    ppl["base"].append({"name": name, "sodra": str(p.base_amount), "kept": str(old["base_amount"])})
                for f, v in old.items():
                    setattr(p, f, v)
                if _settled(p, m.du_start):
                    p.unpaid_amount = ZERO
                p.save(update_fields=list(old) + ["unpaid_amount"])
            if calc.get("lag_ambiguous") and calc.get("lag_choice") is None:
                review.append({"code": "lag", "text": "Nurodykite, kada išmokamas DU (tą patį ar kitą mėnesį)"})
            if (calc.get("advance_q") or {}).get("answer") is None and calc.get("advance_q"):
                q = calc["advance_q"]
                review.append({"code": "advance", "ym": q["ym"], "amount": q["amount"],
                               "text": f"{q['ym']} išmokėta {q['amount']} € daugiau, nei priskaičiuota pagal Sodrą. "
                               f"Ar tai avansas už {q['ym']}?"})
            if calc.get("advance_unassigned") or calc.get("arrears_unassigned"):
                review.append({"code": "unassigned", "text": "Dalis jau išmokėtų / neišmokėtų sumų nepriskirta darbuotojams – "
                               "patikrinkite neišmokėtas sumas"})
            est = [c for c, x in (calc.get("people") or {}).items() if x.get("estimated")]
            if est and calc.get("last_missing"):
                review.append({"code": "estimated", "ym": calc["last_missing"], "count": len(est), "text": f"Nėra {calc['last_missing']} S50 – {len(est)} darbuotojų "
                               "neišmokėta apskaičiuota apytiksliai (pagal algą arba paskutinių mėnesių pajamas). "
                               f"Patikrinkite sumas arba įkelkite {calc['last_missing']} S50"})
            chk_ = (((m.summary or {}).get("choices") or {}).get("checked") or {})
            gc_ = (m.summary or {}).get("gpm_check") or {}
            if gc_.get("needed") and not gc_.get("auto_ok") and not chk_.get("gpm"):
                review.append({"code": "gpm_check", "from": gc_.get("from"), "to": gc_.get("to"), "count": len(gc_.get("people") or []),
                               "text": "Sutikrinkite GPM nuo sausio iki perėjimo su ankstesne programa (reikia GPM312)"})
            lm_ = (m.summary or {}).get("last_month") or {}
            if lm_ and not chk_.get("unpaid") and _last_check_open(m):
                review.append({"code": "last_check", "count": len(lm_),
                               "text": "Sutikrinkite paskutinio mėnesio DU su ankstesnės programos žiniaraščiu (pateks į pirmą GPM313)"})
            sp_ = [x for x in (m.summary or {}).get("sick_pay") or [] if x.get("how") != "single"
                   and x["ym"] not in (((m.summary or {}).get("choices") or {}).get("sick_pay") or {})
                   and int(x["paid"][:4]) >= m.du_start.year]
            if sp_:
                review.append({"code": "sick_pay", "count": len(sp_), "sum": str(sum((Decimal(x["diff"]) for x in sp_), ZERO)),
                               "text": "Nurodykite, kam priklauso GPM313 išmokėta suma, kurios nėra Sodroje (reikia GPM312)"})
            # išskaitų klausimas atsirado vėliau - jau patvirtintuose perėjimuose neklausiama (DU jau skaičiuojamas,
            # išskaitos - darbuotojų kortelėse)
            if calc.get("missing"):
                review.append({"code": "missing", "text": "Trūksta GPM313 / S50 už " + ", ".join(calc["missing"])
                               + " – neišmokėta gali būti netiksli"})
            confirm(m, user or getattr(m.company, "user", None), strict=False)
            m.refresh_from_db()
            after = _recompute_snapshot(m)
            if changes:
                review.append({"code": "people", **ppl, "text": "Pasikeitė darbuotojų duomenys: " + "; ".join(changes[:10])})
            m.summary = dict(m.summary or {}, recomputed={
                "at": timezone.now().isoformat(), "from_v": old_v, "review": review,
                "unpaid_before": before["unpaid_total"], "unpaid_after": after["unpaid_total"]})
            m.save(update_fields=["summary", "updated_at"])
            out.update(after=after, review=review, changes=changes)
            if not apply:
                transaction.set_rollback(True)
    except Exception as e:                              # noqa: BLE001 - perėjimas lieka koks buvo
        logger.exception("Perėjimo perskaičiavimas nepavyko: migration=%s", m.id)
        out = {"status": "error", "reason": f"{e.__class__.__name__}: {e}"[:300], "before": before}
    m.refresh_from_db()
    return out


def recompute_review_done(m, code=None):
    """Vartotojas patikslino (arba uždarė pranešimą): code=None - visi."""
    rc = dict((m.summary or {}).get("recomputed") or {})
    rc["review"] = [x for x in rc.get("review") or [] if code and x.get("code") != code]
    m.summary = dict(m.summary or {}, recomputed=rc)
    m.save(update_fields=["summary", "updated_at"])


def recompute_set_advance(m, ym_key, answer, user=None):
    """Patvirtintame perėjime: paskutinio mėn. permoka - avansas ar ne -> perskaičiuojama iš naujo."""
    if answer not in ("yes", "no") or not re.fullmatch(r"\d{4}-\d{2}", str(ym_key or "")):
        raise ValueError("Neteisingas pasirinkimas")
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    ch["advance"] = dict(ch.get("advance") or {}, **{ym_key: answer})
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    res = recompute_confirmed(m, apply=True, user=user)
    if res["status"] != "ok":
        raise ValueError(f"Nepavyko perskaičiuoti: {res.get('reason')}")
    return res


def recompute_set_lag(m, lag, user=None):
    """Patvirtintame perėjime vartotojas nurodė, kada mokamas DU -> perskaičiuojama iš naujo su šiuo pasirinkimu."""
    if int(lag) not in (0, 1):
        raise ValueError("Neteisingas pasirinkimas")
    s = dict(m.summary or {})
    s["choices"] = dict(s.get("choices") or {}, lag=int(lag))
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    res = recompute_confirmed(m, apply=True, user=user)
    if res["status"] != "ok":
        raise ValueError(f"Nepavyko perskaičiuoti: {res.get('reason')}")
    return res


def set_manual(m, kind, items):
    """
    Trūkstamų mėnesių sumos ranka (kai failo nėra): items = {"YYYY-MM": reikšmės arba None (pašalinti)}.
    kind="gpm313": {"g5": išmokėta bruto, "gpm": GPM}; kind="income": {asmens kodas: Sodros pajamos}.
    Išlieka perskaičiuojant (summary.choices.manual); po išsaugojimo - viena analizė fone.
    """
    _editable(m)
    if kind not in ("gpm313", "income") or not isinstance(items, dict):
        raise ValueError("Neteisingi duomenys")

    def num(v, label):
        if v in (None, ""):
            return None
        try:
            d = Decimal(str(v).replace(",", ".").replace(" ", "")).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            raise ValueError(f"Neteisinga suma: {label}")
        if d < 0 or d > Decimal("10000000"):
            raise ValueError(f"Neteisinga suma: {label}")
        return str(d)

    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    man = {k: dict(v) for k, v in (ch.get("manual") or {}).items()}
    bucket = dict(man.get(kind) or {})
    for ym_key, values in items.items():
        if not re.fullmatch(r"\d{4}-\d{2}", str(ym_key or "")):
            raise ValueError("Neteisingas mėnuo")
        if values is None:
            bucket.pop(ym_key, None)
        elif kind == "gpm313":
            g5, gpm = num(values.get("g5"), f"{ym_key} išmokėta"), num(values.get("gpm"), f"{ym_key} GPM")
            if g5 is None and gpm is None:
                bucket.pop(ym_key, None)
                continue
            if g5 is None:
                raise ValueError(f"{ym_key}: įveskite, kiek išmokėta (bruto); jei tą mėnesį nieko nemokėjote – 0")
            if gpm is not None and Decimal(gpm) > Decimal(g5):
                raise ValueError(f"{ym_key}: GPM negali būti didesnis už išmokėtą sumą")
            bucket[ym_key] = {"g5": g5, "gpm": gpm or "0"}
        else:
            vals = {str(c): num(v, f"{ym_key} {c}") for c, v in (values or {}).items()}
            vals = {c: v for c, v in vals.items() if v is not None}
            if vals:
                bucket[ym_key] = vals
            else:
                bucket.pop(ym_key, None)
    man[kind] = bucket
    ch["manual"] = man
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    analyze_async(m)


GARNISH_NOTE = "Perėjimas"                                 # perėjimo sukurti išskaitų dokumentai (atšaukiant - trinami)
GARNISH_KINDS = ("ordinary", "maintenance", "voluntary")
GARNISH_METHODS = ("max", "percent", "fixed")


def _dec_in(v):
    if v is None or str(v).strip() == "":
        return None
    try:
        return Decimal(str(v).replace(",", ".").replace(" ", ""))
    except Exception:  # noqa: BLE001
        raise ValueError("Neteisinga suma")


CHECK_KEYS = ("salary", "unpaid", "vacation", "gone", "sickpay", "gpm")


def _gpm_check(r, m, npd_status, gpm_calc, late):
    """
    „GPM nuo sausio“ sutikrinimas: kiekvienam (ir išėjusiems), kam šiais metais iki perėjimo kas nors išmokėta -
    išmokėta bruto ir GPM (pagal IŠMOKĖJIMO datą). Reikia metinei GPM312. auto_ok - abejonių nėra (GPM312 sutampa
    arba kiekvieno mėnesio GPM313 išskaidytas tiksliai) - sutikrinti nebūtina.
    """
    s = m.du_start
    if s.month == 1:
        return {"needed": False}
    paid = _paid_month_fn(r)
    income = defaultdict(lambda: ZERO)
    gap = set(resume_gap(m)) if _kind(m) == "resume" and getattr(m, "company", None) is not None else None
    for code, e in r.employees.items():
        for (y, mo), v in e.income.items():
            if v <= 0 or (code, y, mo) in late or (gap is not None and (y, mo) not in gap):
                continue
            k = paid(e, y, mo)
            if k[0] == s.year and k < (s.year, s.month):
                income[code] += v
    people = {p.person_code: p for p in m.people.filter(include=True)}
    rows = []
    for code, inc in income.items():
        p = people.get(code)
        e = r.employees.get(code)
        if p is None or not inc:
            continue
        ex_amt = _extra_for(m, code, s.year, (s.year, s.month))[0] if getattr(m, "summary", None) is not None else ZERO
        inc = inc + ex_amt
        mode, _ = _npd_verdict(npd_status.get(code) or {})
        src = ("edited" if p.gpm_ytd is not None else "gpm312" if (gpm_calc.get("_src") == "gpm312")
               else "none" if (e and e.npd_none) or mode == "none" else "calc")
        rows.append({"code": code, "name": f"{p.first_name} {p.last_name}".strip(), "id": p.id, "employed": p.employed,
                     "end_date": str(p.end_date) if p.end_date else None, "income": str(_q(inc)),
                     "gpm": str(p.gpm_ytd) if p.gpm_ytd is not None else gpm_calc.get(code), "calc": gpm_calc.get(code),
                     "extra": str(_q(ex_amt)) if ex_amt else None,
                     "src": src})
    rows.sort(key=lambda x: (not x["employed"], x["name"]))
    to = date(s.year, s.month, 1) - timedelta(days=1)
    try:
        _, exact = _npd_detect(r)
    except Exception:                                   # noqa: BLE001
        exact = {}
    months = [k for k, g in r.gpm313.items() if k[0] == s.year and k < (s.year, s.month) and g["G6"] + g["G7"] > 0]
    check = _gpm312_check(r, m) if hasattr(r, "gpm312") else None
    use312 = bool(_gpm312_cover(r, m)[1]) if check else False
    auto = use312 or len(rows) <= 1 or (bool(months) and all(k in exact for k in months))
    g313 = sum((r.gpm313[k]["G6"] + r.gpm313[k]["G7"] for k in months), ZERO)
    # kodėl gali nesutapti su GPM313: neįtraukti į perėjimą (bet šiais metais gavo pajamų) ir nepaskirstytos išmokos
    allp = {p.person_code: p for p in m.people.all()} if hasattr(m.people, "all") else {}
    excluded = []
    for code, inc in income.items():
        p = allp.get(code)
        if p is not None and not p.include and inc > 0:
            excluded.append({"id": p.id, "code": code, "name": f"{p.first_name} {p.last_name}".strip(), "income": str(_q(inc)),
                             "gpm": gpm_calc.get(code)})
    sp_choice = ((m.summary or {}).get("choices") or {}).get("sick_pay") or {}
    unassigned = [{"ym": x["ym"], "paid": x["paid"], "diff": x["diff"]} for x in ((m.summary or {}).get("sick_pay") or [])
                  if x.get("how") != "single" and x["ym"] not in sp_choice and int(x["paid"][:4]) == s.year
                  and (int(x["paid"][:4]), int(x["paid"][5:7])) < (s.year, s.month)]
    frm = f"{s.year}-01-01"
    if gap:                                             # po pertraukos - nuo pirmo pertraukos mėnesio
        gy, gm = min(gap)
        frm = max(frm, f"{gy}-{gm:02d}-01")
    return {"needed": bool(rows), "auto_ok": auto and not excluded and not unassigned, "from": frm, "to": str(to), "people": rows,
            "excluded": excluded, "unassigned": unassigned,
            "g313_gpm": str(g313), "use312": use312}


def _last_month_rows(r, m, npd_status, unpaid=None):
    """
    Paskutinio mėnesio prieš perėjimą DU, išmokamas perėjimo mėnesį (lag 1) - pateks į pirmą GPM313: bruto (Sodra),
    GPM (tos pačios pajamos kaip ankstesnį mėnesį - tas pats GPM kaip skaičiavo ankstesnė programa; kitaip - pagal NPD),
    darbuotojo Sodra. -> {kodas: {gross, gpm, sodra, pension}}
    """
    s = m.du_start
    ly, lm = _month_add(s.year, s.month, -1)
    pv = _month_add(ly, lm, -1)
    paid = _paid_month_fn(r)
    try:
        _, exact = _npd_detect(r)
    except Exception:                                   # noqa: BLE001
        exact = {}
    out = {}
    for code, e in r.employees.items():
        inc = e.income.get((ly, lm))
        if not inc or inc <= 0:
            continue
        none = bool(e.npd_none) or _npd_verdict(npd_status.get(code) or {})[0] == "none"
        ex = exact.get(paid(e, *pv)) or {}
        if e.income.get(pv) == inc and code in ex:     # ankstesnio mėn. GPM tiksliai žinomas (GPM313 išskaidytas)
            gpm = ex[code]
        else:
            P = None if none else _params(date(ly, lm, 1))
            gpm = _gpm_std(inc, P) if P is not None else _q(inc * Decimal("0.20"))
        rate = EMPLOYEE_RATE + (PENSION_RATE if e.pension else ZERO)
        emp = e.emp_contrib.get((ly, lm))
        out[code] = {"gross": str(inc), "gpm": str(gpm), "pension": bool(e.pension),
                     "sodra": str(_q(emp)) if emp is not None else str(_q(inc * rate / 100)),
                     "sodra_src": "S50" if emp is not None else "calc", "gross_src": "S50"}
    # Sodra šio mėnesio dar neturi - bruto apytiksliai (pagal algą / ankstesnius mėnesius), viskas pagal formulę
    for code, x in ((unpaid or {}).get("people") or {}).items():
        if code in out or not x.get("estimated") or code not in r.employees:
            continue
        e = r.employees[code]
        inc = Decimal(str(x.get("income") or 0))
        if inc <= 0:
            continue
        none = bool(e.npd_none) or _npd_verdict(npd_status.get(code) or {})[0] == "none"
        P = None if none else _params(date(ly, lm, 1))
        gpm = _gpm_std(inc, P) if P is not None else _q(inc * Decimal("0.20"))
        rate = EMPLOYEE_RATE + (PENSION_RATE if e.pension else ZERO)
        out[code] = {"gross": str(_q(inc)), "gpm": str(gpm), "pension": bool(e.pension), "sodra": str(_q(inc * rate / 100)),
                     "sodra_src": "calc", "gross_src": "estimated"}
    return out


def set_gpm_ytd(m, items):
    """„GPM nuo sausio“ dialogas: {id: suma | null} - null grąžina apskaičiuotą."""
    _editable(m)
    _set_gpm_ytd(m, items)


def _set_gpm_ytd(m, items):
    out = []
    for pid, v in (items or {}).items():
        p = m.people.filter(id=int(pid)).first()
        if p is None:
            continue
        p.gpm_ytd = _q(Decimal(str(v).replace(",", ".").replace(" ", ""))) if v not in (None, "") else None
        edited = set(p.edited or [])
        (edited.add if p.gpm_ytd is not None else edited.discard)("gpm_ytd")
        p.edited = sorted(edited)
        p.save(update_fields=["gpm_ytd", "edited"])
        out.append(p)
    return out


def _seen(summary, key):
    """Ką vartotojas matė sutikrindamas (apskaičiuotos sumos) - jei vėliau pasikeičia, sutikrinti reikia iš naujo."""
    if key == "unpaid":
        return {c: [x.get("gross"), x.get("gpm"), x.get("sodra")] for c, x in (summary.get("last_month") or {}).items()}
    return {x["code"]: [x.get("income"), x.get("calc")] for x in (summary.get("gpm_check") or {}).get("people") or []}


def _remember_seen(m, key):
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    ch["seen"] = dict(ch.get("seen") or {}, **{key: _seen(s, key)})
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])


def _recheck(summary):
    """Po analizės: sutikrintos sumos pasikeitė (kitos ataskaitos, NPD, darbuotojų sąrašas...) - sutikrinti iš naujo."""
    ch = summary.get("choices") or {}
    chk, seen = dict(ch.get("checked") or {}), ch.get("seen") or {}
    again = []
    for key in ("unpaid", "gpm"):
        if chk.get(key) and key in seen and seen[key] != _seen(summary, key):
            chk[key] = False
            again.append(key)
    if again:
        summary["choices"] = dict(ch, checked=chk)
        summary["recheck"] = again


def save_gpm_check(m, items, user=None):
    """
    „GPM nuo sausio – sutikrinkite“: juodraštyje - į perėjimą; patvirtintame - iškart į istoriją iki perėjimo
    (veikia tik GPM312, todėl galima ir jau skaičiuojant DU DokSkene).
    """
    from docscanner_app.models import Employee, PayrollHistoryMonth
    if m.status != "confirmed":
        _editable(m)
        _set_gpm_ytd(m, items)
        set_checked(m, "gpm", True)
        _remember_seen(m, "gpm")
        return
    changed = _set_gpm_ytd(m, items)
    s = dict(m.summary or {})                           # patvirtintame analizė nekartojama - suvestinė atnaujinama čia
    gc = dict(s.get("gpm_check") or {})
    by_id = {p.id: p for p in changed}
    gc["people"] = [dict(x, gpm=str(by_id[x["id"]].gpm_ytd) if by_id[x["id"]].gpm_ytd is not None else x.get("calc"),
                         src="edited" if by_id[x["id"]].gpm_ytd is not None else x.get("src"))
                    if x.get("id") in by_id else x for x in gc.get("people") or []]
    s["gpm_check"] = gc
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    for p in changed:
        q = (Employee.objects.filter(company=m.company, sd_series=p.sd_series, sd_number=p.sd_number)
             if is_foreign_key(p.person_code) else Employee.objects.filter(company=m.company, personal_code=p.person_code))
        e = q.first()
        if e is None:
            continue
        late = {(h.year, h.month) for h in PayrollHistoryMonth.objects.filter(employee=e)
                if getattr(h, "unpaid_income", None) and h.unpaid_income > 0}
        if p.gpm_ytd is not None:
            _apply_gpm_ytd(m, p, e, late)
    set_checked(m, "gpm", True)
    _remember_seen(m, "gpm")
    recompute_review_done(m, "gpm_check")
    _regen_declaration(m.company, "GPM312", m.du_start.year, None)


def _regen_declaration(company, form, year, month):
    """Jau sugeneruota, bet nepateikta deklaracija - perskaičiuojama (blokavimas nuimamas, sumos atnaujinamos)."""
    from docscanner_app.models import PayrollDeclaration
    if not PayrollDeclaration.objects.filter(company=company, form=form, year=year, month=month) \
            .exclude(status__in=("submitted", "accepted")).exists():
        return
    try:
        from ..services import generate_declaration
        generate_declaration(company, form, year=year, month=month)
    except Exception:                                   # noqa: BLE001
        logger.exception("Perėjimas: %s %s-%s perskaičiuoti nepavyko", form, year, month)


def include_for_gpm312(m, pid, user=None):
    """Išėjęs darbuotojas, neįtrauktas į perėjimą, bet šiais metais gavęs pajamų - įtraukiamas (reikia GPM312)."""
    p = m.people.get(id=int(pid))
    if m.status == "confirmed":
        bl = recompute_blockers(m)
        if bl:
            raise ValueError("Pakeisti nebegalima (" + "; ".join(bl) + ")")
    else:
        _editable(m)
    p.include = True
    p.edited = sorted(set(p.edited or []) | {"include"})
    p.save(update_fields=["include", "edited"])
    if m.status == "confirmed":
        res = recompute_confirmed(m, apply=True, user=user)
        if res["status"] != "ok":
            raise ValueError(f"Nepavyko perskaičiuoti: {res.get('reason')}")
        _regen_declaration(m.company, "GPM312", m.du_start.year, None)


def save_last_check(m, sheet, unpaid, user=None):
    """
    Paskutinio mėn. DU pagal žiniaraštį + neišmokėta: juodraštyje - į perėjimą; patvirtintame - perskaičiuojama
    (pirmas GPM313 ir išmokėjimas keičiasi), jei DokSkene dar nėra patvirtintų DU.
    """
    if m.status != "confirmed":
        _editable(m)
        _set_last_month(m, sheet)
        _set_unpaid(m, unpaid)
        set_checked(m, "unpaid", True)
        _remember_seen(m, "unpaid")
        return
    bl = recompute_blockers(m)
    if bl:
        raise ValueError("Pakeisti nebegalima (" + "; ".join(bl) + ") – pataisykite DU arba pateikite patikslintą deklaraciją")
    _set_last_month(m, sheet)
    _set_unpaid(m, unpaid)
    set_checked(m, "unpaid", True)
    _remember_seen(m, "unpaid")
    res = recompute_confirmed(m, apply=True, user=user)
    if res["status"] != "ok":
        raise ValueError(f"Nepavyko perskaičiuoti: {res.get('reason')}")
    _regen_declaration(m.company, "GPM313", m.du_start.year, m.du_start.month)
    _regen_declaration(m.company, "GPM312", m.du_start.year, None)


def declaration_block(company, form, year, month=None):
    """
    Deklaracijos negalima pateikti, kol nesutikrintos perėjimo sumos: GPM313 už perėjimo mėnesį (paskutinio mėnesio
    DU iš ankstesnės programos) ir GPM312 už perėjimo metus (GPM nuo sausio). -> klaidos tekstas arba None.
    """
    from docscanner_app.models import PayrollMigration
    m = PayrollMigration.objects.filter(company=company, status="confirmed").order_by("-confirmed_at").first()
    if m is None or m.mode != "full" or not m.du_start:
        return None
    s = m.summary or {}
    chk = (s.get("choices") or {}).get("checked") or {}
    if form == "GPM313" and (year, month) == (m.du_start.year, m.du_start.month) and s.get("last_month") \
            and not chk.get("unpaid") and _last_check_open(m):
        return ("Perėjimas: sutikrinkite paskutinio mėnesio prieš perėjimą DU (bruto, GPM, į rankas) su ankstesnės "
                "programos žiniaraščiu – „Perėjimas iš kitos programos“ → „Perėjime reikia patikslinti“")
    gc = s.get("gpm_check") or {}
    if form == "GPM312" and year == m.du_start.year and gc.get("needed") and not gc.get("auto_ok") and not chk.get("gpm"):
        return ("Perėjimas: sutikrinkite GPM nuo sausio iki perėjimo su ankstesne programa – „Perėjimas iš kitos "
                "programos“ → „Perėjime reikia patikslinti“")
    return None


def set_last_month(m, items):
    """Paskutinio mėnesio DU kaip žiniaraštyje: {kodas: {gross, gpm}} - pateks į pirmą GPM313 ir GPM312."""
    _editable(m)
    _set_last_month(m, items)


def _set_last_month(m, items):
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    cur = dict(ch.get("last_month") or {})
    for code, v in (items or {}).items():
        v = v or {}
        rec = {}
        for k in ("gross", "gpm", "sodra", "net"):
            x = v.get(k)
            if x not in (None, ""):
                d = _q(Decimal(str(x).replace(",", ".").replace(" ", "")))
                if d < 0:
                    raise ValueError("Suma negali būti neigiama")
                rec[k] = str(d)
        if rec:
            cur[str(code)] = rec
        else:
            cur.pop(str(code), None)
    ch["last_month"] = cur
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])


def set_checked(m, key, value=True):
    """Perėjimo „Patikrinkite“ sąrašas: vartotojas pažymėjo, kad patikrino (algos, neišmokėta, atostogos...)."""
    if key not in CHECK_KEYS:
        raise ValueError("Neteisingas punktas")
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    chk = dict(ch.get("checked") or {})
    if value:
        chk[key] = True
    else:
        chk.pop(key, None)
    ch["checked"] = chk
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])


def summed_norm_hours(m, p):
    """Suminė, laikotarpis prasidėjo prieš DU pradžią: darbo valandos pagal normą nuo laikotarpio pradžios iki DU pradžios."""
    if getattr(p, "work_time_mode", "01") != "02":
        return None
    start = getattr(p, "summed_period_start", None) or summed_default_start(m)
    if not start or start >= m.du_start:
        return None
    from ..work_calendar import is_holiday, scheduled_hours
    week = _person_week(p)
    if p.start_date and p.start_date > start:
        start = p.start_date
    total = ZERO
    for d in _dates(start, m.du_start - timedelta(days=1)):
        if d.weekday() < 5 and not is_holiday(d):
            total += Decimal(str(scheduled_hours(d, week) or 0))
    return total.quantize(Decimal("0.01"))


def bulk_people(m, op, lpk4=None, lpk_code=None):
    """
    Veiksmai visiems dirbantiems iš karto (perėjimo lentelė):
      vdu_ok - visi pažymėti VDU mėnesiai patikrinti; summed_norm - suminės valandos pagal normą (kur neįvesta);
      lpk_group - ta pati profesija visiems tos LPK grupės darbuotojams be profesijos.
    Grąžina pakeistų darbuotojų skaičių.
    """
    _editable(m)
    n = 0
    ppl = list(m.people.filter(include=True, employed=True))
    if op == "lpk_group":
        if not lpk4 or not lpk_code or not str(lpk_code).startswith(str(lpk4)):
            raise ValueError("Pasirinkite profesiją iš tos pačios grupės")
        for p in ppl:
            if p.lpk4 == lpk4 and not p.lpk_code:
                update_person(m, p.id, {"lpk_code": lpk_code})
                n += 1
        return n
    for p in ppl:
        edited = set(p.edited or [])
        if op == "vdu_ok":
            st = vdu_state(m, p)
            if not st or not st.get("check"):
                continue
            months = dict(getattr(p, "vdu_months", None) or {})
            for row in st.get("rows") or []:
                if row.get("flag"):
                    months[row["ym"]] = {**(months.get(row["ym"]) or {}), "ok": True}
            p.vdu_months = _clean_vdu_months(months)
            edited.add("vdu_months")
        elif op == "summed_norm":
            if getattr(p, "summed_worked_hours", None) is not None:
                continue
            h = summed_norm_hours(m, p)
            if h is None:
                continue
            p.summed_worked_hours = h
            edited.add("summed_worked_hours")
        else:
            raise ValueError("Neteisingas veiksmas")
        p.edited = sorted(edited)
        p.save()
        if p.employee_id:
            sync_employee(m, p, {"vdu_months"} if op == "vdu_ok" else {"summed_worked_hours"})
        n += 1
    return n


def set_garnish(m, answer, items=None):
    """
    Išskaitos (antstoliai, alimentai) - Sodros ir VMI ataskaitose jų nėra, todėl klausiame.
    Patvirtinus: sukuriami išskaitų dokumentai, o paskutinio mėn. neišmokėta padalijama darbuotojui ir išskaitos gavėjui.
    """
    _editable(m)
    if answer not in ("yes", "no"):
        raise ValueError("Neteisingas pasirinkimas")
    clean = []
    if answer == "yes":
        ppl = {p.person_code: p for p in m.people.filter(include=True, employed=True)}
        for it in items or []:
            code = str(it.get("person_code") or "")
            p = ppl.get(code)
            if p is None:
                raise ValueError("Pasirinkite darbuotoją")
            name = f"{p.first_name} {p.last_name}"
            kind = it.get("kind") if it.get("kind") in GARNISH_KINDS else "ordinary"
            method = it.get("method") if it.get("method") in GARNISH_METHODS else "max"
            pct, amt = _dec_in(it.get("percent")), _dec_in(it.get("amount"))
            if method == "percent" and not (pct and 0 < pct <= 100):
                raise ValueError(f"{name}: nurodykite išskaitos procentą")
            if method == "fixed" and not (amt and amt > 0):
                raise ValueError(f"{name}: nurodykite išskaitos sumą")
            last, debt = _dec_in(it.get("last_amount")), _dec_in(it.get("total_debt"))
            if last is not None and last < 0 or debt is not None and debt < 0:
                raise ValueError(f"{name}: neteisinga suma")
            if kind == "ordinary" and not debt:          # be likučio išskaita niekada nesustotų
                raise ValueError(f"{name}: nurodykite, kiek skolos liko išieškoti (iš antstolio patvarkymo, "
                                 "atėmus jau išskaitytas sumas)")
            if kind == "maintenance":
                debt = None                              # alimentai - periodinė išmoka, ne skola
            clean.append({"person_code": code, "kind": kind, "method": method,
                          "percent": str(pct) if method == "percent" else None,
                          "amount": str(amt) if method == "fixed" else None,
                          "recipient_name": str(it.get("recipient_name") or "").strip()[:150],
                          "recipient_iban": str(it.get("recipient_iban") or "").replace(" ", "").upper()[:34],
                          "case_no": str(it.get("case_no") or "").strip()[:60],
                          "total_debt": str(debt) if debt is not None else None,
                          "last_amount": str(last) if last else None})
        if not clean:
            raise ValueError("Pridėkite bent vieną išskaitą arba pasirinkite „Ne“")
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    ch["garnish"] = {"answer": answer, "items": clean}
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])


def set_advance_answer(m, ym_key, answer):
    """Paskutinio mėn. permoka: „yes“ - avansas (vartotojas paskirsto), „no“ - ligos dienos / kitos išmokos."""
    _editable(m)
    if answer not in ("yes", "no") or not re.fullmatch(r"\d{4}-\d{2}", str(ym_key or "")):
        raise ValueError("Neteisingas pasirinkimas")
    s = dict(m.summary or {})
    ch = dict(s.get("choices") or {})
    ch["advance"] = dict(ch.get("advance") or {}, **{ym_key: answer})
    s["choices"] = ch
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    analyze_async(m)


# ============================================================
# Pertrauka: DU DokSkene neskaičiuotas (skaičiuota kita programa) - atpažinimas ir atnaujinimas
# ============================================================

GAP_SNOOZE_DAYS = 14


def gap_state(company, today=None):
    """
    Ar DU DokSkene praleistas: pirmas nepatvirtintas mėnuo M nuo DU pradžios, o jau baigėsi ir M+1 (vartotojas galėjo
    tik vėluoti - todėl ne iškart po 15 d.). -> None arba {first, months, new_start, mode, can_snooze}
    mode: "move" - DokSkene dar nėra patvirtintų DU (perkeliama to paties perėjimo pradžia), "resume" - naujas perėjimas
    pertraukos mėnesiams (ankstesni patvirtinti mėnesiai lieka). Duomenys iš pirmo perėjimo naudojami abiem atvejais.
    """
    from docscanner_app.models import PayrollMigration
    from ..readiness import external_months
    m = PayrollMigration.objects.filter(company=company, status="confirmed").order_by("-confirmed_at").first()
    if m is None or m.mode != "full":
        return None
    today = today or timezone.localdate()
    dok, ext = _dok_months(company), set(external_months(company) or [])
    cur = (today.year, today.month)
    y, mo = m.du_start.year, m.du_start.month
    first = None
    while (y, mo) < cur:
        if (y, mo) not in dok and (y, mo) not in ext:
            first = (y, mo)
            break
        y, mo = _month_add(y, mo, 1)
    if first is None or today < date(*_month_add(*_month_add(*first, 1), 1), 1):
        return None                                     # M+1 dar nesibaigė - gal tik vėluoja
    snooze = (m.summary or {}).get("gap_snooze") or {}
    if snooze.get("ym") == f"{first[0]}-{first[1]:02d}" and snooze.get("until") and today.isoformat() < snooze["until"]:
        return None
    months, y, mo = [], first[0], first[1]
    while (y, mo) < cur:
        if (y, mo) not in dok:
            months.append(f"{y}-{mo:02d}")
        y, mo = _month_add(y, mo, 1)
    return {"first": f"{first[0]}-{first[1]:02d}", "months": months, "new_start": f"{cur[0]}-{cur[1]:02d}-01",
            "mode": "resume" if dok else "move", "migration_id": m.id}


def gap_snooze(company, days=GAP_SNOOZE_DAYS):
    """„Skaičiuosiu dabar“ / „Primink vėliau“ - pranešimas apie šį mėnesį nerodomas `days` dienų."""
    st = gap_state(company)
    if not st:
        return None
    from docscanner_app.models import PayrollMigration
    m = PayrollMigration.objects.get(id=st["migration_id"])
    m.summary = dict(m.summary or {}, gap_snooze={
        "ym": st["first"], "until": (timezone.localdate() + timedelta(days=days)).isoformat()})
    m.save(update_fields=["summary", "updated_at"])
    return st


@transaction.atomic
def gap_resolve(company, start=None):
    """
    „Atnaujinti perėjimą nuo …“: be patvirtintų DU - to paties perėjimo pradžia perkeliama (vartotojo įvesti duomenys
    lieka, įkeliamos naujos ataskaitos); su patvirtintais - naujas perėjimas pertraukos mėnesiams (start_resume).
    -> perėjimas (juodraštis), kurį vartotojas užbaigia „Perėjimas“ puslapyje.
    """
    from docscanner_app.models import PayrollMigration
    st = gap_state(company) or {}
    m = PayrollMigration.objects.filter(company=company, status="confirmed").order_by("-confirmed_at").first()
    if m is None:
        raise ValueError("Patvirtinto perėjimo nėra")
    d = start or date.fromisoformat(st.get("new_start") or timezone.localdate().replace(day=1).isoformat())
    d = d.replace(day=1)
    if _dok_months(company):
        return start_resume(m, d)
    reopen(m)
    m.refresh_from_db()
    s = dict(m.summary or {})
    s.pop("gap_snooze", None)
    m.summary = s
    m.save(update_fields=["summary", "updated_at"])
    set_start(m, d)
    m.refresh_from_db()
    return m
