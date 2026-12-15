"""
Vieno darbuotojo mėnesio DU skaičiavimas: tabelis -> priskaitymai -> mokesčiai -> išmokėti.

Grynas modulis (be DB). DB adapteris (services) surenka EmployeeMonthInput iš modelių
ir išsaugo EmployeeMonthResult į PayrollRun / PayrollLine / PayrollEmployeeResult.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .averages import VduMonth, calc_daily_vdu, downtime_pay, pay_by_days
from .gross import TermsSegment, calc_base_pay, monthly_hourly_rate, multiplier_pay
from .seed_data import SYSTEM_PAY_CODES
from .taxes import HUNDRED, ZERO, TaxInput, calc_npd, calculate, q2
from .timesheet import FD, Event, employer_sick_days, generate, roster_of, segment_on
from .work_calendar import is_holiday, month_norm

CODES = {c["code"]: c for c in SYSTEM_PAY_CODES}

HOUR_TYPE_CODES = {
    "overtime": "VRS", "night": "NAK", "rest_day": "POI", "holiday": "SVN",
    "ot_rest": "VRP", "ot_night": "VRN", "ot_holiday": "VRF",
}


@dataclass
class Line:
    code: str
    amount: Decimal
    quantity: Decimal = ZERO
    rate: Decimal = ZERO
    note: str = ""
    sodra_part: Decimal = None   # kiek sumos apmokestinama Sodra (užpildo _tax_input)


@dataclass
class EmployeeMonthInput:
    year: int
    month: int
    segments: list                           # TermsSegment
    events: list = field(default_factory=list)       # timesheet.Event
    overrides: dict = field(default_factory=dict)    # tabelio rankiniai pakeitimai
    roster_extra: dict = field(default_factory=dict) # suminė: naktinės / šventinės val. iš pamainų
    employed_from: date = None
    employed_to: date = None

    vdu_months: list = field(default_factory=list)   # VduMonth x3
    bonuses: list = field(default_factory=list)      # BonusRecord
    extra_lines: list = field(default_factory=list)  # Line (premijos, dovanos, DPN...)
    deductions: list = field(default_factory=list)   # Line (ANT, PRF, ISK...) - teigiamos sumos
    garnishments: list = field(default_factory=list) # išskaitos pagal dokumentus: dict(id, kind, method, percent, amount, remaining, doc)
    advance_paid: Decimal = ZERO

    # darbuotojas / sutartis / įmonė
    npd_mode: str = "standard"
    npd_override: object = None                       # šio mėnesio NPD ranka (Decimal; 0 - netaikyti), None - pagal kortelę
    pension_accumulation: bool = False
    progressive_request: bool = False
    fixed_term: bool = False
    na_rate: Decimal = Decimal("0.14")
    pays_gar_ilg: bool = True
    sick_pay_pct: Decimal = Decimal("62.06")
    grindys_applies: bool = False
    insured_fraction: Decimal = Decimal("1")          # grindims: draustų dienų dalis mėnesyje
    study_paid: bool = False                          # stažas > 5 m.
    vacation_settlement_days: Decimal = ZERO          # atleidžiant: >0 kompensacija (KMP), <0 pereikvota (ATG)

    # metų kaupiniai
    gpm_taxable_ytd: Decimal = ZERO
    vsd_base_ytd: Decimal = ZERO
    limits_used_ytd: dict = field(default_factory=dict)   # {"DOV": 50, "SVD": 0}


@dataclass
class EmployeeMonthResult:
    lines: list
    taxes: object
    timesheet: object
    daily_vdu: Decimal
    payable: Decimal
    limits_used: dict
    tax_input: object = None
    sdup_hours: Decimal = ZERO
    warnings: list = field(default_factory=list)
    npd_auto: Decimal = ZERO                          # NPD pagal kortelę / formulę (palyginimui, kai nustatytas ranka)

    @property
    def gross(self):
        return self.taxes.gross


def _vdu(inp, P, primary):
    norm = month_norm(inp.year, inp.month, primary.week, primary.workload)
    r = calc_daily_vdu(
        date(inp.year, inp.month, 1), inp.vdu_months, inp.bonuses,
        fallback_monthly=primary.base_amount if primary.pay_form == "monthly" else primary.base_amount * norm.hours,
        fallback_days=norm.work_days,
        floor_mma=P.mma, floor_workload=primary.workload, floor_days=norm.work_days,
    )
    return r


def _vdu_days_pay(ts, kind, daily_vdu, hourly_vdu, bonus_part, pct=HUNDRED, use="norm"):
    """
    Išmoka pagal VDU už įvykio dienas -> (suma, kiekis, tarifas).
    Suminė apskaita (CAL-03): valandinis VDU x valandos (atostogoms - normos, kitiems - pamainos), kai yra istorija.
    """
    days = ts.event_workdays(kind)
    if not days:
        return None
    if ts.summed and hourly_vdu and hourly_vdu > 0:
        hours = sum(((d.norm_hours if use == "norm" else (d.scheduled_hours or d.norm_hours)) for d in days), ZERO)
        amount = q2((hourly_vdu * hours + bonus_part * len(days)) * pct / HUNDRED)
        return amount, hours, q2(hourly_vdu)
    n = len(days)
    return pay_by_days(daily_vdu, n, pct), Decimal(n), q2(daily_vdu)


def _build_lines(inp, P, ts, primary, daily_vdu, warnings, hourly_vdu=ZERO, bonus_part=ZERO):
    lines = []

    # 1. Alga / valandinis
    base = calc_base_pay(inp.year, inp.month, inp.segments, ts.absent_dates(),
                         inp.employed_from, inp.employed_to, P)
    warnings.extend(base.warnings)
    for gl in base.lines:
        line = Line(gl.code, gl.amount, gl.hours, gl.rate)
        line.date_from = gl.date_from   # SDUP: grupė pagal laikotarpį
        lines.append(line)

    # 2. Pagal VDU
    for kind, code, pct, use in (("vacation", "ATO", HUNDRED, "norm"), ("parent_day", "MAM", HUNDRED, "shift")):
        r = _vdu_days_pay(ts, kind, daily_vdu, hourly_vdu, bonus_part, pct, use)
        if r:
            lines.append(Line(code, r[0], r[1], r[2]))

    if any(e.kind == "vacation_prepaid" for e in inp.events):
        warnings.append("Dalis kasmetinių atostogų apmokėta ankstesnėje programoje – atostoginiai neišmokami dar kartą, "
                        "o šio mėnesio dalis įtraukiama į SAM (Sodros taisyklių 51.4 p.).")

    if inp.study_paid:
        n = len(ts.event_workdays("study"))
        if n:
            lines.append(Line("MOK", pay_by_days(daily_vdu, n, CODES["MOK"]["vdu_pct"]), Decimal(n), q2(daily_vdu)))

    n = len(ts.event_workdays("downtime"))
    if n:
        lines.append(Line("PRS", downtime_pay(daily_vdu, n), Decimal(n), q2(daily_vdu)))

    roster = roster_of(inp.segments)
    for ev in {id(e): e for e in inp.events if e.kind == "sick"}.values():
        if ev.start.year == inp.year and ev.start.month == inp.month:
            seg = segment_on(inp.segments, ev.start)          # sąlygos ligos pradžios dieną (pakeitimas vidury mėnesio)
            daily = roster if seg.summed else None
            n = employer_sick_days(ev, seg.week, seg.workload, daily)
            pct = ev.pay_pct if getattr(ev, "pay_pct", None) is not None else inp.sick_pay_pct   # % šiam nedarbingumui
            if n and daily is not None and hourly_vdu and hourly_vdu > 0:
                # VDI: suminėje apskaitoje mokama už grafiko valandas pirmosiomis 2 kalendorinėmis dienomis
                # (pvz. 2 x 11 val. = 22 val., ne 16 val.)
                hours = sum((daily.get(ev.start + timedelta(days=i), ZERO) for i in range(2)
                             if ev.start + timedelta(days=i) <= ev.end), ZERO)
                amount = q2(hourly_vdu * hours * pct / HUNDRED)
                lines.append(Line("LIG", amount, hours, q2(hourly_vdu * pct / HUNDRED)))
            elif n:
                lines.append(Line("LIG", pay_by_days(daily_vdu, n, pct), Decimal(n), q2(daily_vdu)))

    # 2b. Kompensacija už nepanaudotas atostogas (atleidimo mėnesį)
    if inp.vacation_settlement_days > 0:
        days = inp.vacation_settlement_days
        lines.append(Line("KMP", pay_by_days(daily_vdu, days), days, q2(daily_vdu),
                          f"Nepanaudotos atostogos: {days} d."))

    # 3. Viršvalandžiai / naktis / šventės - kiekvienai sąlygų daliai savo valandinis įkainis
    # suminė (CAL-01): šventės valandos pagal grafiką jau įeina į bazinį DU -> mokama tik +100 % priemoka
    # standartinė su mėnesio dienomis („dirbti šventės dieną“): ta diena - grafiko darbo diena, irgi tik +100 %
    parts = {}
    for d in ts.days:
        seg = segment_on(inp.segments, d.date)
        parts.setdefault(id(seg), (seg, []))[1].append(d)
    for seg, days in parts.values():
        rate = (seg.base_amount if seg.pay_form == "hourly"
                else monthly_hourly_rate(seg.base_amount, inp.year, inp.month, seg.week, seg.workload))
        summed = seg.summed and roster is not None
        roster_holiday = ZERO
        for d in days:
            if d.code != FD:
                continue
            if summed:
                h = (inp.roster_extra.get(d.date) or {}).get("holiday")
            else:
                h = d.extra.get("holiday") if d.scheduled_hours > 0 and is_holiday(d.date) else None
            if h:
                roster_holiday += Decimal(str(h))
        for hour_type, code in HOUR_TYPE_CODES.items():
            hours = sum((Decimal(d.extra.get(hour_type, 0)) for d in days), ZERO)
            if hour_type == "holiday" and roster_holiday:
                prem = min(roster_holiday, hours)
                lines.append(Line("SVP", multiplier_pay(rate, prem, CODES["SVP"]["multiplier"]), prem, q2(rate)))
                hours -= prem
            if hours:
                mult = CODES[code]["multiplier"]
                lines.append(Line(code, multiplier_pay(rate, hours, mult), hours, q2(rate)))

    # 4. Papildomos eilutės
    lines.extend(inp.extra_lines)
    return lines


def _salary_for_dpn(lines):
    return sum((l.amount for l in lines if CODES.get(l.code, {}).get("category") == "earning"
                and CODES[l.code]["gpm_mode"] == "standard"), ZERO)


def _tax_input(inp, P, lines, warnings):
    ti = TaxInput(
        npd_mode=inp.npd_mode, npd_fixed=inp.npd_override, pension_accumulation=inp.pension_accumulation,
        progressive_request=inp.progressive_request, gpm_taxable_ytd=inp.gpm_taxable_ytd,
        vsd_base_ytd=inp.vsd_base_ytd, fixed_term=inp.fixed_term, na_rate=inp.na_rate,
        pays_gar_ilg=inp.pays_gar_ilg, grindys_applies=inp.grindys_applies,
        insured_fraction=inp.insured_fraction,
    )
    used = dict(inp.limits_used_ytd)
    salary = _salary_for_dpn(lines)

    for l in lines:
        c = CODES.get(l.code)
        if c is None:
            warnings.append(f"Nežinomas DU kodas {l.code}")
            continue
        amount = l.amount
        taxable = amount
        exempt = ZERO

        if c["gpm_mode"] == "exempt":
            taxable, exempt = ZERO, amount
        elif c["gpm_mode"] == "limit":
            key = c["annual_limit_key"]
            limit = {"DOV": P.dov_limit, "SVD": P.svd_limit}.get(key)
            if limit is None:
                warnings.append(f"{l.code}: 25 % limitas dar neįgyvendintas - laikoma neapmokestinama")
                taxable, exempt = ZERO, amount
            else:
                free = max(limit - used.get(key, ZERO), ZERO)
                exempt = min(amount, free)
                taxable = amount - exempt
                used[key] = used.get(key, ZERO) + amount
        elif c["gpm_mode"] == "dpn_rule":
            if salary >= q2(P.mma * P.dpn_threshold_mma):
                taxable, exempt = ZERO, amount
            else:
                free = max(q2(salary / 2) - used.get("DPN_MONTH", ZERO), ZERO)
                exempt = min(amount, free)
                taxable = amount - exempt
                used["DPN_MONTH"] = used.get("DPN_MONTH", ZERO) + exempt

        # GPM
        if c["gpm_mode"] == "sick_15":
            ti.income_sick += taxable
        elif c["in_monthly_npd_base"] or c["gpm_mode"] in ("limit", "dpn_rule"):
            ti.income_standard += taxable
        else:
            ti.income_standard_no_npd += taxable
        ti.income_exempt += exempt

        # Sodra
        mode = c["sodra_mode"]
        if mode == "yes":
            part = amount
        elif mode == "limit" or (c["gpm_mode"] == "dpn_rule" and taxable):
            part = taxable
        elif mode == "aid_5mma":
            part = max(amount - q2(P.mma * P.aid_sodra_mma), ZERO)  # ⚠ per išmoką
        else:
            part = ZERO
        l.sodra_part = part
        ti.sodra_base += part

        # natūra
        if c["category"] == "in_kind":
            ti.in_kind += amount   # visa natūra neišmokama pinigais (ir apmokestinama, ir ne)

    used.pop("DPN_MONTH", None)
    return ti, used


SDUP_PAID_ABSENCES = {"vacation", "vacation_prepaid", "parent_day", "downtime"}
SDUP_EXTRA_HOUR_TYPES = ("overtime", "rest_day", "holiday", "ot_night", "ot_rest", "ot_holiday")


def sdup_paid_hours(ts, study_paid=False):
    """
    SDUP apmokėtas darbo laikas (A1-433 4.6 p.): dirbtos val. (su komandiruotėmis)
    + apmokamos neatvykimo valandos pagal grafiką + faktinės viršvalandžių / poilsio / švenčių val.
    Liga neįskaitoma. Naktinės valandos jau yra dirbtose. Koeficientai valandų nedidina.
    """
    kinds = SDUP_PAID_ABSENCES | ({"study"} if study_paid else set())
    hours = ts.worked_hours
    hours += sum((d.scheduled_hours for d in ts.days if d.event and d.event.kind in kinds), ZERO)
    hours += sum((ts.extra_hours(t) for t in SDUP_EXTRA_HOUR_TYPES), ZERO)
    return hours


def calculate_employee_month(P, inp, P_gpm=None):
    """P - priskaitymo mėnesio parametrai (Sodra, MMA, VDU); P_gpm - išmokėjimo metų (GPM, NPD), jei kiti."""
    warnings = []
    primary = sorted(inp.segments, key=lambda s: s.valid_from)[-1]
    # kiekviena diena - pagal tą dieną galiojusias sąlygas (sąlygos gali keistis vidury mėnesio)
    ts = generate(inp.year, inp.month, week=primary.week, workload=primary.workload,
                  employed_from=inp.employed_from, employed_to=inp.employed_to,
                  events=inp.events, overrides=inp.overrides, daily_extra=inp.roster_extra,
                  segments=inp.segments)

    vdu = _vdu(inp, P, primary)
    warnings.extend(vdu.notes)

    lines = _build_lines(inp, P, ts, primary, vdu.daily, warnings, vdu.hourly, vdu.bonus_part)
    ti, used = _tax_input(inp, P, lines, warnings)
    taxes = calculate(P, ti, P_gpm)
    warnings.extend(taxes.notes)
    npd_base = ti.income_standard + ti.income_sick
    npd_auto = min(calc_npd(npd_base, P_gpm or P, inp.npd_mode), npd_base)
    if inp.npd_override is not None and taxes.npd_total > npd_auto:
        warnings.append(f"NPD nustatytas ranka ({taxes.npd_total:.2f} €) didesnis nei pagal formulę ({npd_auto:.2f} €) – "
                        "metinėje deklaracijoje darbuotojui gali tekti primokėti GPM")

    auto_deductions = []
    if inp.vacation_settlement_days < 0:
        days = -inp.vacation_settlement_days
        atg = Line("ATG", pay_by_days(vdu.daily, days), days, q2(vdu.daily), f"Pereikvotos atostogos: {days} d.")
        auto_deductions.append(atg)
        lines.append(atg)
        warnings.append(f"Pereikvota {days} d. atostogų - išskaičiuojama {atg.amount} (patikrinkite DK 150 str. ribas)")

    garn = garnishment_lines(inp, P, lines, taxes, warnings)
    auto_deductions += garn
    lines.extend(garn)

    deductions = sum((d.amount for d in list(inp.deductions) + auto_deductions), ZERO)
    payable = taxes.net - deductions - inp.advance_paid
    if payable < 0:
        warnings.append(f"Išmokėti lieka neigiama suma {payable}")

    return EmployeeMonthResult(lines=lines, taxes=taxes, timesheet=ts, daily_vdu=vdu.daily,
                               payable=payable, limits_used=used, tax_input=ti,
                               sdup_hours=sdup_paid_hours(ts, inp.study_paid), warnings=warnings, npd_auto=npd_auto)


# ============================================================
# IŠSKAITOS PAGAL CPK (antstolis, alimentai) ⚠ bazė - DU po mokesčių
# ============================================================

def max_deduction(net, P, kind="ordinary"):
    """Didžiausia leistina išskaita: pakopos pagal MMA dalis."""
    tiers = {"ordinary": (10, 30, 50), "maintenance": (30, 50, 50)}[kind]
    m = P.mma
    parts = (min(net, m), max(min(net, 2 * m) - m, ZERO), max(net - 2 * m, ZERO))
    return q2(sum(p * Decimal(t) / HUNDRED for p, t in zip(parts, tiers)))


# Pajamos, iš kurių neišskaitoma (CPK 738-739). ⚠ LEGAL-CHECK: ligos išmoka darbdavio lėšomis ir kompensacija
# už nepanaudotas atostogas - kol kas neišskaitoma (atsargiai).
NOT_GARNISHABLE = {"ordinary": {"ISE", "LIG", "KMP"}, "maintenance": {"LIG", "KMP"}}
GARN_CODE = {"ordinary": "ANT", "harm": "ANT", "maintenance": "ALI", "voluntary": "ALI"}


def _garnish_base(lines, taxes, kind):
    """Išskaitų bazė: DU po mokesčių, proporcingai tik toms piniginėms pajamoms, iš kurių galima išskaityti."""
    excl = NOT_GARNISHABLE["ordinary" if kind == "ordinary" else "maintenance"]
    earn = [l for l in lines if CODES.get(l.code, {}).get("category") == "earning"]
    total = sum((l.amount for l in earn), ZERO)
    ok = sum((l.amount for l in earn if l.code not in excl), ZERO)
    if total <= 0 or taxes.net <= 0:
        return ZERO
    return q2(taxes.net * ok / total)


def _request(o, base, cap):
    if o["method"] == "fixed":
        amt = Decimal(str(o.get("amount") or 0))
    elif o["method"] == "percent":
        amt = q2(base * Decimal(str(o.get("percent") or 0)) / HUNDRED)
    else:                                          # "max" - kiek leidžia CPK 736
        amt = cap
    if o.get("remaining") is not None:
        amt = min(amt, max(Decimal(str(o["remaining"])), ZERO))
    return max(amt, ZERO)


def _allocate(orders, reqs, cap, warnings, label):
    total = sum(reqs, ZERO)
    if total <= cap or total <= 0:
        return reqs
    warnings.append(f"{label}: išskaitos sumažintos iki CPK 736 str. ribos ({cap} €) – paskirstyta proporcingai")
    out = [q2(cap * r / total) for r in reqs]
    out[-1] += cap - sum(out, ZERO)
    return out


def garnishment_lines(inp, P, lines, taxes, warnings):
    """
    Išskaitos pagal antstolio patvarkymus / alimentus (CPK 735-736, 742, 754):
      bazė - DU po mokesčių; ribos pakopomis pagal MMA; ribos nesumuojamos;
      eilė: I - išlaikymas ir žala sveikatai, III - kiti; vienos eilės viduje - proporcingai.
    """
    orders = list(inp.garnishments or [])
    if not orders:
        return []
    first = [o for o in orders if o["kind"] in ("maintenance", "harm")]
    third = [o for o in orders if o["kind"] == "ordinary"]
    vol = [o for o in orders if o["kind"] == "voluntary"]
    if vol and (first or third):
        warnings.append("Savanoriškos alimentų išskaitos netaikomos, kai vykdomi kiti vykdomieji dokumentai (CPK 742 str. 3 d.)")
        vol = []
    out = []
    base_m = _garnish_base(lines, taxes, "maintenance")
    base_o = _garnish_base(lines, taxes, "ordinary")
    cap_m = max_deduction(base_m, P, "maintenance") if first else ZERO
    cap_o = max_deduction(base_o, P, "ordinary") if third else ZERO
    total_cap = max(cap_m, cap_o)
    taken = ZERO
    if first:
        reqs = _allocate(first, [_request(o, base_m, cap_m) for o in first], cap_m, warnings, "I eilė (išlaikymas)")
        for o, a in zip(first, reqs):
            if a > 0:
                out.append((o, a))
                taken += a
    if third:
        avail = max(min(cap_o, total_cap - taken), ZERO)
        reqs = _allocate(third, [_request(o, base_o, cap_o) for o in third], avail, warnings, "III eilė")
        out += [(o, a) for o, a in zip(third, reqs) if a > 0]
    for o in vol:
        a = min(_request(o, base_m, base_m), base_m)
        if a > 0:
            out.append((o, a))
    res = []
    for o, a in out:
        line = Line(GARN_CODE[o["kind"]], q2(a), ZERO, ZERO, (o.get("doc") or "")[:255])
        line.garnishment_id = o["id"]
        res.append(line)
    return res
