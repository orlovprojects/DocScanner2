"""
Perėjimo duomenų atkūrimas iš deklaracijų ir Sodros ataskaitų (be Django):
darbuotojai, mėnesio pajamos (S50 arba SAM + 2-SD), datos (S31 / S29 / 1-SD / 2-SD), nebuvimai (S4 / S5 / 9-SD / 12-SD),
išmokėjimo poslinkis ir GPM pagal GPM313.
"""
import calendar
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

ZERO = Decimal("0")
TOL = Decimal("0.02")
EMPLOYEE_RATE = Decimal("19.50")
EMPLOYER_STD = Decimal("1.77")
FIXED_TERM_EXTRA = Decimal("0.72")               # terminuota sutartis: didesnė nedarbo draudimo įmoka
PENSION = (Decimal("3.00"), Decimal("2.70"), Decimal("1.80"))


def _prev(y, m):
    return (y - (m == 1), (m - 2) % 12 + 1)


def _month_iter(a, b):
    y, m = a.year, a.month
    while (y, m) <= (b.year, b.month):
        yield y, m
        y, m = (y + (m == 12), m % 12 + 1)


@dataclass
class EmpHistory:
    code: str
    first_name: str = ""
    last_name: str = ""
    sd_series: str = ""
    sd_number: str = ""
    start: object = None
    end: object = None
    lpk4: str = ""
    contract_reason: str = ""
    income: dict = field(default_factory=dict)       # (y, m) -> pajamos (Sodros bazė)
    rates: dict = field(default_factory=dict)        # (y, m) -> tarifas
    contrib: dict = field(default_factory=dict)      # (y, m) -> įmokos
    extra: dict = field(default_factory=dict)        # (y, m) -> S50 PapilUzm (papildomos pajamos iki MMA)
    absences: list = field(default_factory=list)     # (forma, pradžia, pabaiga, kodas)
    pension: bool = False
    fixed_term: bool = False
    npd_none: bool = None
    _src: dict = field(default_factory=lambda: {"S50": {}, "SAM": {}, "2SD": {}})
    sd2_months: set = field(default_factory=set)     # mėnesiai su 2-SD (atleidimas - kompensacija už atostogas)
    end_estimated: bool = False                      # pabaiga pagal S50 2-SD mėnesį (S31 neįkelta)


@dataclass
class Reconstruction:
    employees: dict = field(default_factory=dict)
    gpm313: dict = field(default_factory=dict)
    gpm312: dict = field(default_factory=dict)
    lag: int = None
    checks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    files: list = field(default_factory=list)
    income_pending: list = field(default_factory=list)
    s15_loaded: bool = False                            # S15 įkelta (gali būti ir tuščia)   # S50 laikotarpyje, bet Sodroje dar nėra duomenų
    income_months: set = field(default_factory=set)  # mėnesiai, kurių pajamos įkeltos (S50 laikotarpis arba SAM)
    s50_periods: list = field(default_factory=list)
    s29_date: object = None                          # naujausio S29 data
    s29_codes: set = field(default_factory=set)      # kas dirba pagal naujausią S29
    insurer_code: str = ""                           # Sodros draudėjo kodas (SDUP insurerCode)
    s15: list = field(default_factory=list)          # nedarbingumo pažymėjimai (S15)
    sick_suspect: list = field(default_factory=list) # (y, m) pajamų mėnesiai, kai GPM313 rodo darbdavio apmokėtą ligą
    final_same_month: bool = True                    # atleistiems galutinis atsiskaitymas - atleidimo mėnesį (ne kitą)
    paid_same_month: set = field(default_factory=set)  # mėnesiai, kurių DU išmokėtas tą patį mėnesį (pvz. gruodis)
    lag_guessed: bool = False                        # poslinkis nustatytas apytiksliai (GPM313 nesutapo nė vieną mėnesį)
    month_diffs: list = field(default_factory=list)  # [{ym, g5, inc, diff, sick}] - GPM313 išmokėta minus pagal Sodrą


