"""
Sukurtų sąskaitų perskaičiavimas pagal naujus nustatymus. Kreditų nekainuoja.

SF ir visos jos kreditinės keičiamos kartu arba nekeičiamos visai. Bendra suma, data, pirkėjas ir
apmokėjimai lieka tie patys, keičiasi tik automatiškai įrašytų tekstų kalba. Numeris keičiasi tik tada, kai nustatymuose parinkta kita serija.
"""
import logging
import re

from django.db import transaction
from django.utils import timezone

from ..models import Invoice, InvoiceSeries, JournalEntry, JournalEntryLine
from . import importer, mapper
from .client import ShopifyError
from .importer import legacy_id
from .mapper import Review
from .models import ShopifyDocument, ShopifyStore
from .texts import CODES, TEXTS

logger = logging.getLogger("docscanner_app")

DETAILS_LIMIT = 100
API_STATUSES = ("optimum_api_status", "dineta_api_status", "site_pro_api_status", "rivile_api_status")
EXPORTED = "Eksportuota į apskaitos programą"


# ────────────────────────────────────────────────────────────
# Ką galima keisti
# ────────────────────────────────────────────────────────────

def _is_exported(invoice):
    return invoice.exported or any(
        getattr(invoice, f) in ("success", "partial_success") for f in API_STATUSES
    )


def _edited_by_hand(doc):
    """Ar eilutės tebėra tokios, kokias sukūrė sinchronizavimas."""
    lines = mapper.load_lines(doc.lines)
    if sum(l["order_discount"] for l in lines) != abs(doc.invoice.invoice_discount_with_vat or 0):
        return True
    ours = sorted((str(l["key"]), l["qty"], l["gross"] + l["order_discount"], l["rate"]) for l in lines)
    theirs = sorted(
        (l.line_id.removeprefix("shopify-shipping-").removeprefix("shopify-"),
         abs(l.quantity), abs(l.total), l.vat_percent)
        for l in doc.invoice.line_items.all()
    )
    return ours != theirs


def lock_reason(docs):
    """Kodėl šios SF su kreditinėmis keisti negalima. Tuščia - galima."""
    ids = {d.invoice_id for d in docs if d.invoice_id}
    for doc in docs:
        inv = doc.invoice
        if inv is None:
            continue
        if inv.status == "cancelled":
            return "Anuliuota"
        if inv.sent_at or inv.email_sent_count:
            return "Išsiųsta pirkėjui"
        if _edited_by_hand(doc):
            return "Pakeista ranka"
        if JournalEntryLine.objects.filter(
            entry__invoice=inv, entry__source_type=JournalEntry.SOURCE_SALE, is_user_modified=True,
        ).exists():
            return "DK įrašas pakeistas ranka"
        if inv.derived_invoices.exclude(id__in=ids).exclude(status="cancelled").exists():
            return "Turi ranka išrašytą kreditinę"
    return ""


def groups(store, date_from=None, date_to=None):
    """[[užsakymo dokumentas, grąžinimai...]] pagal SF datą, chronologine tvarka."""
    by_order = {}
    docs = store.documents.filter(
        company_profile_id=store.company_profile_id, status="created",
    ).select_related("invoice").order_by("id")
    for d in docs:
        by_order.setdefault(d.order_id, []).append(d)

    out = []
    for items in by_order.values():
        items.sort(key=lambda d: (d.kind != "order", d.id))
        sale = items[0]
        if sale.kind != "order":
            continue
        day = sale.invoice.invoice_date if sale.invoice else None
        if (date_from or date_to) and day is None:
            continue
        if (date_from and day < date_from) or (date_to and day > date_to):
            continue
        out.append(items)
    out.sort(key=lambda items: (
        items[0].invoice is None, items[0].invoice.invoice_date if items[0].invoice else None, items[0].id,
    ))
    return out


def preview(store, date_from=None, date_to=None):
    total = exported = 0
    skipped = {}
    for docs in groups(store, date_from, date_to):
        reason = lock_reason(docs)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + len(docs)
        elif any(d.invoice and _is_exported(d.invoice) for d in docs):
            exported += len(docs)
        else:
            total += len(docs)
    return {
        "documents": total,
        "exported": exported,
        "skipped": [{"reason": k, "count": v} for k, v in skipped.items()],
    }


# ────────────────────────────────────────────────────────────
# Perskaičiavimas
# ────────────────────────────────────────────────────────────

