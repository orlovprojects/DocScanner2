"""
DokSkenas — Išrašymas: sąskaitos sumų skaičiavimas.

Vienas šaltinis taisyklėms, kurias naudoja redaktorius (JS kopija
InvoiceEditorPage.jsx: calcLineAmounts / calcDocTotals), eksporto adapteris
ir kreditinės perskaičiavimas.

Taisyklės:
  1. Eilutė skaičiuojama nuo įvesto lauko:
       kaina_be_pvm  -> neto pirmas, PVM = round(neto * tarifas)
       kaina_su_pvm  -> bruto pirmas, neto = round(bruto / (1 + t)), PVM = bruto - neto
       suma_su_pvm   -> bruto fiksuotas, nuolaida perskaičiuoja kainą
  2. Nuolaida visai sąskaitai visais režimais taikoma sumai be PVM:
     paskirstoma eilutėms Hamilton metodu pagal neto, eilutės PVM
     perskaičiuojamas nuo sumos po nuolaidos.
  3. Antraštė = eilučių (po paskirstymo) suma. Jokio atskiro perskaičiavimo.
Visa aritmetika centais (int), apvalinimas ROUND_HALF_UP.
"""

from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0")
GROSS_MODES = ("kaina_su_pvm", "suma_su_pvm")


def _d(value):
    if value in (None, ""):
        return ZERO
    return Decimal(str(value))


def _rhu(value):
    """Decimal -> int, ROUND_HALF_UP (simetriškai neigiamiems)."""
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _cents(value):
    return _rhu(_d(value) * 100)


def _eur(cents):
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


