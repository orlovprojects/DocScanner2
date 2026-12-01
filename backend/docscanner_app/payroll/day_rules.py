"""
Darbas tam tikromis mėnesio dienomis (standartinė apskaita, nepilnas darbo laikas, DK 40 str.).

Taisyklės saugomos ContractTerms.day_rules:
    {"mode": "monthly",
     "rules": [{"type": "weekday", "nth": 1, "weekday": 0, "hours": 8, "start": "08:00"},   # 1-as pirmadienis
               {"type": "monthday", "day": 15, "hours": 4},                                 # 15 d.
               {"type": "monthday", "day": "last", "hours": 4}],                            # paskutinė mėn. diena
     "on_conflict": "move",          # šventė (ar savaitgalis, kai weekends_off): move / skip / work
     "weekends_off": true}           # mėnesio diena (data), pataikiusi į Š / S, - ne darbo diena

nth: 1..4 arba -1 (paskutinis). weekday: 0 = pirmadienis ... 6 = sekmadienis.
Mėnesio diena, kurios mėnesyje nėra (pvz. 31 d. vasarį), - paskutinė mėnesio diena.
Kiekviena taisyklė - viena diena per mėnesį, todėl savaitės norma = mėnesio valandos x 12 / 52.
"""
import calendar
import re
from datetime import date, timedelta
from decimal import Decimal

from .work_calendar import STANDARD_WEEK, holidays, is_holiday

ZERO = Decimal("0")
CONFLICT = ("move", "skip", "work")
WD_ACC = ["pirmadienį", "antradienį", "trečiadienį", "ketvirtadienį", "penktadienį", "šeštadienį", "sekmadienį"]
NTH_ACC = {1: "pirmą", 2: "antrą", 3: "trečią", 4: "ketvirtą", -1: "paskutinį"}
WD_SHORT = ["Pr", "An", "Tr", "Kt", "Pn", "Š", "S"]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ---------- tikrinimas ----------

def _rule_key(r):
    return (r["type"], r.get("nth"), r.get("weekday"), r.get("day"))


def clean(cfg):
    """Neapdorotos taisyklės -> normalizuotas dict arba None (nėra taisyklių). Klaida - ValueError."""
    if not cfg:
        return None
    if not isinstance(cfg, dict):
        raise ValueError("Netinkamas darbo dienų formatas")
    rules = cfg.get("rules") or []
    if not rules:
        raise ValueError("Pridėkite bent vieną darbo dieną")
    if len(rules) > 20:
        raise ValueError("Daugiausia 20 darbo dienų per mėnesį")
    out, seen = [], set()
    for i, r in enumerate(rules, 1):
        t = r.get("type")
        try:
            hours = Decimal(str(r.get("hours", "")).replace(",", "."))
        except Exception:
            raise ValueError(f"{i}-a diena: nurodykite valandas")
        if not (Decimal("0.5") <= hours <= 12):
            raise ValueError(f"{i}-a diena: valandos nuo 0,5 iki 12 (DK 114 str.)")
        x = {"type": t, "hours": float(hours)}
        if t == "weekday":
            nth, wd = int(r.get("nth", 0)), int(r.get("weekday", -1))
            if nth not in NTH_ACC or not 0 <= wd <= 6:
                raise ValueError(f"{i}-a diena: pasirinkite, kelintą savaitės dieną")
            x.update(nth=nth, weekday=wd)
        elif t == "monthday":
            day = r.get("day")
            if day != "last":
                day = int(day or 0)
                if not 1 <= day <= 31:
                    raise ValueError(f"{i}-a diena: mėnesio diena nuo 1 iki 31")
            x["day"] = day
        else:
            raise ValueError(f"{i}-a diena: nežinomas tipas")
        start = (r.get("start") or "").strip()
        if start:
            if not TIME_RE.match(start):
                raise ValueError(f"{i}-a diena: pradžios laikas formatu 08:00")
            x["start"] = start
        k = _rule_key(x)
        if k in seen:
            raise ValueError(f"{i}-a diena: tokia diena jau pridėta")
        seen.add(k)
        out.append(x)
    oc = cfg.get("on_conflict") or "move"
    if oc not in CONFLICT:
        raise ValueError("Netinkama taisyklė šventei")
    return {"mode": "monthly", "rules": out, "on_conflict": oc, "weekends_off": bool(cfg.get("weekends_off", True))}