def _renumber(store, invoice, invoice_type, prefix, freed):
    """Numeris lieka, jei serija ta pati."""
    series = importer.pick_series(store, invoice_type, prefix)
    if series.prefix == invoice.document_series:
        return
    old = invoice.full_number
    freed.append((invoice.document_series, invoice.document_number))
    invoice.document_series, invoice.document_number = importer._allocate_number(store, invoice_type, prefix)
    new = invoice.full_number

    # Apmokėjimai lieka, keičiasi tik numeris juose
    for alloc in invoice.payment_allocations.select_related(
        "journal_entry", "incoming_transaction", "outgoing_transaction",
    ):
        entry, txn = alloc.journal_entry, alloc.transaction
        if entry:
            entry.document_number = new
            entry.description = (entry.description or "").replace(old, new)
            entry.save(update_fields=["document_number", "description", "updated_at"])
            for line in entry.lines.all():
                line.description = (line.description or "").replace(old, new)
                line.save(update_fields=["description"])
        if txn and txn.matched_document_number == old:
            txn.matched_document_number = new
            txn.save(update_fields=["matched_document_number", "updated_at"])


def _rewrite(store, doc, values, lines, sign, prefix, freed):
    """Perrašo esamą dokumentą. False, jei niekas nepasikeitė."""
    invoice = doc.invoice
    total = sum(l["gross"] for l in lines)
    if total != abs(invoice.amount_with_vat):
        raise Review("Užsakymas Shopify pasikeitė, suma nebesutampa")

    dumped = mapper.dump_lines(lines)
    series = importer.pick_series(store, values["invoice_type"], prefix)
    if (
        dumped == doc.lines
        and series.prefix == invoice.document_series
        and all(getattr(invoice, f) == v for f, v in values.items())
    ):
        return False

    header = importer._header(store, values["invoice_type"], invoice.invoice_date, lines, sign)
    for name in ("vat_percent", "separate_vat", "amount_wo_vat", "vat_amount", "amount_with_vat"):
        setattr(invoice, name, header[name])
    for name, value in values.items():
        setattr(invoice, name, value)
    _renumber(store, invoice, values["invoice_type"], prefix, freed)
    if _is_exported(invoice):
        # Kad būtų galima eksportuoti iš naujo
        invoice.exported, invoice.exported_at = False, None
        for f in API_STATUSES:
            setattr(invoice, f, "")
    invoice.pdf_file = None
    invoice.pvm_kodas = ""
    invoice.save()
    invoice.line_items.all().delete()
    importer._create_lines(invoice, lines, sign)
    importer._finish(store, invoice, sign * total, strict=True)

    doc.lines = dumped
    doc.save(update_fields=["lines", "updated_at"])
    return True


def _recreate(store, doc, order, refund=None):
    """Sąskaita buvo ištrinta - sukuriama iš naujo."""
    if refund is None:
        invoice, lines, warnings = importer.create_invoice(store, order)
        transactions, kinds = order["transactions"], ("SALE", "CAPTURE")
    else:
        invoice, lines, warnings = importer.create_credit(store, order, refund)
        transactions, kinds = refund["transactions"]["nodes"], ("REFUND",)
    if invoice is None:
        raise Review("Šiam užsakymui sąskaita nebereikalinga")
    importer.create_payments(store, invoice, transactions, kinds, importer.VILNIUS)
    doc.invoice, doc.lines, doc.warnings = invoice, mapper.dump_lines(lines), warnings
    doc.save(update_fields=["invoice", "lines", "warnings", "updated_at"])


# Pirkėjo laukai, kurių tekstas priklauso nuo sąskaitos kalbos
BUYER_TEXTS = ("buyer_name", "buyer_name_normalized", "buyer_address", "buyer_country", "buyer_delivery_address")


def _buyer_texts(order, invoice, language):
    """Išversti tik tie laukai, kurių vartotojas nekeitė."""
    variants = [importer.buyer_fields(order, "", "", code) for code in CODES]
    raw = importer.buyer_fields(order, "", "", "")      # taip, kaip atsiuntė Shopify
    new = variants[CODES.index(language)]
    return {
        f: new[f] for f in BUYER_TEXTS if getattr(invoice, f) in {v[f] for v in (*variants, raw)}
    }


def _sale_values(store, doc, order, sale):
    invoice = doc.invoice
    values = {k: sale[k] for k in ("invoice_type", "pvm_tipas", "seller_vat_code", "language")}
    values.update(_buyer_texts(order, invoice, sale["language"]))
    if any(sale["discount"].values()) or invoice.invoice_discount_with_vat:
        values.update(sale["discount"])
    # Pastabą keičiame tik jei ji automatinė
    auto = ("Shopify užsakymas #", *TEXTS["export"].values(), *TEXTS["eu_company"].values())
    if all(row.startswith(auto) for row in (invoice.note or "").split("\n") if row):
        values["note"] = sale["note"]
    if sale["vat_code"] and sale["vat_code"] != invoice.buyer_vat_code:
        values.update(importer.buyer_fields(order, sale["vat_code"], sale["vat_status"], sale["language"]))
    elif sale["bad_vat_code"] and sale["bad_vat_code"] == invoice.buyer_vat_code:
        values.update(buyer_vat_code="", buyer_vat_val="")
    return values