def _r4(value):
    return Decimal(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def hamilton_cents(total_cents, weights_cents):
    """Paskirsto total_cents pagal svorius. Σ rezultatų == |total_cents|."""
    total = abs(int(total_cents))
    weights = [abs(int(w)) for w in weights_cents]
    w_sum = sum(weights)
    if not total or not w_sum:
        return [0] * len(weights)

    base = [(total * w) // w_sum for w in weights]
    rem = [(total * w) % w_sum for w in weights]
    rest = total - sum(base)
    order = sorted(range(len(weights)), key=lambda i: (-rem[i], i))
    for i in order[:rest]:
        base[i] += 1
    return base


def _net_from_gross(gross_c, rate):
    return _rhu(Decimal(gross_c) * 100 / (100 + rate))


def calc_line(mode, quantity, value, discount_value=0, discount_type="percent", rate=0):
    """
    value: kaina be PVM / kaina su PVM / eilutės suma su PVM (pagal mode).
    Grąžina centus (int) ir kainas (Decimal, 4 sk.).
    """
    qty = _d(quantity)
    val = _d(value)
    dv = _d(discount_value)
    r = _d(rate)
    is_pct = discount_type == "percent"

    if mode == "kaina_su_pvm":
        before = _cents(qty * val)
        disc = min(before, _rhu(Decimal(before) * dv / 100) if is_pct else _cents(dv))
        gross = before - disc
        net = _net_from_gross(gross, r)
        vat = gross - net
        price_net = _r4(val * 100 / (100 + r))
        price_gross = val
        disc_with = disc
        disc_wo = _net_from_gross(before, r) - net
    elif mode == "suma_su_pvm":
        gross = _cents(val)
        if is_pct:
            before = gross if dv >= 100 else _rhu(Decimal(gross) * 100 / (100 - dv))
        else:
            before = gross + _cents(dv)
        disc = before - gross
        net = _net_from_gross(gross, r)
        vat = gross - net
        price_gross = _r4(Decimal(before) / 100 / qty) if qty else ZERO
        price_net = _r4(Decimal(before) / 100 * 100 / (100 + r) / qty) if qty else ZERO
        disc_with = disc
        disc_wo = _net_from_gross(before, r) - net
    else:
        before = _cents(qty * val)
        disc = min(before, _rhu(Decimal(before) * dv / 100) if is_pct else _cents(dv))
        net = before - disc
        vat = _rhu(Decimal(net) * r / 100)
        gross = net + vat
        price_net = val
        price_gross = _r4(val * (100 + r) / 100)
        disc_wo = disc
        disc_with = (before + _rhu(Decimal(before) * r / 100)) - gross

    return {
        "before": before, "disc": disc, "net": net, "vat": vat, "gross": gross,
        "disc_wo": disc_wo, "disc_with": disc_with,
        "price_net": price_net, "price_gross": price_gross, "rate": r,
    }


def distribute_document_discount(mode, lines, discount_cents):
    """
    lines: [{"net": int, "vat": int, "gross": int, "rate": Decimal}] (teigiami centai)
    Grąžina eilutes po dokumento nuolaidos ir antraštę.
    """
    gross_based = mode in GROSS_MODES
    weights = [ln["gross"] if gross_based else ln["net"] for ln in lines]
    disc = max(0, min(int(discount_cents), sum(weights)))
    shares = hamilton_cents(disc, weights)

    after = []
    for ln, share in zip(lines, shares):
        if not share:
            after.append(dict(ln))
            continue
        if gross_based:
            gross_a = ln["gross"] - share
            net_a = _net_from_gross(gross_a, ln["rate"])
            vat_a = gross_a - net_a
        else:
            net_a = ln["net"] - share
            vat_a = _rhu(Decimal(net_a) * ln["rate"] / 100)
            gross_a = net_a + vat_a
        after.append({"net": net_a, "vat": vat_a, "gross": gross_a, "rate": ln["rate"]})

    header = {
        "net": sum(a["net"] for a in after),
        "vat": sum(a["vat"] for a in after),
        "gross": sum(a["gross"] for a in after),
    }
    header["disc_wo"] = sum(ln["net"] for ln in lines) - header["net"]
    header["disc_with"] = sum(ln["gross"] for ln in lines) - header["gross"]
    return after, header


# ────────────────────────────────────────────────────────────
# Invoice lygmuo (modeliai)
# ────────────────────────────────────────────────────────────

def _line_rate(invoice, li):
    if (invoice.pvm_tipas or "taikoma") == "netaikoma":
        return ZERO
    if li.vat_percent is not None:
        return abs(_d(li.vat_percent))
    return abs(_d(invoice.vat_percent))


def compute_invoice_totals(invoice, line_items=None):
    """
    Iš išsaugotų eilučių (subtotal/vat/total prieš dokumento nuolaidą)
    paskaičiuoja eilutes po dokumento nuolaidos ir antraštę.

    Ženklas: kreditinės išrašytos sumos BD neigiamos — skaičiuojame
    nuo abs ir grąžiname su eilutės ženklu.

    Grąžina:
      per_line: {li.pk: {"subtotal", "vat", "total", "price"}}  (Decimal, su ženklu)
      header:   {"amount_wo_vat", "vat_amount", "amount_with_vat",
                 "invoice_discount_wo_vat", "invoice_discount_with_vat"}  (Decimal, su ženklu)
    """
    if line_items is None:
        line_items = list(invoice.line_items.order_by("sort_order", "id"))

    rows, signs = [], []
    for li in line_items:
        net = abs(_cents(li.subtotal))
        vat = abs(_cents(li.vat))
        gross = abs(_cents(li.total)) if li.total is not None else net + vat
        sign = -1 if (_d(li.subtotal) < 0 or _d(li.total) < 0) else 1
        rows.append({"net": net, "vat": vat, "gross": gross, "rate": _line_rate(invoice, li)})
        signs.append(sign)

    # Nuolaida visai sąskaitai visais režimais taikoma sumai be PVM
    disc_wo = abs(_cents(invoice.invoice_discount_wo_vat))
    after, _ = distribute_document_discount("kaina_be_pvm", rows, disc_wo)

    per_line = {}
    totals = {"net": 0, "vat": 0, "gross": 0, "net_before": 0, "gross_before": 0}
    for li, row, a, sign in zip(line_items, rows, after, signs):
        qty = _d(li.quantity)
        net_a, vat_a, gross_a = a["net"] * sign, a["vat"] * sign, a["gross"] * sign
        per_line[li.pk] = {
            "subtotal": _eur(net_a),
            "vat": _eur(vat_a),
            "total": _eur(gross_a),
            "price": _r4(Decimal(abs(net_a)) / 100 / abs(qty)) if qty else ZERO,
            "qty": qty,
        }
        totals["net"] += net_a
        totals["vat"] += vat_a
        totals["gross"] += gross_a
        totals["net_before"] += row["net"] * sign
        totals["gross_before"] += row["gross"] * sign

    header = {
        "amount_wo_vat": _eur(totals["net"]),
        "vat_amount": _eur(totals["vat"]),
        "amount_with_vat": _eur(totals["gross"]),
        "invoice_discount_wo_vat": _eur(totals["net_before"] - totals["net"]),
        "invoice_discount_with_vat": _eur(totals["gross_before"] - totals["gross"]),
    }
    return per_line, header


def has_document_discount(invoice):
    return bool(_cents(invoice.invoice_discount_wo_vat))


def is_legacy_invoice(invoice):
    """Sąskaita sukurta prieš kainos įvedimo režimus (price_input_mode tuščias)."""
    return not (getattr(invoice, "price_input_mode", "") or "")


def keep_legacy_header(invoice):
    """
    Seni dokumentai su bendra nuolaida buvo skaičiuojami kitu būdu (nuolaida
    dalinta pagal PVM grupes) - jų išsaugotos antraštės nekeičiame, kad
    nepasikeistų jau išrašytos sumos. Be bendros nuolaidos senas ir naujas
    skaičiavimas sutampa (antraštė = eilučių suma).
    """
    return is_legacy_invoice(invoice) and has_document_discount(invoice)


def reconcile_lines_to_header(invoice, per_line):
    """
    Seniems dokumentams eksportui: eilučių suma priderinama prie išsaugotos
    antraštės (centų skirtumas priskiriamas didžiausiai eilutei).
    """
    if not per_line:
        return per_line
    cent = Decimal("0.01")
    for field, header_field in (("subtotal", "amount_wo_vat"), ("vat", "vat_amount")):
        target = _d(getattr(invoice, header_field, None)).quantize(cent, rounding=ROUND_HALF_UP)
        diff = target - sum((v[field] for v in per_line.values()), ZERO)
        if diff and abs(diff) <= Decimal("0.05"):
            pk = max(per_line, key=lambda k: abs(per_line[k][field]))
            per_line[pk][field] += diff
    for v in per_line.values():
        v["total"] = v["subtotal"] + v["vat"]
        qty = v.get("qty")
        if qty:
            v["price"] = _r4(abs(v["subtotal"]) / abs(qty))
    return per_line


def apply_invoice_totals(invoice):
    """
    Antraštė = eilučių suma po dokumento nuolaidos paskirstymo.
    Taip sąskaita, PDF ir eksportas sutampa iki cento, nepriklausomai
    nuo to, ką atsiuntė frontas. Saugo tik pasikeitusius laukus.
    Seni dokumentai su bendra nuolaida nekeičiami (keep_legacy_header).
    """
    if keep_legacy_header(invoice):
        return []
    _per_line, header = compute_invoice_totals(invoice)
    changed = [f for f, v in header.items() if getattr(invoice, f) != v]
    if changed:
        for f in changed:
            setattr(invoice, f, header[f])
        invoice.save(update_fields=changed)
    return changed


# ────────────────────────────────────────────────────────────
# Periodinės sąskaitos šablonas
# ────────────────────────────────────────────────────────────

def calc_recurring_lines(recurring):
    """
    Šablono eilutės -> calc_line() rezultatai (tas pats kaip redaktoriuje).

    Įvestas laukas pagal režimą:
      kaina_be_pvm -> price, kaina_su_pvm -> price_with_vat, suma_su_pvm -> total.
    Nuolaida: discount_percent (jei įvesta %), kitaip suma
      (be PVM režime discount_wo_vat, su PVM režimuose discount_with_vat).

    Grąžina (mode, [(li, calc)], dokumento nuolaida centais).
    """
    mode = getattr(recurring, "price_input_mode", None) or "kaina_be_pvm"
    taikoma = (recurring.pvm_tipas or "taikoma") != "netaikoma"

    rows = []
    for li in recurring.line_items.all():
        rate = ZERO
        if taikoma:
            rate = abs(_d(li.vat_percent if li.vat_percent is not None else recurring.vat_percent))

        pct = getattr(li, "discount_percent", None)
        if pct is not None:
            disc_type, disc_value = "percent", pct
        else:
            disc_type = "amount"
            disc_with = getattr(li, "discount_with_vat", None)
            if mode == "kaina_be_pvm" or disc_with is None:
                disc_value = li.discount_wo_vat
            else:
                disc_value = disc_with

        if mode == "kaina_su_pvm":
            value = li.price_with_vat if li.price_with_vat is not None else li.price
        elif mode == "suma_su_pvm":
            value = li.total
        else:
            value = li.price

        rows.append((li, calc_line(mode, li.quantity, value, disc_value or 0, disc_type, rate)))

    sum_net = sum(c["net"] for _, c in rows)
    doc_pct = getattr(recurring, "invoice_discount_percent", None)
    if doc_pct is not None:
        disc = _rhu(Decimal(sum_net) * _d(doc_pct) / 100)
    else:
        disc = abs(_cents(getattr(recurring, "invoice_discount_wo_vat", None)))
    disc = max(0, min(disc, sum_net))
    return mode, rows, disc


def recurring_estimated_total(recurring):
    """Būsimos sąskaitos suma su PVM (sąrašui), identiška sugeneruotai."""
    _mode, rows, disc = calc_recurring_lines(recurring)
    lines = [{"net": c["net"], "vat": c["vat"], "gross": c["gross"], "rate": c["rate"]} for _, c in rows]
    _after, header = distribute_document_discount("kaina_be_pvm", lines, disc)
    return _eur(header["gross"])


def cents_to_eur(cents):
    return _eur(cents)

