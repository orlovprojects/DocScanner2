import datetime
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from ..models import (
    RecurringInvoice, RecurringInvoiceRun,
    Invoice, InvoiceLineItem, InvoiceSeries,
)
from ..services.invoice_email_service import send_invoice_email


def generate_invoice_from_recurring(recurring: RecurringInvoice) -> Invoice:
    """
    Создаёт Invoice из шаблона RecurringInvoice.
    Вызывается из Celery task.
    """
    with transaction.atomic():
        # 1. Создаём Run запись
        run = RecurringInvoiceRun.objects.create(
            recurring_invoice=recurring,
            scheduled_for=recurring.next_run_at or timezone.now(),
            status="started",
        )

        try:
            # 2. Определяем даты
            invoice_date = timezone.localdate()
            due_date = None
            if recurring.payment_term_days:
                due_date = invoice_date + datetime.timedelta(
                    days=recurring.payment_term_days
                )

            # 3. Šablono eilutės skaičiuojamos taip pat kaip redaktoriuje
            from ..utils.invoice_math import (
                calc_recurring_lines, cents_to_eur, apply_invoice_totals,
            )
            price_mode, calc_rows, doc_disc_cents = calc_recurring_lines(recurring)

            # 3.1 Создаём Invoice
            invoice = Invoice.objects.create(
                user=recurring.user,
                company_profile_id=(
                    recurring.company_profile_id
                    or getattr(recurring.user, "active_company_profile_id", None)
                ),
                invoice_type=recurring.invoice_type,
                document_series=recurring.document_series,
                status="draft",
                invoice_date=invoice_date,
                due_date=due_date,
                currency=recurring.currency,
                language=recurring.language,
                pvm_tipas=recurring.pvm_tipas,
                vat_percent=recurring.vat_percent,
                price_input_mode=price_mode,
                invoice_discount_wo_vat=cents_to_eur(doc_disc_cents),
                invoice_discount_percent=recurring.invoice_discount_percent,
                note=recurring.note,
                order_number=recurring.order_number,
                public_link_enabled=recurring.public_link_enabled,
                pirkimas_pardavimas="pardavimas",
                send_payment_reminders=recurring.send_payment_reminders,
                auto_create_sf_on_paid=recurring.auto_create_sf_on_paid,
                auto_sf_series=recurring.auto_sf_series,
                auto_sf_send=recurring.auto_sf_send,
                # Seller
                seller_counterparty=recurring.seller_counterparty,
                seller_name=recurring.seller_name,
                seller_id=recurring.seller_id,
                seller_vat_code=recurring.seller_vat_code,
                seller_address=recurring.seller_address,
                seller_country=recurring.seller_country,
                seller_country_iso=recurring.seller_country_iso,
                seller_phone=recurring.seller_phone,
                seller_email=recurring.seller_email,
                seller_bank_name=recurring.seller_bank_name,
                seller_iban=recurring.seller_iban,
                seller_swift=recurring.seller_swift,
                seller_is_person=recurring.seller_is_person,
                seller_extra_info=recurring.seller_extra_info,
                seller_name_normalized=(recurring.seller_name or "").strip().upper(),
                # Buyer
                buyer_counterparty=recurring.buyer_counterparty,
                buyer_name=recurring.buyer_name,
                buyer_id=recurring.buyer_id,
                buyer_vat_code=recurring.buyer_vat_code,
                buyer_address=recurring.buyer_address,
                buyer_country=recurring.buyer_country,
                buyer_country_iso=recurring.buyer_country_iso,
                buyer_phone=recurring.buyer_phone,
                buyer_email=recurring.buyer_email,
                buyer_bank_name=recurring.buyer_bank_name,
                buyer_iban=recurring.buyer_iban,
                buyer_swift=recurring.buyer_swift,
                buyer_is_person=recurring.buyer_is_person,
                buyer_extra_info=recurring.buyer_extra_info,
                buyer_delivery_address=recurring.buyer_delivery_address,
                buyer_name_normalized=(recurring.buyer_name or "").strip().upper(),
                # Подписи
                issued_by=recurring.issued_by,
                received_by=recurring.received_by,
                # Связь
                recurring_invoice=recurring,
            )

            # 4. Line items (sumos jau suapvalintos centais)
            for li, c in calc_rows:
                InvoiceLineItem.objects.create(
                    invoice=invoice,
                    prekes_pavadinimas=li.prekes_pavadinimas,
                    prekes_kodas=li.prekes_kodas,
                    prekes_barkodas=li.prekes_barkodas,
                    preke_paslauga=li.preke_paslauga,
                    unit=li.unit,
                    quantity=li.quantity,
                    price=c["price_net"],
                    price_with_vat=c["price_gross"],
                    subtotal=cents_to_eur(c["net"]),
                    vat_percent=li.vat_percent,
                    vat=cents_to_eur(c["vat"]),
                    total=cents_to_eur(c["gross"]),
                    discount_wo_vat=cents_to_eur(c["disc_wo"]),
                    discount_with_vat=cents_to_eur(c["disc_with"]),
                    discount_percent=li.discount_percent,
                    sort_order=li.sort_order,
                )

            # Antraštė = eilučių suma po bendros nuolaidos paskirstymo
            apply_invoice_totals(invoice)

            # 5. Auto-issue
            if recurring.auto_issue:
                series_obj = InvoiceSeries.objects.select_for_update().filter(
                    user=recurring.user,
                    company_profile_id=invoice.company_profile_id,
                    prefix=recurring.document_series,
                    invoice_type=recurring.invoice_type,
                    is_active=True,
                ).first()

                if series_obj:
                    prefix, number_str, _ = series_obj.allocate_number()
                    invoice.document_series = prefix
                    invoice.document_number = number_str
                    invoice.status = "issued"
                    invoice.assign_pvm_codes()

                    # ── Kontrahentas: jei šablone kortelės nėra ar ji pasenusi ──
                    if invoice.company_profile_id:
                        from .counterparties import ensure_party_counterparty
                        invoice.buyer_counterparty = ensure_party_counterparty(
                            invoice.company_profile_id, recurring.user, invoice, "buyer",
                            role="buyer", source="israsymas",
                        )

                    invoice.save(update_fields=[
                        "document_series", "document_number",
                        "status", "pvm_kodas", "buyer_counterparty",
                    ])

            # 5.5. Payment link
            if recurring.payment_link_provider and invoice.status == "issued":
                try:
                    from ..services.payment_link_service import generate_payment_link
                    generate_payment_link(invoice, recurring.payment_link_provider)
                except Exception as e:
                    import logging
                    logging.getLogger("docscanner_app").warning(
                        "Payment link generation failed for invoice %d (recurring %d): %s",
                        invoice.id, recurring.id, e,
                    )

            # 6. Auto-send
            if recurring.auto_send and recurring.send_to_email and invoice.status == "issued":
                try:
                    send_invoice_email(invoice.id, "invoice", recipient_email=recurring.send_to_email)
                    invoice.status = "sent"
                    invoice.sent_at = timezone.now()
                    invoice.sent_to_email = recurring.send_to_email
                    invoice.save(update_fields=["status", "sent_at", "sent_to_email"])
                except Exception:
                    pass  # не ломаем генерацию из-за отправки

            # 7. Обновляем recurring
            recurring.last_run_at = timezone.now()
            recurring.last_invoice = invoice
            recurring.generation_count += 1
            recurring.refresh_next_run_at(from_dt=recurring.next_run_at)
            recurring.mark_finished_if_needed()
            recurring.save(update_fields=[
                "last_run_at", "last_invoice", "generation_count",
                "next_run_at", "status", "updated_at",
            ])

            # 8. Успех
            run.status = "success"
            run.invoice = invoice
            run.save(update_fields=["status", "invoice"])

            return invoice

        except Exception as e:
            run.status = "failed"
            run.error_text = str(e)[:2000]
            run.save(update_fields=["status", "error_text"])
            raise