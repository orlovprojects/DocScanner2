"""
Pinigų grąžinimas pirkėjui (išlaida banko ar PayPal išraše) <-> pardavimo kreditinė.

Automatiškai siejama tik kai sutampa valiuta, visa suma ir pirkėjas (arba dokumento numeris).
Kitais atvejais vartotojas kreditinę pasirenka pats susiejimo lange.
"""
import logging
import re
from datetime import timedelta
from decimal import Decimal

from django.db import transaction as db_transaction
from django.db.models import Q
from django.utils import timezone

from ..models import Invoice, OutgoingTransaction, PaymentAllocation, normalize_name

logger = logging.getLogger("docscanner_app")

DAYS_BEFORE = 5     # pinigai grąžinti anksčiau nei išrašyta kreditinė
DAYS_AFTER = 30     # pinigai grąžinti vėliau
REFUND_CATEGORIES = ("payment_refund", "payment_reversal", "chargeback")
CONFIRMED = ("auto", "confirmed", "manual")


def _words(name):
    """Vardo ir pavardės tvarka nesvarbi."""
    return sorted(re.findall(r"\w+", normalize_name(name)))


def _remaining(invoice):
    paid = sum(
        (a.amount for a in invoice.payment_allocations.all() if a.status in CONFIRMED),
        Decimal("0"),
    )
    return abs(invoice.amount_with_vat or Decimal("0")) - abs(paid)


def _is_match(txn, invoice):
    if (txn.currency or "EUR").upper() != (invoice.currency or "EUR").upper():
        return False
    remaining = _remaining(invoice)
    if remaining <= 0 or remaining != txn.unallocated_amount:
        return False
    days = (txn.transaction_date - invoice.invoice_date).days
    if not -DAYS_BEFORE <= days <= DAYS_AFTER:
        return False

    name = _words(txn.counterparty_name)
    if name and name == _words(invoice.buyer_name):
        return True
    numbers = {n for n in (invoice.full_number, invoice.order_number) if n and len(n) >= 4}
    text = f" {txn.doc_number} {txn.payment_purpose} "
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text) for n in numbers)


def _gap(txn, invoice):
    return abs((txn.transaction_date - invoice.invoice_date).days)


def _transactions(user, company_profile):
    return OutgoingTransaction.objects.filter(
        Q(match_status="unmatched")
        | Q(match_status="classified", transaction_category__in=REFUND_CATEGORIES),
        user=user, company_profile=company_profile,
        bank_statement__isnull=False, journal_entry__isnull=True, allocated_amount=0,
    ).select_related("bank_statement")


def _link(txn, invoice):
    from .accounting_transfer import create_je_for_allocation
    from .allocation_fx import build_fx

    fx = build_fx(invoice, txn, _remaining(invoice), txn.unallocated_amount)
    with db_transaction.atomic():
        alloc = PaymentAllocation.objects.create(
            outgoing_transaction=txn,
            invoice=invoice,
            amount=fx["amount"],
            amount_txn=fx["amount_txn"],
            amount_eur=fx["amount_eur"],
            doc_rate=fx["doc_rate"],
            source="bank_import",
            status="auto",
            confidence=Decimal("1.00"),
            match_reasons={"refund": True},
            payment_date=txn.transaction_date,
            confirmed_at=timezone.now(),
        )
        txn.recalc_allocation_state(save=False)
        txn.match_status = "auto_matched"
        txn.match_confidence = Decimal("1.00")
        txn.matched_document_number = invoice.full_number
        txn.transaction_category = "payment_refund"
        txn.save(update_fields=[
            "allocated_amount", "match_status", "match_confidence",
            "matched_document_number", "transaction_category", "updated_at",
        ])
        invoice.recalc_payment_status()
        create_je_for_allocation(alloc)
    return alloc


def match_refunds(user, company_profile, statement):
    """Išrašo importas: grąžinimams surandamos kreditinės. Grąžina susietų skaičių."""
    txns = list(_transactions(user, company_profile).filter(
        bank_statement=statement,
    ).order_by("transaction_date", "id"))
    if not txns:
        return 0

    credits = list(
        Invoice.objects.filter(
            user=user, company_profile=company_profile, invoice_type="kreditine",
            invoice_date__gte=txns[0].transaction_date - timedelta(days=DAYS_AFTER),
            invoice_date__lte=txns[-1].transaction_date + timedelta(days=DAYS_BEFORE),
        )
        .exclude(status__in=["draft", "cancelled"])
        .prefetch_related("payment_allocations")
    )
    count = 0
    for txn in txns:
        found = [inv for inv in credits if _is_match(txn, inv)]
        if not found:
            continue
        invoice = min(found, key=lambda inv: _gap(txn, inv))
        try:
            _link(txn, invoice)
        except Exception as e:
            logger.exception("[RefundMatch] txn=%s invoice=%s: %s", txn.id, invoice.id, e)
            continue
        credits.remove(invoice)
        count += 1
    logger.info("[RefundMatch] statement=%s matched=%d/%d", statement.id, count, len(txns))
    return count


def match_credit_invoice(invoice):
    """Nauja kreditinė: gal pinigų grąžinimas jau yra importuotame išraše."""
    txns = _transactions(invoice.user, invoice.company_profile).filter(
        transaction_date__gte=invoice.invoice_date - timedelta(days=DAYS_BEFORE),
        transaction_date__lte=invoice.invoice_date + timedelta(days=DAYS_AFTER),
    )
    found = [t for t in txns if _is_match(t, invoice)]
    if not found:
        return None
    txn = min(found, key=lambda t: _gap(t, invoice))
    alloc = _link(txn, invoice)
    txn.bank_statement.refresh_stats()
    return alloc