def _emp(r, per):
    e = r.employees.setdefault(per.code, EmpHistory(per.code))
    e.first_name = e.first_name or per.first_name
    e.last_name = e.last_name or per.last_name
    e.sd_series = e.sd_series or per.sd_series
    e.sd_number = e.sd_number or per.sd_number
    return e


def _merge_foreign(r):
    """
    Užsienietis gali būti vienuose failuose su LT asmens kodu, kituose - tik su SD numeriu ("SD"+serija+numeris).
    Tokie įrašai sujungiami į vieną - pagal asmens kodą.
    """
    by_sd = {}
    for code, e in r.employees.items():
        if not code.startswith("SD") and e.sd_series and e.sd_number:
            by_sd.setdefault(f"SD{e.sd_series}{e.sd_number}", code)
    for sd_code, code in by_sd.items():
        src = r.employees.pop(sd_code, None)
        if src is None:
            continue
        dst = r.employees[code]
        # tas pats mėnuo abiem identifikatoriais - tai tie patys duomenys iš skirtingų failų, nesumuojama
        for k in ("S50", "SAM", "2SD"):
            for ym, v in src._src[k].items():
                dst._src[k].setdefault(ym, v)
        for ym, v in src.contrib.items():
            dst.contrib.setdefault(ym, v)
        for ym, v in src.extra.items():
            dst.extra.setdefault(ym, v)
        for ym, v in src.rates.items():
            dst.rates.setdefault(ym, v)
        for item in src.absences:
            if item not in dst.absences:
                dst.absences.append(item)
        dst.sd2_months |= src.sd2_months
        dst.start = dst.start or src.start
        if src.end and (not dst.end or src.end > dst.end):
            dst.end = src.end
        dst.first_name = dst.first_name or src.first_name
        dst.last_name = dst.last_name or src.last_name
        dst.lpk4 = dst.lpk4 or src.lpk4
        dst.contract_reason = dst.contract_reason or src.contract_reason
        if sd_code in r.s29_codes:
            r.s29_codes.discard(sd_code)
            r.s29_codes.add(code)
        r.warnings.append(f"{dst.first_name} {dst.last_name}: įrašai su SD numeriu {sd_code[2:]} sujungti su asmens kodu")