def month_hours(cfg):
    return sum((Decimal(str(r["hours"])) for r in cfg["rules"]), ZERO)


def weekly_hours(cfg):
    """Vidutinė savaitės norma (sutarčiai, etatui, DAS, SDUP): mėnesio valandos x 12 / 52."""
    return (month_hours(cfg) * 12 / 52).quantize(Decimal("0.01"))


def rule_label(r):
    h = f"{Decimal(str(r['hours'])).normalize():f}".replace(".", ",")
    if r["type"] == "weekday":
        what = f"{NTH_ACC[r['nth']]} {WD_ACC[r['weekday']]}"
    else:
        what = "paskutinę mėnesio dieną" if r["day"] == "last" else f"{r['day']} d."
    return f"{what} {h} val." + (f" nuo {r['start']}" if r.get("start") else "")


CONFLICT_TEXT = {"move": "sutapus su švente – perkeliama į artimiausią darbo dieną",
                 "skip": "sutapus su švente – tą mėnesį nedirbama",
                 "work": "sutapus su švente – dirbama, apmokama dvigubai"}


def label(cfg, full=False):
    """„Kas mėnesį: pirmą pirmadienį 8 val.“; full - su švenčių taisykle (sutarčiai, pranešimui)."""
    text = "Kas mėnesį: " + "; ".join(rule_label(r) for r in cfg["rules"])
    if full:
        text += f" ({CONFLICT_TEXT[cfg.get('on_conflict') or 'move']}"
        if any(r["type"] == "monthday" for r in cfg["rules"]) and cfg.get("weekends_off", True):
            text += "; savaitgaliai – poilsio dienos"
        text += ")"
    return text


# ---------- datos ----------

def _nominal(r, year, month):
    last = calendar.monthrange(year, month)[1]
    if r["type"] == "monthday":
        return date(year, month, last if r["day"] == "last" else min(int(r["day"]), last))
    wd, nth = r["weekday"], r["nth"]
    if nth == -1:
        d = date(year, month, last)
        return d - timedelta(days=(d.weekday() - wd) % 7)
    d = date(year, month, 1)
    d += timedelta(days=(wd - d.weekday()) % 7)
    return d + timedelta(weeks=nth - 1)


def _free_workday(d, taken, step):
    """Artimiausia Pr–Pn ne šventės diena tame pačiame mėnesyje (step +1 / -1), dar neužimta."""
    x = d + timedelta(days=step)
    while x.month == d.month:
        if x.weekday() < 5 and not is_holiday(x) and x not in taken:
            return x
        x += timedelta(days=step)
    return None


