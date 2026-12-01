"""
Atsiskaitymo lapeliai (algalapiai) PDF - darbuotojams be eSavitarnos (spausdinti arba siųsti el. paštu).
DK 141 str.: darbdavys kartą per mėnesį pateikia informaciją apie priskaičiuotą ir išmokėtą DU, išskaitas.
"""
import io
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

MONTHS_NOM = ["sausis", "vasaris", "kovas", "balandis", "gegužė", "birželis", "liepa", "rugpjūtis",
              "rugsėjis", "spalis", "lapkritis", "gruodis"]

C_TEXT = colors.HexColor("#1D2939")
C_MUTED = colors.HexColor("#667085")
C_LINE = colors.HexColor("#E4E7EC")
C_HEAD = colors.HexColor("#F2F4F7")


def _fonts():
    """Tie patys šriftai kaip sąskaitose (lietuviškos raidės)."""
    from ..invoice_pdf import _register_fonts
    _register_fonts()
    return "InvFont", "InvFontBold"


def money(v):
    v = Decimal(v or 0).quantize(Decimal("0.01"))
    s = f"{abs(v):,.2f}".replace(",", " ").replace(".", ",")
    return f"{'−' if v < 0 else ''}{s} €"


def _hours(v):
    v = Decimal(v or 0)
    return f"{v.normalize():f}".replace(".", ",") if v else "0"


def _story(d, reg, bold, draft):
    def st(size=10, font=None, color=C_TEXT, lead=None, align=0):
        return ParagraphStyle("x", fontName=font or reg, fontSize=size, leading=lead or size * 1.3,
                              textColor=color, alignment=align)

    def P(text, style):
        return Paragraph(escape(str(text or "")), style)
    out = []
    title = "Atsiskaitymo lapelis" + (" (juodraštis)" if draft else "")
    out.append(P(d.company_name, st(9.5, color=C_MUTED)))
    out.append(Spacer(1, 2 * mm))
    out.append(Paragraph(title, st(16, bold)))
    out.append(Paragraph(f"{d.year} m. {MONTHS_NOM[d.month - 1]}", st(10.5, color=C_MUTED)))
    out.append(Spacer(1, 5 * mm))
    info = [
        ["Darbuotojas", d.employee_name],
        ["Pareigos", d.position or "–"],
        ["Dirbta", f"{d.worked_days} d. / {_hours(d.worked_hours)} val."],
    ]
    t = Table([[P(a, st(9.5, color=C_MUTED)), P(b, st(10.5, bold if i == 0 else reg))]
               for i, (a, b) in enumerate(info)], colWidths=[35 * mm, 135 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    out += [t, Spacer(1, 5 * mm)]

    def section(head, rows, total_label, total, sign="", qty_head="Kiekis"):
        data = [[Paragraph(head, st(9.5, bold)), Paragraph(qty_head, st(9.5, bold, align=2)), Paragraph("Suma", st(9.5, bold, align=2))]]
        for name, qty, amount in rows:
            data.append([P(name, st(10)), P(qty, st(10, color=C_MUTED, align=2)),
                         Paragraph(f"{sign}{money(amount)}", st(10, align=2))])
        if not rows:
            data.append([Paragraph("–", st(10, color=C_MUTED)), "", ""])
        data.append([Paragraph(total_label, st(10.5, bold)), "", Paragraph(money(total), st(10.5, bold, align=2))])
        tb = Table(data, colWidths=[110 * mm, 25 * mm, 35 * mm], hAlign="LEFT")
        tb.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), C_HEAD), ("LINEBELOW", (0, 0), (-1, -2), .4, C_LINE),
            ("LINEABOVE", (0, -1), (-1, -1), 1, C_TEXT), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return tb

    out.append(section("Priskaičiuota", d.earnings, "Iš viso priskaičiuota", d.gross))
    out.append(Spacer(1, 4 * mm))
    ded_total = sum((Decimal(a or 0) for _, a in d.deductions), Decimal("0"))
    out.append(section("Išskaičiuota", [(n, "", a) for n, a in d.deductions], "Iš viso išskaičiuota", ded_total, sign="−", qty_head=""))
    out.append(Spacer(1, 3 * mm))
    pay = Table([[Paragraph("Išmokėti", st(12, bold)), Paragraph(money(d.payable), st(12, bold, align=2))]],
                colWidths=[135 * mm, 35 * mm], hAlign="LEFT")
    pay.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF8FF")),
                             ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    out += [pay, Spacer(1, 5 * mm)]
    out.append(P(f"Atskaičius mokesčius (į rankas): {money(d.net)}.", st(9, color=C_MUTED)))
    out.append(P(f"Darbdavio mokamos „Sodros“ įmokos (nuo jūsų atlyginimo): {money(d.employer)}.", st(9, color=C_MUTED)))
    if draft:
        out.append(Spacer(1, 2 * mm))
        out.append(P("Juodraštis – darbo užmokestis dar nepatvirtintas, sumos gali keistis.", st(9, bold, color=colors.HexColor("#B54708"))))
    return out


def render_payslips_pdf(items, draft=False):
    """items: [requests_logic.PayslipData] -> PDF (kiekvienas darbuotojas - atskirame lape)."""
    reg, bold = _fonts()
    buf = io.BytesIO()
    title = "Atsiskaitymo lapelis" if len(items) == 1 else "Atsiskaitymo lapeliai"
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title=title, author="DokSkenas")
    story = []
    for i, d in enumerate(items):
        if i:
            story.append(PageBreak())
        story += _story(d, reg, bold, draft)
    doc.build(story)
    return buf.getvalue()
