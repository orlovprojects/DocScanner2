"""
Perėjimų derinimas (tik admin): patikrinimai iš išsaugotos analizės, „sausas“ perskaičiavimas dabartiniu kodu
(niekas neišsaugoma) ir visų failų ZIP - kad būtų galima atkartoti klaidą lokaliai.
"""
import io
import json
import time
import zipfile
from decimal import Decimal, InvalidOperation

from django.db import transaction

# laukai, kuriuos lyginame: išsaugota vs perskaičiuota dabartiniu kodu
DIFF_FIELDS = ("employed", "include", "start_date", "end_date", "base_amount", "pay_form", "unpaid_amount", "lpk4",
               "work_time_mode", "npd_mode", "pension", "transition_state", "transition_until", "advance_amount",
               "vacation_balance", "first_name", "last_name")
LEVELS = {"error": 0, "warn": 1, "info": 2}


def _d(v):
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except (InvalidOperation, ValueError):
        return None


def _name(p):
    return f"{p.first_name} {p.last_name}".strip() or p.person_code


def _names(items, n=6):
    items = list(items)
    return ", ".join(items[:n]) + (f" ir dar {len(items) - n}" if len(items) > n else "")


def checks(m, summary=None, people=None):
    """[{level, code, text}] - kas gali būti negerai (iš išsaugotų duomenų, be perskaičiavimo)."""
    from .services import ANALYZE_VERSION
    s = summary if summary is not None else (m.summary or {})
    people = list(people if people is not None else m.people.all())
    out = []

    def add(level, code, text):
        out.append({"level": level, "code": code, "text": text})

    draft = m.status != "confirmed"
    active = [p for p in people if p.include and p.employed]
    job = s.get("job") or {}
    if job.get("state") == "error":
        add("error", "job_error", f"Analizė nepavyko: {job.get('error')}")
    if job.get("state") == "running":
        add("warn", "job_running", f"Analizė vykdoma nuo {job.get('since')} (jei seniau nei 10 min. - pakibo)")
    if draft and m.files.exists() and s.get("analyze_v") != ANALYZE_VERSION:
        add("info", "old_analysis", f"Analizė senesnės versijos ({s.get('analyze_v')} ≠ {ANALYZE_VERSION}) - "
                                    "bus perskaičiuota atidarius")

    # failai
    if not m.files.exists() and m.mode != "sdup":
        add("warn", "no_files", "Neįkelta nė viena ataskaita")
    chk = s.get("checklist") or {}
    miss_inc = [x["ym"] for x in chk.get("income") or [] if not x.get("ok")]
    miss_313 = [x["ym"] for x in chk.get("gpm313") or [] if not x.get("ok")]
    if miss_inc:
        add("error", "missing_income", f"Trūksta S50/SAM už {_names(miss_inc, 12)} (VDU, metų sumos netikslios)")
    if miss_313:
        add("error", "missing_313", f"Trūksta GPM313 už {_names(miss_313, 12)} (GPM312, neišmokėta - netikslu)")
    sd = s.get("sdup_check") or {}
    if sd.get("employees_file") and sd.get("s29_fresh") is False:
        add("warn", "s29_old", f"S29 pasenusi ({sd.get('s29_date')})" if sd.get("s29_date")
            else "S29 neįkelta - kas dirba, nustatyta tik pagal S31 / pajamas")
    for w in s.get("warnings") or []:
        add("error" if w.startswith("Neįtraukta kitos įmonės") else "warn",
            "foreign_files" if w.startswith("Neįtraukta kitos įmonės") else "warning", w)

    # neišmokėta
    u = s.get("unpaid_calc") or {}
    if u.get("last_missing"):
        add("warn", "last_missing", f"S50 neturi {u['last_missing']} pajamų - neišmokėta apskaičiuota apytiksliai pagal algą")
    rest = [x for x in u.get("missing") or [] if x != u.get("last_missing")]
    if rest:
        add("error", "unpaid_missing", f"Neišmokėta neįvertinta - trūksta mėnesių: {_names(rest, 12)}")
    if s.get("lag") == 1:
        calc_codes = set(u.get("people") or {})        # kam skaičiuota neišmokėta (be pajamų paskutinį mėn. - nėra ko mokėti)
        none = [_name(p) for p in active if p.unpaid_amount is None
                and not (p.start_date and m.du_start and p.start_date >= m.du_start)
                and (not calc_codes or p.person_code in calc_codes or u.get("last_missing"))]
        if none:
            add("error" if not draft else "warn", "unpaid_none",
                f"DU mokamas kitą mėnesį, bet neišmokėta suma neįvesta: {_names(none)}"
                + (" - paskutinio mėnesio DU išmokėjimas DokSkene neapskaitytas" if not draft else ""))
    # vartotojas pašalino / pažymėjo „nedirba“, nors paskutinį mėnesį turi pajamų (gal klaida, gal ne DU - pvz. valdyba)
    calc_people = u.get("people") or {}
    excl = [f"{_name(p)} ({calc_people[p.person_code].get('income')} €)" for p in people
            if (not p.include or not p.employed) and not p.end_date and p.person_code in calc_people
            and (_d(calc_people[p.person_code].get("income")) or 0) > 0]
    if excl:
        add("warn", "excluded_income", f"Neįtraukti / „nedirba“, bet paskutinį mėnesį turi pajamų: {_names(excl)}")
    if u.get("lag_ambiguous"):
        ch = u.get("lag_choice")
        add("warn" if ch is None else "info", "lag_ambiguous",
            ("Neįkelti GPM313 - " if u.get("lag_reason") == "no_313" else "Sumos kas mėnesį vienodos - ")
            + "DU išmokėjimo mėnuo nenustatomas iš ataskaitų: "
            + ("vartotojas dar nepasirinko (laikoma „kitą mėnesį“)" if ch is None
               else f"vartotojas pasirinko „{'tą patį' if ch == 0 else 'kitą'} mėnesį“"))
    if u.get("guessed") or s.get("lag_guessed"):
        add("warn", "lag_guessed", "Išmokėjimo mėnuo (tas pats / kitas) atspėtas - patikrinkite neišmokėtas sumas")
    if s.get("lag") is None and m.files.exists():
        add("error", "lag_none", "Nepavyko nustatyti, kada mokamas DU - neišmokėta neapskaičiuota")
    arr = _d(u.get("arrears_gross")) or Decimal(0)
    if arr > 0:
        add("warn", "arrears", f"Anksčiau neišmokėta (įsiskolinimai) {arr} € bruto - patikrinkite, ar tikrai")
    calc = u.get("people") or {}
    big, neg = [], []
    for p in active:
        x = calc.get(p.person_code) or {}
        un, net = _d(p.unpaid_amount), _d(x.get("net"))
        if un is not None and un < 0:
            neg.append(_name(p))
        if un and net and un > net * Decimal("1.6") and "unpaid_amount" not in (p.edited or []):
            big.append(f"{_name(p)} ({un} € > {net} €)")
    if neg:
        add("error", "unpaid_negative", f"Neigiama neišmokėta suma: {_names(neg)}")
    if big:
        add("warn", "unpaid_big", f"Neišmokėta gerokai daugiau nei mėnesio alga į rankas: {_names(big)}")
    total = sum((_d(p.unpaid_amount) or Decimal(0) for p in people if p.include), Decimal(0))
    add("info", "unpaid_total", f"Neišmokėta iš viso: {total} €" + (f" · paskutinį mėnesį išmokėjo sena programa ({u['paid_last']})"
                                                                   if u.get("paid_last") else ""))

    # GPM313 vs Sodra pagal mėnesius
    bad = [c["ym"] for c in s.get("checks") or [] if not c.get("ok")]
    if bad:
        add("warn", "gpm_vs_sodra", f"GPM313 ir Sodros pajamos nesutampa: {_names(bad, 12)}")

    # darbuotojai
    s29_missing = set(s.get("s29_missing") or [])
    gone = [p for p in active if p.id in s29_missing]
    if gone:
        share = len(gone) / max(1, len(active))
        add("error" if share > 0.3 else "warn", "s29_missing",
            f"Nėra naujame S29: {len(gone)} iš {len(active)}" + (" - greičiausiai įkelta ne ta S29" if share > 0.3 else "")
            + f" ({_names(_name(p) for p in gone)})")
    if draft:
        for code, label, cond in (
                ("no_lpk", "be profesijos", lambda p: not p.lpk_code),
                ("no_salary", "be algos", lambda p: not (_d(p.base_amount) or 0) > 0),
                ("no_start", "be darbo pradžios", lambda p: not p.start_date),
                ("no_vacation", "be atostogų likučio", lambda p: p.vacation_balance is None)):
            bad_p = [_name(p) for p in active if cond(p)]
            if bad_p:
                add("info", code, f"{len(bad_p)} {label} (pildo vartotojas): {_names(bad_p)}")
    else:
        no_emp = [_name(p) for p in active if not p.employee_id]
        if no_emp:
            add("error", "no_employee", f"Patvirtinta, bet nesukurti darbuotojai: {_names(no_emp)}")
    # alga labai skiriasi nuo paskutinių mėnesių pajamų (pvz. sukeistos algos, valandinis įkainis vietoj mėnesinės)
    vin = s.get("vdu_inputs") or {}
    odd = []
    for p in active:
        by_m = (vin.get(p.person_code) or {}).get("income") or {}
        inc = sorted(_d(v) for v in by_m.values() if _d(v))
        base = _d(p.base_amount)
        if not inc or not base or (p.pay_form or "monthly") != "monthly":
            continue
        med = inc[len(inc) // 2]
        last3 = [_d(by_m[k]) for k in sorted(by_m)[-3:]]
        stable = len(last3) == 3 and max(last3) - min(last3) <= 1
        if base > med * 2 or base < med / 2 or (stable and abs(base - last3[-1]) > last3[-1] * Decimal("0.15")):
            odd.append(f"{_name(p)} (alga {base} €, pajamos ~{last3[-1] if stable else med} €)")
    if odd:
        add("warn", "salary_odd", f"Mėnesinė alga labai skiriasi nuo Sodros pajamų: {_names(odd)}")
    ow = s.get("owners") or {}
    if ow:
        add("info", "owners", f"Ne darbuotojai ({', '.join(sorted({v.get('role', '') for v in ow.values()}))}): {len(ow)}")
    sc = s.get("salary_check") or {}
    if sc:
        add("info", "salary_check", f"Alga pasiūlyta pagal Sodrą (reikia patikrinti): {len(sc)}")
    sa = s.get("summed_auto") or {}
    off = [_name(p) for p in active if p.person_code in sa and p.work_time_mode != "02"]
    if off:
        add("info", "summed_off", f"Suminė pasiūlyta, bet perjungta į standartinę: {_names(off)}")
    mid = [_name(p) for p in active if p.work_time_mode == "02" and getattr(p, "summed_worked_hours", None) is None]
    if mid and draft:
        add("info", "summed_hours", f"Suminė be dirbtų valandų laikotarpio pradžioje: {len(mid)}")
    out.sort(key=lambda c: LEVELS[c["level"]])
    return out


def _row(p):
    return {f: (str(getattr(p, f, None)) if getattr(p, f, None) is not None else None) for f in DIFF_FIELDS}


def dry_run(m):
    """
    Perskaičiuoja dabartiniu kodu ir viską atšaukia (transakcija atmetama). Grąžina: kas pasikeistų
    (darbuotojų laukai, nauji / dingę), naujos analizės patikrinimai ir trukmė.
    """
    from .services import analyze
    before = {p.person_code: (p, _row(p)) for p in m.people.all()}
    old_s = m.summary or {}
    t0 = time.monotonic()
    error = None
    with transaction.atomic():
        try:
            analyze(m)
            after_people = list(m.people.all())
            new_s = m.summary or {}
            fresh_checks = checks(m, new_s, after_people)
        except Exception as e:                          # noqa: BLE001 - parodome adminui
            error, after_people, new_s, fresh_checks = f"{e.__class__.__name__}: {e}", [], {}, []
        transaction.set_rollback(True)                  # nieko neišsaugome
    m.refresh_from_db()
    secs = round(time.monotonic() - t0, 2)
    after = {p.person_code: (p, _row(p)) for p in after_people}
    changed, added, removed = [], [], []
    for code, (p, row) in after.items():
        if code not in before:
            added.append(_name(p))
            continue
        old = before[code][1]
        diff = {}
        for f in DIFF_FIELDS:
            a, b = old[f], row[f]
            if a != b and not (_d(a) is not None and _d(a) == _d(b)):
                diff[f] = [a, b]
        if diff:
            changed.append({"name": _name(p), "code": code[:3] + "…" + code[-2:], "edited": sorted(p.edited or []),
                            "diff": diff})
    removed = [_name(p) for code, (p, _) in before.items() if code not in after]
    ou, nu = old_s.get("unpaid_calc") or {}, new_s.get("unpaid_calc") or {}
    return {
        "error": error, "seconds": secs,
        "summary": {k: [str(ou.get(k)), str(nu.get(k))] for k in ("total", "paid_ahead", "arrears_gross", "paid_last", "missing")
                    if str(ou.get(k)) != str(nu.get(k))}
        | ({"lag": [old_s.get("lag"), new_s.get("lag")]} if old_s.get("lag") != new_s.get("lag") else {}),
        "changed": changed, "added": added, "removed": removed, "checks": fresh_checks,
        "confirmed": m.status == "confirmed",
    }


def _all_fields(obj):
    from django.forms.models import model_to_dict
    d = model_to_dict(obj)
    d.pop("migration", None)
    return d


def bundle(m):
    """
    ZIP klaidai atkartoti: visi perėjimo failai, summary.json (analizės rezultatas), people.json (visi darbuotojų laukai
    + ką vartotojas keitė ranka), settings.json (DU nustatymai, kurie keičia skaičiavimą), checks.json, migration.json.
    """
    from .services import ANALYZE_VERSION
    dump = lambda v: json.dumps(v, ensure_ascii=False, indent=1, default=str)   # noqa: E731
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        seen = set()
        for f in m.files.all():
            name = f.file_name or f"file_{f.id}"
            if name in seen:
                name = f"{f.id}_{name}"
            seen.add(name)
            z.writestr(f"files/{name}", f.content or "")
        people = list(m.people.all())
        z.writestr("summary.json", dump(m.summary or {}))
        z.writestr("people.json", dump([_all_fields(p) for p in people]))
        z.writestr("checks.json", dump(checks(m, people=people)))
        try:
            from ..services import _settings
            st = _all_fields(_settings(m.company))
            secret = ("pass", "secret", "token", "key", "cred", "user", "login", "cert", "pin", "email", "phone", "iban")
            z.writestr("settings.json", dump({k: v for k, v in st.items()
                                              if not any(x in k.lower() for x in secret)}))   # be slaptažodžių ir kontaktų
        except Exception as e:                          # noqa: BLE001
            z.writestr("settings.json", dump({"error": str(e)}))
        z.writestr("migration.json", dump({
            "id": m.id, "company": m.company.name, "company_code": m.company.company_code, "du_start": m.du_start,
            "status": m.status, "mode": m.mode, "kind": getattr(m, "kind", ""), "gap_mode": m.gap_mode,
            "history": getattr(m, "history", None), "confirmed_at": getattr(m, "confirmed_at", None),
            "updated_at": m.updated_at, "analyze_version_now": ANALYZE_VERSION,
            "other_payments": list(m.other_payments.values()),
        }))
    return buf.getvalue()


def list_rows():
    """Visi perėjimai su patikrinimų santrauka (be perskaičiavimo - greitai)."""
    from docscanner_app.models import PayrollMigration
    rows = []
    for m in PayrollMigration.objects.select_related("company", "company__user").order_by("-updated_at")[:300]:
        people = list(m.people.all())
        c = checks(m, people=people)
        active = [p for p in people if p.include and p.employed]
        rows.append({
            "id": m.id, "company_id": m.company_id, "company_name": m.company.name,
            "company_code": m.company.company_code or "", "user_email": getattr(m.company.user, "email", ""),
            "user_id": m.company.user_id,
            "status": m.status, "mode": m.mode, "kind": getattr(m, "kind", "") or "initial",
            "du_start": m.du_start.isoformat() if m.du_start else None,
            "updated_at": m.updated_at.isoformat() if m.updated_at else None,
            "files": m.files.count(), "people": len(people), "active": len(active),
            "unpaid": str(sum((_d(p.unpaid_amount) or Decimal(0) for p in people if p.include), Decimal(0))),
            "errors": sum(1 for x in c if x["level"] == "error"), "warns": sum(1 for x in c if x["level"] == "warn"),
            "checks": c,
        })
    return rows
