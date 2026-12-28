"""
JAV pardavimo mokestis, kai Etsy pirkėjas moka tiesiai į pardavėjo PayPal.

Pirkėjas sumoka kartu su mokesčiu (38,97), o sąskaita yra be jo (36,00). Likutį (2,97) Etsy vėliau
nurašo nuo pardavėjo sąskaitos, todėl tai skola Etsy, o ne pajamos. Susiejus mokėjimą su sąskaita,
likutis, lygus užsakymo mokesčiui, automatiškai priskiriamas Etsy: D bankas / K 4420.
"""
import logging
from decimal import Decimal

from django.db import transaction
from django.db.models.signals import post_delete, post_save

from .models import EtsyOrder, ShopifyDocument

logger = logging.getLogger("docscanner_app")

ETSY_NAME = "Etsy Ireland UC"
MARK = "etsy_tax"                    # match_reasons raktas: tokią eilutę sukūrėme mes
CONFIRMED = ("auto", "confirmed", "manual")
CENT = Decimal("0.01")


def order_tax(invoice):
    """(mokestis, valiuta, užsakymo id), jei sąskaita iš Etsy užsakymo, apmokėto ne per Etsy."""
    doc = ShopifyDocument.objects.filter(
        invoice=invoice, kind="order", status="created", store__platform="etsy",
    ).first()
    order = doc and EtsyOrder.objects.filter(store_id=doc.store_id, order_id=doc.order_id).first()
    if not order or order.data["transactions"][0]["gateway"] == "etsy":
        return None
    tax = Decimal(order.data.get("marketplaceTax") or "0")
    return (tax, order.data["presentmentCurrencyCode"], doc.order_id) if tax > 0 else None


def assign_tax(allocation_id):
    from ..models import Counterparty, IncomingTransaction, PaymentAllocation
    from ..services.allocation_remainder import create_remainder_allocation

    alloc = PaymentAllocation.objects.select_related("invoice").filter(pk=allocation_id).first()
    if alloc is None or alloc.status not in CONFIRMED:
        return
    invoice = alloc.invoice
    found = order_tax(invoice)
    if not found:
        return
    tax, currency, order_id = found

    with transaction.atomic():
        txn = IncomingTransaction.objects.select_for_update().get(pk=alloc.incoming_transaction_id)
        if (txn.currency or "EUR").upper() != currency or txn.allocations.exclude(kind="document").exists():
            return
        paid = sum(
            (a.amount for a in invoice.payment_allocations.filter(status__in=CONFIRMED)), Decimal("0"),
        )
        txn.recalc_allocation_state(save=False)
        # Tik kai sąskaita padengta visa, o likutis yra būtent šis mokestis
        if abs(paid - invoice.amount_with_vat) > CENT or abs(txn.unallocated_amount - tax) > CENT:
            return
        profile = invoice.company_profile
        etsy = Counterparty.objects.filter(
            company_profile=profile, name__icontains="Etsy Ireland",
        ).order_by("id").first()
        extra = create_remainder_allocation(
            txn=txn, user=invoice.user, cp=profile, kind="advance", amount_txn=txn.unallocated_amount,
            counterparty=etsy, counterparty_name=etsy.name if etsy else ETSY_NAME,
            note=f"Etsy surinktas JAV mokestis, užsakymas #{order_id}",
        )
        extra.match_reasons = {**extra.match_reasons, MARK: order_id}
        extra.save(update_fields=["match_reasons"])


def release_tax(txn_id):
    """Mokėjimas atsietas nuo sąskaitos: kartu nuimamas ir mokėtojo mokestis."""
    from ..models import PaymentAllocation
    from ..services.accounting_transfer import delete_je_for_allocation

    with transaction.atomic():
        for extra in PaymentAllocation.objects.filter(incoming_transaction_id=txn_id, kind="advance"):
            if MARK in (extra.match_reasons or {}):
                txn = extra.incoming_transaction
                delete_je_for_allocation(extra)
                extra.delete()
                txn.recalc_allocation_state()


def _safe(func, pk):
    # Mokėjimo susiejimas svarbiau: jei nepavyksta, likutį vartotojas paskirsto pats
    try:
        func(pk)
    except Exception as e:
        logger.exception("[Etsy] sales tax %s(%s) failed: %s", func.__name__, pk, e)


def _saved(sender, instance, raw=False, **_kwargs):
    if raw or instance.kind != "document" or not instance.invoice_id or not instance.incoming_transaction_id:
        return
    if instance.status in CONFIRMED:
        transaction.on_commit(lambda: _safe(assign_tax, instance.pk))


def _deleted(sender, instance, **_kwargs):
    if instance.kind == "document" and instance.invoice_id and instance.incoming_transaction_id:
        txn_id = instance.incoming_transaction_id
        transaction.on_commit(lambda: _safe(release_tax, txn_id))


post_save.connect(_saved, sender="docscanner_app.PaymentAllocation", dispatch_uid="etsy_tax_saved")
post_delete.connect(_deleted, sender="docscanner_app.PaymentAllocation", dispatch_uid="etsy_tax_deleted")