def recalc_group(store, docs, order, freed):
    """Pakeistų dokumentų skaičius. Viskas vienoje transakcijoje."""
    sale_doc, refunds = docs[0], docs[1:]
    changed = 0
    if sale_doc.invoice is None:
        _recreate(store, sale_doc, order)
        changed += 1
    else:
        sale = importer.compute_sale(store, order, sale_doc.invoice.invoice_date)
        if sale is None:
            raise Review("Užsakymas Shopify pasikeitė, suma nebesutampa")
        values = _sale_values(store, sale_doc, order, sale)
        changed += _rewrite(store, sale_doc, values, sale["lines"], 1, store.sf_series, freed)
        sale_doc.warnings = sale["warnings"]
        sale_doc.save(update_fields=["warnings"])

    original = sale_doc.invoice
    sold, credited = mapper.load_lines(sale_doc.lines), []
    raw = {legacy_id(r["id"]): r for r in order["refunds"]}
    for doc in refunds:
        refund = raw.get(doc.shopify_id)
        if refund is None:
            raise Review("Grąžinimas Shopify nerastas")
        if doc.invoice is None:
            _recreate(store, doc, order, refund)
            changed += 1
        else:
            from ..utils.invoice_i18n import credit_note_text, get_lang

            lines = mapper.refund_lines(refund, sold, credited)
            values = {
                "invoice_type": "kreditine",
                "pvm_tipas": original.pvm_tipas,
                "language": original.language,
                **_buyer_texts(order, doc.invoice, original.language),
                "note": credit_note_text(get_lang(original), original.full_number, str(original.invoice_date)),
                **{f: getattr(original, f) for f in ("seller_vat_code", "buyer_vat_code", "buyer_vat_val")},
            }
            changed += _rewrite(store, doc, values, lines, -1, store.credit_series, freed)
        credited += mapper.load_lines(doc.lines)
    return changed


def _release_numbers(store, freed):
    """Atlaisvinti numeriai serijos gale panaudojami vėl. Grąžina likusius tarpus."""
    gaps = []
    for prefix in {p for p, _n in freed}:
        with transaction.atomic():
            series = InvoiceSeries.objects.select_for_update().filter(
                user=store.user, company_profile_id=store.company_profile_id, prefix=prefix,
            ).first()
            numbers = sorted(int(n) for p, n in freed if p == prefix and re.fullmatch(r"\d+", n))
            if series is None or not numbers:
                continue
            used = [
                int(n) for n in Invoice.objects.filter(
                    user=store.user, company_profile_id=store.company_profile_id, document_series=prefix,
                ).values_list("document_number", flat=True) if re.fullmatch(r"\d+", n)
            ]
            last = max([u for u in used if u < series.next_number], default=0)
            series.next_number = min(series.next_number, max(last + 1, numbers[0]))
            series.save(update_fields=["next_number"])
            taken = set(used)
            gaps += [
                f"{prefix}{series.format_number(n)}" for n in numbers
                if n < series.next_number and n not in taken
            ]
    return gaps


def run_recalc(sync):
    from .queries import OrderNotFound, fetch_order

    store, freed, details = sync.store, [], []

    def note(name, reason):
        if len(details) < DETAILS_LIMIT:
            details.append({"order_name": name, "reason": reason})

    try:
        if store.user_id is None or store.company_profile_id is None:
            raise ShopifyError("Parduotuvė nesusieta su DokSkeno įmone")
        work = []
        for docs in groups(store, sync.date_from, sync.date_to):
            exported = any(d.invoice and _is_exported(d.invoice) for d in docs)
            if not lock_reason(docs) and (sync.include_exported or not exported):
                work.append(docs)
        sync.total = sum(len(d) for d in work)
        sync.save(update_fields=["total", "updated_at"])

        for docs in work:
            name = docs[0].order_name
            try:
                order = fetch_order(store, docs[0].order_id)
                group_freed = []
                with transaction.atomic():
                    ShopifyStore.objects.select_for_update().get(pk=store.pk)
                    fresh = list(
                        ShopifyDocument.objects.filter(pk__in=[d.pk for d in docs]).select_related("invoice")
                    )
                    fresh.sort(key=lambda d: (d.kind != "order", d.id))
                    reason = lock_reason(fresh)
                    if reason:
                        raise Review(reason)
                    sync.created_count += recalc_group(store, fresh, order, group_freed)
                freed += group_freed
            except (Review, OrderNotFound) as e:
                sync.review_count += len(docs)
                note(name, str(e))
            sync.processed += len(docs)
            sync.save(update_fields=["processed", "created_count", "review_count", "updated_at"])
        sync.status = "done"
    except ShopifyError as e:
        sync.status, sync.error = "failed", str(e)
    except Exception as e:
        logger.exception("[Shopify] recalc %s failed: %s", sync.id, e)
        sync.status, sync.error = "failed", "Įvyko klaida. Bandykite dar kartą"

    gaps = _release_numbers(store, freed)
    if gaps:
        note("", f"Nebenaudojami numeriai: {', '.join(sorted(gaps)[:20])}")
    sync.details = details
    sync.finished_at = timezone.now()
    sync.save()
