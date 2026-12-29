"""
Mokėjimo DK įrašas iš Shopify užsakymo, kai pirkėjas mokėjo per tarpininką (Stripe ir pan.).

    SF:         D 273x Pinigai kelyje / K 2410
    Kreditinė:  D 2410 / K 273x Pinigai kelyje

273x uždaro tarpininko išmoka banko išraše (AggregatorPayoutJournalBuilder), todėl imame
tą patį kanalą "payment_link". PayPal čia nekuriamas: jo operacijos ateina iš PayPal išrašo
ir pinigai būtų įskaityti du kartus.
"""
from decimal import Decimal

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ..models import JournalEntry, JournalEntryLine, PaymentAllocation
from .mapper import ZERO, money

TRANSIT_CHANNEL = "payment_link"

# Shopify "gateway" dalis -> CompanyProfile.AGGREGATOR_LABELS raktas
GATEWAYS = {
    "shopify_payments": "shopify",
    "stripe": "stripe",
    "montonio": "montonio",
    "paysera": "paysera",
    "checkout.com": "checkout",
    "opay": "opay",
    "etsy": "etsy",
    "woocommerce": "woocommerce",
}


def provider_for(gateway):
    name = (gateway or "").lower()
    return next((p for part, p in GATEWAYS.items() if part in name), "")


def by_provider(transactions, kinds):
    """{tarpininkas: (suma, paskutinio mokėjimo laikas)}"""
    out = {}
    for t in transactions:
        provider = provider_for(t["gateway"])
        if not provider or t["kind"] not in kinds or t["status"] != "SUCCESS":
            continue
        amount, last = out.get(provider, (ZERO, ""))
        out[provider] = (amount + money(t["amountSet"]), max(last, t["processedAt"] or ""))
    return out


def create_payments(store, invoice, transactions, kinds, tz):
    """Sukuria mokėjimus ir jų DK įrašus. Grąžina True, jei bent vienas sukurtas."""
    from ..services.accounting_transfer import create_je_for_allocation, rate_to_eur
    from ..services.allocation_fx import get_doc_rate
    from ..utils.journal_generators import can_post_to_dk

    left = abs(invoice.amount_with_vat)
    currency = (invoice.currency or "EUR").upper()
    created = False

    for provider, (paid, at) in by_provider(transactions, kinds).items():
        amount = min(paid, left)
        if amount <= 0:
            continue
        left -= amount
        date = parse_datetime(at).astimezone(tz).date() if at else invoice.invoice_date
        transit = store.company_profile.get_transit_account(TRANSIT_CHANNEL, provider, label="Etsy" if provider == "etsy" else "")
        amount_eur = amount
        if currency != "EUR":
            amount_eur = (amount / rate_to_eur(currency, date)).quantize(Decimal("0.01"))

        alloc = PaymentAllocation.objects.create(
            invoice=invoice,
            source="ecommerce",
            status="auto",
            amount=amount,
            amount_txn=amount,
            amount_eur=amount_eur,
            doc_rate=get_doc_rate(invoice),
            payment_date=date,
            payment_account=transit["account"],
            confidence=Decimal("1.00"),
            match_reasons={store.platform: True, "provider": provider},
            note=store.branded(f"Shopify: {transit['label']}"),
            confirmed_at=timezone.now(),
        )
        created = True

        # Dokumentai iki perėjimo datos jau yra pradiniuose likučiuose
        if can_post_to_dk(invoice):
            entry = create_je_for_allocation(alloc)
            if entry is None:
                raise ValueError("DK įrašas nesukurtas")
            action = "Grąžinimas pirkėjui" if invoice.is_credit_invoice else "Apmokėjimas"
            text = f"{action} per {transit['label']}: {invoice.full_number}"
            JournalEntry.objects.filter(pk=entry.pk).update(description=text)
            entry.lines.update(description=text)
            JournalEntryLine.objects.filter(entry=entry, account_code=transit["account"]).update(
                account_name=f"Pinigai kelyje ({transit['label']})",
            )

    if created:
        invoice.recalc_payment_status()
    return created