def month_days(cfg, year, month):
    """
    [{date, hours, start, rule, note, holiday}] - darbo dienos tą mėnesį (prieššventinis trumpinimas čia netaikomas -
    jį taiko work_calendar.scheduled_hours). Šventė / savaitgalis (mėnesio datai) pagal on_conflict:
      move - į artimiausią vėlesnę darbo dieną (jei mėnuo baigiasi - į ankstesnę), skip - tą mėnesį nedirbama,
      work - dirbama (šventės dieną - apmokama dvigubai).
    Dvi taisyklės ta pačia diena - antroji perkeliama.
    """
    hol = holidays(year)

    def why(r, d):
        if d in hol:
            return hol[d]
        if r["type"] == "monthday" and cfg.get("weekends_off", True) and d.weekday() >= 5:
            return "šeštadienis" if d.weekday() == 5 else "sekmadienis"
        return None

    items = [(i, r, _nominal(r, year, month)) for i, r in enumerate(cfg["rules"])]
    items.sort(key=lambda x: why(x[1], x[2]) is not None)     # pirmiausia - dienos be konflikto, tada perkeliamos
    out, taken, skipped = [], set(), []
    for i, r, d in items:
        hours = Decimal(str(r["hours"]))
        reason = why(r, d)
        note, on_holiday = "", False
        if reason and cfg["on_conflict"] == "skip":
            skipped.append({"date": d, "rule": i, "note": f"{d:%m-%d} – {reason}: tą mėnesį nedirbama"})
            continue
        if reason and cfg["on_conflict"] == "work":
            on_holiday = d in hol
            note = f"{reason} – dirbama" + (", apmokama dvigubai" if on_holiday else "")
        elif reason:
            nd = _free_workday(d, taken, 1) or _free_workday(d, taken, -1)
            if nd is None:
                skipped.append({"date": d, "rule": i, "note": f"{d:%m-%d} – {reason}: nėra kur perkelti"})
                continue
            note, d = f"perkelta iš {d:%m-%d} ({reason})", nd
        if d in taken:
            nd = _free_workday(d, taken, 1) or _free_workday(d, taken, -1)
            if nd is None:
                skipped.append({"date": d, "rule": i, "note": f"{d:%m-%d} sutampa su kita diena"})
                continue
            note, d = f"sutapo su kita diena {d:%m-%d} – perkelta", nd
        taken.add(d)
        out.append({"date": d, "hours": hours, "start": r.get("start") or "", "rule": i, "note": note,
                    "holiday": on_holiday})
    out.sort(key=lambda x: x["date"])
    return out, skipped


class RuleWeek(tuple):
    """
    Savaitės šablonas (7 reikšmės visam etatui) + mėnesio dienų taisyklės.
    Tuple dalis - 5 d. savaitė (atostogų trukmė ir likutis skaičiuojami pagal 5 d. darbo savaitę),
    o faktinės darbo valandos konkrečią dieną - hours_on(d) (normai, tabeliui, DU, ligai) per
    work_calendar.base_hours / scheduled_hours.
    """

    def __new__(cls, cfg, workload=Decimal("1"), full_time_hours=Decimal("40")):
        k = Decimal(str(full_time_hours or 40)) / Decimal("40")
        obj = super().__new__(cls, tuple(h * k for h in STANDARD_WEEK))
        obj.cfg = cfg
        obj.workload = Decimal(str(workload or 1))
        obj.full_time_hours = full_time_hours
        obj._cache = {}
        return obj

    def __getnewargs__(self):
        return (self.cfg, self.workload, self.full_time_hours)

    def _month(self, y, m):
        if (y, m) not in self._cache:
            days, _ = month_days(self.cfg, y, m)
            self._cache[(y, m)] = {x["date"]: x["hours"] for x in days}
        return self._cache[(y, m)]

    def hours_on(self, d):
        """Faktinės valandos tą dieną (workload nedauginama). Šventė čia jau išspręsta: perkelta / nedirbama / dirbama."""
        return self._month(d.year, d.month).get(d, ZERO)


def preview(cfg, year, month, months=3):
    """API: kelių mėnesių darbo dienos su pastabomis."""
    from .work_calendar import is_pre_holiday
    out = []
    y, m = year, month
    for _ in range(months):
        days, skipped = month_days(cfg, y, m)
        rows, total = [], ZERO
        for x in days:
            h = x["hours"]
            pre = is_pre_holiday(x["date"]) and not is_holiday(x["date"])
            if pre:
                h = max(h - 1, ZERO)
            total += h
            rows.append({"date": x["date"].isoformat(), "weekday": WD_SHORT[x["date"].weekday()], "hours": str(h),
                         "start": x["start"],
                         "note": "; ".join(n for n in (x["note"], "prieššventinė – 1 val. trumpiau" if pre else "") if n),
                         "holiday": x["holiday"]})
        out.append({"year": y, "month": m, "hours": str(total), "days": rows,
                    "skipped": [{"date": s["date"].isoformat(), "note": s["note"]} for s in skipped]})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out
