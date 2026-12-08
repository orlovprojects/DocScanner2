"""
Atostoginiai prieš atostogas (DK 127 str. 5 d.).

Atostoginiai išmokami ne vėliau kaip paskutinę darbo dieną prieš atostogas, jeigu darbuotojas nepageidauja kitaip
(prašyme: „atostogines prašau išmokėti su darbo užmokesčiu“). Kai AbsenceEvent.pay_before = True, kiekvienam
atostogų mėnesiui sukuriamas išmokėjimas (PayrollPayment kind="vac_advance", terminas - paskutinė darbo diena
prieš atostogas). To mėnesio DU skaičiavime atostoginiai (ATO) skaičiuojami kaip įprasta, o FAKTIŠKAI sumokėta
suma išskaičiuojama kaip avansas.

Suma - preliminari, į rankas: VDU x atostogų darbo dienos - darbuotojo Sodra - GPM (be NPD, todėl šiek tiek
mažesnė už galutinę). Tikslūs mokesčiai - mėnesio DU skaičiavime.
"""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace

ZERO = Decimal("0")


def _q2(v):
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pct(amount, rate):
    return _q2(amount * Decimal(rate) / 100)


def _month_parts(start, end):
    out, d = [], start
    while d <= end:
        last = date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1)
        out.append((d, min(end, last)))
        d = last + timedelta(days=1)
    return out


def estimate(ev):
    """-> [{"year", "month", "from", "to", "days", "daily_vdu", "gross", "net"}] kiekvienam atostogų mėnesiui."""
    from .parameters import get_params
    from .run import _vdu
    from .services import _active_contract, _bonuses, _segments, _vdu_months, month_bounds, requested_vacation_days
    e = ev.employee
    out = []
    for a, b in _month_parts(ev.start_date, ev.end_date):
        first, last = month_bounds(a.year, a.month)
        contract = _active_contract(e, first, last)
        segs = _segments(contract) if contract else []
        if not segs:
            continue
        primary = sorted(segs, key=lambda s: s.valid_from)[-1]
        P = get_params(first)
        vdu = _vdu(SimpleNamespace(year=a.year, month=a.month, vdu_months=_vdu_months(e, first),
                                   bonuses=_bonuses(e, first)), P, primary)
        days = Decimal(requested_vacation_days(e, a, b))
        if days <= 0 or not vdu.daily:
            continue
        gross = _q2(vdu.daily * days)
        sodra = _pct(gross, P.employee_sodra_rate + (P.kaupimas if e.pension_accumulation else ZERO))
        gpm = _pct(gross, P.gpm_rate_1)
        out.append({"year": a.year, "month": a.month, "from": a, "to": b, "days": days,
                    "daily_vdu": _q2(vdu.daily), "gross": gross, "net": gross - sodra - gpm})
    return out


def payments_of(ev):
    from docscanner_app.models import PayrollPayment
    if not getattr(ev, "pk", None):
        return []
    return list(PayrollPayment.objects.filter(absence_event=ev, kind="vac_advance").exclude(status="cancelled")
                .order_by("year", "month"))


def summary(ev):
    """Nebuvimo serializeriui: išmokėjimai prieš atostogas."""
    return [{"id": p.id, "year": p.year, "month": p.month, "amount": str(p.amount), "paid": str(p.paid_amount),
             "due_date": p.due_date.isoformat() if p.due_date else None, "status": p.status,
             "status_display": p.get_status_display()} for p in payments_of(ev)]


def _locked(p):
    """Jau (dalinai) sumokėta arba išsiųsta į banką - nebetrinama ir neperskaičiuojama."""
    return p.paid_amount > 0 or p.status == "sent" or bool(p.batch_id)


def release(ev):
    """Nebuvimas ištrinamas / atšaukiamas: nesumokėti išmokėjimai pašalinami, sumokėti lieka (išskaičiuojami iš DU)."""
    warnings = []
    for p in payments_of(ev):
        if _locked(p):
            warnings.append(f"Atostoginiai {p.amount} € jau išmokėti arba išsiųsti į banką – sumokėta suma bus "
                            f"išskaičiuota iš {p.year}-{p.month:02d} atlyginimo.")
            continue
        p.delete()
    return warnings


def sync(ev):
    """
    Pagal nebuvimą sukurti / perskaičiuoti / pašalinti atostoginių išmokėjimus. -> įspėjimai.
    Jei bent dalis jau sumokėta - sumos nekeičiamos (tikslinama DU skaičiavime).
    """
    from django.utils import timezone
    from docscanner_app.models import PayrollRun
    from .payments import _create
    from .services import CLOSED_STATUSES, prev_work_day
    want = ev.kind == "vacation" and ev.status == "approved" and bool(getattr(ev, "pay_before", False))
    if not want:
        return release(ev)
    existing = payments_of(ev)
    if any(_locked(p) for p in existing):
        return ["Atostoginiai jau išmokėti arba išsiųsti į banką – suma nebeperskaičiuojama, galutinė bus mėnesio "
                "DU skaičiavime."]
    for p in existing:
        p.delete()
    e = ev.employee
    today = timezone.localdate()
    due = max(prev_work_day(ev.start_date), today)
    warnings = []
    parts = estimate(ev)
    if not parts:
        return ["Nepavyko apskaičiuoti atostoginių (nėra galiojančios sutarties ar VDU) – išmokėjimas nesukurtas."]
    for part in parts:
        y, m = part["year"], part["month"]
        if PayrollRun.objects.filter(company=e.company, year=y, month=m, kind="regular",
                                     status__in=CLOSED_STATUSES).exists():
            warnings.append(f"{y}-{m:02d} atlyginimai jau patvirtinti – atostoginiai už šio mėnesio dienas "
                            "išmokami su atlyginimu.")
            continue
        if part["net"] <= 0:
            continue
        a, b = part["from"], part["to"]
        _create(e.company, None, "vac_advance", y, m, part["net"], employee=e, absence_event=ev,
                recipient_name=e.full_name, recipient_iban=(e.iban or "").replace(" ", ""), due_date=due,
                purpose=f"Atostoginiai {a:%Y-%m-%d} – {b:%m-%d}", breakdown={"4480": str(_q2(part["net"]))})
    return warnings


def default_pay_before(company):
    """Naujoms atostogoms: pagal DU nustatymus (numatyta - su darbo užmokesčiu)."""
    from .services import _settings
    return not getattr(_settings(company), "vacation_pay_with_salary", True)