def build(parsed_list):
    r = Reconstruction()
    sam_by_month, g313_by_month = defaultdict(list), defaultdict(list)
    # S50: keli failai gali dengti tą patį mėnesį - imamas naujausias (pagal laikotarpio pabaigą), nesumuojama
    parsed_list = sorted([p for p in parsed_list if p is not None],
                         key=lambda p: (p.form == "S50", p.period[1] or date.min) if p.form == "S50" else (False, date.min))
    s50_seen = set()
    s50_data, s50_tail = set(), []   # S50: mėnesiai su duomenimis; (laikotarpio pabaiga, paskutinis mėnuo su duomenimis)
    for p in parsed_list:
        if p is None:
            continue
        r.files.append((p.file_name, p.form, p.year, p.month))
        if p.form == "SAM":
            sam_by_month[(p.year, p.month)].append(p)
            continue
        if p.form == "S15":
            r.s15_loaded = True
            r.s15 += [row for row in p.rows if not row.get("annulled")]
            continue
        if p.form == "GPM313":
            g313_by_month[(p.year, p.month)].append(p)
            continue
        if p.form == "GPM312":
            r.gpm312.setdefault(p.year, []).extend(p.rows)
            continue
        if p.form == "S50" and p.period[0] and p.period[1]:
            r.s50_periods.append(p.period)
            r.income_months |= set(_month_iter(p.period[0], p.period[1]))
            data = {(row["year"], row["month"]) for row in p.rows if row.get("year") and row.get("month")}
            s50_data |= data
            s50_tail.append((p.period[1], max(data) if data else None))
        if (p.header or {}).get("DraudejoKodas"):
            r.insurer_code = re.sub(r"\D", "", p.header["DraudejoKodas"])
        if p.form == "S29" and p.period[1] and (r.s29_date is None or p.period[1] >= r.s29_date):
            r.s29_date = p.period[1]
            r.s29_codes = {row["person"].code for row in p.rows}
        file_s50 = set()
        rows = sorted(p.rows, key=lambda x: x.get("start") or date.min) if p.form == "S31" else p.rows
        for row in rows:                                # S31 - laikotarpiai iš eilės, paskutinis lemia pabaigą
            e = _emp(r, row["person"])
            f = p.form
            if f == "S50":
                ym = (row["year"], row["month"])
                k = (e.code, ym)
                if k in s50_seen and k not in file_s50:      # senesnio failo duomenys - pakeičiami
                    e._src["S50"][ym] = ZERO
                    e.contrib[ym] = ZERO
                    e.extra[ym] = ZERO
                file_s50.add(k)
                e._src["S50"][ym] = e._src["S50"].get(ym, ZERO) + row["income"]
                e.rates[ym], e.contrib[ym] = row["rate"], e.contrib.get(ym, ZERO) + row["contrib"]
                e.extra[ym] = e.extra.get(ym, ZERO) + (row.get("extra") or ZERO)
                if row.get("pran") == "2-SD":
                    e.sd2_months.add(ym)
            elif f in ("1-SD", "S2", "S29", "S31"):
                if row.get("start") and (not e.start or f in ("1-SD", "S31", "S29")):
                    e.start = row["start"]
                if f == "1-SD":
                    e.lpk4, e.contract_reason = row["lpk4"] or e.lpk4, row["reason"] or e.contract_reason
                if f == "S29":
                    e.lpk4 = e.lpk4 or row.get("lpk4", "")
                if f == "S31" and row.get("end") and not (e.start and e.start > row["end"]):
                    e.end = row["end"]
                elif not row.get("end") and row.get("start") and e.end and row["start"] > e.end:
                    e.end = None                        # vėl dirba: priimtas iš naujo / pakeista sutarties rūšis
            elif f in ("2-SD", "S3"):
                if row.get("end") and not (e.start and e.start > row["end"]):   # ne senesnės sutarties pabaiga
                    e.end = row["end"]
                    e.sd2_months.add((row["end"].year, row["end"].month))
                if f == "2-SD" and row.get("end"):
                    ym = (row["end"].year, row["end"].month)
                    e._src["2SD"][ym] = e._src["2SD"].get(ym, ZERO) + row["income"]
                    e.rates.setdefault(ym, row["rate"])
                    e.contrib[ym] = e.contrib.get(ym, ZERO) + row["contrib"]
            elif f in ("9-SD", "12-SD", "S4", "S5"):
                kind = "9-SD" if f in ("9-SD", "S4") else "12-SD"
                item = (kind, row["start"], row.get("cancel") or row["end"], row.get("reason", ""))
                if item not in e.absences:
                    e.absences.append(item)
        s50_seen |= file_s50

    # SAM: vienas mėnuo - viena versija
    for ym, items in sorted(sam_by_month.items()):
        items.sort(key=lambda x: (x.revised, x.doc_date or date.min))
        if len(items) > 1:
            r.warnings.append(f"SAM {ym[0]}-{ym[1]:02d}: rastos {len(items)} versijos - naudojama paskutinė")
        r.income_months.add(ym)
        for row in items[-1].rows:
            e = _emp(r, row["person"])
            e._src["SAM"][ym] = e._src["SAM"].get(ym, ZERO) + row["income"]
            e.rates.setdefault(ym, row["rate"])
            e.contrib.setdefault(ym, row["contrib"])

    _merge_foreign(r)

    # pajamos: S50 (apima ir 2-SD mėnesį) > SAM + 2-SD
    for e in r.employees.values():
        months = set(e._src["S50"]) | set(e._src["SAM"]) | set(e._src["2SD"])
        for ym in months:
            if ym in e._src["S50"]:
                e.income[ym] = e._src["S50"][ym]
            else:
                e.income[ym] = e._src["SAM"].get(ym, ZERO) + e._src["2SD"].get(ym, ZERO)
        # S31 neįkelta: S50 rodo 2-SD (atleistas), vėliau pajamų nėra ir nėra S29 - laikome išėjusiu tą mėnesį
        if not e.end and e.sd2_months and not (r.s29_codes and e.code in r.s29_codes):
            y2, m2 = max(e.sd2_months)
            if not any(v > 0 for ym, v in e.income.items() if ym > (y2, m2)):
                e.end = date(y2, m2, calendar.monthrange(y2, m2)[1])
                e.end_estimated = True
        # pensijų kaupimas / terminuota sutartis - pagal naujausio mėnesio tarifą (kaupimą galima nutraukti)
        for rate in ([e.rates[max(e.rates)]] if e.rates else []):
            rest = rate - EMPLOYEE_RATE - EMPLOYER_STD
            for pen in PENSION:
                if abs(rest - pen) <= TOL or abs(rest - pen - FIXED_TERM_EXTRA) <= TOL:
                    e.pension = True
            if abs(rest - FIXED_TERM_EXTRA) <= TOL or any(abs(rest - pen - FIXED_TERM_EXTRA) <= TOL for pen in PENSION):
                e.fixed_term = True
        if not e.contract_reason:
            e.contract_reason = "02" if e.fixed_term else "01"

    # S50 laikotarpis ilgesnis nei duomenys: paskutinių mėnesių Sodroje dar nėra (mėnesio ataskaita dar nepateikta) -
    # tie mėnesiai laikomi neįkeltais, jei tada kas nors dirbo (kitaip neišmokėta ir VDU būtų skaičiuojami be jų)
    for end, last in s50_tail:
        if not last:
            continue
        y, mo = last
        nxt = (y + (mo == 12), mo % 12 + 1)
        for ym in _month_iter(date(*nxt, 1), end):
            if ym in s50_data or ym in sam_by_month:
                continue
            m0 = date(ym[0], ym[1], 1)
            m1 = date(ym[0], ym[1], calendar.monthrange(*ym)[1])
            if any(e.start and e.start <= m1 and (not e.end or e.end >= m0) for e in r.employees.values()):
                r.income_months.discard(ym)
                if ym not in r.income_pending:
                    r.income_pending.append(ym)
    past = [ym for ym in sorted(r.income_pending) if ym < (date.today().year, date.today().month)]
    if past:
        r.warnings.append(f"S50 neturi {', '.join(f'{y}-{m:02d}' for y, m in past)} duomenų – tikriausiai mėnesio ataskaita "
                          "Sodrai dar nepateikta. Įkelkite S50 po jos pateikimo (arba SAM už tą mėnesį), kitaip neišmokėta "
                          "suma ir VDU bus netikslūs")

    # GPM313
    for ym, items in sorted(g313_by_month.items()):
        vals = {tuple(x.rows[0][k] for k in ("G5", "G6", "G7")) for x in items}
        if len(vals) > 1:
            r.warnings.append(f"GPM313 {ym[0]}-{ym[1]:02d}: kelios versijos su skirtingomis DU sumomis - nurodykite galutinę")
        r.gpm313[ym] = items[-1].rows[0]

    def end_ym(e):
        return (e.end.year, e.end.month) if e.end else None

    def paid_by(ym, lag):
        """Kaip paid_in, bet pagal darbuotojus: {kodas: suma} - kam priklausė išmokėti mėnesį ym."""
        out = {}
        for c, e in r.employees.items():
            if lag == 0:
                v = e.income.get(ym, ZERO)
            else:
                src, v = _prev(*ym), ZERO
                if src not in r.paid_same_month and not (r.final_same_month and end_ym(e) == src):
                    v += e.income.get(src, ZERO)
                if ym in r.paid_same_month or (r.final_same_month and end_ym(e) == ym):
                    v += e.income.get(ym, ZERO)
            if v:
                out[c] = v
        return out

    def paid_in(ym, lag, final_same=None):
        """Kiek DU išmokėta mėnesį ym: lag 1 - praeito mėn. DU; atleistiems galutinis atsiskaitymas paprastai -
        atleidimo mėnesį (DK: paskutinę darbo dieną), kai kurios įmonės - kartu su kitais kitą mėnesį."""
        if lag == 0:
            return sum((e.income.get(ym, ZERO) for e in r.employees.values()), ZERO)
        src = _prev(*ym)
        fs = r.final_same_month if final_same is None else final_same
        total = ZERO
        for e in r.employees.values():
            if src not in r.paid_same_month and not (fs and end_ym(e) == src):
                total += e.income.get(src, ZERO)            # praeito mėnesio DU
            if ym in r.paid_same_month or (fs and end_ym(e) == ym):
                total += e.income.get(ym, ZERO)             # šio mėnesio DU, išmokėtas tą patį mėnesį
        return total

    score = {(0, True): 0, (1, True): 0, (1, False): 0}
    for ym, g in r.gpm313.items():
        for lag, fs in score:
            if g["G5"] > 0 and abs(paid_in(ym, lag, fs) - g["G5"]) <= TOL:
                score[(lag, fs)] += 1
    guessed = False
    if any(score.values()):
        best = max(score, key=lambda k: (score[k], k == (1, True)))
        r.lag, r.final_same_month = best
    elif r.gpm313:
        # nė vienas mėnuo tiksliai nesutapo (pvz. apvalūs avansai, ne Sodros išmokos) - imamas artimiausias
        # variantas, jei jis aiškiai artimesnis už kitą išmokėjimo mėnesį. Sausis neskaičiuojamas: gruodžio DU
        # dažnai išmokamas dar gruodį.
        def dist(k):
            return sum((abs(paid_in(ym, k[0], k[1]) - g["G5"]) for ym, g in r.gpm313.items()
                        if g["G5"] > 0 and ym[1] != 1), ZERO)
        d = {k: dist(k) for k in score}
        best0, best1 = (0, True), min(((1, True), (1, False)), key=lambda k: d[k])
        if d[best1] <= d[best0] * Decimal("0.6"):
            r.lag, r.final_same_month, guessed = 1, best1[1], True
        elif d[best0] <= d[best1] * Decimal("0.6"):
            r.lag, r.final_same_month, guessed = 0, True, True
        if guessed:
            r.warnings.append(
                "GPM313 išmokėtos sumos nė vieną mėnesį tiksliai nesutampa su Sodros pajamomis (galimi avansai ar "
                "išmokos, kurių nėra Sodroje) – laikome, kad DU išmokamas "
                + ("kitą mėnesį" if r.lag == 1 else "tą patį mėnesį") + ". Patikrinkite neišmokėtą sumą perėjimo dienai.")
    r.lag_guessed = guessed
    # gruodžio DU dažnai išmokamas dar gruodį (prieš šventes) - tada sausio GPM313 jo neturi
    if r.lag == 1:
        for ym, g in sorted(r.gpm313.items()):
            src = _prev(*ym)
            expected = paid_in(ym, 1)
            if ym[1] == 1 and src in r.income_months and expected > 0 and g["G5"] < expected * Decimal("0.5"):
                r.paid_same_month.add(src)
                r.warnings.append(f"GPM313 {ym[0]}-01 neturi {src[0]} m. gruodžio DU – laikome, kad jis išmokėtas dar "
                                  f"gruodį (į {ym[0]} m. išmokas ir GPM312 neįtraukiamas)")

    if r.lag is not None:
        none_months = all_months = 0
        rows, sick_warn = [], []
        for ym, g in sorted(r.gpm313.items()):
            src = ym if r.lag == 0 else _prev(*ym)
            inc = paid_in(ym, r.lag)
            rows.append({"ym": ym, "g": g, "src": src, "inc": inc, "diff": g["G5"] - inc})
        # atostoginiai išmokami prieš atostogas: dalis kito mėnesio DU išmokėta jau šį mėnesį (+X),
        # o kitą mėnesį jos trūksta (-X) - tai ne klaida, sumos sutampa
        for row in rows:                                # likučiui perėjimo dienai - neapdoroti skirtumai
            r.month_diffs.append({"ym": row["ym"], "g5": row["g"]["G5"], "inc": row["inc"], "diff": row["diff"],
                                  "known": row["src"] in r.income_months, "sick": False,
                                  "per": paid_by(row["ym"], r.lag)})
        for a, b in zip(rows, rows[1:]):
            if guessed:                                 # sumos ir taip nesutampa - porų neieškome
                break
            if _prev(*b["ym"]) != a["ym"] or not (a["diff"] > TOL and b["diff"] < -TOL):
                continue
            x = min(a["diff"], -b["diff"])
            a["diff"] -= x
            b["diff"] += x
            r.warnings.append(f"GPM313 {a['ym'][0]}-{a['ym'][1]:02d}: {x} € {b['src'][0]}-{b['src'][1]:02d} DU "
                              f"(tikėtina atostoginiai) išmokėta iš anksto – su {b['ym'][0]}-{b['ym'][1]:02d} "
                              f"deklaracija sumos sutampa")
        for row in rows:
            ym, g, src, inc, diff = row["ym"], row["g"], row["src"], row["inc"], row["diff"]
            gpm = g["G6"] + g["G7"]
            known = src in r.income_months
            sick_diff = known and diff > TOL and not guessed   # išmokėta daugiau nei Sodroje - darbdavio apmokėtos ligos dienos
            r.checks.append((ym, g["G5"], inc, gpm, known and (abs(diff) <= TOL or sick_diff)))
            if sick_diff:
                r.sick_suspect.append(src)
                for md in r.month_diffs:
                    if md["ym"] == ym:
                        md["sick"] = True
                # išmokėta daugiau nei Sodros pajamose - dažniausiai darbdavio apmokėtos 2 ligos dienos (be Sodros įmokų)
                sick_warn.append(f"{src[0]}-{src[1]:02d} (+{diff} €)")
            elif known and inc > 0 and not g["G5"]:
                r.warnings.append(f"GPM313 {ym[0]}-{ym[1]:02d}: DU išmokų nedeklaruota, nors Sodroje už "
                                  f"{src[0]}-{src[1]:02d} yra {inc} € pajamų – patikrinkite, ar tas DU išmokėtas tą patį "
                                  f"mėnesį, ar GPM313 pateikta be jo")
            if inc > 0:
                all_months += 1
                if abs(gpm - (inc * Decimal("0.20")).quantize(Decimal("0.01"))) <= TOL:
                    none_months += 1
        if sick_warn:                                   # vienas įspėjimas visiems mėnesiams
            r.warnings.append(
                f"GPM313 išmokėta daugiau nei Sodros pajamose už {', '.join(sick_warn)} – tikėtina darbdavio apmokėtos "
                "ligos dienos (Sodros įmokomis neapmokestinamos). "
                + ("Įkelta S15 neturi ligos pažymų – tikriausiai pasirinktas per trumpas laikotarpis: suformuokite S15 nuo "
                   "metų pradžios ir įkelkite iš naujo, kad VDU būtų tikslus" if r.s15_loaded and not r.s15
                   else "Įkelkite S15, kad tiksliau apskaičiuotume VDU"))
        if all_months and none_months == all_months:
            for e in r.employees.values():
                if any(v > 0 for v in e.income.values()):
                    e.npd_none = True
    return r
