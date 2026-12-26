from django.db import models
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.utils.timezone import now
import os
import uuid
import hashlib
from django.conf import settings
from django.utils import timezone
import secrets
from decimal import Decimal
import string
from django.core.validators import MaxValueValidator
from dateutil.relativedelta import relativedelta
from datetime import timedelta
import re
from .ilgalaikis_turtas.constants import (
    FixedAssetCategory,
    FixedAssetStatus,
    FixedAssetOperationType,
    DepreciationBook,
    ILT_MONTHS,
)
from docscanner_app.payroll.roster.planning import default_weekday_need, default_weekday_max

#wagtail importy
from wagtail.models import Page
from wagtail.fields import StreamField, RichTextField
from wagtail.admin.panels import FieldPanel
from wagtail import blocks
from wagtail.api import APIField
from wagtail.images.blocks import ImageChooserBlock
from wagtail.embeds.blocks import EmbedBlock
from wagtail.images.api.fields import ImageRenditionField
from wagtail.api import APIField
from .blocks import DownloadButtonBlock

#search
from django.utils.html import strip_tags


#helpers
def _body_to_text(stream_value) -> str:
    parts = []
    try:
        items = getattr(stream_value, "stream_data", None) or list(stream_value)
    except Exception:
        items = stream_value
    if isinstance(items, dict):
        items = items.get("stream") or items.get("blocks") or []
    if isinstance(items, str):
        return strip_tags(items)
    for blk in items or []:
        btype = getattr(blk, "block_type", None) or getattr(blk, "type", None)
        bval = getattr(blk, "value", None)
        if btype is None and isinstance(blk, dict):
            btype = blk.get("type"); bval = blk.get("value")
        if btype in {"heading", "paragraph", "quote", "code"} and bval:
            parts.append(strip_tags(str(bval)))
        elif btype == "table" and isinstance(bval, dict):
            data = bval.get("data") or {}
            stream = data.get("stream") or data.get("blocks") or data
            try:
                for row in stream:
                    row_val = getattr(row, "value", None) or row
                    if isinstance(row_val, list):
                        parts.append(" ".join([strip_tags(str(x)) for x in row_val]))
            except Exception:
                pass
    return " ".join(p for p in parts if p).strip()


def user_upload_path(instance, filename):
    email_hash = hashlib.sha256(instance.user.email.lower().encode()).hexdigest()[:16]
    ext = filename.split('.')[-1]
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    return os.path.join("uploads", email_hash, unique_name)


# Dlia podsciota progresa v progress bar posle zagruzki failov
class UploadSession(models.Model):
    STAGES = [
        ("uploading", "uploading"),
        ("credit_check", "credit_check"),
        ("queued", "queued"),
        ("processing", "processing"),
        ("done", "done"),
        ("blocked", "blocked"),
        ("failed", "failed"),
    ]

    ARCHIVE_FORMATS = [
        ("", "None"),
        ("zip", "ZIP"),
        ("rar", "RAR"),
        ("7z", "7Z"),
        ("tar", "TAR"),
        ("tar.gz", "TAR.GZ"),
        ("tar.bz2", "TAR.BZ2"),
        ("tar.xz", "TAR.XZ"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="upload_sessions",
    )

    scan_type = models.CharField(max_length=32, default="sumiskai", db_index=True)
    stage = models.CharField(max_length=32, choices=STAGES, default="uploading", db_index=True)

    client_total_files = models.PositiveIntegerField(default=0)

    uploaded_files = models.PositiveIntegerField(default=0)
    uploaded_bytes = models.BigIntegerField(default=0)

    expected_items = models.PositiveIntegerField(default=0)  # dlya credit-check (kak budto vsyo uspeshno)
    actual_items = models.PositiveIntegerField(default=0)    # real'no postavleno v obrabotku
    processed_items = models.PositiveIntegerField(default=0)
    done_items = models.PositiveIntegerField(default=0)
    failed_items = models.PositiveIntegerField(default=0)

    pending_archives = models.PositiveIntegerField(default=0)

    archive_formats = models.JSONField(default=list, blank=True)

    error_message = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    reserved_credits = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    reserved_items = models.PositiveIntegerField(default=0)  # сколько “единиц” зарезервили (expected docs)

    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    multi_doc = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["user", "stage"]),
            models.Index(fields=["created_at"]),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"UploadSession({self.id}) user={self.user_id} stage={self.stage}"
    

class ChunkedUpload(models.Model):
    STATUS = [
        ("uploading", "uploading"),
        ("complete", "complete"),
        ("failed", "failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chunked_uploads")
    session = models.ForeignKey("UploadSession", on_delete=models.CASCADE, related_name="chunked_uploads")

    filename = models.CharField(max_length=255)
    total_size = models.BigIntegerField()
    chunk_size = models.IntegerField()
    total_chunks = models.IntegerField()

    # simplest: список полученных индексов (не идеально для 10000, но для 2GB при chunk=10-25MB это ок)
    received = models.JSONField(default=list, blank=True)  # e.g. [0,1,2,5,...]
    status = models.CharField(max_length=16, choices=STATUS, default="uploading")

    tmp_path = models.TextField(blank=True, default="")  # путь до .part
    error_message = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["session", "status"]),
        ]



class ScannedDocument(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Tikrinami'),
        ('processing', 'Vykdomi'),
        ('completed', 'Atlikti (Neeksportuoti)'),
        ('rejected', 'Atmesti'),
        ('exported', 'Atlikti (Eksportuoti)'),
    ]

    SCAN_TYPE_CHOICES = [
        ('sumiskai', 'Sumiškai'),
        ('detaliai', 'Detaliai'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    file = models.FileField(upload_to=user_upload_path)
    original_filename = models.CharField(max_length=255)

    # Статус и ошибки
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='processing')
    error_message = models.TextField(blank=True, null=True)
    preview_url = models.URLField(blank=True, null=True)
    scan_type = models.CharField(
        max_length=32,
        choices=SCAN_TYPE_CHOICES,
        default='sumiskai'
    )  # <-- Новое поле

    # OCR и JSON-результаты
    raw_text = models.TextField(blank=True, null=True)
    glued_raw_text = models.TextField(blank=True, null=True)
    gpt_raw_json = models.JSONField(blank=True, null=True)
    structured_json = models.JSONField(blank=True, null=True)
    enhanced_ocr_text = models.TextField(blank=True, null=True)
    enhanced_ocr_source = models.CharField(max_length=50, blank=True, null=True)
    matched_catalog_json = models.TextField(
        "Katalogo susiejimo atsakymas (JSON)",
        blank=True,
        default="",
    )

    # Поля из структурированных данных (для фильтрации/поиска)
    document_type = models.CharField(max_length=100, blank=True, null=True)
    is_credit_invoice = models.BooleanField(
        "Kreditinė SF",
        null=True,
        blank=True,
        default=None,
        help_text="True = kreditinė sąskaita faktūra (grąžinimas/nuolaida)",
    )
    is_debit_invoice = models.BooleanField(
        "Debetinė SF",
        null=True,
        blank=True,
        default=None,
        help_text="True = debetinė sąskaita faktūra (papildomas mokestis)",
    )
    similarity_percent = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    pirkimas_pardavimas = models.CharField(
        max_length=20,
        choices=[("pirkimas", "Pirkimas"), ("pardavimas", "Pardavimas"), ("nezinoma", "Nežinoma")],
        blank=True,
        null=True,
    )

    seller_id_programoje = models.CharField(max_length=64, blank=True, null=True)
    seller_id = models.CharField(max_length=100, blank=True, null=True)
    seller_name = models.CharField(max_length=255, blank=True, null=True)
    seller_vat_code = models.CharField(max_length=50, blank=True, null=True)
    seller_address = models.CharField(max_length=255, blank=True, null=True)
    seller_country = models.CharField(max_length=50, blank=True, null=True)
    seller_country_iso = models.CharField(max_length=10, blank=True, null=True)
    seller_iban = models.CharField(max_length=255, blank=True, null=True)
    seller_is_person = models.BooleanField(blank=True, null=True)
    seller_name_normalized = models.CharField(max_length=255, blank=True, default="")
    seller_vat_val = models.CharField(max_length=32, null=True, blank=True)

    buyer_id_programoje = models.CharField(max_length=64, blank=True, null=True)
    buyer_id = models.CharField(max_length=100, blank=True, null=True)
    buyer_name = models.CharField(max_length=255, blank=True, null=True)
    buyer_vat_code = models.CharField(max_length=50, blank=True, null=True)
    buyer_address = models.CharField(max_length=255, blank=True, null=True)
    buyer_country = models.CharField(max_length=50, blank=True, null=True)
    buyer_country_iso = models.CharField(max_length=10, blank=True, null=True)
    buyer_iban = models.CharField(max_length=255, blank=True, null=True)
    buyer_is_person = models.BooleanField(blank=True, null=True)
    buyer_name_normalized = models.CharField(max_length=255, blank=True, default="")
    buyer_vat_val = models.CharField(max_length=32, null=True, blank=True)

    invoice_date = models.DateField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    operation_date = models.DateField(blank=True, null=True)
    document_series = models.CharField(max_length=50, blank=True, null=True)
    document_number = models.CharField(max_length=100, blank=True, null=True)
    order_number = models.CharField(max_length=100, blank=True, null=True)
    amount_wo_vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    vat_amount = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    amount_with_vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    invoice_discount_with_vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    invoice_discount_wo_vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    separate_vat = models.BooleanField(blank=True, null=True)
    doc_96_str = models.BooleanField(blank=True, null=True)
    currency = models.CharField(max_length=20, blank=True, null=True)
    with_receipt = models.BooleanField(blank=True, null=True)
    paid_by_cash = models.BooleanField(blank=True, null=True)
    buyer_replaced_by_rule = models.BooleanField(default=False)
    seller_replaced_by_rule = models.BooleanField(default=False)
    is_long_term_asset_candidate = models.BooleanField(default=False)
    suggested_asset_type = models.CharField(max_length=50, blank=True, default="")
    pirkimo_saskaita = models.CharField(
        "Pirkimo sąskaita (AI)",
        max_length=20,
        blank=True,
        null=True,
        help_text="AI pasiūlytas pirkimo debeto sąskaitos kodas",
    )
    pardavimo_saskaita = models.CharField(
        "Pardavimo sąskaita (user)",
        max_length=20,
        blank=True,
        null=True,
        help_text="Vartotojo nustatyta pardavimo kredito sąskaita",
    )

    note = models.TextField(blank=True, null=True)
    report_to_isaf = models.BooleanField(blank=True, null=True)
    document_type_code = models.CharField(max_length=50, blank=True, null=True)
    xml_source = models.CharField(max_length=255, blank=True, null=True)

    # ===== Дополнительные поля для autocomplete =====
    # Продуктовые поля
    prekes_kodas = models.CharField("Prekės kodas", max_length=128, blank=True, null=True)
    prekes_barkodas = models.CharField("Prekės barkodas", max_length=128, blank=True, null=True)
    prekes_pavadinimas = models.CharField("Prekės pavadinimas", max_length=255, blank=True, null=True)
    prekes_tipas = models.CharField("Prekės tipas", max_length=128, blank=True, null=True)
    preke_paslauga = models.CharField("Preke_paslauga", max_length=12, blank=True, null=True)


    sandelio_kodas = models.CharField("Sandėlio kodas", max_length=128, blank=True, null=True)
    sandelio_pavadinimas = models.CharField("Sandėlio pavadinimas", max_length=255, blank=True, null=True)
    objekto_kodas = models.CharField("Objekto kodas", max_length=128, blank=True, null=True)
    objekto_pavadinimas = models.CharField("Objekto pavadinimas", max_length=255, blank=True, null=True)
    padalinio_kodas = models.CharField("Padalinio kodas", max_length=128, blank=True, null=True)
    padalinio_pavadinimas = models.CharField("Padalinio pavadinimas", max_length=255, blank=True, null=True)
    mokescio_kodas = models.CharField("Mokesčio kodas", max_length=128, blank=True, null=True)
    mokescio_pavadinimas = models.CharField("Mokesčio pavadinimas", max_length=255, blank=True, null=True)
    atsakingo_asmens_kodas = models.CharField("Atsakingo asmens kodas", max_length=128, blank=True, null=True)
    atsakingo_asmens_pavadinimas = models.CharField("Atsakingo asmens pavadinimas", max_length=255, blank=True, null=True)
    operacijos_kodas = models.CharField("Operacijos kodas", max_length=128, blank=True, null=True)
    operacijos_pavadinimas = models.CharField("Operacijos pavadinimas", max_length=255, blank=True, null=True)
    islaidu_straipsnio_kodas = models.CharField("Išlaidų straipsnio kodas", max_length=128, blank=True, null=True)
    islaidu_straipsnio_pavadinimas = models.CharField("Išlaidų straipsnio pavadinimas", max_length=255, blank=True, null=True)
    pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, null=True)
    pvm_pavadinimas = models.CharField("PVM pavadinimas", max_length=255, blank=True, null=True)
    tipo_kodas = models.CharField("Tipo kodas", max_length=128, blank=True, null=True)
    tipo_pavadinimas = models.CharField("Tipo pavadinimas", max_length=255, blank=True, null=True)
    zurnalo_kodas = models.CharField("Žurnalo kodas", max_length=128, blank=True, null=True)
    zurnalo_pavadinimas = models.CharField("Žurnalo pavadinimas", max_length=255, blank=True, null=True)
    projekto_kodas = models.CharField("Projekto kodas", max_length=128, blank=True, null=True)
    projekto_pavadinimas = models.CharField("Projekto pavadinimas", max_length=255, blank=True, null=True)
    projekto_vadovo_kodas = models.CharField("Projekto vadovo kodas", max_length=128, blank=True, null=True)
    projekto_vadovo_pavadinimas = models.CharField("Projekto vadovo pavadinimas", max_length=255, blank=True, null=True)
    skyrio_kodas = models.CharField("Skyriaus kodas", max_length=128, blank=True, null=True)
    skyrio_pavadinimas = models.CharField("Skyriaus pavadinimas", max_length=255, blank=True, null=True)
    partijos_nr_kodas = models.CharField("Partijos nr. kodas", max_length=128, blank=True, null=True)
    partijos_nr_pavadinimas = models.CharField("Partijos nr. pavadinimas", max_length=255, blank=True, null=True)
    korespondencijos_kodas = models.CharField("Korespondencijos kodas", max_length=128, blank=True, null=True)
    korespondencijos_pavadinimas = models.CharField("Korespondencijos pavadinimas", max_length=255, blank=True, null=True)
    serijos_kodas = models.CharField("Serijos kodas", max_length=128, blank=True, null=True)
    serijos_pavadinimas = models.CharField("Serijos pavadinimas", max_length=255, blank=True, null=True)
    centro_kodas = models.CharField("Centro kodas", max_length=128, blank=True, null=True)
    centro_pavadinimas = models.CharField("Centro pavadinimas", max_length=255, blank=True, null=True)

    # ===== Validators =====
    val_ar_sutapo = models.BooleanField(null=True, blank=True)
    val_subtotal_match = models.BooleanField(null=True, blank=True)
    val_vat_match = models.BooleanField(null=True, blank=True)
    val_total_match = models.BooleanField(null=True, blank=True)
    ready_for_export = models.BooleanField(null=True, blank=True, default=None)
    math_validation_passed = models.BooleanField(null=True, blank=True, default=None)
    traded_type = models.CharField(
        "Prekė/Paslauga/Mišrus",
        max_length=12,
        choices=[("services", "Paslaugos"), ("goods", "Prekės"), ("mixed", "Mišrus")],
        blank=True, null=True,
    )

    # ===== Novyje dlia progress bar i razdelenija uploadov na neskolko sessij =====
    upload_session = models.ForeignKey(
        UploadSession,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="documents",
    )

    counted_in_session = models.BooleanField(default=False)

    is_archive_container = models.BooleanField(default=False)
    archive_file_count = models.PositiveIntegerField(default=0)


    parent_document = models.ForeignKey(
        "self",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="children",
    )

    upload_batch_index = models.PositiveIntegerField(null=True, blank=True)

    uploaded_size_bytes = models.BigIntegerField(default=0)

    optimum_api_status = models.CharField(max_length=20, blank=True, default='')
    optimum_last_try_date = models.DateTimeField(null=True, blank=True)

    dineta_api_status = models.CharField(max_length=20, blank=True, default='')
    dineta_last_try_date = models.DateTimeField(null=True, blank=True)

    site_pro_api_status = models.CharField(max_length=20, blank=True, null=True)
    site_pro_last_try_date = models.DateTimeField(blank=True, null=True)
    epris_codes = models.JSONField(
        "EPRIS prekių kodai",
        blank=True,
        null=True,
        default=None,
        help_text='[{"code": "1", "subcode": "1.1.2", "free_text": "", "language": ""}, ...]',
    )
    epris_status = models.CharField(max_length=20, blank=True, default="")
    epris_details = models.JSONField(default=dict, blank=True)
    epris_submitted_at = models.DateTimeField(blank=True, null=True)

    rivile_api_status = models.CharField(
        "Rivile API statusas",
        max_length=20,
        blank=True,
        null=True,
        help_text="success / partial_success / error",
    )
    rivile_api_last_try = models.DateTimeField(
        "Rivile API paskutinis bandymas",
        null=True,
        blank=True,
    )
    rivile_api_kodas_po = models.CharField(
        "Rivile operacijos numeris (I06_KODAS_PO)",
        max_length=20,
        blank=True,
        help_text="Grąžintas Rivile GAMA operacijos numeris",
    )

    catalog_unmatched_count = models.PositiveSmallIntegerField(default=0)

    is_multi_doc_container = models.BooleanField(default=False)
    source_pages = models.JSONField(null=True, blank=True)
    pre_extracted_ocr_text = models.TextField(null=True, blank=True)

    perkelta_i_apskaita = models.BooleanField(
        "Perkelta į apskaitą",
        default=False,
    )
    perkelta_i_apskaita_at = models.DateTimeField(
        "Perkelta į apskaitą (data)",
        null=True,
        blank=True,
    )
    perkelta_i_company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="perkelti_dokumentai",
        verbose_name="Perkelta į įmonę",
    )

    class Meta:
        indexes = [
            models.Index(fields=["user", "-uploaded_at"], name="idx_user_uploaded_desc"),
            models.Index(fields=["user", "status", "-uploaded_at"], name="idx_user_status_uploaded"),
            # verxnije 2 indexa novyje, nize 3 kotoryje byli do verxnix
            # models.Index(fields=["user"]),
            # models.Index(fields=["uploaded_at"]),
            # models.Index(fields=["seller_name"]),
            models.Index(fields=["user", "seller_name_normalized"], name="idx_user_seller_norm"),
            models.Index(fields=["user", "buyer_name_normalized"], name="idx_user_buyer_norm"),
            models.Index(fields=["upload_session"]),
            models.Index(fields=["parent_document"]),
        ]

    def __str__(self):
        return f"{self.original_filename} ({self.user.email})"
    






class LineItem(models.Model):
    document = models.ForeignKey('ScannedDocument', on_delete=models.CASCADE, related_name='line_items')
    line_id = models.CharField(max_length=100, blank=True, null=True)
    prekes_kodas = models.CharField("Prekės kodas", max_length=128, blank=True, null=True)
    prekes_barkodas = models.CharField("Prekės barkodas", max_length=128, blank=True, null=True)
    prekes_pavadinimas = models.CharField("Prekės pavadinimas", max_length=255, blank=True, null=True)
    prekes_tipas = models.CharField("Prekės tipas", max_length=128, blank=True, null=True)
    unit = models.CharField(max_length=50, blank=True, null=True)               # <matovnt> / unit
    quantity = models.DecimalField(max_digits=15, decimal_places=5, blank=True, null=True)  # <kiekis>
    price = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)     # <kaina> / price
    subtotal = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)  # <suma_v> / subtotal
    vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)       # <suma_pvmv> / vat
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True) # <pvm_proc> / vatpercent
    total = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)     # <total>
    preke_paslauga = models.CharField("Preke_paslauga", max_length=12, blank=True, null=True)

    discount_with_vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    discount_wo_vat = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)

    is_long_term_asset_candidate = models.BooleanField(default=False)
    suggested_asset_type = models.CharField(max_length=50, blank=True, default="")
    # ── Pirkimo sąskaita (AI) ──
    pirkimo_saskaita = models.CharField(
        "Pirkimo sąskaita (AI)",
        max_length=20,
        blank=True,
        null=True,
    )
    pardavimo_saskaita = models.CharField(
        "Pardavimo sąskaita (user)",
        max_length=20,
        blank=True,
        null=True,
    )

    # ДОБАВЛЕННЫЕ поля для product autocomplete (те же как в ProductAutocomplete)

    sandelio_kodas = models.CharField("Sandėlio kodas", max_length=128, blank=True, null=True)
    sandelio_pavadinimas = models.CharField("Sandėlio pavadinimas", max_length=255, blank=True, null=True)
    objekto_kodas = models.CharField("Objekto kodas", max_length=128, blank=True, null=True)
    objekto_pavadinimas = models.CharField("Objekto pavadinimas", max_length=255, blank=True, null=True)
    padalinio_kodas = models.CharField("Padalinio kodas", max_length=128, blank=True, null=True)
    padalinio_pavadinimas = models.CharField("Padalinio pavadinimas", max_length=255, blank=True, null=True)
    mokescio_kodas = models.CharField("Mokesčio kodas", max_length=128, blank=True, null=True)
    mokescio_pavadinimas = models.CharField("Mokesčio pavadinimas", max_length=255, blank=True, null=True)
    atsakingo_asmens_kodas = models.CharField("Atsakingo asmens kodas", max_length=128, blank=True, null=True)
    atsakingo_asmens_pavadinimas = models.CharField("Atsakingo asmens pavadinimas", max_length=255, blank=True, null=True)
    operacijos_kodas = models.CharField("Operacijos kodas", max_length=128, blank=True, null=True)
    operacijos_pavadinimas = models.CharField("Operacijos pavadinimas", max_length=255, blank=True, null=True)
    islaidu_straipsnio_kodas = models.CharField("Išlaidų straipsnio kodas", max_length=128, blank=True, null=True)
    islaidu_straipsnio_pavadinimas = models.CharField("Išlaidų straipsnio pavadinimas", max_length=255, blank=True, null=True)
    pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, null=True)
    pvm_pavadinimas = models.CharField("PVM pavadinimas", max_length=255, blank=True, null=True)
    tipo_kodas = models.CharField("Tipo kodas", max_length=128, blank=True, null=True)
    tipo_pavadinimas = models.CharField("Tipo pavadinimas", max_length=255, blank=True, null=True)
    zurnalo_kodas = models.CharField("Žurnalo kodas", max_length=128, blank=True, null=True)
    zurnalo_pavadinimas = models.CharField("Žurnalo pavadinimas", max_length=255, blank=True, null=True)
    projekto_kodas = models.CharField("Projekto kodas", max_length=128, blank=True, null=True)
    projekto_pavadinimas = models.CharField("Projekto pavadinimas", max_length=255, blank=True, null=True)
    projekto_vadovo_kodas = models.CharField("Projekto vadovo kodas", max_length=128, blank=True, null=True)
    projekto_vadovo_pavadinimas = models.CharField("Projekto vadovo pavadinimas", max_length=255, blank=True, null=True)
    skyrio_kodas = models.CharField("Skyriaus kodas", max_length=128, blank=True, null=True)
    skyrio_pavadinimas = models.CharField("Skyriaus pavadinimas", max_length=255, blank=True, null=True)
    partijos_nr_kodas = models.CharField("Partijos nr. kodas", max_length=128, blank=True, null=True)
    partijos_nr_pavadinimas = models.CharField("Partijos nr. pavadinimas", max_length=255, blank=True, null=True)
    korespondencijos_kodas = models.CharField("Korespondencijos kodas", max_length=128, blank=True, null=True)
    korespondencijos_pavadinimas = models.CharField("Korespondencijos pavadinimas", max_length=255, blank=True, null=True)
    serijos_kodas = models.CharField("Serijos kodas", max_length=128, blank=True, null=True)
    serijos_pavadinimas = models.CharField("Serijos pavadinimas", max_length=255, blank=True, null=True)
    centro_kodas = models.CharField("Centro kodas", max_length=128, blank=True, null=True)
    centro_pavadinimas = models.CharField("Centro pavadinimas", max_length=255, blank=True, null=True)

    # ── Automatinio susiejimo su katalogu rezultatas ─────────
    matched_prekes_pavadinimas = models.CharField(
        "Susietos prekės pavadinimas",
        max_length=255,
        blank=True,
        default="",
    )

    matched_prekes_kodas = models.CharField(
        "Susietos prekės kodas",
        max_length=128,
        blank=True,
        default="",
    )

    matched_prekes_barkodas = models.CharField(
        "Susietos prekės barkodas",
        max_length=128,
        blank=True,
        default="",
    )

    matched_unit = models.CharField(
        "Susietos prekės mato vienetas",
        max_length=50,
        blank=True,
        default="",
    )

    matched_preke_paslauga = models.CharField(
        "Susietos prekės / paslaugos tipas",
        max_length=12,
        blank=True,
        default="",
    )

    catalog_match_user_override = models.BooleanField(
        "Vartotojas pakeitė/atšaukė katalogo susiejimą",
        default=False,
    )

    def __str__(self):
        return f"{self.product_name or ''} ({self.product_code or ''}) x{self.quantity or ''}"




# Log dlia kreditov
class CreditUsageLog(models.Model):
    user = models.ForeignKey(
        'CustomUser',
        on_delete=models.CASCADE,
        related_name='credit_usage_logs',
    )
    scanned_document = models.ForeignKey(
        'ScannedDocument',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='credit_usage_logs',
    )
    credits_used = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    document_filename = models.CharField(max_length=512, blank=True, default='')
    document_deleted_by_user = models.BooleanField(default=False)
    document_deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        status = ' [DELETED]' if self.document_deleted_by_user else ''
        return f"User {self.user_id} | -{self.credits_used} cr | {self.document_filename}{status}"


class BlockedEmail(models.Model):
    email = models.CharField(
        max_length=254,
        unique=True,
        help_text="El. paštas (jonas@gmail.com) arba visas domenas (@domenas.lt). Normalizuojama automatiškai.",
    )
    note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Užblokuotas el. paštas"
        verbose_name_plural = "Užblokuoti el. paštai"

    def save(self, *args, **kwargs):
        from .utils.registration_guard import canonical_email
        self.email = canonical_email(self.email)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email



#Cache proverenyx PVM kodov 
class VatCheckCache(models.Model):
    """Кэш ответов VIES: valid — 24ч, invalid — 6ч. Ошибки VIES не кэшируются."""
    country_code = models.CharField(max_length=2)
    vat_number = models.CharField(max_length=32)
    valid = models.BooleanField()
    name = models.CharField(max_length=500, blank=True, default="")
    address = models.TextField(blank=True, default="")
    checked_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country_code", "vat_number"],
                name="uniq_vat_check_cache",
            ),
        ]

    def __str__(self):
        return f"{self.country_code}{self.vat_number} valid={self.valid}"









# Менеджер пользователя
class CustomUserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        """
        Создаёт обычного пользователя с email и паролем.
        """
        if not email:
            raise ValueError("The Email field must be set")
        email = self.normalize_email(email)
        extra_fields.setdefault('is_active', True)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        """
        Создаёт суперпользователя с email и паролем.
        """
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
        return self.create_user(email, password, **extra_fields)
    

ACCOUNTING_PROGRAM_CHOICES = [
    ('rivile', 'Rivilė GAMA'),
    ('rivile_erp', 'Rivilė ERP'),
    ('bss', 'BSS'),
    ('finvalda', 'Finvalda'),
    ('apskaita5', 'Apskaita5'),
    ('centas', 'Centas'),
    ('agnum', 'Agnum'),
    ('pragma3', 'Pragma 3.2'),
    ('pragma4', 'Pragma 4'),
    ('butent', 'Būtent'),
    ('dineta', 'Dineta'),
    ('optimum', 'Optimum'),
    ('debetas', 'Debetas'),
    ('site_pro', 'Site.Pro (B1)'),
    ("site_pro_api", "Site.pro (per API)"),
    ('apsa', 'APSA'),
    ('isaf', 'iSAF'),
    ('paulita', 'Paulita'),
    ('lengvaskaita', 'Lengvaskaita'),
    ('rivile_gama_api', 'Rivilė GAMA (per API)'),
    ('dokskenas_erp', 'DokSkenas ERP'),
    # добавь нужные программы
]





def _purchase_default_list():
    return []  # список профилей (каждый профиль — dict)

def _sales_default_list():
    return []




class CustomUser(AbstractUser):
    # --- NEW: view mode choices ---
    VIEW_MODE_SINGLE = "single"
    VIEW_MODE_MULTI  = "multi"
    VIEW_MODE_CHOICES = [
        (VIEW_MODE_SINGLE, "Single-company"),
        (VIEW_MODE_MULTI,  "Multi-company"),
    ]

    username = None
    email = models.EmailField(unique=True)

    pswd_reset_code = models.CharField(
        max_length=7, 
        blank=True, 
        null=True,
        verbose_name="Slaptažodžio atkūrimo kodas"
    )
    pswd_code_sent = models.DateTimeField(
        blank=True, 
        null=True,
        verbose_name="Kodo išsiuntimo laikas"
    )
    pswd_reset_attempts = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="Neteisingų bandymų skaičius"
    )

    credits = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    credits_reserved = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    stripe_customer_id = models.CharField(max_length=255, blank=True, null=True)
    subscription_status = models.CharField(max_length=50, blank=True, null=True)
    subscription_plan = models.CharField(max_length=255, blank=True, null=True)
    subscription_start_date = models.DateTimeField(blank=True, null=True)
    subscription_end_date = models.DateTimeField(blank=True, null=True)
    default_accounting_program = models.CharField(
        max_length=32, choices=ACCOUNTING_PROGRAM_CHOICES, blank=True, null=True
    )
    company_name = models.CharField("Įmonės pavadinimas", max_length=255, blank=True, null=True)
    company_code = models.CharField("Įmonės kodas", max_length=50, blank=True, null=True)
    vat_code = models.CharField("PVM kodas", max_length=50, blank=True, null=True)
    company_iban = models.CharField("Įmonės IBAN", max_length=255, blank=True, null=True)
    company_address = models.CharField("Įmonės adresas", max_length=255, blank=True, null=True)
    company_country_iso = models.CharField("Įmonės šalis", max_length=10, blank=True, null=True)

    purchase_defaults = models.JSONField(default=_purchase_default_list, blank=True)
    sales_defaults = models.JSONField(default=_sales_default_list, blank=True)
    lineitem_rules = models.JSONField(default=list, blank=True)
    company_replace_rules = models.JSONField(default=list, blank=True)


    extra_settings = models.JSONField(blank=True, null=True)

    dineta_settings = models.JSONField(default=dict, blank=True)
    optimum_settings = models.JSONField(default=dict, blank=True)

    rivile_erp_extra_fields = models.JSONField(default=dict, blank=True)
    rivile_gama_extra_fields = models.JSONField(default=dict, blank=True)
    butent_extra_fields      = models.JSONField(default=dict, blank=True)
    finvalda_extra_fields    = models.JSONField(default=dict, blank=True)
    centas_extra_fields      = models.JSONField(default=dict, blank=True)
    agnum_extra_fields       = models.JSONField(default=dict, blank=True)
    debetas_extra_fields       = models.JSONField(default=dict, blank=True)
    site_pro_extra_fields       = models.JSONField(default=dict, blank=True)
    pragma3_extra_fields       = models.JSONField(default=dict, blank=True)
    pragma4_extra_fields       = models.JSONField(default=dict, blank=True)
    optimum_extra_fields       = models.JSONField(default=dict, blank=True)
    dineta_extra_fields       = models.JSONField(default=dict, blank=True)
    site_pro_api_extra_fields   = models.JSONField(default=dict, blank=True)

    min_ilgalaikis_turtas_amount = models.IntegerField(default=500)

    email_inbox_token = models.CharField(
        max_length=15,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
    )

    registration_ip = models.GenericIPAddressField(
        "Registracijos IP", null=True, blank=True
    )

    registration_source = models.CharField(
        "Registracijos šaltinis",
        max_length=32,
        choices=[
            ("skaitmenizavimas", "Skaitmenizavimas"),
            ("israsymas", "Sąskaitų išrašymas"),
        ],
        blank=True,
        null=True,
    )

    has_waybill_access = models.BooleanField(
        "Važtaraščių prieiga",
        default=False,
        help_text="Ar vartotojas mato važtaraščių modulį meniu",
    )

    trial_expired_email_sent_at = models.DateTimeField(
        "Trial pabaigos laiško data",
        blank=True,
        null=True,
    )

    onboarding_email_sent_at = models.DateTimeField(
        "Onboarding laiško išsiuntimo data",
        blank=True,
        null=True,
    )

    active_company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Aktyvi įmonė",
    )
    onboarding_completed = models.BooleanField(default=False)

    # mobile_key = models.CharField(max_length=64, unique=True, null=True, blank=True)

    # def generate_mobile_key(self, save: bool = True) -> str:
    #     """
    #     Генерирует новый мобильный ключ для пользователя.
    #     """
    #     # token_urlsafe(32) даёт ~43 символа
    #     self.mobile_key = secrets.token_urlsafe(32)
    #     if save:
    #         self.save(update_fields=["mobile_key"])
    #     return self.mobile_key

    # --- NEW: UI režimas dokumentų sąrašui ---
    view_mode = models.CharField(
        max_length=16,
        choices=VIEW_MODE_CHOICES,
        default=VIEW_MODE_MULTI,
        help_text="UI mode for documents: single or multi company."
    )

    # --- ISRASYMAS ---
    payment_providers = models.JSONField(
        "Mokėjimo nuorodų teikėjai",
        default=dict,
        blank=True,
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = CustomUserManager()

    def __str__(self):
        return self.email

    def get_subscription_status(self):
        current_time = now()
        if self.subscription_status == "trial":
            if self.subscription_end_date and self.subscription_end_date < current_time:
                return "trial_expired"
            return "trial"
        elif self.subscription_status == "active":
            if self.subscription_end_date and self.subscription_end_date < current_time:
                return "expired"
            return "active"
        elif self.subscription_status == "canceled":
            if self.subscription_end_date and self.subscription_end_date < current_time:
                return "canceled_expired"
            return "canceled"
        return "unknown"
    
    @staticmethod
    def _generate_inbox_token():
        """15 символов: lowercase буквы + цифры, без путаницы (без o/0/l/1)."""
        alphabet = 'abcdefghjkmnpqrstuvwxyz23456789'
        return ''.join(secrets.choice(alphabet) for _ in range(15))

    def ensure_inbox_token(self, save=True):
        """Генерирует токен если его ещё нет."""
        if not self.email_inbox_token:
            for _ in range(10):  # на случай коллизии
                token = self._generate_inbox_token()
                if not CustomUser.objects.filter(email_inbox_token=token).exists():
                    self.email_inbox_token = token
                    if save:
                        self.save(update_fields=["email_inbox_token"])
                    return token
            raise RuntimeError("Failed to generate unique inbox token")
        return self.email_inbox_token

    @property
    def inbox_email_address(self):
        if self.email_inbox_token:
            return f"{self.email_inbox_token}@inbox.dokskenas.lt"
        return None



class CompanyProfile(models.Model):
    ENTITY_IMONE = "imone"
    ENTITY_IV = "iv"
    ENTITY_TYPE_CHOICES = [
        (ENTITY_IMONE, "Įmonė (UAB, MB, IĮ, ...)"),
        (ENTITY_IV, "Individuali veikla"),
    ]

    user = models.ForeignKey(
        "CustomUser",
        on_delete=models.CASCADE,
        related_name="company_profiles",
    )
    entity_type = models.CharField(
        "Veiklos tipas",
        max_length=10,
        choices=ENTITY_TYPE_CHOICES,
    )

    # ── Общие ───────────────────────────────────────────
    name = models.CharField("Pavadinimas", max_length=255)
    vat_code = models.CharField("PVM kodas", max_length=50, blank=True, null=True)
    iban = models.CharField("IBAN", max_length=255, blank=True, null=True)
    address = models.CharField("Adresas", max_length=255, blank=True, null=True)
    country_iso = models.CharField("Šalis", max_length=10, default="LT")

    # ── Įmonė-specific ─────────────────────────────────
    company_code = models.CharField(
        "Įmonės kodas", max_length=50, blank=True, null=True
    )

    # ── IV-specific ─────────────────────────────────────
    owner_name = models.CharField(
        "Savininko vardas, pavardė", max_length=255, blank=True, null=True
    )
    iv_certificate_nr = models.CharField(
        "IV pažymėjimo nr.", max_length=50, blank=True, null=True
    )

    # ── Apskaitos programa ──────────────────────────────
    accounting_program = models.CharField(
        "Apskaitos programa",
        max_length=32,
        choices=ACCOUNTING_PROGRAM_CHOICES,
        blank=True,
        null=True,
    )
    uses_inventory = models.BooleanField(
        "Naudoja sandėlio apskaitą",
        default=False,
        help_text=(
            "Jei įjungta, prekės perpardavimui keliamos į 2040 (atsargos). "
            "Jei išjungta, jos keliamos tiesiai į sąnaudas (6002)."
        ),
    )

    # ── Išrašymas ───────────────────────────────────────
    payment_providers = models.JSONField(
        "Mokėjimo nuorodų teikėjai", default=dict, blank=True
    )

    bank_accounts_mapping = models.JSONField(
        "Banko sąskaitų susiejimas",
        default=dict,
        blank=True,
        help_text=(
            'IBAN → buhalterinė sąskaita. Formatas: '
            '{"LT19...": {"account": "2711", "bank": "seb", "label": "SEB pagrindinė"}}'
        ),
    )
    transit_accounts_mapping = models.JSONField(
        "Tarpinių (agregatorių) sąskaitų susiejimas",
        default=dict,
        blank=True,
        help_text=(
            'channel:provider → buhalterinė sąskaita (273 grupė). Formatas: '
            '{"payment_link:montonio": {"account": "2731", "channel": "payment_link", '
            '"provider": "montonio", "label": "Montonio", "currency": "EUR"}}'
        ),
    )
    # Kontaktai / bankas (pardavėjo rekvizitai sąskaitoms)
    phone = models.CharField("Telefonas", max_length=50, blank=True, null=True)
    email = models.EmailField("El. paštas", blank=True, null=True)
    bank_name = models.CharField("Banko pavadinimas", max_length=255, blank=True, null=True)
    swift = models.CharField("SWIFT/BIC", max_length=50, blank=True, null=True)

    # ── Meta ────────────────────────────────────────────
    is_active = models.BooleanField(default=True)
    archived_at = models.DateTimeField("Archyvuota", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Įmonės profilis"
        verbose_name_plural = "Įmonių profiliai"

    def __str__(self):
        return self.name

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.entity_type == self.ENTITY_IMONE:
            if not self.company_code:
                raise ValidationError(
                    {"company_code": "Įmonės kodas privalomas įmonei."}
                )
        elif self.entity_type == self.ENTITY_IV:
            if not self.owner_name and not self.iv_certificate_nr:
                raise ValidationError(
                    "Nurodykite savininko vardą arba IV pažymėjimo nr."
                )

    def sync_to_user_billing(self):
        user = self.user
        if user.company_profiles.count() == 1:
            user.company_name = self.name
            user.company_code = self.company_code or ""
            user.vat_code = self.vat_code or ""
            user.company_iban = self.iban or ""
            user.company_address = self.address or ""
            user.company_country_iso = self.country_iso
            user.save(update_fields=[
                "company_name", "company_code", "vat_code",
                "company_iban", "company_address", "company_country_iso",
            ])

    def apply_as_active(self):
        """Padaro šį profilį aktyviu ir nukopijuoja jo programą į CustomUser."""
        user = self.user
        user.active_company_profile = self
        if self.accounting_program:
            user.default_accounting_program = self.accounting_program
        user.save(update_fields=[
            "active_company_profile",
            "default_accounting_program",
        ])

    def get_bank_chart_account(self, iban: str, bank_name: str = "", currency: str = "EUR") -> dict:
        """
        Grąžina banko sąskaitos info:
        - jei yra tikras IBAN → ieško pagal IBAN
        - jei IBAN nėra → ieško pagal bank_currency, pvz. revolut_USD
        - jei nėra mapping → sukuria naują 271x sąskaitą
        """
        mapping = self.bank_accounts_mapping or {}

        iban_clean = (iban or "").replace(" ", "").upper()
        bank = (bank_name or "").strip().lower()
        cur = (currency or "EUR").strip().upper()

        key = self._bank_mapping_key(iban_clean, bank, cur)

        # 1. Exact key match: IBAN arba bank_currency
        if key and key in mapping:
            entry = dict(mapping[key])
            changed = False

            if bank and not entry.get("bank"):
                entry["bank"] = bank
                changed = True

            if cur and not entry.get("currency"):
                entry["currency"] = cur
                changed = True

            if not entry.get("label"):
                entry["label"] = self._bank_label(bank, cur)
                changed = True

            if changed:
                mapping[key] = entry
                self.bank_accounts_mapping = mapping
                self.save(update_fields=["bank_accounts_mapping"])

            return entry

        # 2. Jei IBAN nėra, galima ieškoti pagal bank + currency
        # Pvz. Revolut USD be IBAN turi rasti revolut_USD, bet ne revolut_EUR
        if not self._is_iban(iban_clean) and bank:
            candidates = [
                (k, v) for k, v in mapping.items()
                if (v.get("bank", "") or "").lower() == bank
                and (v.get("currency", "EUR") or "EUR").upper() == cur
            ]

            if len(candidates) == 1:
                found_key, entry = candidates[0]
                logger.info(
                    "[CompanyProfile] Bank mapping found by bank+currency: %s → %s",
                    found_key,
                    entry.get("account"),
                )
                return entry

            if len(candidates) > 1:
                logger.warning(
                    "[CompanyProfile] Ambiguous bank mapping: bank=%s currency=%s candidates=%s",
                    bank,
                    cur,
                    [k for k, _ in candidates],
                )

        # 3. Sukurti naują mapping
        existing_accounts = {
            v.get("account", "") for v in mapping.values()
        }

        next_account = "2711"
        for i in range(1, 20):
            candidate = f"271{i}"
            if candidate not in existing_accounts:
                next_account = candidate
                break

        label = self._bank_label(bank, cur)

        entry = {
            "account": next_account,
            "bank": bank,
            "label": label,
            "currency": cur,
        }

        if key:
            mapping[key] = entry
            self.bank_accounts_mapping = mapping
            self.save(update_fields=["bank_accounts_mapping"])

            logger.info(
                "[CompanyProfile] Auto-created bank mapping: %s → %s (%s, %s)",
                key,
                next_account,
                bank,
                cur,
            )

        return entry

    def set_bank_chart_account(self, iban: str, account: str, bank: str = "",
                            label: str = "", currency: str = "EUR"):
        """Nustato buhalterinę sąskaitą IBAN arba bank_currency raktui."""
        mapping = self.bank_accounts_mapping or {}

        bank = (bank or "").strip().lower()
        currency = (currency or "EUR").strip().upper()
        key = self._bank_mapping_key(iban, bank, currency)

        if not key:
            return

        mapping[key] = {
            "account": account,
            "bank": bank,
            "label": label or self._bank_label(bank, currency),
            "currency": currency,
        }

        self.bank_accounts_mapping = mapping
        self.save(update_fields=["bank_accounts_mapping"])

    @staticmethod
    def _is_iban(value: str) -> bool:
        value = (value or "").replace(" ", "").upper()
        return bool(re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$", value))
    
    @staticmethod
    def _bank_label(bank_name: str = "", currency: str = "EUR") -> str:
        bank = (bank_name or "").strip().lower()
        cur = (currency or "EUR").strip().upper()

        bank_labels = {
            "swedbank": "Swedbank",
            "seb": "SEB",
            "luminor": "Luminor",
            "siauliu": "Artea",
            "revolut": "Revolut",
            "paypal": "PayPal",
        }

        label = bank_labels.get(bank, bank_name or "Bankas")

        if bank == "revolut":
            return f"{label} {cur}"

        return label


    @staticmethod
    def _bank_mapping_key(iban: str, bank_name: str = "", currency: str = "EUR") -> str:
        """
        Mapping raktas:
        - jei yra tikras IBAN → IBAN
        - jei IBAN nėra → bank_currency, pvz. revolut_USD
        """
        iban_clean = (iban or "").replace(" ", "").upper()

        if CompanyProfile._is_iban(iban_clean):
            return iban_clean

        bank = (bank_name or "").strip().lower()
        cur = (currency or "EUR").strip().upper()

        if bank:
            return f"{bank}_{cur}"

        return ""

    def get_all_bank_accounts(self) -> list:
        """Grąžina visų banko sąskaitų sąrašą."""
        mapping = self.bank_accounts_mapping or {}
        result = []

        for key, entry in mapping.items():
            is_iban = self._is_iban(key)

            result.append({
                "key": key,
                "iban": key if is_iban else "",
                "account": entry.get("account", "2711"),
                "bank": entry.get("bank", ""),
                "label": entry.get("label", ""),
                "currency": entry.get("currency", "EUR"),
            })

        return result
    
    # ── Tarpinės (agregatorių) sąskaitos — Pinigai kelyje (273) ──

    AGGREGATOR_LABELS = {
        "montonio": "Montonio",
        "paysera": "Paysera",
        "stripe": "Stripe",
        "checkout": "Checkout.com",
        "shopify": "Shopify",
        "paypal": "PayPal",
        "woocommerce": "WooCommerce",
        "opencart": "OpenCart",
        "opay": "Opay",
    }

    @staticmethod
    def _transit_key(channel: str, provider: str) -> str:
        ch = (channel or "").strip().lower()
        pr = (provider or "").strip().lower()
        if not ch or not pr:
            return ""
        return f"{ch}:{pr}"

    def get_transit_account(self, channel: str, provider: str,
                            currency: str = "EUR", label: str = "") -> dict:
        """
        Grąžina tarpinės (Pinigai kelyje, 273) sąskaitos info pagal channel:provider.
        Jei nėra — sukuria naują 273x sąskaitą (auto-detection).
        Analogiška get_bank_chart_account.
        """
        mapping = self.transit_accounts_mapping or {}

        key = self._transit_key(channel, provider)
        if not key:
            return {"account": "2731", "channel": channel, "provider": provider,
                    "label": label or "Pinigai kelyje", "currency": (currency or "EUR").upper()}

        cur = (currency or "EUR").strip().upper()
        pr = (provider or "").strip().lower()

        # 1. Exact match
        if key in mapping:
            entry = dict(mapping[key])
            changed = False
            if not entry.get("label"):
                entry["label"] = label or self.AGGREGATOR_LABELS.get(pr, provider or "Pinigai kelyje")
                changed = True
            if not entry.get("currency"):
                entry["currency"] = cur
                changed = True
            if changed:
                mapping[key] = entry
                self.transit_accounts_mapping = mapping
                self.save(update_fields=["transit_accounts_mapping"])
            return entry

        # 2. Sukurti naują — sekantis laisvas 273x
        existing_accounts = {v.get("account", "") for v in mapping.values()}
        next_account = "2731"
        for i in range(1, 10):
            candidate = f"273{i}"
            if candidate not in existing_accounts:
                next_account = candidate
                break

        entry = {
            "account": next_account,
            "channel": (channel or "").strip().lower(),
            "provider": pr,
            "label": label or self.AGGREGATOR_LABELS.get(pr, provider or "Pinigai kelyje"),
            "currency": cur,
        }

        mapping[key] = entry
        self.transit_accounts_mapping = mapping
        self.save(update_fields=["transit_accounts_mapping"])

        logger.info(
            "[CompanyProfile] Auto-created transit mapping: %s → %s (%s)",
            key, next_account, entry["label"],
        )
        return entry

    def set_transit_account(self, channel: str, provider: str, account: str,
                            label: str = "", currency: str = "EUR"):
        """Rankinis tarpinės sąskaitos priskyrimas (UI dialogas)."""
        mapping = self.transit_accounts_mapping or {}
        key = self._transit_key(channel, provider)
        if not key:
            return

        pr = (provider or "").strip().lower()
        mapping[key] = {
            "account": account,
            "channel": (channel or "").strip().lower(),
            "provider": pr,
            "label": label or self.AGGREGATOR_LABELS.get(pr, provider or "Pinigai kelyje"),
            "currency": (currency or "EUR").strip().upper(),
        }
        self.transit_accounts_mapping = mapping
        self.save(update_fields=["transit_accounts_mapping"])

    def get_all_transit_accounts(self) -> list:
        """Visų tarpinių sąskaitų sąrašas (UI)."""
        mapping = self.transit_accounts_mapping or {}
        result = []
        for key, entry in mapping.items():
            result.append({
                "key": key,
                "channel": entry.get("channel", ""),
                "provider": entry.get("provider", ""),
                "account": entry.get("account", "2731"),
                "label": entry.get("label", ""),
                "currency": entry.get("currency", "EUR"),
            })
        return result

    # ── Sumų skirtumų (mokėjimo vs dokumento) sąskaitos ──

    DIFF_ACCOUNTS_DEFAULT = {
        "fee":          "6810",   # banko / tarpininko mokestis
        "writeoff_exp": "6401",   # gavome mažiau -> kitos sąnaudos
        "writeoff_inc": "5401",   # sumokėjome mažiau -> kitos pajamos
        "advance_out":  "2080",   # permoka tiekėjui
        "advance_in":   "4420",   # permoka iš pirkėjo
        "fx_gain":      "5803",
        "fx_loss":      "6803",
    }

    DIFF_ACCOUNT_LABELS = {
        "fee":          "Kitos finansinės ir investicinės veiklos sąnaudos",
        "writeoff_exp": "Kitos sąnaudos",
        "writeoff_inc": "Kitos pajamos",
        "advance_out":  "Sumokėti avansai tiekėjams",
        "advance_in":   "Iš pirkėjų gauti avansai",
        "fx_gain":      "Teigiama valiutų kursų pokyčio įtaka",
        "fx_loss":      "Neigiama valiutų kursų pokyčio įtaka",
    }

    def get_diff_account(self, kind: str) -> dict:
        """
        Grąžina sąskaitą sumų skirtumui.
        kind: fee | writeoff_exp | writeoff_inc | advance_out | advance_in | fx_gain | fx_loss
        """
        k = (kind or "").strip().lower()
        return {
            "account": self.DIFF_ACCOUNTS_DEFAULT.get(k, "6401"),
            "label": self.DIFF_ACCOUNT_LABELS.get(k, "Kitos sąnaudos"),
        }

    @staticmethod
    def detect_aggregator_provider(counterparty_name: str) -> str:
        """
        Pagal banko išrašo kontrahento pavadinimą atpažįsta agregatorių.
        Grąžina provider raktą (montonio/paysera/stripe/...) arba "".
        """
        name = (counterparty_name or "").lower()
        for provider in CompanyProfile.AGGREGATOR_LABELS:
            if provider in name:
                return provider
        return ""

    
### Integracii s buhalterskimi programami:

class ProductAutocomplete(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="product_autocomplete"
    )

    prekes_kodas = models.CharField("Prekės kodas", max_length=128, blank=True, null=True)
    prekes_barkodas = models.CharField("Prekės barkodas", max_length=128, blank=True, null=True)
    prekes_pavadinimas = models.CharField("Prekės pavadinimas", max_length=255, blank=True, null=True)
    prekes_tipas = models.CharField("Prekės tipas", max_length=128, blank=True, null=True)
    preke_paslauga = models.CharField("Preke_paslauga", max_length=12, blank=True, null=True)

    unit = models.CharField("Mato vienetas", max_length=50, blank=True, null=True)

    sandelio_kodas = models.CharField("Sandėlio kodas", max_length=128, blank=True, null=True)
    sandelio_pavadinimas = models.CharField("Sandėlio pavadinimas", max_length=255, blank=True, null=True)
    objekto_kodas = models.CharField("Objekto kodas", max_length=128, blank=True, null=True)
    objekto_pavadinimas = models.CharField("Objekto pavadinimas", max_length=255, blank=True, null=True)
    padalinio_kodas = models.CharField("Padalinio kodas", max_length=128, blank=True, null=True)
    padalinio_pavadinimas = models.CharField("Padalinio pavadinimas", max_length=255, blank=True, null=True)
    mokescio_kodas = models.CharField("Mokesčio kodas", max_length=128, blank=True, null=True)
    mokescio_pavadinimas = models.CharField("Mokesčio pavadinimas", max_length=255, blank=True, null=True)
    atsakingo_asmens_kodas = models.CharField("Atsakingo asmens kodas", max_length=128, blank=True, null=True)
    atsakingo_asmens_pavadinimas = models.CharField("Atsakingo asmens pavadinimas", max_length=255, blank=True, null=True)
    operacijos_kodas = models.CharField("Operacijos kodas", max_length=128, blank=True, null=True)
    operacijos_pavadinimas = models.CharField("Operacijos pavadinimas", max_length=255, blank=True, null=True)
    islaidu_straipsnio_kodas = models.CharField("Išlaidų straipsnio kodas", max_length=128, blank=True, null=True)
    islaidu_straipsnio_pavadinimas = models.CharField("Išlaidų straipsnio pavadinimas", max_length=255, blank=True, null=True)
    pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, null=True)
    pvm_pavadinimas = models.CharField("PVM pavadinimas", max_length=255, blank=True, null=True)
    tipo_kodas = models.CharField("Tipo kodas", max_length=128, blank=True, null=True)
    tipo_pavadinimas = models.CharField("Tipo pavadinimas", max_length=255, blank=True, null=True)
    zurnalo_kodas = models.CharField("Žurnalo kodas", max_length=128, blank=True, null=True)
    zurnalo_pavadinimas = models.CharField("Žurnalo pavadinimas", max_length=255, blank=True, null=True)
    projekto_kodas = models.CharField("Projekto kodas", max_length=128, blank=True, null=True)
    projekto_pavadinimas = models.CharField("Projekto pavadinimas", max_length=255, blank=True, null=True)
    projekto_vadovo_kodas = models.CharField("Projekto vadovo kodas", max_length=128, blank=True, null=True)
    projekto_vadovo_pavadinimas = models.CharField("Projekto vadovo pavadinimas", max_length=255, blank=True, null=True)
    skyrio_kodas = models.CharField("Skyriaus kodas", max_length=128, blank=True, null=True)
    skyrio_pavadinimas = models.CharField("Skyriaus pavadinimas", max_length=255, blank=True, null=True)
    partijos_nr_kodas = models.CharField("Partijos nr. kodas", max_length=128, blank=True, null=True)
    partijos_nr_pavadinimas = models.CharField("Partijos nr. pavadinimas", max_length=255, blank=True, null=True)
    korespondencijos_kodas = models.CharField("Korespondencijos kodas", max_length=128, blank=True, null=True)
    korespondencijos_pavadinimas = models.CharField("Korespondencijos pavadinimas", max_length=255, blank=True, null=True)
    serijos_kodas = models.CharField("Serijos kodas", max_length=128, blank=True, null=True)
    serijos_pavadinimas = models.CharField("Serijos pavadinimas", max_length=255, blank=True, null=True)
    centro_kodas = models.CharField("Centro kodas", max_length=128, blank=True, null=True)
    centro_pavadinimas = models.CharField("Centro pavadinimas", max_length=255, blank=True, null=True)


    class Meta:
        verbose_name = "Prekės autocomplete įrašas"
        verbose_name_plural = "Prekės autocomplete įrašai"
        indexes = [
            models.Index(fields=["user", "prekes_kodas"]),
        ]

    def __str__(self):
        return f"{self.prekes_pavadinimas or self.prekes_kodas}"



# class ClientAutocomplete(models.Model):
#     user = models.ForeignKey(
#         settings.AUTH_USER_MODEL,
#         on_delete=models.CASCADE,
#         related_name="clients"
#     )
#     kodas_programoje = models.CharField("Kliento kodas programoje", max_length=128, blank=True, null=True)
#     imones_kodas = models.CharField("Imonės kodas", max_length=128, blank=True, db_index=True, null=True)
#     pavadinimas = models.CharField("Pavadinimas", max_length=255, blank=True, null=True)
#     pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, null=True)
#     ibans = models.CharField("IBANs (per kablelį, jei keli)", max_length=512, blank=True, null=True)
#     address = models.CharField(max_length=255, blank=True, null=True)
#     country_iso = models.CharField(max_length=10, blank=True, null=True)
#     is_person = models.BooleanField("Fizinis asmuo", default=False)

#     class Meta:
#         verbose_name = "Klientas autocomplete įrašas"
#         verbose_name_plural = "Klientai autocomplete įrašai"
#         indexes = [
#             models.Index(fields=["user", "imones_kodas"]),
#         ]
#         constraints = [
#             models.UniqueConstraint(
#                 fields=["user", "imones_kodas"],
#                 condition=~models.Q(imones_kodas__isnull=True) & ~models.Q(imones_kodas=""),
#                 name="unique_client_code_per_user",
#             ),
#         ]

#     def __str__(self):
#         return f"{self.pavadinimas or self.imones_kodas}"


class ClientAutocomplete(models.Model):
    SOURCE_CHOICES = [
        ("imported", "Importuotas"),
        ("document", "Iš dokumentų"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="clients"
    )
    kodas_programoje = models.CharField("Kliento kodas programoje", max_length=128, blank=True, null=True)
    imones_kodas = models.CharField("Imonės kodas", max_length=128, blank=True, db_index=True, null=True)
    pavadinimas = models.CharField("Pavadinimas", max_length=255, blank=True, null=True)
    pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, null=True)
    ibans = models.CharField("IBANs (per kablelį, jei keli)", max_length=512, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    country_iso = models.CharField(max_length=10, blank=True, null=True)
    is_person = models.BooleanField("Fizinis asmuo", default=False)

    # Новые поля
    source = models.CharField(
        max_length=20,
        choices=SOURCE_CHOICES,
        default="imported",
    )
    doc_count = models.PositiveIntegerField(default=0)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    name_normalized = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "Klientas autocomplete įrašas"
        verbose_name_plural = "Klientai autocomplete įrašai"
        indexes = [
            models.Index(fields=["user", "imones_kodas"]),
            models.Index(fields=["user", "pvm_kodas"]),
            models.Index(fields=["user", "name_normalized"]),
            models.Index(fields=["user", "source", "-doc_count"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "imones_kodas", "source"],
                condition=~models.Q(imones_kodas__isnull=True) & ~models.Q(imones_kodas=""),
                name="unique_client_code_source_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.pavadinimas or self.imones_kodas}"
    



class PVMKlasifikatoriai(models.Model):
    kodas = models.CharField(max_length=16, unique=True)
    aprasymas = models.TextField()
    tarifas = models.CharField(max_length=8, blank=True, null=True)

    def __str__(self):
        return f"{self.kodas} ({self.tarifas})"
    


class CurrencyRate(models.Model):
    currency = models.CharField(max_length=8, db_index=True)
    date = models.DateField(db_index=True)
    rate = models.DecimalField(max_digits=15, decimal_places=8)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', 'currency']
        constraints = [
            models.UniqueConstraint(
                fields=['currency', 'date'],
                name='uniq_currency_date',
            )
        ]
    



class Company(models.Model):
    im_kodas     = models.CharField(max_length=16, unique=True, blank=True, null=True)     # Идентификационный код фирмы
    sodra_kodas  = models.CharField(max_length=10, blank=True, null=True, db_index=True)  # Sodros draudėjo kodas
    pavadinimas  = models.CharField(max_length=255, db_index=True, blank=True, null=True)  # Название фирмы
    normalized_pavadinimas = models.CharField(max_length=255, db_index=True, blank=True, null=True)
    ireg_data    = models.DateField(null=True, blank=True)          # Дата регистрации
    isreg_data   = models.DateField(null=True, blank=True)          # Дата закрытия (если есть)
    tipas        = models.CharField(max_length=64, blank=True, null=True)      # Тип организации
    pvm_kodas    = models.CharField(max_length=32, blank=True, null=True)      # PVM/VAT код
    pvm_ireg     = models.DateField(null=True, blank=True)          # Дата регистрации PVM
    pvm_isreg    = models.DateField(null=True, blank=True)          # Дата снятия с PVM
    adresas      = models.CharField(max_length=512, blank=True, null=True, verbose_name="Adresas")
    aob_kodas    = models.IntegerField(blank=True, null=True, db_index=True)
    last_synced_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        indexes = [
            models.Index(fields=["pavadinimas"]),
            models.Index(fields=["pvm_kodas"]),
            models.Index(fields=["normalized_pavadinimas"]),
        ]
        verbose_name = "Company"
        verbose_name_plural = "Company"

    def __str__(self):
        return f"{self.pavadinimas} ({self.im_kodas})"


class AdClick(models.Model):
    ad_name = models.CharField(max_length=100)  # например "DokskenAd"
    user = models.ForeignKey('CustomUser', on_delete=models.SET_NULL, null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    page_url = models.CharField(max_length=500, blank=True)   # где кликнули
    referrer = models.CharField(max_length=500, blank=True)   # откуда пришёл на страницу
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.ad_name} - {self.created_at}"
    

#Dlia soxranenii danyx o paymentax
class Payments(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='payments')

    # Stripe
    stripe_event_id = models.CharField(max_length=255, db_index=True, unique=True)
    session_id = models.CharField(max_length=255, db_index=True)
    payment_intent_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)
    customer_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)

    # Money
    amount_subtotal = models.BigIntegerField(default=0)   # cents
    amount_tax = models.BigIntegerField(default=0)
    amount_total = models.BigIntegerField(default=0)
    stripe_fee = models.BigIntegerField(default=0)
    net_amount = models.BigIntegerField(default=0)  # amount_total - stripe_fee
    currency = models.CharField(max_length=10, default='eur')

    # Credits
    credits_purchased = models.IntegerField(default=0)

    dok_number = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        db_index=True,
        unique=True,
    )

    # Buyer snapshot
    buyer_email = models.EmailField(blank=True, null=True)
    buyer_address_json = models.JSONField(default=dict, blank=True)

    # Status/time
    payment_status = models.CharField(max_length=32, default='paid')
    paid_at = models.DateTimeField(default=timezone.now)

    # Links
    receipt_url = models.URLField(blank=True, null=True)

    # Raw
    created_at = models.DateTimeField(auto_now_add=True)

    # Subscription
    payment_type = models.CharField(max_length=20, default="credits", db_index=True)  # "credits" | "inv_subscription"
    plan = models.CharField(max_length=50, blank=True, default="")
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    stripe_invoice_id = models.CharField(max_length=255, blank=True, default="")
    invoice_pdf_url = models.URLField(blank=True, default="")

    meta = models.JSONField(default=dict, blank=True)   # DU: company_id, company_name, employees; Išrašymas: interval




#Wagtail modeli
from django.db import models
from wagtail.models import Page
from wagtail.fields import StreamField, RichTextField
from wagtail.admin.panels import FieldPanel
from wagtail import blocks
# (опционально) from wagtail.api import APIField  # если используешь API


class GuideIndexPage(Page):
    subpage_types = ["docscanner_app.GuideCategoryPage"]



class GuideCategoryPage(Page):
    description = RichTextField(blank=True)
    cat_image = models.ForeignKey(
        "wagtailimages.Image",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    order = models.PositiveIntegerField(default=0)
    search_text = models.TextField(blank=True, default="")

    def save(self, *args, **kwargs):
        title = self.title or ""
        desc = strip_tags(self.description or "")
        self.search_text = f"{title}\n{desc}".strip()
        super().save(*args, **kwargs)

    content_panels = Page.content_panels + [
        FieldPanel("description"),
        FieldPanel("cat_image"),
        FieldPanel("order"),
    ]

    parent_page_types = ["docscanner_app.GuideIndexPage"]
    subpage_types = ["docscanner_app.GuidePage"]

    api_fields = [
        APIField("title"),
        APIField("slug"),
        APIField("seo_title"),
        APIField("search_description"),
        APIField("description"),
        APIField(
            "cat_image_rendition",
            serializer=ImageRenditionField("fill-800x450|jpegquality-70", source="cat_image"),
        ),
        APIField("order"),
    ]





class GuidePage(Page):
    # 🔹 Основное содержимое статьи
    body = StreamField(
        [
            # Текстовые блоки
            ("heading", blocks.CharBlock(form_classname="full title")),
            ("paragraph", blocks.RichTextBlock(features=[
                "h2", "h3", "h4", "h5",
                "bold", "italic", "link", "ol", "ul", "image", "blockquote"
            ])),

            # Медиа
            ("image", ImageChooserBlock()),
            ("youtube", EmbedBlock(help_text="Вставь YouTube ссылку")),

            # Код
            ("code", blocks.TextBlock(help_text="Вставь кодовый блок")),

            # Цитата
            ("quote", blocks.BlockQuoteBlock()),

            # Таблица
            ("table", blocks.StructBlock([
                ("caption", blocks.CharBlock(required=False)),
                ("data", blocks.StreamBlock([
                    ("row", blocks.ListBlock(blocks.CharBlock())),
                ])),
            ])),

            # Разделитель
            ("divider", blocks.StaticBlock(label="Space line")),

        ],
        use_json_field=True,
        blank=True,
    )

    # 🔹 Изображение и автор
    main_image = models.ForeignKey(
        "wagtailimages.Image",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    author_name = models.CharField(max_length=100, blank=True)
    last_updated = models.DateTimeField(auto_now=True)

    search_text = models.TextField(blank=True, default="")

    def save(self, *args, **kwargs):
        title = self.title or ""
        body_txt = _body_to_text(self.body)
        self.search_text = f"{title}\n{body_txt}".strip()
        super().save(*args, **kwargs)

    # 🔹 Панели Wagtail Admin
    content_panels = Page.content_panels + [
        FieldPanel("body"),
        FieldPanel("main_image"),
        FieldPanel("author_name"),
    ]

    # 🔹 Структура Wagtail
    parent_page_types = ["docscanner_app.GuideCategoryPage"]
    subpage_types = []

    # 🔹 Поля, доступные в API
    api_fields = [
        APIField("id"),
        APIField("title"),
        APIField("slug"),
        APIField("content_type"),
        APIField("live"),
        APIField("seo_title"),
        APIField("search_description"),
        APIField("first_published_at"),
        APIField("last_published_at"),
        APIField("body"),
        APIField("main_image"),
        APIField("author_name"),
    ]


# -------
# Wagtail modeli dlai tinklarastis
# -------

class TinklarastisIndexPage(Page):
    search_auto_update = False
    intro = RichTextField(blank=True)

    content_panels = Page.content_panels + [
        FieldPanel("intro"),
    ]

    subpage_types = ["docscanner_app.BlogCategoryPage"]
    max_count = 1

    api_fields = [
        APIField("title"),
        APIField("slug"),
        APIField("seo_title"),
        APIField("search_description"),
        APIField("intro"),
    ]


class BlogCategoryPage(Page):
    search_auto_update = False
    description = RichTextField(blank=True)
    cat_image = models.ForeignKey(
        "wagtailimages.Image",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    order = models.PositiveIntegerField(default=0)
    search_text = models.TextField(blank=True, default="")

    def save(self, *args, **kwargs):
        title = self.title or ""
        desc = strip_tags(self.description or "")
        self.search_text = f"{title}\n{desc}".strip()
        super().save(*args, **kwargs)

    content_panels = Page.content_panels + [
        FieldPanel("description"),
        FieldPanel("cat_image"),
        FieldPanel("order"),
    ]

    parent_page_types = ["docscanner_app.TinklarastisIndexPage"]
    subpage_types = ["docscanner_app.BlogPostPage"]

    api_fields = [
        APIField("title"),
        APIField("slug"),
        APIField("seo_title"),
        APIField("search_description"),
        APIField("description"),
        APIField(
            "cat_image_rendition",
            serializer=ImageRenditionField("fill-800x450|jpegquality-70", source="cat_image"),
        ),
        APIField("order"),
    ]


class BlogPostPage(Page):
    search_auto_update = False
    body = StreamField(
        [
            ("heading", blocks.CharBlock(form_classname="full title")),
            ("paragraph", blocks.RichTextBlock(features=[
                "h2", "h3", "h4", "h5",
                "bold", "italic", "link", "ol", "ul", "image", "blockquote"
            ])),
            ("image", ImageChooserBlock()),
            ("youtube", EmbedBlock(help_text="Вставь YouTube ссылку")),
            ("download_button", DownloadButtonBlock()),
            ("code", blocks.TextBlock(help_text="Вставь кодовый блок")),
            ("quote", blocks.BlockQuoteBlock()),
            ("table", blocks.StructBlock([
                ("caption", blocks.CharBlock(required=False)),
                ("data", blocks.StreamBlock([
                    ("row", blocks.ListBlock(blocks.CharBlock())),
                ])),
            ])),
            ("divider", blocks.StaticBlock(label="Space line")),
        ],
        use_json_field=True,
        blank=True,
    )

    main_image = models.ForeignKey(
        "wagtailimages.Image",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    author_name = models.CharField(max_length=100, blank=True)
    last_updated = models.DateTimeField(auto_now=True)
    search_text = models.TextField(blank=True, default="")

    def save(self, *args, **kwargs):
        title = self.title or ""
        body_txt = _body_to_text(self.body)
        self.search_text = f"{title}\n{body_txt}".strip()
        super().save(*args, **kwargs)

    content_panels = Page.content_panels + [
        FieldPanel("body"),
        FieldPanel("main_image"),
        FieldPanel("author_name"),
    ]

    parent_page_types = ["docscanner_app.BlogCategoryPage"]
    subpage_types = []

    api_fields = [
        APIField("id"),
        APIField("title"),
        APIField("slug"),
        APIField("content_type"),
        APIField("live"),
        APIField("seo_title"),
        APIField("search_description"),
        APIField("first_published_at"),
        APIField("last_published_at"),
        APIField("body"),
        APIField("main_image"),
        APIField("author_name"),
    ]





def mobile_document_upload_to(instance, filename: str) -> str:
    """
    Храним mobile-файлы в такой же структуре, как web:
    uploads/<email_hash>/<uuid>_mob.<ext>

    - email_hash = первые 16 символов sha256(email)
    - uuid гарантирует уникальность, никаких конфликтов в inbox
    - суффикс _mob чисто для отладки (видно, что это mobile-источник)
    """
    # email юзера (на всякий случай lower + fallback на пустую строку)
    email = (getattr(instance.user, "email", "") or "").lower()
    email_hash = hashlib.sha256(email.encode("utf-8")).hexdigest()[:16]

    # расширение из исходного файла (если вдруг нет — считаем, что pdf)
    base, ext = os.path.splitext(filename)
    ext = ext or ".pdf"

    # уникальное имя, отличимое от web-аплоада по суффиксу _mob
    unique_name = f"{uuid.uuid4().hex}_mob{ext}"

    # кладём в ту же базовую папку, что и ScannedDocument: "uploads/<email_hash>/..."
    return os.path.join("uploads", email_hash, unique_name)



class MobileAccessKey(models.Model):
    """
    Отдельный мобильный ключ для конкретного отправителя (email/label).
    Ключ в БД хранится только как SHA256-хэш + последние 4 символа.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mobile_access_keys",
    )

    key_hash = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        help_text="SHA256 hešas nuo pilno mobilio rakto",
    )

    key_last4 = models.CharField(
        max_length=4,
        db_index=True,
        help_text="Paskutiniai 4 rakto simboliai (rodymui nustatymuose)",
    )

    sender_email = models.EmailField()
    label = models.CharField(max_length=100, blank=True)

    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        status = "active" if self.is_active else "revoked"
        return f"{self.sender_email} ({self.label or 'no label'}) [{status}]"

    @staticmethod
    def generate_raw_key() -> str:
        return secrets.token_urlsafe(32)

    @staticmethod
    def make_hash(raw_key: str) -> str:
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    @classmethod
    def create_for_user(cls, user, sender_email: str, label: str | None = None):
        raw_key = cls.generate_raw_key()
        key_hash = cls.make_hash(raw_key)
        obj = cls.objects.create(
            user=user,
            key_hash=key_hash,
            key_last4=raw_key[-4:],
            sender_email=sender_email,
            label=label or "",
        )
        return obj, raw_key

    def revoke(self):
        if self.is_active:
            self.is_active = False
            self.revoked_at = timezone.now()
            self.save(update_fields=["is_active", "revoked_at"])


#DLIA GOOGLE DRIVE I DROPBOX
# ──────────────────────────────────────────────
# Cloud Integration
# ──────────────────────────────────────────────

class CloudConnection(models.Model):
    """OAuth подключение к Google Drive / Dropbox."""
    PROVIDER_CHOICES = [
        ("google_drive", "Google Drive"),
        ("dropbox", "Dropbox"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cloud_connections",
    )
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, db_index=True)

    access_token = models.TextField()
    refresh_token = models.TextField(blank=True, null=True)
    token_expires_at = models.DateTimeField(blank=True, null=True)

    dropbox_cursor = models.TextField(blank=True, null=True)
    gdrive_channel_id = models.CharField(max_length=255, blank=True, null=True)
    gdrive_channel_expiration = models.DateTimeField(blank=True, null=True)

    account_email = models.EmailField(blank=True, null=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_synced_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        unique_together = [("user", "provider")]

    def __str__(self):
        return f"{self.user.email} — {self.get_provider_display()}"

    @property
    def is_token_expired(self):
        if not self.token_expires_at:
            return False
        from django.utils import timezone
        now = timezone.now()
        expires = self.token_expires_at
        # Если одно naive, другое aware — приводим к aware
        if expires.tzinfo is None:
            from datetime import timezone as dt_tz
            expires = expires.replace(tzinfo=dt_tz.utc)
        return now >= expires


class CloudClient(models.Model):
    """Kliento (firmos) įrašas. UAB Senukai → UAB_Senukai_DokSkenas"""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cloud_clients",
    )
    name = models.CharField("Kliento pavadinimas", max_length=255)
    folder_name = models.CharField("Aplanko pavadinimas", max_length=255)
    company_code = models.CharField("Įmonės kodas", max_length=50, blank=True, null=True)

    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        unique_together = [("user", "folder_name")]

    def __str__(self):
        return f"{self.name} ({self.folder_name})"

    def save(self, *args, **kwargs):
        if not self.folder_name:
            self.folder_name = self.generate_folder_name(self.name)
        super().save(*args, **kwargs)

    @staticmethod
    def generate_folder_name(client_name):
        safe = "".join(
            c if c.isalnum() or c in (" ", "-", "_") else ""
            for c in client_name
        )
        safe = safe.strip().replace(" ", "_")
        while "__" in safe:
            safe = safe.replace("__", "_")
        return f"{safe}_DokSkenas"


class CloudClientFolder(models.Model):
    """Папка клиента в конкретном облачном провайдере."""
    cloud_client = models.ForeignKey(
        CloudClient, on_delete=models.CASCADE, related_name="cloud_folders",
    )
    connection = models.ForeignKey(
        CloudConnection, on_delete=models.CASCADE, related_name="client_folders",
    )
    remote_folder_id = models.CharField(max_length=512)

    is_shared = models.BooleanField(default=False)
    shared_with_emails = models.JSONField(default=list, blank=True)

    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_polled_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        unique_together = [("cloud_client", "connection")]

    def __str__(self):
        return f"{self.cloud_client.name} @ {self.connection.get_provider_display()}"






#XRANIM FAILY IZ EMAIL, MOB, GOOGLE DRIVE, DROPBOX (pokazyvajem v is-klientu)
class MobileInboxDocument(models.Model):
    """
    Чистая таблица ИМЕННО для файлов из mobile app.

    Тут просто лежат PDF, пока пользователь в вебе не решит:
    'перенести эти документы в suvestinė'.
    Никаких статусов не нужно — 'необработанные' = все записи,
    у которых processed_document IS NULL.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mobile_inbox_documents",
    )

    access_key = models.ForeignKey(
        MobileAccessKey,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="documents",
        help_text="Конкретный моб. ключ, через который пришёл файл",
    )

    uploaded_file = models.FileField(upload_to=mobile_document_upload_to)
    original_filename = models.CharField(max_length=255)
    size_bytes = models.PositiveBigIntegerField(default=0)
    page_count = models.PositiveIntegerField(null=True, blank=True)

    sender_email = models.EmailField(
        null=True,
        blank=True,
        db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    processed_document = models.ForeignKey(
        "ScannedDocument",    
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_mobile_documents",
    )

    processed_at = models.DateTimeField(null=True, blank=True)

    # 🔹 новые реальные поля
    is_processed = models.BooleanField(
        default=False,
        db_index=True,
    )

    preview_url = models.URLField(
        max_length=500,
        null=True,
        blank=True,
        help_text="Pilnas URL, kurį WEB gali naudoti peržiūrai (PDF/preview)",
    )

    source = models.CharField(
        max_length=20,
        choices=[("mob", "Mob. programėlė"), ("email", "El. paštas")],
        default="mob",
        db_index=True,
    )
    sender_subject = models.CharField(
        max_length=500,
        blank=True,
        default="",
    )    
    cloud_client = models.ForeignKey(
        "CloudClient",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="inbox_documents",
    )

    remote_file_id = models.CharField(
        max_length=512, blank=True, null=True,
        help_text="Failo ID debesyje (reikalingas pervadinimui)",
    )

    rename_status = models.CharField(
        max_length=10,
        choices=[("na","N/A"),("pending","Laukia"),("done","Atlikta"),("failed","Klaida")],
        default="na",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"MobileInboxDocument(id={self.id}, user={self.user_id}, filename={self.original_filename})"







class APIExportLog(models.Model):
    class ExportStatus(models.TextChoices):
        SUCCESS = 'success', 'Success'
        PARTIAL_SUCCESS = 'partial_success', 'Partial Success'
        ERROR = 'error', 'Error'

    class ExportProgram(models.TextChoices):
        OPTIMUM = 'optimum', 'Optimum'
        DINETA = 'dineta', 'Dineta'
        RIVILE_GAMA_API = 'rivile_gama_api', 'Rivile GAMA API'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='api_export_logs'
    )
    document_id = models.IntegerField(
        "Dokumento ID",
        db_index=True,
        help_text="ScannedDocument arba Invoice ID",
    )
    program = models.CharField(max_length=50, choices=ExportProgram.choices)
    status = models.CharField(max_length=20, choices=ExportStatus.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    message = models.CharField(max_length=255, blank=True, default="")

    invoice_type = models.CharField(max_length=30)
    invoice_status = models.CharField(max_length=20)
    invoice_result = models.IntegerField(null=True, blank=True)
    invoice_error = models.TextField(blank=True, default='')

    full_response = models.TextField(blank=True, default='')
    partner_status = models.CharField(max_length=10, blank=True, default='')
    partner_error = models.TextField(blank=True, default='')
    partner_message = models.CharField(max_length=255, blank=True, default="")

    session = models.ForeignKey(
        'ExportSession',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='export_logs'
    )

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'program', '-created_at']),
        ]

    def __str__(self):
        return f"{self.document} → {self.program} [{self.status}]"


class APIExportArticleLog(models.Model):
    export_log = models.ForeignKey(
        APIExportLog,
        on_delete=models.CASCADE,
        related_name='article_logs'
    )
    article_name = models.CharField(max_length=255)
    article_code = models.CharField(max_length=100, blank=True, default="")
    kind = models.CharField(max_length=10, blank=True, default="item")  # "item" | "line"
    status = models.CharField(max_length=10)
    result = models.IntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default='')
    message = models.CharField(max_length=255, blank=True, default="")

    full_response = models.TextField(blank=True, default='')

    def __str__(self):
        return f"{self.article_name} ({self.article_code}) [{self.status}]"
    

class ExportSession(models.Model):
    class Stage(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        PROCESSING = 'processing', 'Processing'
        DONE = 'done', 'Done'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='export_sessions'
    )
    program = models.CharField(
        max_length=50,
        choices=APIExportLog.ExportProgram.choices
    )
    stage = models.CharField(
        max_length=20,
        choices=Stage.choices,
        default=Stage.QUEUED
    )

    # Документы для экспорта
    documents = models.ManyToManyField(
        'ScannedDocument',
        related_name='export_sessions'
    )

    invoice_documents = models.ManyToManyField(
        "Invoice",
        blank=True,
        related_name="inv_export_sessions",
    )

    # Счётчики
    total_documents = models.IntegerField(default=0)
    processed_documents = models.IntegerField(default=0)
    success_count = models.IntegerField(default=0)
    partial_count = models.IntegerField(default=0)
    error_count = models.IntegerField(default=0)

    # Время
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    # Celery task id — для возможной отмены
    task_id = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'stage', '-created_at']),
        ]

    def __str__(self):
        return f"ExportSession #{self.pk} {self.program} [{self.stage}]"

    @property
    def total_time_seconds(self):
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None
    







#NEW - saskaitu israsymas
"""
DokSkenas — Sąskaitų išrašymas (Invoice Issuing)
Django models for creating, sending, and managing outgoing invoices.

Модели:
  1. Counterparty     — справочник контрагентов (buyer/seller)
  2. InvoiceSettings  — настройки пользователя (серия, нумерация, логотип, дефолты)
  3. Invoice          — счёт (išankstinė / PVM SF / SF / kreditinė)
  4. InvoiceLineItem  — строки счёта
"""



# ────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────

def invoice_logo_path(instance, filename):
    return f"invoicing/logos/{instance.user.id}/{filename}"


def invoice_pdf_path(instance, filename):
    return f"invoicing/pdfs/{instance.user.id}/{filename}"


# ────────────────────────────────────────────────────────────
# 1. Counterparty — справочник контрагентов
# ────────────────────────────────────────────────────────────
class Counterparty(models.Model):
    """
    Справочник контрагентов (per CompanyProfile).
    Единая карточка для pirkėjas и tiekėjas.
    В документах (Invoice/Purchase) реквизиты хранятся снимком + FK counterparty.
    Создаётся автоматически через services.counterparties.get_or_create_counterparty.
    """

    ROLE_CHOICES = [
        ("buyer", "Pirkėjas"),
        ("seller", "Pardavėjas"),
        ("both", "Abu"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="counterparties",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="counterparties",
    )

    # Основные реквизиты
    name = models.CharField("Pavadinimas", max_length=255)
    name_normalized = models.CharField(max_length=255, blank=True, default="", db_index=True)
    company_code = models.CharField("Įmonės kodas", max_length=100, blank=True, default="")
    vat_code = models.CharField("PVM kodas", max_length=50, blank=True, default="")
    address = models.CharField("Adresas", max_length=255, blank=True, default="")
    country = models.CharField("Šalis", max_length=50, blank=True, default="")
    country_iso = models.CharField("Šalies ISO", max_length=10, blank=True, default="")
    phone = models.CharField("Telefonas", max_length=50, blank=True, default="")
    email = models.EmailField("El. paštas", blank=True, default="")

    # Банковские реквизиты (основной счёт; все счета — в CounterpartyBankAccount)
    bank_name = models.CharField("Banko pavadinimas", max_length=255, blank=True, default="")
    iban = models.CharField("IBAN", max_length=255, blank=True, default="")
    swift = models.CharField("SWIFT/BIC", max_length=50, blank=True, default="")

    # Мета
    is_person = models.BooleanField("Fizinis asmuo", default=False)
    default_role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="buyer")
    extra_info = models.TextField(blank=True, default='')
    delivery_address = models.TextField(blank=True, default='')

    # ID в бухгалтерской программе (для экспорта; для fiz. asmenų — стабильный сгенерированный код)
    id_programoje = models.CharField("ID programoje", max_length=64, blank=True, default="")

    # Источник создания карточки
    SOURCE_CHOICES = [
        ("manual", "Rankinis"),
        ("israsymas", "Išrašymas"),
        ("transfer", "Perkėlimas į apskaitą"),
        ("opening", "Pradiniai likučiai"),
        ("bank", "Banko išrašas"),
    ]
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default="manual")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Counterparty"
        verbose_name_plural = "Counterparties"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["company_profile", "name_normalized"], name="idx_cp_prof_name_norm"),
            models.Index(fields=["company_profile", "company_code"], name="idx_cp_prof_code"),
            models.Index(fields=["company_profile", "vat_code"], name="idx_cp_prof_vat"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["company_profile", "company_code"],
                condition=~models.Q(company_code=""),
                name="unique_cp_profile_company_code",
            ),
            models.UniqueConstraint(
                fields=["company_profile", "vat_code"],
                condition=~models.Q(vat_code=""),
                name="unique_cp_profile_vat_code",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.company_code or '—'})"

    def save(self, *args, **kwargs):
        from .services.counterparties import normalize_company_name, normalize_code
        self.company_code = normalize_code(self.company_code)
        self.vat_code = normalize_code(self.vat_code)
        if self.name:
            self.name_normalized = normalize_company_name(self.name)
        super().save(*args, **kwargs)


class CounterpartyBankAccount(models.Model):
    """Все известные IBAN контрагента — для matching банковских операций."""

    counterparty = models.ForeignKey(
        Counterparty, on_delete=models.CASCADE, related_name="bank_accounts"
    )
    company_profile = models.ForeignKey(
        "CompanyProfile", on_delete=models.CASCADE, related_name="counterparty_bank_accounts"
    )
    iban = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company_profile", "iban"],
                name="unique_cp_bank_account_profile_iban",
            ),
        ]

# ────────────────────────────────────────────────────────────
# 2. InvoiceSettings — настройки пользователя
# ────────────────────────────────────────────────────────────

class InvoiceSettings(models.Model):
    """
    Настройки выставления счетов: данные продавца, серии, нумерация, дефолты.
    Один объект на пользователя.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="invoice_settings",
    )
    company_profile = models.ForeignKey(
        "docscanner_app.CompanyProfile",
        on_delete=models.CASCADE,
        related_name="invoice_settings",
        null=True,
        blank=True,
    )

    # Логотип
    logo = models.FileField("Logotipas", upload_to=invoice_logo_path, blank=True, null=True)


    # Дефолты
    default_currency = models.CharField("Numatyta valiuta", max_length=10, default="EUR")
    default_vat_percent = models.DecimalField(
        "Numatytas PVM %", max_digits=5, decimal_places=2, default=21
    )
    default_payment_days = models.PositiveIntegerField("Mokėjimo terminas (dienomis)", default=14)

    reminder_enabled = models.BooleanField(default=False)
    reminder_days_after_due = models.PositiveIntegerField(default=3)
    reminder_interval_days = models.PositiveIntegerField(default=7)
    reminder_max_count = models.PositiveSmallIntegerField(default=3)

    invoice_reminder_days = models.JSONField(
        "Priminimų dienos",
        default=list,  # будем ставить [-7, -1, 3] в save()
        blank=True,
        help_text="Dienos iki/po termino: neigiamos = prieš, teigiamos = po. Pvz: [-7, -1, 3]",
    )   

    # Email
    email_subject_template = models.CharField(
        max_length=255,
        blank=True,
        default="Sąskaita faktūra Nr. {series}{number}",
    )
    email_body_template = models.TextField(
        blank=True,
        default=(
            "Laba diena,\n\n"
            "Siunčiame sąskaitą faktūrą Nr. {series}{number}.\n"
            "Mokėti iki: {due_date}.\n"
            "Suma: {total} {currency}.\n\n"
            "Pagarbiai,\n{seller_name}"
        ),
    )

    class Meta:
        verbose_name = "Invoice Settings"
        verbose_name_plural = "Invoice Settings"
        unique_together = ("user", "company_profile")  # включим после бэкфилла

    def __str__(self):
        return f"Invoice settings for {self.user}"

    def save(self, *args, **kwargs):
        if not self.invoice_reminder_days:
            self.invoice_reminder_days = [-7, -1, 3]
        super().save(*args, **kwargs)

# ────────────────────────────────────────────────────────────
# 3. Invoice — счёт
# ────────────────────────────────────────────────────────────

INVOICE_LANGUAGE_CHOICES = [
    ("lt", "Lietuvių"),
    ("en", "English"),
    ("pl", "Polski"),
    ("de", "Deutsch"),
]

class Invoice(models.Model):
    """
    Исходящий счёт.

    Типы:
      - isankstine    — Išankstinė sąskaita faktūra (проформа, не идёт в i.SAF)
      - pvm_saskaita  — PVM sąskaita faktūra (бухгалтерский документ)
      - saskaita      — Sąskaita faktūra (без PVM)
      - kreditine     — Kreditinė sąskaita faktūra

    Flow:
      draft → issued → sent → paid
                         ↘ overdue (auto)
             → cancelled
    """

    INVOICE_TYPE_CHOICES = [
        ("isankstine", "Išankstinė sąskaita faktūra"),
        ("pvm_saskaita", "PVM sąskaita faktūra"),
        ("saskaita", "Sąskaita faktūra"),
        ("kreditine", "Kreditinė sąskaita faktūra"),
    ]

    STATUS_CHOICES = [
        ("draft", "Juodraštis"),
        ("issued", "Išrašyta"),
        ("sent", "Išsiųsta"),
        ("partially_paid", "Dalinai apmokėta"),
        ("paid", "Apmokėta"),
        ("cancelled", "Atšaukta"),
    ]

    PVM_TYPE_CHOICES = [
        ("taikoma", "Taikoma"),
        ("netaikoma", "Netaikoma"),
    ]

    # ---- Core ----
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="invoices",
    )
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    invoice_type = models.CharField(max_length=20, choices=INVOICE_TYPE_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")

    # ---- Связь išankstinė → PVM SF ----
    source_invoice = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="derived_invoices",
        help_text="Išankstinė, iš kurios sukurta ši PVM SF",
    )

    # ---- Нумерация (присваивается при issued) ----
    document_series = models.CharField("Serija", max_length=50, blank=True, default="")
    document_number = models.CharField("Numeris", max_length=100, blank=True, default="")

    # ---- Даты ----
    invoice_date = models.DateField("Sąskaitos data", null=True, blank=True)
    due_date = models.DateField("Mokėti iki", null=True, blank=True)
    operation_date = models.DateField("Operacijos data", null=True, blank=True)

    # ---- Seller (денормализованные, копируются из settings/counterparty) ----
    seller_counterparty = models.ForeignKey(
        Counterparty,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoices_as_seller",
    )
    seller_id_programoje = models.CharField(max_length=64, blank=True, default="")
    seller_name = models.CharField(max_length=255, blank=True, default="")
    seller_name_normalized = models.CharField(max_length=255, blank=True, default="")
    seller_id = models.CharField("Įmonės kodas", max_length=100, blank=True, default="")
    seller_vat_code = models.CharField(max_length=50, blank=True, default="")
    seller_address = models.CharField(max_length=255, blank=True, default="")
    seller_country = models.CharField(max_length=50, blank=True, default="")
    seller_country_iso = models.CharField(max_length=10, blank=True, default="")
    seller_phone = models.CharField(max_length=50, blank=True, default="")
    seller_email = models.EmailField(blank=True, default="")
    seller_bank_name = models.CharField(max_length=255, blank=True, default="")
    seller_iban = models.CharField(max_length=255, blank=True, default="")
    seller_swift = models.CharField(max_length=50, blank=True, default="")
    seller_is_person = models.BooleanField(null=True, blank=True)
    seller_vat_val = models.CharField(max_length=32, blank=True, default="")
    seller_extra_info = models.TextField(blank=True, default="")

    # ---- Buyer (денормализованные) ----
    buyer_counterparty = models.ForeignKey(
        Counterparty,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoices_as_buyer",
    )
    buyer_id_programoje = models.CharField(max_length=64, blank=True, default="")
    buyer_name = models.CharField(max_length=255, blank=True, default="")
    buyer_name_normalized = models.CharField(max_length=255, blank=True, default="")
    buyer_id = models.CharField("Įmonės kodas", max_length=100, blank=True, default="")
    buyer_vat_code = models.CharField(max_length=50, blank=True, default="")
    buyer_address = models.CharField(max_length=255, blank=True, default="")
    buyer_country = models.CharField(max_length=50, blank=True, default="")
    buyer_country_iso = models.CharField(max_length=10, blank=True, default="")
    buyer_phone = models.CharField(max_length=50, blank=True, default="")
    buyer_email = models.EmailField(blank=True, default="")
    buyer_bank_name = models.CharField(max_length=255, blank=True, default="")
    buyer_iban = models.CharField(max_length=255, blank=True, default="")
    buyer_swift = models.CharField(max_length=50, blank=True, default="")
    buyer_is_person = models.BooleanField(null=True, blank=True)
    buyer_vat_val = models.CharField(max_length=32, blank=True, default="")
    buyer_extra_info = models.TextField(blank=True, default="")
    buyer_delivery_address = models.TextField(blank=True, default="")

    # ---- Суммы ----
    currency = models.CharField(max_length=20, default="EUR")
    language = models.CharField("Sąskaitos kalba", max_length=5, choices=INVOICE_LANGUAGE_CHOICES, default="lt")
    pvm_tipas = models.CharField(max_length=20, choices=PVM_TYPE_CHOICES, default="taikoma")
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, default=21)
    amount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    vat_amount = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    amount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    invoice_discount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    invoice_discount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    invoice_discount_percent = models.DecimalField("Nuolaida visai sąskaitai, %", max_digits=7, decimal_places=4, null=True, blank=True)
    delivery_fee = models.DecimalField("Pristatymo mokestis", max_digits=12, decimal_places=4, null=True, blank=True)
    separate_vat = models.BooleanField(null=True, blank=True)
    doc_96_str = models.BooleanField(null=True, blank=True)
    price_input_mode = models.CharField(
        "Kainos įvedimo būdas",
        max_length=20,
        choices=[
            ("kaina_be_pvm", "Kaina be PVM"),
            ("kaina_su_pvm", "Kaina su PVM"),
            ("suma_su_pvm", "Suma su PVM"),
        ],
        blank=True,
        default="",
    )

    # ---- Прочие поля (совместимые с ScannedDocument для экспортеров) ----
    document_type = models.CharField(max_length=100, blank=True, default="")
    document_type_code = models.CharField(max_length=50, blank=True, default="")
    is_credit_invoice = models.BooleanField(null=True, blank=True, default=None)
    order_number = models.CharField(max_length=100, blank=True, default="")
    pirkimas_pardavimas = models.CharField(
        max_length=20,
        choices=[("pirkimas", "Pirkimas"), ("pardavimas", "Pardavimas")],
        default="pardavimas",
    )
    note = models.TextField(blank=True, default="")
    report_to_isaf = models.BooleanField(null=True, blank=True)

    # ---- Autocomplete поля (идентичны ScannedDocument для экспорта) ----
    prekes_kodas = models.CharField("Prekės kodas", max_length=128, blank=True, default="")
    prekes_barkodas = models.CharField("Prekės barkodas", max_length=128, blank=True, default="")
    prekes_pavadinimas = models.CharField("Prekės pavadinimas", max_length=255, blank=True, default="")
    prekes_tipas = models.CharField("Prekės tipas", max_length=128, blank=True, default="")
    preke_paslauga = models.CharField("Preke_paslauga", max_length=12, blank=True, default="")

    # ---- PDF и отправка ----
    pdf_file = models.FileField(
        "PDF failas",
        upload_to=invoice_pdf_path,
        blank=True,
        null=True,
    )
    sent_at = models.DateTimeField("Išsiųsta", null=True, blank=True)
    sent_to_email = models.EmailField("Siųsta kam", blank=True, default="")
    paid_at = models.DateTimeField("Apmokėta", null=True, blank=True)
    # ---- Payment tracking (денормализованные) ----
    paid_amount = models.DecimalField(
        "Apmokėta suma",
        max_digits=12,
        decimal_places=4,
        default=0,
        null=True,
        blank=True,
    )
    last_payment_date = models.DateField(
        "Paskutinio mokėjimo data",
        null=True,
        blank=True,
    )
    cancelled_at = models.DateTimeField("Atšaukta", null=True, blank=True)
    public_link_enabled = models.BooleanField(
        "Viešas peržiūros nuoroda",
        default=True,
        help_text="Ar pirkėjas gali peržiūrėti sąskaitą per uuid nuorodą",
    )

    # ---- Экспорт в бухгалтерские программы ----
    optimum_api_status = models.CharField(max_length=20, blank=True, default="")
    optimum_last_try_date = models.DateTimeField(null=True, blank=True)
    dineta_api_status = models.CharField(max_length=20, blank=True, default="")
    dineta_last_try_date = models.DateTimeField(null=True, blank=True)
    site_pro_api_status = models.CharField(max_length=20, blank=True, null=True)
    site_pro_last_try_date = models.DateTimeField(blank=True, null=True)
    rivile_api_status = models.CharField(
        "Rivile API statusas",
        max_length=20,
        blank=True,
        null=True,
        help_text="success / partial_success / error",
    )
    rivile_api_last_try = models.DateTimeField(
        "Rivile API paskutinis bandymas",
        null=True,
        blank=True,
    )
    rivile_api_kodas_po = models.CharField(
        "Rivile operacijos numeris (I06_KODAS_PO)",
        max_length=20,
        blank=True,
        help_text="Grąžintas Rivile GAMA operacijos numeris",
    )

    exported = models.BooleanField("Eksportuota", default=False)
    exported_at = models.DateTimeField("Eksportavimo data", null=True, blank=True)
    pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, default="")
    issued_by = models.CharField(max_length=255, blank=True, default="")
    received_by = models.CharField(max_length=255, blank=True, default="")
    recurring_invoice = models.ForeignKey("RecurringInvoice", null=True, blank=True, on_delete=models.SET_NULL, related_name="generated_invoices")
    auto_create_sf_on_paid = models.BooleanField(default=False)
    auto_sf_series = models.CharField(max_length=50, blank=True, default="")
    auto_sf_send = models.BooleanField(default=False)
    send_payment_reminders = models.BooleanField(default=False)
    payment_link_url = models.URLField(
        "Mokėjimo nuoroda",
        max_length=1024,
        blank=True,
        default="",
    )
    payment_link_provider = models.CharField(
        "Mokėjimo nuorodų teikėjas",
        max_length=30,
        blank=True,
        default="",
        help_text="montonio / paysera / seb_paylink"
    )
    payment_link_provider_id = models.CharField(
        "Teikėjo mokėjimo ID",
        max_length=255,
        blank=True,
        default="",
        help_text="UUID/ID from provider for webhook matching"
    )
    payment_link_created_at = models.DateTimeField(
        null=True, blank=True,
    )
    email_sent_count = models.PositiveSmallIntegerField(default=0)
    email_last_status = models.CharField(max_length=20, blank=True, default="")  # sent/opened/failed

    # ---- Timestamps ----
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # ── Связь со скайтменизавимас ───────────────────────
    scanned_document = models.ForeignKey(
        "ScannedDocument",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invoices_from_scan",
        help_text="Jei sukurta iš skaitmenizavimo",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="sale_documents",
    )

    # ── Korespondencijos (document level) ───────────────
    period = models.DateField(
        "Apskaitos periodas",
        null=True,
        blank=True,
    )
    debeto_saskaita = models.CharField(
        "Debeto sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 2410 (pirkėjų skolos)",
    )
    kredito_saskaita = models.CharField(
        "Kredito sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 5001 (pardavimo pajamos)",
    )
    pvm_saskaita = models.CharField(
        "PVM sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 449 (pardavimo PVM)",
    )
    pirkimo_saskaita = models.CharField(
        "Pirkimo sąskaita (AI)",
        max_length=20,
        blank=True,
        null=True,
        help_text="AI pasiūlytas pirkimo debeto sąskaitos kodas",
    )
    # ── Apskaitos validacija ─────────────────────────────
    ready_for_export = models.BooleanField(
        "Paruošta registravimui",
        null=True,
        blank=True,
        default=None,
    )

    math_validation_passed = models.BooleanField(
        "Sumos sutampa",
        null=True,
        blank=True,
        default=None,
    )

    kor_balanced = models.BooleanField(
        "Korespondencija subalansuota",
        null=True,
        blank=True,
        default=None,
    )


    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="idx_inv_user_created"),
            models.Index(fields=["user", "status", "-created_at"], name="idx_inv_user_status"),
            models.Index(fields=["user", "invoice_type", "-created_at"], name="idx_inv_user_type"),
            models.Index(fields=["uuid"], name="idx_inv_uuid"),
            models.Index(fields=["user", "buyer_name_normalized"], name="idx_inv_buyer_norm"),
            models.Index(fields=["due_date"], name="idx_inv_due_date"),
            models.Index(fields=["source_invoice"], name="idx_inv_source"),
        ]

    def __str__(self):
        return f"{self.get_invoice_type_display()} {self.document_series}{self.document_number} ({self.user})"

    def recalc_payment_status(self):
        from decimal import Decimal
        from django.db.models import Max, Sum
        from django.utils import timezone

        confirmed_statuses = ["auto", "confirmed", "manual"]

        agg = (
            self.payment_allocations
            .filter(status__in=confirmed_statuses)
            .aggregate(
                total=Sum("amount"),
                last_date=Max("payment_date"),
            )
        )

        total_paid = agg["total"] or Decimal("0")
        last_date = agg["last_date"]

        self.paid_amount = total_paid
        self.last_payment_date = last_date

        # Kreditinių sumos neigiamos, aliokacijos — teigiamos. Lyginam moduliu.
        invoice_total = abs(self.amount_with_vat or Decimal("0"))
        total_paid = abs(total_paid)
        tolerance = Decimal("0.009")

        if invoice_total > 0 and total_paid >= invoice_total - tolerance:
            if self.status not in ("cancelled",):
                self.status = "paid"
                if not self.paid_at:
                    self.paid_at = timezone.now()
        elif total_paid > Decimal("0"):
            if self.status not in ("cancelled", "paid"):
                self.status = "partially_paid"
        # Если total_paid == 0 и status был partially_paid — вернуть sent/issued
        elif total_paid == Decimal("0") and self.status == "partially_paid":
            self.status = "sent" if self.sent_at else "issued"

        self.save(update_fields=[
            "paid_amount", "last_payment_date",
            "status", "paid_at", "updated_at",
        ])

    @property
    def full_number(self):
        """SF001, ISF002 и т.д."""
        return f"{self.document_series}{self.document_number}"
    
    @property
    def has_proposed_payments(self):
        return self.payment_allocations.filter(status="proposed").exists()

    @property
    def is_editable(self):
        return self.status == "draft"

    @property
    def can_be_sent(self):
        return self.status in ("issued", "sent")

    @property
    def can_create_pvm_sf(self):
        """Можно создать SF из išankstinė (любой статус кроме draft/cancelled)."""
        return (
            self.invoice_type == "isankstine"
            and self.status in ("issued", "sent", "paid")
            and not self.derived_invoices.filter(
                invoice_type__in=["pvm_saskaita", "saskaita"]
            ).exists()
        )

    @property
    def can_create_credit(self):
        """Можно создать kreditinę из этой SF."""
        return (
            self.invoice_type in ("pvm_saskaita", "saskaita")
            and self.status in ("issued", "sent", "partially_paid", "paid")
        )

    @property
    def is_from_scan(self):
        """True jei sąskaita sukurta iš skaitmenizavimo."""
        return self.scanned_document_id is not None

    @property
    def can_delete(self):
        """Galima ištrinti juodraščius ir iš skaitmenizavimo perkeltas sąskaitas."""
        if self.status == "draft":
            return True
        if self.is_from_scan and self.status != "cancelled":
            return True
        return False

    @property
    def public_url(self):
        """URL для просмотра покупателем без логина."""
        if self.public_link_enabled:
            return f"/sf/{self.uuid}"
        return None
    
    # ---- PVM auto-assign ----
    def assign_pvm_codes(self):
        from decimal import Decimal, ROUND_HALF_UP
        from .validators.vat_klas import auto_select_pvm_code

        user = self.user
        seller_country_iso = getattr(user, "company_country_iso", None) or "LT"
        seller_has_vat_code = bool(getattr(user, "vat_code", None))
        buyer_country_iso = self.buyer_country_iso or None
        buyer_has_vat_code = bool(self.buyer_vat_code)

        line_items = list(self.line_items.all())
        pvm_codes = set()

        vat_taikoma = self.pvm_tipas != "netaikoma"

        for li in line_items:
            code = auto_select_pvm_code(
                pirkimas_pardavimas="pardavimas",
                buyer_country_iso=buyer_country_iso,
                seller_country_iso=seller_country_iso,
                preke_paslauga=(
                    # Shopify pristatymas - prekių pardavimo dalis, todėl PVM kodas kaip prekės
                    "1" if (li.line_id or "").startswith("shopify-shipping-")
                    else li.preke_paslauga or None
                ),
                vat_percent=(
                    float(li.vat_percent)
                    if li.vat_percent is not None
                    else None
                ),
                separate_vat=False,
                buyer_has_vat_code=buyer_has_vat_code,
                seller_has_vat_code=seller_has_vat_code,
                doc_96_str=bool(self.doc_96_str),
            )
            li.pvm_kodas = code or ""
            pvm_codes.add(code)

            # ── Pajamų sąskaita (kreditas): prekė → 5000, paslauga → 5001 ──
            if not li.kredito_saskaita:
                raw = (li.preke_paslauga or self.preke_paslauga or "")
                kind = str(raw).strip().lower()
                # Palaikomos ir tekstinės ("preke"/"paslauga"), ir skaitinės (1-4) reikšmės
                if kind in ("preke", "prekes", "1", "3"):
                    li.kredito_saskaita = "5000"
                elif kind in ("paslauga", "paslaugos", "2", "4"):
                    li.kredito_saskaita = "5001"
                else:
                    li.kredito_saskaita = "5001"  # numatytoji, kai tipas nežinomas

            # ── PVM sąskaita ──
            if not li.pvm_saskaita:
                li.pvm_saskaita = "4492"

            # ── PVM suma eilutėje, jei nepaskaičiuota ──
            if (li.vat is None or li.vat == 0) and vat_taikoma:
                subtotal = li.subtotal or Decimal("0")
                pct = li.vat_percent if li.vat_percent is not None else (self.vat_percent or Decimal("0"))
                li.vat = (Decimal(str(subtotal)) * Decimal(str(pct)) / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

        if line_items:
            InvoiceLineItem.objects.bulk_update(
                line_items,
                ["pvm_kodas", "kredito_saskaita", "pvm_saskaita", "vat"],
            )

        pvm_codes.discard(None)
        pvm_codes.discard("")
        if len(pvm_codes) == 1:
            self.pvm_kodas = pvm_codes.pop()
        elif len(pvm_codes) > 1:
            self.pvm_kodas = "Keli skirtingi PVM"
        else:
            self.pvm_kodas = ""

        # Antraštė = eilučių suma po bendros nuolaidos paskirstymo (utils/invoice_math.py),
        # todėl centų skirtumo nėra ir su nuolaida visai sąskaitai
        # Seni dokumentai su bendra nuolaida - antraštė nekeičiama (skaičiuota kitu būdu)
        legacy_with_discount = not self.price_input_mode and bool(self.invoice_discount_wo_vat)
        if line_items and not legacy_with_discount:
            from .utils.invoice_math import compute_invoice_totals

            _per_line, header = compute_invoice_totals(self, line_items)
            for field, value in header.items():
                setattr(self, field, value)

            if self.pk:
                Invoice.objects.filter(pk=self.pk).update(**header)


# ────────────────────────────────────────────────────────────
# 4. InvoiceLineItem — строки счёта
# ────────────────────────────────────────────────────────────

class InvoiceLineItem(models.Model):
    """
    Строка счёта. Поля идентичны LineItem для совместимости с экспортерами.
    """

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="line_items",
    )
    line_id = models.CharField(max_length=100, blank=True, default="")

    # ---- Продукт ----
    prekes_kodas = models.CharField("Prekės kodas", max_length=128, blank=True, default="")
    prekes_barkodas = models.CharField("Prekės barkodas", max_length=128, blank=True, default="")
    prekes_pavadinimas = models.CharField("Prekės pavadinimas", max_length=255, blank=True, default="")
    prekes_tipas = models.CharField("Prekės tipas", max_length=128, blank=True, default="")
    preke_paslauga = models.CharField("Preke_paslauga", max_length=12, blank=True, default="")

    # ---- Количество / цена / суммы ----
    unit = models.CharField("Mato vnt.", max_length=50, blank=True, default="vnt")
    quantity = models.DecimalField(max_digits=15, decimal_places=5, null=True, blank=True)
    price = models.DecimalField("Kaina", max_digits=12, decimal_places=4, null=True, blank=True)
    price_with_vat = models.DecimalField("Kaina su PVM", max_digits=12, decimal_places=4, null=True, blank=True)
    subtotal = models.DecimalField("Suma be PVM", max_digits=12, decimal_places=4, null=True, blank=True)
    vat = models.DecimalField("PVM suma", max_digits=12, decimal_places=4, null=True, blank=True)
    vat_percent = models.DecimalField("PVM %", max_digits=5, decimal_places=2, null=True, blank=True)
    total = models.DecimalField("Suma su PVM", max_digits=12, decimal_places=4, null=True, blank=True)

    discount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    discount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    discount_percent = models.DecimalField("Nuolaida, %", max_digits=7, decimal_places=4, null=True, blank=True)

    pvm_kodas = models.CharField("PVM kodas", max_length=128, blank=True, default="")

    pirkimo_saskaita = models.CharField(
        "Pirkimo sąskaita (AI)",
        max_length=20,
        blank=True,
        null=True,
    )
    kredito_saskaita = models.CharField(
        "Pardavimo pajamų sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 5000 / 5001",
    )

    pvm_saskaita = models.CharField(
        "PVM sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 4492",
    )

    # ---- Ilgalaikis turtas ----
    fixed_asset = models.ForeignKey(
        "FixedAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sale_lines",
        help_text="Jei eilutėje parduodamas ilgalaikis turtas",
    )

    # ---- Порядок ----
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        indexes = [
            models.Index(fields=["invoice"], name="idx_invline_invoice"),
        ]

    def __str__(self):
        return f"{self.prekes_pavadinimas or ''} ({self.prekes_kodas or ''}) x{self.quantity or ''}"



# ═══════════════════════════════════════════════════════════
# Matavimo vienetai
# ═══════════════════════════════════════════════════════════

# Дефолтные единицы, которые создаются для каждого нового пользователя
DEFAULT_UNITS = [
    # Top 5 pagal dažnumą
    ("vnt", "Vienetas", True),
    ("m", "Metras", False),
    ("pak", "Pakuotė", False),
    ("m3", "Kubinis metras", False),
    ("val", "Valanda", False),
    # Kiti — abėcėlės tvarka
    ("cm", "Centimetras", False),
    ("diena", "Diena", False),
    ("dėžė", "Dėžė", False),
    ("erdm", "Erdvinis metras", False),
    ("g", "Gramas", False),
    ("kg", "Kilogramas", False),
    ("km", "Kilometras", False),
    ("kompl", "Komplektas", False),
    ("l", "Litras", False),
    ("m2", "Kvadratinis metras", False),
    ("ml", "Mililitras", False),
    ("mėn", "Mėnuo", False),
    ("pora", "Pora", False),
    ("rul", "Rulonas", False),
    ("t", "Tona", False),
]


class MeasurementUnit(models.Model):
    """
    Единицы измерения. У каждого пользователя свой набор.
    При регистрации создаются дефолтные, потом можно менять.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="measurement_units",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="measurement_units",
    )
    code = models.CharField(max_length=20, help_text="Короткий код: vnt, kg, val...")
    name = models.CharField(max_length=100, blank=True, help_text="Полное название")
    sort_order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)

    is_default = models.BooleanField(default=False, help_text="Numatytasis matavimo vienetas")


    class Meta:
        ordering = ["sort_order", "code"]
        unique_together = [("user", "company_profile", "code")]

    def __str__(self):
        return f"{self.code} ({self.name})"

    @classmethod
    def create_defaults_for_user(cls, user, company_profile_id=None):
        if company_profile_id is None:
            company_profile_id = getattr(user, "active_company_profile_id", None)
        if company_profile_id is None:
            return  # нет активной фирмы — сеять некуда
        if cls.objects.filter(user=user, company_profile_id=company_profile_id).exists():
            return
        objs = [
            cls(user=user, company_profile_id=company_profile_id,
                code=code, name=name, sort_order=i, is_default=is_def)
            for i, (code, name, is_def) in enumerate(DEFAULT_UNITS)
        ]
        cls.objects.bulk_create(objs, ignore_conflicts=True)

    @classmethod
    def ensure_only_one_default(cls, user, default_id):
        cls.objects.filter(
            user=user, is_default=True
        ).exclude(id=default_id).update(is_default=False)


# ═══════════════════════════════════════════════════════════
# Sąskaitų serijos
# ═══════════════════════════════════════════════════════════

INVOICE_TYPE_CHOICES = [
    ("isankstine", "Išankstinė SF"),
    ("pvm_saskaita", "PVM SF"),
    ("saskaita", "SF"),
    ("kreditine", "Kreditinė SF"),
]

#                       (invoice_type, prefix, is_default)
DEFAULT_SERIES = [
    ("isankstine", "ISF", True),
    ("pvm_saskaita", "SF", True),
    ("saskaita", "SA", True),
    ("kreditine", "KS", True),
]


class InvoiceSeries(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="invoice_series",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoice_series",
    )
    invoice_type = models.CharField(max_length=20, choices=INVOICE_TYPE_CHOICES)
    prefix = models.CharField(max_length=20)
    next_number = models.PositiveIntegerField(default=1)
    padding = models.PositiveSmallIntegerField(default=3)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["invoice_type", "-is_default", "prefix"]
        unique_together = [("user", "company_profile", "prefix")]
        verbose_name_plural = "Invoice series"

    def __str__(self):
        return f"{self.prefix} ({self.get_invoice_type_display()}) next={self.next_number}"

    def format_number(self, number=None):
        n = number or self.next_number
        return str(n).zfill(self.padding)

    def preview(self):
        return f"{self.prefix}-{self.format_number()}"

    def allocate_number(self):
        n = self.next_number
        self.next_number = n + 1
        self.save(update_fields=["next_number"])
        return self.prefix, self.format_number(n), n

    @classmethod
    def get_default_for_type(cls, user, invoice_type, company_profile_id=None):
        if company_profile_id is None:
            company_profile_id = getattr(user, "active_company_profile_id", None)
        base = cls.objects.filter(user=user, invoice_type=invoice_type, is_active=True)
        if company_profile_id is not None:
            base = base.filter(company_profile_id=company_profile_id)
        s = base.filter(is_default=True).first()
        if not s:
            s = base.first()
        return s

    @classmethod
    def ensure_only_one_default(cls, user, invoice_type, default_id, company_profile_id=None):
        if company_profile_id is None:
            obj = cls.objects.filter(id=default_id).first()
            company_profile_id = obj.company_profile_id if obj else None
        qs = cls.objects.filter(
            user=user, invoice_type=invoice_type, is_default=True
        )
        if company_profile_id is not None:
            qs = qs.filter(company_profile_id=company_profile_id)
        qs.exclude(id=default_id).update(is_default=False)

    @classmethod
    def create_defaults_for_user(cls, user, company_profile_id=None):
        if company_profile_id is None:
            company_profile_id = getattr(user, "active_company_profile_id", None)
        if company_profile_id is None:
            return  # нет активной фирмы — серии не сеем (как с units)
        if cls.objects.filter(user=user, company_profile_id=company_profile_id).exists():
            return
        objs = [
            cls(
                user=user,
                company_profile_id=company_profile_id,
                invoice_type=inv_type,
                prefix=prefix,
                next_number=1,
                padding=3,
                is_default=is_def,
            )
            for inv_type, prefix, is_def in DEFAULT_SERIES
        ]
        cls.objects.bulk_create(objs, ignore_conflicts=True)



# ═══════════════════════════════════════════════════════════
# Prekes / paslaugos israsymui
# ═══════════════════════════════════════════════════════════

class Product(models.Model):
    """
    Справочник товаров/услуг пользователя.
    Поля максимально совместимы со ScannedDocument для единой логики экспорта.
    """

    TYPE_CHOICES = [
        ("preke", "Prekė"),
        ("paslauga", "Paslauga"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="products",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
    )

    # ── Основные (совпадают с ScannedDocument) ──────────
    preke_paslauga = models.CharField(
        "Tipas",
        max_length=12,
        choices=TYPE_CHOICES,
        default="preke",
    )
    pavadinimas = models.CharField("Pavadinimas", max_length=255)
    kodas = models.CharField("Prekės kodas", max_length=128)
    barkodas = models.CharField("Barkodas", max_length=128, blank=True, default="")

    # FK на MeasurementUnit (mato vienetas)
    measurement_unit = models.ForeignKey(
        "MeasurementUnit",
        verbose_name="Mato vienetas",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
    )

    # ── Kaina ir PVM ────────────────────────────────────
    pardavimo_kaina = models.DecimalField(
        "Pardavimo kaina (be PVM)",
        max_digits=12,
        decimal_places=4,
        default=0,
    )
    pvm_procentas = models.PositiveSmallIntegerField(
        "PVM %",
        null=True,
        blank=True,
        validators=[MaxValueValidator(100)],
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Product"
        verbose_name_plural = "Products"
        ordering = ["pavadinimas"]
        indexes = [
            models.Index(fields=["user", "kodas"], name="idx_prod_user_kodas"),
            models.Index(fields=["user", "pavadinimas"], name="idx_prod_user_pav"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "company_profile", "kodas"],
                name="unique_user_product_kodas",
            ),
        ]

    def __str__(self):
        return f"{self.kodas} — {self.pavadinimas}"


# ═══════════════════════════════════════════════════════════
# Periodines saskaitos
# ═══════════════════════════════════════════════════════════

class RecurringInvoice(models.Model):
    """
    Шаблон периодической счёт-фактуры.

    Это НЕ сама счёт-фактура, а правило:
    - что создавать
    - когда создавать
    - отправлять ли автоматически
    """

    FREQUENCY_CHOICES = [
        ("daily", "Kasdien"),
        ("weekly", "Kas savaitę"),
        ("monthly", "Kas mėnesį"),
        ("quarterly", "Kas ketvirtį"),
        ("yearly", "Kas metus"),
    ]

    STATUS_CHOICES = [
        ("active", "Aktyvi"),
        ("paused", "Pristabdyta"),
        ("finished", "Baigta"),
        ("cancelled", "Atšaukta"),
    ]

    WEEKDAY_CHOICES = [
        (0, "Pirmadienis"),
        (1, "Antradienis"),
        (2, "Trečiadienis"),
        (3, "Ketvirtadienis"),
        (4, "Penktadienis"),
        (5, "Šeštadienis"),
        (6, "Sekmadienis"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="recurring_invoices",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        null=True,
        related_name="recurring_invoices_cp",
    )
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")

    # ---- Что создавать ----
    invoice_type = models.CharField(
        max_length=20,
        choices=Invoice.INVOICE_TYPE_CHOICES,
        default="pvm_saskaita",
    )
    document_series = models.CharField("Serija", max_length=50, blank=True, default="")
    currency = models.CharField(max_length=20, default="EUR")
    language = models.CharField("Sąskaitos kalba", max_length=5, choices=INVOICE_LANGUAGE_CHOICES, default="lt")

    pvm_tipas = models.CharField(
        max_length=20,
        choices=Invoice.PVM_TYPE_CHOICES,
        default="taikoma",
    )
    vat_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        default=Decimal("21.00"),
    )
    price_input_mode = models.CharField(
        "Kainos įvedimo būdas",
        max_length=20,
        choices=[
            ("kaina_be_pvm", "Kaina be PVM"),
            ("kaina_su_pvm", "Kaina su PVM"),
            ("suma_su_pvm", "Suma su PVM"),
        ],
        blank=True,
        default="",
    )
    invoice_discount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    invoice_discount_percent = models.DecimalField("Nuolaida visai sąskaitai, %", max_digits=7, decimal_places=4, null=True, blank=True)

    note = models.TextField(blank=True, default="")
    order_number = models.CharField(max_length=100, blank=True, default="")
    public_link_enabled = models.BooleanField(default=True)

    # ---- Даты и расписание ----
    start_date = models.DateField("Начать с")
    end_date = models.DateField("Остановить после", null=True, blank=True)

    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES)
    interval = models.PositiveIntegerField(default=1)

    weekday = models.PositiveSmallIntegerField(
        choices=WEEKDAY_CHOICES,
        null=True,
        blank=True,
        help_text="Используется для weekly",
    )
    day_of_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Используется для monthly/quarterly/yearly",
    )

    issue_time = models.TimeField(
        null=True,
        blank=True,
        help_text="Во сколько создавать/отправлять",
    )
    timezone_name = models.CharField(max_length=64, default="Europe/Vilnius")

    payment_term_days = models.PositiveIntegerField(default=0)

    # ---- Автодействия ----
    auto_issue = models.BooleanField(default=True)
    auto_send = models.BooleanField(default=True)
    send_to_email = models.EmailField(blank=True, default="")

    # ---- Seller snapshot ----
    seller_counterparty = models.ForeignKey(
        Counterparty,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recurring_invoices_as_seller",
    )
    seller_name = models.CharField(max_length=255, blank=True, default="")
    seller_id = models.CharField("Įmonės kodas", max_length=100, blank=True, default="")
    seller_vat_code = models.CharField(max_length=50, blank=True, default="")
    seller_address = models.CharField(max_length=255, blank=True, default="")
    seller_country = models.CharField(max_length=50, blank=True, default="")
    seller_country_iso = models.CharField(max_length=10, blank=True, default="")
    seller_phone = models.CharField(max_length=50, blank=True, default="")
    seller_email = models.EmailField(blank=True, default="")
    seller_bank_name = models.CharField(max_length=255, blank=True, default="")
    seller_iban = models.CharField(max_length=255, blank=True, default="")
    seller_swift = models.CharField(max_length=50, blank=True, default="")
    seller_is_person = models.BooleanField(null=True, blank=True)
    seller_extra_info = models.TextField(blank=True, default="")

    # ---- Buyer snapshot ----
    buyer_counterparty = models.ForeignKey(
        Counterparty,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recurring_invoices_as_buyer",
    )
    buyer_name = models.CharField(max_length=255, blank=True, default="")
    buyer_id = models.CharField("Įmonės kodas", max_length=100, blank=True, default="")
    buyer_vat_code = models.CharField(max_length=50, blank=True, default="")
    buyer_address = models.CharField(max_length=255, blank=True, default="")
    buyer_country = models.CharField(max_length=50, blank=True, default="")
    buyer_country_iso = models.CharField(max_length=10, blank=True, default="")
    buyer_phone = models.CharField(max_length=50, blank=True, default="")
    buyer_email = models.EmailField(blank=True, default="")
    buyer_bank_name = models.CharField(max_length=255, blank=True, default="")
    buyer_iban = models.CharField(max_length=255, blank=True, default="")
    buyer_swift = models.CharField(max_length=50, blank=True, default="")
    buyer_is_person = models.BooleanField(null=True, blank=True)
    buyer_extra_info = models.TextField(blank=True, default="")
    buyer_delivery_address = models.TextField(blank=True, default="")

    # ---- Подписи ----
    issued_by = models.CharField(max_length=255, blank=True, default="")
    received_by = models.CharField(max_length=255, blank=True, default="")

    # ---- Служебные поля schedulers ----
    next_run_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_invoice = models.ForeignKey(
        Invoice,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="generated_from_recurring_templates",
    )
    generation_count = models.PositiveIntegerField(default=0)
    max_count = models.PositiveIntegerField(null=True, blank=True, help_text="Sustabdyti po N sąskaitų")
    first_day_of_month = models.BooleanField(default=False)
    last_day_of_month = models.BooleanField(default=False)

    send_payment_reminders = models.BooleanField(default=False)
    auto_create_sf_on_paid = models.BooleanField(default=False)
    auto_sf_series = models.CharField(max_length=50, blank=True, default="")
    auto_sf_send = models.BooleanField(default=False)
    payment_link_provider = models.CharField(
        max_length=50, blank=True, default=""
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status"], name="idx_recinv_user_status"),
            models.Index(fields=["status", "next_run_at"], name="idx_recinv_status_next"),
            models.Index(fields=["user", "buyer_name"], name="idx_recinv_buyer_name"),
        ]

    def __str__(self):
        return f"Recurring {self.document_series} ({self.user})"

    @property
    def is_active(self):
        return self.status == "active"

    def clean_schedule_fields(self):
        """
        Вспомогательная нормализация.
        Можно вызывать из serializer/service перед save().
        """
        if self.frequency == "weekly":
            self.day_of_month = None
        elif self.frequency in ("monthly", "quarterly", "yearly"):
            self.weekday = None
        else:
            self.weekday = None
            self.day_of_month = None

    def should_finish(self, current_date=None):
        current_date = current_date or timezone.localdate()
        if self.end_date and current_date > self.end_date:
            return True
        if self.max_count and self.generation_count >= self.max_count:
            return True
        return False

    def mark_finished_if_needed(self, current_date=None):
        if self.should_finish(current_date=current_date):
            self.status = "finished"

    def compute_first_run_at(self):
        """
        Считает первый запуск от start_date + issue_time.
        Если issue_time не задано, берём 09:00.
        """
        from zoneinfo import ZoneInfo
        import datetime

        tz = ZoneInfo(self.timezone_name or "Europe/Vilnius")
        run_time = self.issue_time or datetime.time(hour=9, minute=0)

        base_date = self.start_date
        dt = datetime.datetime.combine(base_date, run_time)
        aware = dt.replace(tzinfo=tz)
        return aware.astimezone(timezone.get_current_timezone())

    def compute_next_run_after(self, from_dt=None):
        """
        Считает следующий запуск после from_dt.
        Для MVP логика достаточно простая и предсказуемая.
        """
        from zoneinfo import ZoneInfo
        import datetime
        import calendar

        tz = ZoneInfo(self.timezone_name or "Europe/Vilnius")
        run_time = self.issue_time or datetime.time(hour=9, minute=0)

        current = from_dt or self.next_run_at or self.compute_first_run_at()
        local_current = current.astimezone(tz)
        local_date = local_current.date()

        if self.frequency == "daily":
            next_date = local_date + relativedelta(days=self.interval)

        elif self.frequency == "weekly":
            next_date = local_date + relativedelta(weeks=self.interval)
            if self.weekday is not None:
                delta = self.weekday - next_date.weekday()
                next_date = next_date + relativedelta(days=delta)

        elif self.frequency == "monthly":
            candidate = local_date + relativedelta(months=self.interval)
            target_day = self.day_of_month or self.start_date.day
            last_day = calendar.monthrange(candidate.year, candidate.month)[1]
            next_date = candidate.replace(day=min(target_day, last_day))

        elif self.frequency == "quarterly":
            candidate = local_date + relativedelta(months=3 * self.interval)
            target_day = self.day_of_month or self.start_date.day
            last_day = calendar.monthrange(candidate.year, candidate.month)[1]
            next_date = candidate.replace(day=min(target_day, last_day))

        elif self.frequency == "yearly":
            candidate = local_date + relativedelta(years=self.interval)
            target_day = self.day_of_month or self.start_date.day
            last_day = calendar.monthrange(candidate.year, candidate.month)[1]
            next_date = candidate.replace(day=min(target_day, last_day))

        else:
            raise ValueError(f"Unsupported frequency: {self.frequency}")

        dt = datetime.datetime.combine(next_date, run_time)
        aware = dt.replace(tzinfo=tz)
        return aware.astimezone(timezone.get_current_timezone())

    def refresh_next_run_at(self, from_dt=None, save=False):
        next_run = self.compute_next_run_after(from_dt=from_dt)
        self.next_run_at = next_run

        if self.end_date:
            local_next_date = timezone.localtime(next_run).date()
            if local_next_date > self.end_date:
                self.next_run_at = None
                self.status = "finished"

        if save:
            self.save(update_fields=["next_run_at", "status", "updated_at"])

        return self.next_run_at




class RecurringInvoiceLineItem(models.Model):
    """
    Строки шаблона периодической счёт-фактуры.
    Без autosuggest полей.
    """

    recurring_invoice = models.ForeignKey(
        RecurringInvoice,
        on_delete=models.CASCADE,
        related_name="line_items",
    )

    prekes_pavadinimas = models.CharField("Prekės pavadinimas", max_length=255, blank=True, default="")
    prekes_kodas = models.CharField("Prekės kodas", max_length=128, blank=True, default="")
    prekes_barkodas = models.CharField("Prekės barkodas", max_length=128, blank=True, default="")
    preke_paslauga = models.CharField("Preke_paslauga", max_length=12, blank=True, default="")

    unit = models.CharField("Mato vnt.", max_length=50, blank=True, default="vnt")
    quantity = models.DecimalField(max_digits=15, decimal_places=5, null=True, blank=True)
    price = models.DecimalField("Kaina", max_digits=12, decimal_places=4, null=True, blank=True)
    price_with_vat = models.DecimalField("Kaina su PVM", max_digits=12, decimal_places=4, null=True, blank=True)
    total = models.DecimalField("Suma su PVM", max_digits=12, decimal_places=4, null=True, blank=True)
    vat_percent = models.DecimalField("PVM %", max_digits=5, decimal_places=2, null=True, blank=True)
    discount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    discount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    discount_percent = models.DecimalField("Nuolaida, %", max_digits=7, decimal_places=4, null=True, blank=True)

    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        indexes = [
            models.Index(fields=["recurring_invoice"], name="idx_recinvline_parent"),
        ]

    def __str__(self):
        return f"{self.prekes_pavadinimas or ''} x{self.quantity or ''}"




class RecurringInvoiceRun(models.Model):
    STATUS_CHOICES = [
        ("started", "Started"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]

    recurring_invoice = models.ForeignKey(
        RecurringInvoice,
        on_delete=models.CASCADE,
        related_name="runs",
    )

    scheduled_for = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="started")

    invoice = models.ForeignKey(
        Invoice,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recurring_runs",
    )

    error_text = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["recurring_invoice", "scheduled_for"],
                name="uniq_recinv_run_per_slot",
            )
        ]
        indexes = [
            models.Index(fields=["recurring_invoice", "status"], name="idx_recinvrun_parent_status"),
        ]

    def __str__(self):
        return f"Run {self.recurring_invoice_id} @ {self.scheduled_for} [{self.status}]"




# В модели InvoiceEmail — ЗАМЕНИТЬ/ДОПОЛНИТЬ:

class InvoiceEmail(models.Model):
    EMAIL_TYPE_CHOICES = [
        ("invoice", "S\u0105skaitos siuntimas"),
        ("invoice_paid", "Apmok\u0117ta SF i\u0161 i\u0161ankstin\u0117s"),
        ("invoice_info", "Informacin\u0117 s\u0105skaita"),          # NEW
        ("auto_sf", "Automatin\u0117 SF"),
        ("reminder_before", "Priminimas prie\u0161 termin\u0105"),
        ("reminder_overdue", "Priminimas po termino"),
        ("reminder", "Priminimas"),
        ("manual_reminder", "Rankinis priminimas"),
        ("cancelled", "S\u0105skaita at\u0161aukta"),
        ("paid_notice", "Apmok\u0117jimo patvirtinimas"),
    ]

    STATUS_CHOICES = [
        ("pending", "Laukiama"),
        ("sent", "Išsiųsta"),
        ("failed", "Nepavyko"),
        ("bounced", "Atmesta"),
    ]

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="emails",
    )
    email_type = models.CharField(max_length=20, choices=EMAIL_TYPE_CHOICES)
    to_email = models.EmailField()
    subject = models.CharField(max_length=500, blank=True, default="")
    sent_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="sent")
    error_text = models.TextField(blank=True, default="")
    reminder_number = models.PositiveSmallIntegerField(null=True, blank=True)

    # --- NEW: tracking ---
    mailgun_message_id = models.CharField(max_length=255, blank=True, default="")
    reminder_day = models.IntegerField(null=True, blank=True)  # -7, -1, 3 — для дедупликации
    opened_at = models.DateTimeField(null=True, blank=True)
    open_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-sent_at"]
        indexes = [
            models.Index(fields=["invoice", "-sent_at"], name="idx_invemail_inv_sent"),
            models.Index(fields=["invoice", "email_type"], name="idx_invemail_inv_type"),
            models.Index(fields=["mailgun_message_id"], name="idx_invemail_msgid"),
        ]

    def __str__(self):
        return f"{self.get_email_type_display()} → {self.to_email} ({self.sent_at})"





# ────────────────────────────────────────────────────────────
# Modeli dlia importa bankovskix scetov dlia israsymas
# ────────────────────────────────────────────────────────────

"""
Модели для банковского импорта, платежей и matching'а.

BankStatement          — загруженный файл банковской выписки
BaseTransaction        — abstract база для транзакций
IncomingTransaction    — входящий платёж (кредит из банка / webhook)
OutgoingTransaction    — исходящий платёж (дебет из банка)
PaymentAllocation      — связь транзакция → Invoice (M:N с суммами)

PaymentAllocation — единый источник правды про оплаты:
  - source="bank_import"   + incoming_transaction FK  → из банковской выписки
  - source="manual"        + incoming_transaction=null → ручная пометка юзером
  - source="payment_link"  + incoming_transaction FK  → webhook Montonio/Paysera
"""

import hashlib
import re
import unicodedata
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


# ────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────


def normalize_name(name: str) -> str:
    """Нормализация названия компании для fuzzy matching."""
    if not name:
        return ""
    name = name.lower().strip()
    name = unicodedata.normalize("NFD", name)
    name = "".join(c for c in name if unicodedata.category(c) != "Mn")
    for suffix in [
        r"\buab\b", r"\bab\b", r"\bvsi\b", r"\bmb\b", r"\biiv\b",
        r"\buz\b", r"\buzdaroji\b", r"\bakcine\b", r"\bbendrov[eė]\b",
        r"\bviesoji\b", r"\bistaiga\b", r"\bmazoji\b",
        r"\bsia\b", r"\boo\b", r"\booo\b", r"\bllc\b", r"\bgmbh\b",
        r"\bsp\.?\s*z\.?\s*o\.?\s*o\.?\b",
    ]:
        name = re.sub(suffix, "", name)
    name = re.sub(r'[\"\'\u201e\u201c\u00ab\u00bb\(\)]', "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


# ────────────────────────────────────────────────────────────
# 1. BankStatement
# ────────────────────────────────────────────────────────────


def bank_statement_path(instance, filename):
    return f"bank_statements/{instance.user_id}/{timezone.now():%Y/%m}/{filename}"


class BankStatement(models.Model):
    """Один загруженный файл банковской выписки."""

    BANK_CHOICES = [
        ("swedbank", "Swedbank"),
        ("seb", "SEB"),
        ("luminor", "Luminor"),
        ("siauliu", "Artea"),
        ("revolut", "Revolut"),
        ("paypal", "PayPal"),
        ("other", "Kitas"),
    ]

    FORMAT_CHOICES = [
        ("csv", "CSV"),
        ("xml", "XML (ISO 20022)"),
        ("xlsx", "XLSX"),
    ]

    STATUS_CHOICES = [
        ("uploaded", "Įkeltas"),
        ("processing", "Apdorojamas"),
        ("processed", "Apdorotas"),
        ("error", "Klaida"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bank_statements",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="bank_statements",
    )
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    bank_name = models.CharField("Bankas", max_length=50, choices=BANK_CHOICES)
    file = models.FileField("Failas", upload_to=bank_statement_path, blank=True, null=True)
    file_format = models.CharField("Formatas", max_length=10, choices=FORMAT_CHOICES)
    original_filename = models.CharField(max_length=255, blank=True, default="")

    account_iban = models.CharField("IBAN", max_length=50, blank=True, default="")
    currency = models.CharField(max_length=10, default="EUR")
    period_from = models.DateField("Laikotarpis nuo", null=True, blank=True)
    period_to = models.DateField("Laikotarpis iki", null=True, blank=True)

    total_entries = models.PositiveIntegerField("Iš viso įrašų", default=0)
    credit_entries = models.PositiveIntegerField("Įplaukos", default=0)
    debit_entries = models.PositiveIntegerField("Išlaidos", default=0)
    duplicates_skipped = models.PositiveIntegerField("Praleisti dublikatai", default=0)
    duplicate_details = models.JSONField("Dublikatų detalės", default=list, blank=True)
    auto_matched_count = models.PositiveIntegerField("Automatiškai susieta", default=0)
    likely_matched_count = models.PositiveIntegerField("Galimi atitikimai", default=0)
    unmatched_count = models.PositiveIntegerField("Nesusieta", default=0)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="uploaded")
    error_message = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="idx_bs_user_created"),
            models.Index(fields=["company_profile", "-created_at"], name="idx_bs_cp_created"),
        ]

    def __str__(self):
        return f"{self.get_bank_name_display()} {self.period_from}–{self.period_to}"

    def refresh_stats(self):
        inc = self.incoming_transactions.all()
        out = self.outgoing_transactions.all()
        self.credit_entries = inc.count()
        self.debit_entries = out.count()
        self.total_entries = self.credit_entries + self.debit_entries
        self.auto_matched_count = (
            inc.filter(match_status="auto_matched").count()
            + out.filter(match_status="auto_matched").count()
        )
        self.likely_matched_count = (
            inc.filter(match_status="likely_matched").count()
            + out.filter(match_status="likely_matched").count()
        )
        self.unmatched_count = (
            inc.filter(match_status="unmatched").count()
            + out.filter(match_status="unmatched").count()
        )
        self.save(update_fields=[
            "total_entries", "credit_entries", "debit_entries",
            "auto_matched_count", "likely_matched_count", "unmatched_count",
            "updated_at",
        ])

# ────────────────────────────────────────────────────────────
# 2. BaseTransaction → IncomingTransaction / OutgoingTransaction
# ────────────────────────────────────────────────────────────


class BaseTransaction(models.Model):
    """Abstract база — общие поля для входящих и исходящих транзакций."""

    SOURCE_CHOICES = [
        ("bank_import", "Banko išrašas"),
        ("payment_link", "Mokėjimo nuoroda"),
        ("manual", "Rankinis"),
        ("api", "API"),
    ]

    MATCH_STATUS_CHOICES = [
        ("unmatched", "Nesusieta"),
        ("auto_matched", "Automatiškai susieta"),
        ("likely_matched", "Galimas atitikimas"),
        ("confirmed", "Patvirtinta vartotojo"),
        ("manually_matched", "Susieta rankiniu būdu"),
        ("deferred", "Atidėta"),
        ("ignored", "Ignoruota"),
        ("classified", "Kategorizuota"),
    ]

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    source = models.CharField("Šaltinis", max_length=20, choices=SOURCE_CHOICES)

    # ---- Данные из банка / провайдера ----
    transaction_date = models.DateField("Operacijos data")
    value_date = models.DateField("Valiutos data", null=True, blank=True)
    doc_number = models.CharField("Dok. nr.", max_length=100, blank=True, default="")
    bank_operation_code = models.CharField(
        "Banko žyma / transakcijos tipas",
        max_length=255,
        blank=True,
        default="",
        help_text="Swedbank: K/MK/TT/M. SEB: TRANSAKCIJOS TIPAS. Luminor: operacijos tipas.",
    )

    counterparty_name = models.CharField(
        "Mokėtojo/gavėjo pavadinimas", max_length=255, blank=True, default="",
    )
    counterparty_name_normalized = models.CharField(max_length=255, blank=True, default="")
    counterparty_code = models.CharField(
        "Įmonės/asmens kodas", max_length=50, blank=True, default="",
    )
    counterparty_account = models.CharField(
        "Sąskaitos nr.", max_length=50, blank=True, default="",
    )

    payment_purpose = models.TextField("Mokėjimo paskirtis", blank=True, default="")
    reference_number = models.CharField("Nuorodos nr.", max_length=255, blank=True, default="")

    amount = models.DecimalField("Suma", max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10, default="EUR")

    # ---- Payment link providers ----
    provider_name = models.CharField(
        "Paslaugų teikėjas", max_length=50, blank=True, default="",
    )
    provider_payment_id = models.CharField(
        "Mokėjimo ID", max_length=255, blank=True, default="",
    )

    # ---- Дедупликация ----
    transaction_hash = models.CharField(max_length=64, unique=True, editable=False)

    # ---- Matching ----
    match_status = models.CharField(
        max_length=20, choices=MATCH_STATUS_CHOICES, default="unmatched",
    )
    match_confidence = models.DecimalField(max_digits=3, decimal_places=2, default=0)
    match_details = models.JSONField(default=dict, blank=True)

    deferred_until = models.DateField(
        "Atidėta iki", null=True, blank=True, db_index=True,
        help_text="Kai data praeina, operacija vėl patenka į „Reikia veiksmų“",
    )

    own_account_key = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_index=True,
    )

    # ---- Категория транзакции ----
    TRANSACTION_CATEGORY_CHOICES = [
        ("", "Nekategorizuota"),
        # ── Auto (per matching) ──
        ("supplier_payment", "Mokėjimas tiekėjui"),
        ("customer_receipt", "Įplauka iš pirkėjo"),
        # ── Auto (per classifier) ──
        ("bank_fee", "Banko mokestis"),
        ("tax_vmi", "VMI mokestis"),
        ("tax_sodra", "Sodra / VSDFV"),
        ("salary", "Darbo užmokestis"),
        ("provider_payout", "Tarpininko išmoka"),
        ("tax_customs", "Muitinės mokestis"),
        # ── Rankinis ──
        ("owner_withdrawal", "Savininko lėšų paėmimas"),
        ("owner_deposit", "Savininko įnašas"),
        ("loan_payment", "Paskolos grąžinimas"),
        ("loan_received", "Gauta paskola"),
        ("refund_received", "Gautas grąžinimas"),
        ("payment_refund", "Mokėjimo grąžinimas"),
        ("payment_reversal", "Mokėjimo atšaukimas"),
        ("chargeback", "Chargeback"),
        ("paypal_card_funding", "PayPal sąskaitos papildymas"),
        ("internal_transfer", "Vidinis pervedimas"),
        ("other_expense", "Kitos sąnaudos"),
        ("manual_dk", "Apdorota rankiniu būdu"),
        ("other_income", "Kitos pajamos"),
        ("shopify_pardavimas", "Shopify pardavimas"),
    ]

    transaction_category = models.CharField(
        "Kategorija",
        max_length=30,
        choices=TRANSACTION_CATEGORY_CHOICES,
        blank=True,
        default="",
    )
    category_account_debit = models.CharField(
        "Debeto sąskaita",
        max_length=20,
        blank=True,
        default="",
        help_text="Sąskaitų plano sąskaita, pvz. 6810 (banko mokesčiai)",
    )
    category_account_credit = models.CharField(
        "Kredito sąskaita",
        max_length=20,
        blank=True,
        default="",
        help_text="Jei tuščia, naudojama banko sąskaita iš IBAN mapping",
    )
    category_rule = models.ForeignKey(
        "BankTransactionRule",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Taisyklė, kuri priskyrė kategoriją automatiškai",
    )
    matched_document_number = models.CharField(
        "Susieto dokumento numeris",
        max_length=100,
        blank=True,
        default="",
        help_text="Užpildoma automatiškai per matching",
    )
    journal_entry = models.ForeignKey(
        "JournalEntry",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Sukurtas DK įrašas",
    )

    allocated_amount = models.DecimalField(
        "Paskirstyta suma", max_digits=12, decimal_places=2, default=0,
    )

    # ---- Валюта → EUR конвертация ----
    amount_eur = models.DecimalField(
        "Suma eurais", max_digits=12, decimal_places=2,
        null=True, blank=True,
        help_text="Konvertuota suma EUR. Jei currency=EUR, lygi amount.",
    )
    exchange_rate = models.DecimalField(
        "Valiutos kursas", max_digits=12, decimal_places=6,
        null=True, blank=True,
        help_text="1 EUR = X valiutos vienetų, pvz. 1.1000 (USD)",
    )
    exchange_rate_date = models.DateField(
        "Valiutos kurso data", null=True, blank=True,
    )
    exchange_fee = models.DecimalField(
        "Valiutos keitimo mokestis", max_digits=12, decimal_places=2,
        default=0,
        help_text="Banko konvertavimo komisinis, EUR",
    )
    fee_amount = models.DecimalField(
        "Komisinis mokestis", max_digits=12, decimal_places=2, default=0,
        help_text="PayPal/banko komisinis operacijos valiuta. Visada teigiamas.",
    )
    fee_amount_eur = models.DecimalField(
        "Komisinis mokestis EUR", max_digits=12, decimal_places=2,
        null=True, blank=True,
        help_text="Komisinis EUR. Jei currency=EUR — lygus fee_amount.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    # Statusai, kuriuose operacija susieta su dokumentu per PaymentAllocation.
    # Tik jiems tikrinamas likutis — classified/deferred neturi aliokacijų.
    ALLOCATION_MATCH_STATUSES = ("auto_matched", "confirmed", "manually_matched")

    @property
    def debt_amount(self):
        """
        Kiek operacijos sumos realiai dengia skolą.
        Mokesčiai (banko/PayPal, valiutos keitimo) nurašomi į 6810,
        jie nėra „nepaskirstytas likutis".
        """
        from decimal import Decimal
        amt = Decimal(str(self.amount or "0"))
        fee = Decimal(str(getattr(self, "fee_amount", 0) or "0"))
        fx_fee = Decimal(str(getattr(self, "exchange_fee", 0) or "0"))
        total_fee = fee + fx_fee
        # Įplauka: mokestis išskaičiuotas IŠ sumos → skola buvo didesnė.
        # Išlaida: mokestis nurašytas PAPILDOMAI → skola buvo mažesnė.
        # Mokesčiai saugomi EUR. Jei operacija kita valiuta — mokestis
        # nurašomas atskirai (EUR), valiutinės sumos jis nekeičia.
        if (self.currency or "EUR").upper() != "EUR":
            return amt

        incoming = getattr(self, "is_incoming", None)
        if incoming is None:
            incoming = self.__class__.__name__.startswith("Incoming")
        return amt + total_fee if incoming else amt - total_fee

    @property
    def unallocated_amount(self):
        return self.debt_amount - self.allocated_amount

    @property
    def is_fully_allocated(self):
        from decimal import Decimal
        return self.unallocated_amount <= Decimal("0.01")

    @property
    def is_partially_allocated(self):
        """Susieta, bet liko nepaskirstyta suma → „Dalinai apdorota"."""
        from decimal import Decimal
        if self.match_status not in self.ALLOCATION_MATCH_STATUSES:
            return False
        if not self.amount or self.amount <= Decimal("0"):
            return False
        return self.unallocated_amount > Decimal("0.01")

    def recalc_allocation_state(self, save=True):
        """
        Perskaičiuoja allocated_amount iš PaymentAllocation.
        Sumuojam operacijos valiuta (effective_amount_txn), nes
        alloc.amount saugomas dokumento valiuta.
        """
        from decimal import Decimal

        total = Decimal("0")
        for a in self.allocations.filter(
            status__in=("auto", "confirmed", "manual"),
        ):
            total += a.effective_amount_txn or Decimal("0")

        self.allocated_amount = total
        if save:
            self.save(update_fields=["allocated_amount", "updated_at"])
        return total

    def compute_hash(self):
        purpose = (self.payment_purpose or "")[:200].strip().lower()
        purpose = " ".join(purpose.split())

        raw = (
            f"{self.user_id}|"
            f"{self.currency}|"
            f"{self.transaction_date.isoformat()}|"
            f"{self.amount}|"
            f"{(self.own_account_key or '').strip().upper()}|"
            f"{(self.doc_number or '').strip()}|"
            f"{(self.reference_number or '').strip()}|"
            f"{self.counterparty_code.strip()}|"
            f"{self.counterparty_account.strip().upper()}|"  # IBAN всегда uppercase
            f"{purpose}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        if not self.transaction_hash:
            self.transaction_hash = self.compute_hash()
        if not self.counterparty_name_normalized and self.counterparty_name:
            self.counterparty_name_normalized = normalize_name(self.counterparty_name)
        super().save(*args, **kwargs)


class IncomingTransaction(BaseTransaction):
    """Входящий платёж — нам заплатили (кредит)."""

    is_incoming = True

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="incoming_transactions",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="incoming_transactions",
    )
    bank_statement = models.ForeignKey(
        BankStatement,
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="incoming_transactions",
    )
    manual_aggregator_provider = models.CharField(
        "Rankiniu būdu pažymėtas agregatorius",
        max_length=32,
        blank=True,
        default="",
        help_text="Jei užpildyta — ši incoming operacija laikoma agregatoriaus išmoka (payout).",
    )

    class Meta:
        ordering = ["-transaction_date", "-id"]
        indexes = [
            models.Index(fields=["user", "-transaction_date"], name="idx_inc_user_date"),
            models.Index(fields=["user", "match_status"], name="idx_inc_user_match"),
            models.Index(fields=["transaction_hash"], name="idx_inc_hash"),
            models.Index(fields=["counterparty_code"], name="idx_inc_cpty_code"),
            models.Index(fields=["company_profile", "match_status"], name="idx_inc_cp_match"),
        ]

    def __str__(self):
        return f"↓ {self.transaction_date} {self.amount} {self.currency} – {self.counterparty_name}"


class OutgoingTransaction(BaseTransaction):
    """Исходящий платёж — мы заплатили (дебет). Потом: matching с ScannedDocument."""

    is_incoming = False

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="outgoing_transactions",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="outgoing_transactions",
    )
    bank_statement = models.ForeignKey(
        BankStatement,
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="outgoing_transactions",
    )

    class Meta:
        ordering = ["-transaction_date", "-id"]
        indexes = [
            models.Index(fields=["user", "-transaction_date"], name="idx_out_user_date"),
            models.Index(fields=["transaction_hash"], name="idx_out_hash"),
            models.Index(fields=["company_profile", "-transaction_date"], name="idx_out_cp_date"),
            models.Index(fields=["company_profile", "match_status"], name="idx_out_cp_match"),
        ]

    def __str__(self):
        return f"↑ {self.transaction_date} {self.amount} {self.currency} – {self.counterparty_name}"


# ────────────────────────────────────────────────────────────
# 3. PaymentAllocation
# ────────────────────────────────────────────────────────────


class PaymentAllocation(models.Model):
    """
    Единый источник правды про оплаты Invoice и Purchase.

    Режимы:
      1. bank_import + incoming_transaction → invoice    (клиент заплатил нам)
      2. bank_import + outgoing_transaction → purchase   (мы заплатили поставщику)
      3. manual → invoice или purchase                   (ручная пометка)
      4. payment_link + incoming_transaction → invoice   (webhook Montonio/Paysera)
      5. provider_payout + incoming_transaction           (агрегированная выплата Stripe/Shopify)
    """

    SOURCE_CHOICES = [
        ("bank_import", "Banko išrašas"),
        ("payment_link", "Mokėjimo nuoroda"),
        ("provider_payout", "Tarpininko išmoka"),
        ("ecommerce", "E-parduotuvė"),
        ("manual", "Rankinis"),
        ("api", "API"),
    ]

    STATUS_CHOICES = [
        ("auto", "Automatinis"),
        ("proposed", "Pasiūlytas"),
        ("confirmed", "Patvirtintas"),
        ("manual", "Rankinis"),
    ]

    KIND_CHOICES = [
        ("document", "Dokumentas"),
        ("advance", "Avansas"),
        ("writeoff", "Nurašymas"),
        ("payroll", "Darbo užmokestis"),
    ]

    # ── Транзакция (одна из двух или null при manual) ───
    incoming_transaction = models.ForeignKey(
        IncomingTransaction,
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="allocations",
    )
    outgoing_transaction = models.ForeignKey(
        OutgoingTransaction,
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="allocations",
    )

    # ── Документ (один из двух) ─────────────────────────
    invoice = models.ForeignKey(
        "Invoice",
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="payment_allocations",
    )
    purchase = models.ForeignKey(
        "Purchase",
        null=True, blank=True,
        on_delete=models.CASCADE,
        related_name="payment_allocations",
    )

    kind = models.CharField(
        "Tipas", max_length=12, choices=KIND_CHOICES, default="document",
    )

    # ── Kontrahentas (privalomas kai kind="advance") ────
    counterparty = models.ForeignKey(
        "Counterparty",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="payment_allocations",
    )
    counterparty_name = models.CharField(max_length=255, blank=True, default="")
    counterparty_code = models.CharField(max_length=100, blank=True, default="")

    source = models.CharField("Šaltinis", max_length=20, choices=SOURCE_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="proposed")

    amount = models.DecimalField("Paskirstyta suma", max_digits=12, decimal_places=2)
    amount_txn = models.DecimalField(
        "Paskirstyta suma operacijos valiuta",
        max_digits=12, decimal_places=2,
        null=True, blank=True,
        help_text="Kiek nurašoma nuo operacijos likučio. Kai valiutos sutampa = amount",
    )
    amount_eur = models.DecimalField(
        "Paskirstyta suma EUR (banko pusė)",
        max_digits=12, decimal_places=2,
        null=True, blank=True,
        help_text="Kiek realiai judėjo banko sąskaitoje, EUR",
    )
    doc_rate = models.DecimalField(
        "Dokumento valiutos kursas",
        max_digits=12, decimal_places=6,
        null=True, blank=True,
        help_text="1 EUR = X dokumento valiutos, dokumento datai. Skolos pusė skaičiuojama juo.",
    )
    payment_date = models.DateField("Mokėjimo data", null=True, blank=True)

    payment_account = models.CharField(
        "Pinigų sąskaita", max_length=20, blank=True, default="",
        help_text="Iš kur sumokėta: 271x bankas, kasa ar kt. Tik rankiniams mokėjimams.",
    )
    needs_account = models.BooleanField(
        "Trūksta pinigų sąskaitos", default=False,
        help_text="Rankinis mokėjimas be nurodytos sąskaitos — DK įrašas dar nesukurtas.",
    )

    confidence = models.DecimalField(
        "Patikimumas", max_digits=3, decimal_places=2, default=0,
    )
    match_reasons = models.JSONField("Atitikimo kriterijai", default=dict, blank=True)

    note = models.TextField("Pastaba", blank=True, default="")

    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    journal_entry = models.ForeignKey(
        "JournalEntry",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="payment_allocations",
        help_text="DK įrašas sukurtas patvirtinus susiejimą",
    )

    payroll_payment = models.ForeignKey(
        "PayrollPayment", null=True, blank=True, on_delete=models.CASCADE, related_name="allocations",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["invoice"], name="idx_pa_invoice"),
            models.Index(fields=["purchase"], name="idx_pa_purchase"),
            models.Index(fields=["incoming_transaction"], name="idx_pa_inc_txn"),
            models.Index(fields=["outgoing_transaction"], name="idx_pa_out_txn"),
            models.Index(fields=["status"], name="idx_pa_status"),
            models.Index(fields=["kind"], name="idx_pa_kind"),
            models.Index(fields=["needs_account"], name="idx_pa_needs_acc"),
        ]
        constraints = [
            # Одна incoming транзакция → одна invoice (не дублировать)
            models.UniqueConstraint(
                fields=["incoming_transaction", "invoice"],
                condition=models.Q(
                    incoming_transaction__isnull=False,
                    invoice__isnull=False,
                ),
                name="uq_allocation_inc_inv",
            ),
            # Одна outgoing транзакция → одна purchase
            models.UniqueConstraint(
                fields=["outgoing_transaction", "purchase"],
                condition=models.Q(
                    outgoing_transaction__isnull=False,
                    purchase__isnull=False,
                ),
                name="uq_allocation_out_purch",
            ),
            # Документ обязателен только для kind="document".
            # advance / writeoff живут без документа.
            models.CheckConstraint(
                condition=(
                    ~models.Q(kind="document")
                    | ~models.Q(invoice__isnull=True, purchase__isnull=True)
                ),
                name="chk_allocation_has_document",
            ),
        ]

    def __str__(self):
        if self.incoming_transaction_id:
            src = f"Inc#{self.incoming_transaction_id}"
        elif self.outgoing_transaction_id:
            src = f"Out#{self.outgoing_transaction_id}"
        else:
            src = "Manual"

        if self.invoice_id:
            doc = f"Inv#{self.invoice_id}"
        elif self.purchase_id:
            doc = f"Purch#{self.purchase_id}"
        elif self.kind == "advance":
            doc = f"Avansas ({self.counterparty_name or '?'})"
        elif self.kind == "writeoff":
            doc = "Nurašymas"
        else:
            doc = "?"

        return f"{src} → {doc} = {self.amount}"

    @property
    def direction(self):
        """incoming / outgoing / manual."""
        if self.incoming_transaction_id:
            return "incoming"
        if self.outgoing_transaction_id:
            return "outgoing"
        return "manual"

    @property
    def effective_amount_txn(self):
        return self.amount_txn if self.amount_txn is not None else self.amount

    @property
    def debt_eur(self):
        """Skolos pusė EUR — dokumento kursu (B variantas)."""
        from decimal import Decimal, ROUND_HALF_UP
        amt = self.amount or Decimal("0")
        if not self.doc_rate or self.doc_rate == 0:
            return amt
        return (amt / self.doc_rate).quantize(Decimal("0.01"), ROUND_HALF_UP)

    @property
    def fx_diff_eur(self):
        """Banko pusė − skolos pusė. Teigiama = kurso nuostolis."""
        from decimal import Decimal
        bank = self.amount_eur if self.amount_eur is not None else self.effective_amount_txn
        return (bank or Decimal("0")) - self.debt_eur

    @property
    def document(self):
        """Возвращает привязанный документ (Invoice или Purchase)."""
        return self.invoice or self.purchase

    @property
    def transaction(self):
        """Возвращает привязанную транзакцию."""
        return self.incoming_transaction or self.outgoing_transaction

    @property
    def effective_payment_date(self):
        if self.payment_date:
            return self.payment_date
        txn = self.transaction
        if txn:
            return txn.transaction_date
        return self.created_at.date() if self.created_at else None
    

class BankTransactionRule(models.Model):
    """
    Пользовательское правило автоматической классификации банковских транзакций.

    Когда юзер вручную классифицирует транзакцию, система предлагает
    создать правило. При следующем импорте правило срабатывает автоматически.
    """

    MATCH_FIELD_CHOICES = [
        ("counterparty_name", "Mokėtojo/gavėjo pavadinimas"),
        ("counterparty_code", "Įmonės kodas"),
        ("tx_type", "Transakcijos tipas"),
        ("purpose_contains", "Mokėjimo paskirtis (ieško teksto)"),
    ]

    MATCH_OPERATOR_CHOICES = [
        ("contains", "Turi tekstą"),
        ("exact", "Tiksliai sutampa"),
        ("starts_with", "Prasideda"),
        ("regex", "Regex"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bank_transaction_rules",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        related_name="bank_transaction_rules",
    )

    name = models.CharField(
        "Pavadinimas",
        max_length=255,
        help_text="Pvz. 'Caffeine kavos pirkimai', 'SEB mėnesio mokestis'",
    )

    # ── Matching kriterijai ─────────────────────────────
    match_field = models.CharField(
        "Palyginimo laukas",
        max_length=30,
        choices=MATCH_FIELD_CHOICES,
    )
    match_operator = models.CharField(
        "Palyginimo tipas",
        max_length=20,
        choices=MATCH_OPERATOR_CHOICES,
        default="contains",
    )
    match_value = models.CharField(
        "Palyginimo reikšmė",
        max_length=500,
        help_text="Pvz. 'CAFFEINE', 'SEB bankas', 'ACMTMDOPFEES'",
    )

    # Opsionaliai можно ограничить по направлению
    direction = models.CharField(
        "Kryptis",
        max_length=10,
        choices=[("", "Visos"), ("debit", "Tik išlaidos"), ("credit", "Tik įplaukos")],
        blank=True,
        default="",
    )

    # ── Результат классификации ─────────────────────────
    category = models.CharField(
        "Kategorija",
        max_length=30,
        choices=BaseTransaction.TRANSACTION_CATEGORY_CHOICES,
    )
    debit_account = models.CharField(
        "Debeto sąskaita",
        max_length=20,
        blank=True,
        default="",
        help_text="Pvz. 6880, 6803, 4481",
    )
    credit_account = models.CharField(
        "Kredito sąskaita",
        max_length=20,
        blank=True,
        default="",
        help_text="Jei tuščia – naudojama banko sąskaita",
    )
    description_template = models.CharField(
        "Aprašymo šablonas",
        max_length=500,
        blank=True,
        default="",
        help_text="Pvz. 'Kava – {counterparty_name}'. Galimi kintamieji: "
                  "{counterparty_name}, {amount}, {date}, {purpose}",
    )

    # ── Prioritetas и статус ────────────────────────────
    priority = models.PositiveIntegerField(
        "Prioritetas",
        default=10,
        help_text="Didesnis = svarbiau. Kai kelios taisyklės tinka – laimi didesnė.",
    )
    is_active = models.BooleanField("Aktyvi", default=True)
    auto_create_je = models.BooleanField(
        "Automatiškai kurti DK įrašą",
        default=True,
        help_text="Jei True – DK įrašas kuriamas automatiškai be patvirtinimo",
    )

    # ── Статистика ──────────────────────────────────────
    times_applied = models.PositiveIntegerField("Panaudota kartų", default=0)
    last_applied_at = models.DateTimeField("Paskutinį kartą", null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "name"]
        verbose_name = "Banko operacijos taisyklė"
        verbose_name_plural = "Banko operacijų taisyklės"
        indexes = [
            models.Index(
                fields=["user", "company_profile", "is_active"],
                name="idx_btr_user_cp_active",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_match_field_display()} {self.match_operator} '{self.match_value}')"

    def matches(self, transaction) -> bool:
        """Проверить, подходит ли транзакция под это правило."""
        # Направление
        if self.direction:
            is_incoming = isinstance(transaction, IncomingTransaction)
            if self.direction == "debit" and is_incoming:
                return False
            if self.direction == "credit" and not is_incoming:
                return False

        # Получаем значение поля
        field_map = {
            "counterparty_name": (transaction.counterparty_name or "").lower(),
            "counterparty_code": (transaction.counterparty_code or "").strip(),
            "tx_type": (transaction.bank_operation_code or ""),
            "purpose_contains": (transaction.payment_purpose or "").lower(),
            "bank_operation_code": (transaction.bank_operation_code or ""),
        }
        field_value = field_map.get(self.match_field, "")
        match_val = self.match_value

        # Сравнение
        if self.match_operator == "contains":
            return match_val.lower() in field_value
        elif self.match_operator == "exact":
            return field_value.lower() == match_val.lower()
        elif self.match_operator == "starts_with":
            return field_value.lower().startswith(match_val.lower())
        elif self.match_operator == "regex":
            try:
                return bool(re.search(match_val, field_value, re.IGNORECASE))
            except re.error:
                return False
        return False

    def render_description(self, transaction) -> str:
        """Сгенерировать описание по шаблону."""
        if not self.description_template:
            return ""
        return self.description_template.format(
            counterparty_name=transaction.counterparty_name or "",
            amount=transaction.amount,
            date=transaction.transaction_date,
            purpose=(transaction.payment_purpose or "")[:100],
        )





class InvSubscription(models.Model):
    """
    Подписка на модуль выставления счетов (Išrašymas).
    Создаётся при регистрации пользователя.
    """
    STATUS_FREE   = "free"
    STATUS_TRIAL  = "trial"
    STATUS_ACTIVE = "active"
    STATUS_CHOICES = [
        (STATUS_FREE,   "Free (basic)"),
        (STATUS_TRIAL,  "Trial"),
        (STATUS_ACTIVE, "Active (paid)"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="inv_subscriptions",
        help_text="Kas užsakė / moka (Stripe customer)",
    )
    company_profile = models.OneToOneField(
        "CompanyProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="inv_subscription",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_FREE,
    )
    trial_used = models.BooleanField(default=False)
    trial_end = models.DateTimeField(null=True, blank=True)
    plan = models.CharField(max_length=50, null=True, blank=True)
    plan_end = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "Inv subscription"
        verbose_name_plural = "Inv subscriptions"

    def __str__(self):
        return f"{self.user.email} — {self.status}"

    def check_and_expire(self):
        """
        Lazy check: если trial/active истёк — переводим в free.
        Вызывается при каждом обращении к статусу.
        Возвращает True если статус изменился.
        """
        changed = False
        now_dt = timezone.now()

        if self.status == self.STATUS_TRIAL and self.trial_end and self.trial_end < now_dt:
            self.status = self.STATUS_FREE
            changed = True

        if self.status == self.STATUS_ACTIVE and self.plan_end and self.plan_end < now_dt:
            self.status = self.STATUS_FREE
            changed = True

        if changed:
            self.save(update_fields=["status"])

        return changed

    def start_trial(self):
        """Активирует 14-дневный trial. Можно только один раз."""
        if self.trial_used or InvSubscription.objects.filter(user=self.user, trial_used=True).exists():
            raise ValueError("Trial already used")
        self.status = self.STATUS_TRIAL
        self.trial_used = True
        self.trial_end = timezone.now() + timedelta(days=14)
        self.save(update_fields=["status", "trial_used", "trial_end"])

    @property
    def days_left(self):
        """Дней до конца trial или платной подписки."""
        end = None
        if self.status == self.STATUS_TRIAL:
            end = self.trial_end
        elif self.status == self.STATUS_ACTIVE:
            end = self.plan_end
        if end:
            delta = (end - timezone.now()).days
            return max(delta, 0)
        return None

    @property
    def show_trial_banner(self):
        """Жёлтый баннер за 3 дня до конца trial."""
        if self.status == self.STATUS_TRIAL and self.days_left is not None:
            return self.days_left <= 3
        return False

    def get_features(self):
        full_access = self.status in (self.STATUS_TRIAL, self.STATUS_ACTIVE)
        return {
            "bank_import": full_access,
            "payment_links": full_access,
            "recurring": full_access,
            "auto_reminders": full_access,
            "watermark": not full_access,
            "export_limit": None if full_access else 10,
            "email_limit": None if full_access else 10,
        }


class InvMonthlyUsage(models.Model):
    """
    Месячные счётчики лимитов free-плана Išrašymas.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="inv_monthly_usages",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="inv_monthly_usages",
    )
    month = models.CharField(
        max_length=7,
        help_text="YYYY-MM format, e.g. 2026-03",
    )
    exported_invoice_ids = models.JSONField(default=list, blank=True)
    emailed_invoice_ids = models.JSONField(default=list, blank=True)

    class Meta:
        unique_together = ("user", "company_profile", "month")
        verbose_name = "Inv monthly usage"
        verbose_name_plural = "Inv monthly usages"

    def __str__(self):
        return f"{self.user.email} — {self.month}"

    @classmethod
    def get_current(cls, user, company_profile_id=None):
        """Получить или создать запись за текущий месяц (по фирме)."""
        current_month = timezone.now().strftime("%Y-%m")
        obj, _ = cls.objects.get_or_create(
            user=user, company_profile_id=company_profile_id, month=current_month,
        )
        return obj

    def can_export(self, invoice_id):
        """Можно ли экспортировать эту фактуру (лимит 10 уникальных)."""
        if invoice_id in self.exported_invoice_ids:
            return True  # повторный экспорт — всегда ок
        return len(self.exported_invoice_ids) < 10

    def record_export(self, invoice_id):
        """Записать экспорт фактуры."""
        if invoice_id not in self.exported_invoice_ids:
            self.exported_invoice_ids.append(invoice_id)
            self.save(update_fields=["exported_invoice_ids"])

    def can_email(self, invoice_id):
        """Можно ли отправить email по этой фактуре (лимит 10 уникальных)."""
        if invoice_id in self.emailed_invoice_ids:
            return True  # повторная отправка той же — ок
        return len(self.emailed_invoice_ids) < 10

    def record_email(self, invoice_id):
        """Записать email-отправку фактуры."""
        if invoice_id not in self.emailed_invoice_ids:
            self.emailed_invoice_ids.append(invoice_id)
            self.save(update_fields=["emailed_invoice_ids"])

    @property
    def exports_used(self):
        return len(self.exported_invoice_ids)

    @property
    def emails_used(self):
        return len(self.emailed_invoice_ids)











from .services.encryption import encrypt_value, decrypt_value
 
# ═══════════════════════════════════════════════════════════
# 1. RivileGamaAPIKey — одна карточка = одна фирма (DB)
# ═══════════════════════════════════════════════════════════
class RivileGamaAPIKey(models.Model):
    """
    Один API ключ Rivile GAMA = одна база данных = одна фирма клиента.
    Бухгалтер, ведущий несколько фирм, создаёт несколько карточек.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="rivile_gama_api_keys",
    )
 
    # Описание
    label = models.CharField(
        "Pavadinimas",
        max_length=150,
        blank=True,
        help_text="Pvz. 'UAB Mano Įmonė' — laisvos formos pavadinimas",
    )
    company_code = models.CharField(
        "Įmonės kodas",
        max_length=50,
        help_text="Unikalus įmonės kodas, pvz. 123456789",
    )
 
    # API ключ (зашифрованный)
    api_key_encrypted = models.TextField(
        "API raktas (šifruotas)",
        help_text="Fernet-encrypted API key",
    )
    key_suffix = models.CharField(
        "Rakto pabaiga",
        max_length=8,
        blank=True,
        help_text="Paskutiniai 4 simboliai rodymui UI",
    )
 
    # Состояние
    is_active = models.BooleanField("Aktyvus", default=True)
    verified_at = models.DateTimeField("Patikrinimo laikas", null=True, blank=True)
    last_ok = models.BooleanField("Paskutinis patikrinimas OK", null=True, blank=True)
    last_error = models.TextField("Paskutinė klaida", blank=True)
 
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
 
    class Meta:
        verbose_name = "Rivile GAMA API raktas"
        verbose_name_plural = "Rivile GAMA API raktai"
        unique_together = ("user", "company_code")
        ordering = ["created_at"]
 
    def __str__(self):
        return f"{self.label or self.company_code} (****{self.key_suffix})"
 
    # ─── Работа с ключом ───
 
    def set_api_key(self, raw_key: str):
        self.api_key_encrypted = encrypt_value(raw_key)
        self.key_suffix = raw_key[-4:] if len(raw_key) >= 4 else raw_key

    def get_api_key(self) -> str:
        return decrypt_value(self.api_key_encrypted)
    
 
    def mark_verified(self, success: bool, error: str = ""):
        """Обновляет статус проверки ключа."""
        self.verified_at = timezone.now()
        self.last_ok = success
        self.last_error = error if not success else ""
        self.save(update_fields=["verified_at", "last_ok", "last_error", "updated_at"])
 
 
# ═══════════════════════════════════════════════════════════
# 2. RivileAPIRefLog — лог запросов к справочникам
# ═══════════════════════════════════════════════════════════
class RivileAPIRefLog(models.Model):
    """
    Лог каждого запроса к справочникам Rivile GAMA API.
    Привязан к конкретной карточке API ключа (= конкретная фирма).
 
    Используется для:
      - Отладки ошибок
      - Будущей оптимизации (пропуск уже отправленных записей)
    """
    api_key = models.ForeignKey(
        "APIProviderKey",
        on_delete=models.CASCADE,
        related_name="ref_logs",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
    )
 
    session = models.CharField(
        "Eksporto sesija",
        max_length=64,
        blank=True,
        db_index=True,
        help_text="Session ID пачки экспорта",
    )
 
    method = models.CharField(
        "API metodas",
        max_length=30,
        help_text="EDIT_N08_FULL / EDIT_N17 / EDIT_N25",
    )
    entity_code = models.CharField(
        "Objekto kodas",
        max_length=50,
        help_text="N08_KODAS_KS / N17_KODAS_PS / N25_KODAS_BS",
    )
 
    # Результат
    STATUS_CHOICES = [
        ("Success", "Success"),
        ("Error", "Error"),
        ("Duplicate", "Duplicate"),
    ]
    status = models.CharField("Statusas", max_length=20, choices=STATUS_CHOICES)
    http_status = models.IntegerField("HTTP statusas", default=0)
    error_code = models.CharField("Klaidos kodas", max_length=20, blank=True)
    error_message = models.TextField("Klaidos pranešimas", blank=True)
    raw_response = models.TextField("Atsakymas (raw)", blank=True)
 
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
 
    class Meta:
        verbose_name = "Rivile API ref log"
        verbose_name_plural = "Rivile API ref logs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["api_key", "method", "entity_code"],
                name="idx_riv_ref_mth_code",
            ),
            models.Index(
                fields=["api_key", "method", "status"],
                name="idx_riv_ref_mth_stat",
            ),
        ]
 
    def __str__(self):
        return f"{self.method} {self.entity_code} → {self.status}"



import json
from .services.encryption import encrypt_value, decrypt_value


class APIProviderKey(models.Model):
    """
    Универсальный API ключ для любого провайдера (Rivile GAMA API, Dineta, Optimum).
    Один ключ = одна фирма (или __all__ для всех, или __israsymas__ для Išrašymas).
    """
    PROVIDER_CHOICES = [
        ("rivile_gama_api", "Rivile GAMA API"),
        ("dineta", "Dineta"),
        ("optimum", "Optimum"),
        ("site_pro_api", "Site.pro"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="api_provider_keys",
    )
    provider = models.CharField(
        "Teikėjas",
        max_length=30,
        choices=PROVIDER_CHOICES,
    )

    label = models.CharField(
        "Pavadinimas",
        max_length=150,
        blank=True,
    )
    company_code = models.CharField(
        "Įmonės kodas",
        max_length=50,
        help_text="Įmonės kodas, '__all__' visoms, '__israsymas__' išrašymui",
    )

    # Зашифрованные credentials (JSON)
    # rivile_gama_api: {"api_key": "..."}
    # dineta: {"url": "...", "username": "...", "password": "..."}
    # optimum: {"api_key": "..."}
    credentials_encrypted = models.TextField(
        "Prisijungimo duomenys (šifruoti)",
    )
    key_suffix = models.CharField(
        "Rakto pabaiga",
        max_length=8,
        blank=True,
        help_text="Paskutiniai 4 simboliai rodymui UI",
    )

    is_active = models.BooleanField("Aktyvus", default=True)
    use_for_all = models.BooleanField(
        "Naudoti visoms įmonėms",
        default=False,
        help_text="Jei True, šis raktas naudojamas kai nėra specifinio rakto įmonei",
    )
    verified_at = models.DateTimeField("Patikrinimo laikas", null=True, blank=True)
    last_ok = models.BooleanField("Paskutinis patikrinimas OK", null=True, blank=True)
    last_error = models.TextField("Paskutinė klaida", blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "API provider key"
        verbose_name_plural = "API provider keys"
        unique_together = ("user", "provider", "company_code")
        ordering = ["provider", "created_at"]

    def __str__(self):
        return f"{self.get_provider_display()} | {self.label or self.company_code} (****{self.key_suffix})"

    # ─── Credentials ───

    def set_credentials(self, creds: dict):
        """Шифрует и сохраняет credentials dict."""
        raw = json.dumps(creds, ensure_ascii=False)
        self.credentials_encrypted = encrypt_value(raw)
        # key_suffix из основного ключа
        main_key = creds.get("api_key") or creds.get("password") or ""
        self.key_suffix = main_key[-4:] if len(main_key) >= 4 else main_key

    def get_credentials(self) -> dict:
        """Расшифровывает и возвращает credentials dict."""
        raw = decrypt_value(self.credentials_encrypted)
        return json.loads(raw)

    # ─── Convenience для обратной совместимости с Rivile GAMA API ───

    def get_api_key(self) -> str:
        """Для rivile_gama_api и optimum."""
        return self.get_credentials().get("api_key", "")

    def set_api_key(self, raw_key: str):
        """Для rivile_gama_api и optimum."""
        self.set_credentials({"api_key": raw_key})

    def mark_verified(self, success: bool, error: str = ""):
        self.verified_at = timezone.now()
        self.last_ok = success
        self.last_error = error if not success else ""
        self.save(update_fields=["verified_at", "last_ok", "last_error", "updated_at"])






"""
Обновлённая модель ScannedWaybill — 38 доменных полей для oro važtaraštis.
Заменяет предыдущую версию в models.py.
"""
import uuid
import logging
from decimal import Decimal

from django.conf import settings
from django.db import models

logger = logging.getLogger("docscanner_app")

WAYBILL_CREDIT_COST = Decimal("1.30")


def waybill_upload_path(instance, filename):
    return f"waybills/{instance.user.id}/{filename}"


# ============================================================
# Upload infrastruktūra (bez izmaiņām)
# ============================================================

class WaybillUploadSession(models.Model):
    STAGES = [
        ("uploading", "uploading"),
        ("credit_check", "credit_check"),
        ("queued", "queued"),
        ("processing", "processing"),
        ("done", "done"),
        ("blocked", "blocked"),
        ("failed", "failed"),
    ]

    ARCHIVE_FORMATS = [
        ("", "None"),
        ("zip", "ZIP"),
        ("rar", "RAR"),
        ("7z", "7Z"),
        ("tar", "TAR"),
        ("tar.gz", "TAR.GZ"),
        ("tar.bz2", "TAR.BZ2"),
        ("tar.xz", "TAR.XZ"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="waybill_upload_sessions",
    )
    scan_type = models.CharField(max_length=32, default="detaliai", db_index=True)
    stage = models.CharField(max_length=32, choices=STAGES, default="uploading", db_index=True)

    client_total_files = models.PositiveIntegerField(default=0)
    uploaded_files = models.PositiveIntegerField(default=0)
    uploaded_bytes = models.BigIntegerField(default=0)

    expected_items = models.PositiveIntegerField(default=0)
    actual_items = models.PositiveIntegerField(default=0)
    processed_items = models.PositiveIntegerField(default=0)
    done_items = models.PositiveIntegerField(default=0)
    failed_items = models.PositiveIntegerField(default=0)

    pending_archives = models.PositiveIntegerField(default=0)
    archive_formats = models.JSONField(default=list, blank=True)
    error_message = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    reserved_credits = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    reserved_items = models.PositiveIntegerField(default=0)

    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    multi_doc = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["user", "stage"]),
            models.Index(fields=["created_at"]),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"WaybillUploadSession({self.id}) user={self.user_id} stage={self.stage}"


class WaybillChunkedUpload(models.Model):
    STATUS = [
        ("uploading", "uploading"),
        ("complete", "complete"),
        ("failed", "failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="waybill_chunked_uploads",
    )
    session = models.ForeignKey(
        WaybillUploadSession, on_delete=models.CASCADE, related_name="chunked_uploads",
    )
    filename = models.CharField(max_length=255)
    total_size = models.BigIntegerField()
    chunk_size = models.IntegerField()
    total_chunks = models.IntegerField()
    received = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="uploading")
    tmp_path = models.TextField(blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["session", "status"]),
        ]


# ============================================================
# ScannedWaybill — основная модель
# ============================================================

class ScannedWaybill(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Tikrinami'),
        ('processing', 'Vykdomi'),
        ('completed', 'Atlikti (Neeksportuoti)'),
        ('rejected', 'Atmesti'),
        ('exported', 'Atlikti (Eksportuoti)'),
    ]

    PAYMENT_TYPE_CHOICES = [
        ('invoice', 'Invoice'),
        ('fuelling_card', 'Fuelling card'),
        ('cash', 'Cash'),
        ('credit_card', 'Credit card'),
        ('other', 'Other'),
    ]

    FLIGHT_NATURE_CHOICES = [
        ('commercial', 'Commercial'),
        ('private', 'Private'),
        ('other', 'Other'),
    ]

    # ===== Infrastruktūra =====
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    file = models.FileField(upload_to=waybill_upload_path)
    original_filename = models.CharField(max_length=255)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='processing')
    error_message = models.TextField(blank=True, null=True)
    preview_url = models.URLField(blank=True, null=True)

    # ===== OCR / JSON =====
    raw_text = models.TextField(blank=True, null=True)
    glued_raw_text = models.TextField(blank=True, null=True)
    gpt_raw_json = models.JSONField(blank=True, null=True)
    structured_json = models.JSONField(blank=True, null=True)
    enhanced_ocr_text = models.TextField(blank=True, null=True)
    enhanced_ocr_source = models.CharField(max_length=50, blank=True, null=True)

    # ========================================================
    # DOKUMENTO DUOMENYS (6)
    # ========================================================
    airport = models.CharField(
        "Oro uostas", max_length=100, blank=True, null=True,
        help_text="pvz. KUN / Kaunas",
    )
    document_number = models.CharField(
        "Važtaraščio numeris", max_length=100, blank=True, null=True,
    )
    document_date = models.DateField(
        "Važtaraščio data", blank=True, null=True,
    )
    payment_type = models.CharField(
        "Mokėjimo būdas", max_length=50, choices=PAYMENT_TYPE_CHOICES,
        blank=True, null=True,
    )
    delivery_receipt = models.BooleanField(
        "Delivery receipt (kurai užpilti)", null=True, blank=True, default=None,
    )
    defuelling_receipt = models.BooleanField(
        "Defuelling receipt (kurai išpilti)", null=True, blank=True, default=None,
    )

    # ========================================================
    # PIRKĖJAS / CUSTOMER (6)
    # ========================================================
    buyer_iata_code = models.CharField(
        "IATA kodas", max_length=10, blank=True, null=True,
    )
    buyer_name = models.CharField(
        "Pirkėjo pavadinimas", max_length=256, blank=True, null=True,
    )
    buyer_address = models.CharField(
        "Pirkėjo adresas", max_length=256, blank=True, null=True,
    )
    buyer_vat_code = models.CharField(
        "PVM kodas", max_length=50, blank=True, null=True,
    )
    buyer_remark_half_income = models.BooleanField(
        "Half income from transportation", null=True, blank=True, default=None,
    )
    buyer_remark_other = models.TextField(
        "Kitos pastabos", blank=True, null=True,
    )

    # ========================================================
    # ORLAIVIS IR SKRYDIS (4)
    # ========================================================
    aircraft_type = models.CharField(
        "Orlaivio tipas", max_length=50, blank=True, null=True,
    )
    flight_type = models.CharField(
        "Tipas", max_length=20, blank=True, null=True,
    )
    outside_eu = models.BooleanField(
        "Už ES ribų", null=True, blank=True, default=None,
    )
    flight_nature = models.CharField(
        "Skrydžio pobūdis", max_length=50, choices=FLIGHT_NATURE_CHOICES,
        blank=True, null=True,
    )

    # ========================================================
    # LAIKAS (5) - saugomos kaip CharField nes tai laiko reikšmės be datos
    # ========================================================
    time_departure = models.CharField("Departure", max_length=20, blank=True, null=True)
    time_arrival = models.CharField("Arrival", max_length=20, blank=True, null=True)
    time_start = models.CharField("Start", max_length=20, blank=True, null=True)
    time_finish = models.CharField("Finish", max_length=20, blank=True, null=True)
    time_return = models.CharField("Return", max_length=20, blank=True, null=True)

    # ========================================================
    # MARŠRUTAS (6)
    # ========================================================
    from_city = models.CharField(
        "Iš (miestas)", max_length=100, blank=True, null=True,
    )
    from_airport_code = models.CharField(
        "Iš (oro uosto kodas)", max_length=10, blank=True, null=True,
    )
    from_country_iso = models.CharField(
        "Iš (šalis ISO)", max_length=2, blank=True, null=True,
    )
    to_city = models.CharField(
        "Į (miestas)", max_length=100, blank=True, null=True,
    )
    to_airport_code = models.CharField(
        "Į (oro uosto kodas)", max_length=10, blank=True, null=True,
    )
    to_country_iso = models.CharField(
        "Į (šalis ISO)", max_length=2, blank=True, null=True,
    )

    # ========================================================
    # SKAITIKLIAI / READINGS (4)
    # ========================================================
    refueller_number = models.CharField(
        "Autocisternos numeris", max_length=50, blank=True, null=True,
    )
    reading_before = models.DecimalField(
        "Prieš užpildymą", max_digits=12, decimal_places=2, blank=True, null=True,
    )
    reading_after = models.DecimalField(
        "Po užpildymo", max_digits=12, decimal_places=2, blank=True, null=True,
    )
    reading_difference = models.DecimalField(
        "Skirtumas", max_digits=12, decimal_places=2, blank=True, null=True,
    )

    # ========================================================
    # OPERATORIUS (1)
    # ========================================================
    company_representative = models.CharField(
        "Operatorius / atstovas", max_length=140, blank=True, null=True,
    )

    # ========================================================
    # DEGALŲ MATAVIMAI - FAKTINIS (4)
    # ========================================================
    density_observed = models.DecimalField(
        "Tankis (faktinis)", max_digits=6, decimal_places=4, blank=True, null=True,
    )
    temperature_observed = models.DecimalField(
        "Temperatūra °C (faktinė)", max_digits=5, decimal_places=1, blank=True, null=True,
    )
    quantity_liters_observed = models.DecimalField(
        "Litrai (faktinis)", max_digits=13, decimal_places=3, blank=True, null=True,
    )
    quantity_kg_observed = models.DecimalField(
        "Kilogramai (faktinis)", max_digits=13, decimal_places=3, blank=True, null=True,
    )

    # ========================================================
    # DEGALŲ MATAVIMAI - STANDARTINIS +15°C (3)
    # ========================================================
    density_standard = models.DecimalField(
        "Tankis (+15°C)", max_digits=6, decimal_places=4, blank=True, null=True,
    )
    temperature_standard = models.DecimalField(
        "Temperatūra °C (+15°C)", max_digits=5, decimal_places=1, blank=True, null=True,
    )
    quantity_liters_standard = models.DecimalField(
        "Litrai (+15°C)", max_digits=13, decimal_places=3, blank=True, null=True,
    )

    # ========================================================
    # UPLOAD INFRASTRUKTŪRA
    # ========================================================
    upload_session = models.ForeignKey(
        WaybillUploadSession, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="waybills",
    )
    counted_in_session = models.BooleanField(default=False)
    uploaded_size_bytes = models.BigIntegerField(default=0)

    is_archive_container = models.BooleanField(default=False)
    archive_file_count = models.PositiveIntegerField(default=0)

    parent_document = models.ForeignKey(
        "self", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="children",
    )
    upload_batch_index = models.PositiveIntegerField(null=True, blank=True)

    is_multi_doc_container = models.BooleanField(default=False)
    source_pages = models.JSONField(null=True, blank=True)
    pre_extracted_ocr_text = models.TextField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "-uploaded_at"], name="idx_wb_user_uploaded_desc"),
            models.Index(fields=["user", "status", "-uploaded_at"], name="idx_wb_user_status_uploaded"),
            models.Index(fields=["user", "buyer_name"], name="idx_wb_user_buyer"),
            models.Index(fields=["upload_session"]),
            models.Index(fields=["parent_document"]),
        ]

    def __str__(self):
        return f"Važtaraštis {self.document_number or '-'} ({self.user.email})"



# ─── Newsletter Campaign ───────────────────────────────────
class NewsletterCampaign(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Juodraštis"
        SENDING = "sending", "Siunčiama"
        PAUSED = "paused", "Pristabdyta"
        DONE = "done", "Baigta"
        FAILED = "failed", "Klaida"

    subject = models.CharField(max_length=255)
    body = models.TextField()
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True,
    )
    sender = models.ForeignKey(
        "CustomUser", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="newsletter_campaigns",
    )
    exclude_user_ids = models.JSONField(default=list, blank=True)
    registration_sources = models.JSONField(default=list, blank=True)
    batch_size = models.PositiveIntegerField(default=190)
    total_recipients = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    celery_task_id = models.CharField(max_length=255, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Campaign #{self.pk} — {self.subject[:50]}"


class NewsletterRecipient(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Laukia"
        SENT = "sent", "Išsiųsta"
        FAILED = "failed", "Klaida"

    campaign = models.ForeignKey(
        NewsletterCampaign, on_delete=models.CASCADE, related_name="recipients",
    )
    user = models.ForeignKey(
        "CustomUser", on_delete=models.SET_NULL, null=True, blank=True,
    )
    email = models.EmailField()
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True,
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["campaign", "status"]),
        ]

    def __str__(self):
        return f"{self.email} — {self.status}"
# END ─── Newsletter Campaign ──────────────────────────────


# ========================================================
# Pirkimai
# ========================================================

class Purchase(models.Model):
    """
    Pirkimo dokumentas — įeinanti SF iš tiekėjo.
    Sukuriamas perkėlus dokumentą iš skaitmenizavimo į apskaitą.
    """

    STATUS_CHOICES = [
        ("new", "Naujas"),
        ("accounted", "Užpajamuotas"),
    ]

    PAYMENT_STATUS_CHOICES = [
        ("unpaid", "Neapmokėta"),
        ("partially_paid", "Dalinai apmokėta"),
        ("paid", "Apmokėta"),
    ]

    # ── Связи ───────────────────────────────────────────
    user = models.ForeignKey(
        "CustomUser",
        on_delete=models.CASCADE,
        related_name="purchases",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        related_name="purchases",
    )
    scanned_document = models.ForeignKey(
        "ScannedDocument",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="purchases_from_scan",
        help_text="Negalima ištrinti skaitmenizuoto dok. kol jis priskirtas pirkimams",
    )

    # ── Statusas ────────────────────────────────────────
    status = models.CharField(
        "Dokumento statusas",
        max_length=16,
        choices=STATUS_CHOICES,
        default="new",
    )
    exported = models.BooleanField("Eksportuota", default=False)
    exported_at = models.DateTimeField("Eksportavimo data", null=True, blank=True)

    # ── Mokėjimo statusas ───────────────────────────────
    payment_status = models.CharField(
        "Mokėjimo statusas",
        max_length=16,
        choices=PAYMENT_STATUS_CHOICES,
        default="unpaid",
    )
    paid_amount = models.DecimalField(
        "Apmokėta suma",
        max_digits=12,
        decimal_places=4,
        default=0,
        null=True,
        blank=True,
    )
    last_payment_date = models.DateField(
        "Paskutinio mokėjimo data",
        null=True,
        blank=True,
    )

    # ── Periodas ir korespondencijos ────────────────────
    period = models.DateField(
        "Apskaitos periodas",
        null=True,
        blank=True,
        help_text="Mėnesio pirma diena, pvz. 2026-01-01",
    )
    debeto_saskaita = models.CharField(
        "Debeto sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 2014 (prekės), 6001 (sąnaudos)",
    )
    kredito_saskaita = models.CharField(
        "Kredito sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 443 (tiekėjų skolos)",
    )
    pvm_saskaita = models.CharField(
        "PVM sąskaita",
        max_length=20,
        blank=True,
        null=True,
        help_text="Pvz. 2492 (pirkimo PVM)",
    )
    kor_balanced = models.BooleanField(null=True, blank=True, default=None)


    # ── Dokumento duomenys (kopija iš ScannedDocument) ──
    document_type = models.CharField(max_length=100, blank=True, null=True)
    is_credit_invoice = models.BooleanField(null=True, blank=True, default=None)
    is_debit_invoice = models.BooleanField(null=True, blank=True, default=None)

    document_series = models.CharField(max_length=50, blank=True, null=True)
    document_number = models.CharField(max_length=100, blank=True, null=True)
    invoice_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    operation_date = models.DateField(null=True, blank=True)

    # ── Seller (tiekėjas) ───────────────────────────────
    seller_counterparty = models.ForeignKey(
        "Counterparty",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchases_as_seller",
    )
    seller_name = models.CharField(max_length=255, blank=True, null=True)
    seller_name_normalized = models.CharField(max_length=255, blank=True, default="")
    seller_id = models.CharField("Įmonės kodas", max_length=100, blank=True, null=True)
    seller_vat_code = models.CharField(max_length=50, blank=True, null=True)
    seller_address = models.CharField(max_length=255, blank=True, null=True)
    seller_country = models.CharField(max_length=50, blank=True, null=True)
    seller_country_iso = models.CharField(max_length=10, blank=True, null=True)
    seller_iban = models.CharField(max_length=255, blank=True, null=True)
    seller_is_person = models.BooleanField(null=True, blank=True)
    seller_vat_val = models.CharField(max_length=20, blank=True, null=True)

    # ── Buyer (mes / mūsų įmonė) ───────────────────────
    buyer_name = models.CharField(max_length=255, blank=True, null=True)
    buyer_name_normalized = models.CharField(max_length=255, blank=True, default="")
    buyer_id = models.CharField("Įmonės kodas", max_length=100, blank=True, null=True)
    buyer_vat_code = models.CharField(max_length=50, blank=True, null=True)
    buyer_address = models.CharField(max_length=255, blank=True, null=True)
    buyer_country = models.CharField(max_length=50, blank=True, null=True)
    buyer_country_iso = models.CharField(max_length=10, blank=True, null=True)
    buyer_iban = models.CharField(max_length=255, blank=True, null=True)
    buyer_is_person = models.BooleanField(null=True, blank=True)

    # ── Sumos ───────────────────────────────────────────
    currency = models.CharField(max_length=20, blank=True, null=True)
    amount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    vat_amount = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    amount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    invoice_discount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    invoice_discount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    separate_vat = models.BooleanField(null=True, blank=True)
    doc_96_str = models.BooleanField(null=True, blank=True)
    scan_type = models.CharField(max_length=32, blank=True, null=True)
    order_number = models.CharField(max_length=100, blank=True, null=True)
    paid_by_cash = models.BooleanField(blank=True, null=True)
    is_long_term_asset_candidate = models.BooleanField(default=False)
    suggested_asset_type = models.CharField(max_length=50, blank=True, default="")

    # ── iSAF ────────────────────────────────────────────
    pirkimas_pardavimas = models.CharField(max_length=20, default="pirkimas")
    report_to_isaf = models.BooleanField(null=True, blank=True)
    document_type_code = models.CharField(max_length=50, blank=True, null=True)
    ready_for_export = models.BooleanField(null=True, blank=True, default=None)
    math_validation_passed = models.BooleanField(null=True, blank=True, default=None)

    # ── Autocomplete / eksporto laukai ──────────────────
    prekes_kodas = models.CharField(max_length=128, blank=True, null=True)
    prekes_pavadinimas = models.CharField(max_length=255, blank=True, null=True)
    preke_paslauga = models.CharField(max_length=12, blank=True, null=True)

    pvm_kodas = models.CharField(max_length=128, blank=True, null=True)

    # ── Pastabos ────────────────────────────────────────
    notes = models.TextField(blank=True, null=True)

    # ── Laikai ──────────────────────────────────────────
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Pirkimo dokumentas"
        verbose_name_plural = "Pirkimo dokumentai"
        indexes = [
            models.Index(
                fields=["company_profile", "-created_at"],
                name="idx_purchase_profile",
            ),
            models.Index(
                fields=["user", "-created_at"],
                name="idx_purchase_user",
            ),
            models.Index(
                fields=["scanned_document"],
                name="idx_purchase_scan",
            ),
            models.Index(
                fields=["user", "seller_name_normalized"],
                name="idx_purchase_seller_norm",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["scanned_document", "company_profile"],
                name="unique_purchase_scan_per_company",
            ),
        ]

    def __str__(self):
        return (
            f"Pirkimas {self.document_series or ''}"
            f"{self.document_number or ''}"
            f" — {self.seller_name or '?'}"
        )

    def save(self, *args, **kwargs):
        if self.seller_name:
            self.seller_name_normalized = self.seller_name.strip().upper()
        if self.buyer_name:
            self.buyer_name_normalized = self.buyer_name.strip().upper()
        super().save(*args, **kwargs)

    def recalc_payment_status(self):
        from decimal import Decimal

        total = abs(self.amount_with_vat or Decimal("0"))
        paid = abs(self.paid_amount or Decimal("0"))
        tolerance = Decimal("0.009")

        if total > 0 and paid >= total - tolerance:
            self.payment_status = "paid"
        elif paid > Decimal("0"):
            self.payment_status = "partially_paid"
        else:
            self.payment_status = "unpaid"

        self.save(update_fields=[
            "payment_status", "paid_amount",
            "last_payment_date", "updated_at",
        ])

    @property
    def remaining_doc_currency(self):
        """Likutis dokumento valiuta (skolą gesinam valiuta, ne eurais)."""
        from decimal import Decimal
        total = abs(self.amount_with_vat or Decimal("0"))
        paid = abs(self.paid_amount or Decimal("0"))
        return max(total - paid, Decimal("0"))

    def recalc_from_allocations(self):
        """Perskaičiuoti paid_amount iš PaymentAllocation."""
        from decimal import Decimal
        from django.db.models import Sum

        total_paid = self.payment_allocations.filter(
            status__in=("auto", "confirmed", "manual"),
        ).aggregate(
            total=Sum("amount"),
        )["total"] or Decimal("0")

        self.paid_amount = total_paid

        last_alloc = self.payment_allocations.filter(
            status__in=("auto", "confirmed", "manual"),
        ).order_by("-payment_date").first()
        if last_alloc:
            self.last_payment_date = last_alloc.effective_payment_date

        self.recalc_payment_status()


class PurchaseLine(models.Model):
    """
    Pirkimo eilutė — kopiruojama iš LineItem perkėlimo metu.
    Papildomai turi korespondencijos laukus.
    """

    purchase = models.ForeignKey(
        Purchase,
        on_delete=models.CASCADE,
        related_name="line_items",
    )
    source_line_item = models.ForeignKey(
        "LineItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="purchase_lines",
    )

    # ── Prekės duomenys ─────────────────────────────────
    prekes_kodas = models.CharField(max_length=128, blank=True, null=True)
    prekes_barkodas = models.CharField(max_length=128, blank=True, null=True)
    prekes_pavadinimas = models.CharField(max_length=255, blank=True, null=True)
    preke_paslauga = models.CharField(max_length=12, blank=True, null=True)

    unit = models.CharField(max_length=50, blank=True, null=True)
    quantity = models.DecimalField(max_digits=15, decimal_places=5, null=True, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    vat_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    total = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)

    discount_with_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    discount_wo_vat = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)

    is_long_term_asset_candidate = models.BooleanField(default=False)
    suggested_asset_type = models.CharField(max_length=50, blank=True, default="")

    pvm_kodas = models.CharField(max_length=128, blank=True, null=True)

    # ── Per-line korespondencija ────────────────────────
    debeto_saskaita = models.CharField(
        "Debeto sąskaita",
        max_length=20,
        blank=True,
        null=True,
    )
    kredito_saskaita = models.CharField(
        "Kredito sąskaita",
        max_length=20,
        blank=True,
        null=True,
    )
    pvm_saskaita = models.CharField(
        "PVM sąskaita",
        max_length=20,
        blank=True,
        null=True,
    )

    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name = "Pirkimo eilutė"
        verbose_name_plural = "Pirkimo eilutės"

    def __str__(self):
        return f"{self.prekes_pavadinimas or ''} x{self.quantity or ''}"

    @property
    def effective_debeto(self):
        return self.debeto_saskaita or self.purchase.debeto_saskaita

    @property
    def effective_kredito(self):
        return self.kredito_saskaita or self.purchase.kredito_saskaita

    @property
    def effective_pvm(self):
        return self.pvm_saskaita or self.purchase.pvm_saskaita

# ========================================================
# END - Pirkimai
# ========================================================

# ========================================================
# DK
# ========================================================

class JournalEntry(models.Model):
    SOURCE_PURCHASE = "purchase"
    SOURCE_SALE = "sale"
    SOURCE_BANK = "bank"
    SOURCE_MANUAL = "manual"
    SOURCE_OPENING = "opening"
    SOURCE_FIXED_ASSET = "fixed_asset"
    SOURCE_PAYROLL = "payroll"
    SOURCE_CHOICES = [
        (SOURCE_PURCHASE, "Pirkimas"),
        (SOURCE_SALE, "Pardavimas"),
        (SOURCE_BANK, "Bankas"),
        (SOURCE_MANUAL, "Rankinis"),
        (SOURCE_OPENING, "Pradiniai likučiai"),
        (SOURCE_FIXED_ASSET, "Ilgalaikis turtas"),
        (SOURCE_PAYROLL, "Darbo užmokestis"),
    ]

    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_NEEDS_REVIEW = "needs_review"
    STATUS_UNBALANCED = "unbalanced"
    STATUS_VOID = "void"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Juodraštis"),
        (STATUS_POSTED, "Užregistruotas"),
        (STATUS_NEEDS_REVIEW, "Reikia peržiūros"),
        (STATUS_UNBALANCED, "Nesubalansuotas"),
        (STATUS_VOID, "Anuliuotas"),
    ]

    # ── Связи ───────────────────────────────────────────
    user = models.ForeignKey(
        "CustomUser",
        on_delete=models.CASCADE,
        related_name="journal_entries",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile",
        on_delete=models.CASCADE,
        related_name="journal_entries",
    )

    # ── Источник ────────────────────────────────────────
    source_type = models.CharField(
        "Šaltinio tipas",
        max_length=12,
        choices=SOURCE_CHOICES,
    )
    purchase = models.ForeignKey(
        "Purchase",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="journal_entries",
    )
    invoice = models.ForeignKey(
        "Invoice",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="journal_entries",
    )
    # BankTransaction FK добавим позже

    # ── Даты ────────────────────────────────────────────
    entry_date = models.DateField(
        "Įrašo data",
        help_text="Operacijos data (pvz. SF data arba mokėjimo data)",
    )
    period = models.DateField(
        "Periodas",
        help_text="Mėnesio pirma diena, pvz. 2026-01-01",
    )

    # ── Dokumento info (denormalizuota, greitesnei paieškai) ──
    document_number = models.CharField(
        "Dokumento nr.",
        max_length=100,
        blank=True,
        null=True,
    )
    counterparty_name = models.CharField(
        "Kontrahentas",
        max_length=255,
        blank=True,
        null=True,
    )
    counterparty_code = models.CharField(
        "Kontrahento kodas",
        max_length=50,
        blank=True,
        null=True,
    )
    counterparty_vat_code = models.CharField(
        "Kontrahento PVM kodas",
        max_length=32,
        blank=True,
        default="",
    )
    description = models.CharField(
        "Aprašymas",
        max_length=255,
        blank=True,
        null=True,
    )

    # ── Statusas ir sumos ──────────────────────────────
    status = models.CharField(
        "Statusas",
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
    )
    total_debit = models.DecimalField(
        "Debeto suma",
        max_digits=14,
        decimal_places=4,
        default=0,
    )
    total_credit = models.DecimalField(
        "Kredito suma",
        max_digits=14,
        decimal_places=4,
        default=0,
    )
    difference = models.DecimalField(
        "Skirtumas (D − K)",
        max_digits=14,
        decimal_places=4,
        default=0,
    )
    currency = models.CharField(
        "Valiuta",
        max_length=10,
        default="EUR",
    )

    original_amount = models.DecimalField(
        "Originali suma", max_digits=12, decimal_places=2,
        null=True, blank=True,
    )
    original_currency = models.CharField(
        "Originali valiuta", max_length=10, blank=True, default="",
    )
    exchange_rate = models.DecimalField(
        "Valiutos kursas", max_digits=12, decimal_places=6,
        null=True, blank=True,
    )
    exchange_rate_date = models.DateField(
        "Valiutos kurso data", null=True, blank=True,
    )

    # ── Meta ────────────────────────────────────────────
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-entry_date", "-id"]
        verbose_name = "DK įrašas"
        verbose_name_plural = "DK įrašai"
        indexes = [
            models.Index(
                fields=["company_profile", "-entry_date"],
                name="idx_je_profile_date",
            ),
            models.Index(
                fields=["company_profile", "period"],
                name="idx_je_profile_period",
            ),
            models.Index(
                fields=["company_profile", "source_type", "-entry_date"],
                name="idx_je_profile_source",
            ),
            models.Index(
                fields=["purchase"],
                name="idx_je_purchase",
            ),
            models.Index(
                fields=["invoice"],
                name="idx_je_invoice",
            ),
            models.Index(
                fields=["company_profile", "counterparty_code"],
                name="idx_je_counterparty",
            ),
        ]

    def __str__(self):
        return f"DK #{self.id} {self.get_source_type_display()} {self.document_number or ''}"

    def recalc_totals(self):
        """Пересчитывает total_debit, total_credit, difference и status."""
        from decimal import Decimal

        debit = Decimal("0")
        credit = Decimal("0")
        for line in self.lines.all():
            if line.side == "D":
                debit += line.amount or Decimal("0")
            elif line.side == "K":
                credit += line.amount or Decimal("0")

        self.total_debit = debit
        self.total_credit = credit
        self.difference = debit - credit

        # Auto-update status if draft/unbalanced
        if self.status in (self.STATUS_DRAFT, self.STATUS_UNBALANCED):
            tolerance = Decimal("0.009")
            if abs(self.difference) <= tolerance:
                self.status = self.STATUS_DRAFT
            else:
                self.status = self.STATUS_UNBALANCED

        self.save(update_fields=[
            "total_debit", "total_credit", "difference",
            "status", "updated_at",
        ])


class JournalEntryLine(models.Model):
    SIDE_DEBIT = "D"
    SIDE_CREDIT = "K"
    SIDE_CHOICES = [
        (SIDE_DEBIT, "Debetas"),
        (SIDE_CREDIT, "Kreditas"),
    ]

    entry = models.ForeignKey(
        JournalEntry,
        on_delete=models.CASCADE,
        related_name="lines",
    )

    side = models.CharField(
        "Pusė",
        max_length=1,
        choices=SIDE_CHOICES,
    )
    account_code = models.CharField(
        "Sąskaitos kodas",
        max_length=20,
    )
    account_name = models.CharField(
        "Sąskaitos pavadinimas",
        max_length=255,
        blank=True,
        null=True,
    )
    amount = models.DecimalField(
        "Suma",
        max_digits=14,
        decimal_places=4,
    )
    description = models.CharField(
        "Aprašymas",
        max_length=255,
        blank=True,
        null=True,
    )
    is_user_modified = models.BooleanField(default=False)

    # ── Ryšys su source line (opcionalu) ────────────────
    purchase_line = models.ForeignKey(
        "PurchaseLine",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="journal_lines",
    )
    invoice_line = models.ForeignKey(
        "InvoiceLineItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="journal_lines",
    )

    # ── Kontrahentas (2410/4430/2080/4420 eilutėms) ─────
    counterparty = models.ForeignKey(
        "Counterparty",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="journal_lines",
    )

    employee = models.ForeignKey(
        "Employee", null=True, blank=True, on_delete=models.SET_NULL, related_name="journal_lines",
    )

    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name = "DK įrašo eilutė"
        verbose_name_plural = "DK įrašo eilutės"
        indexes = [
            models.Index(
                fields=["entry", "side"],
                name="idx_jel_entry_side",
            ),
            models.Index(
                fields=["account_code"],
                name="idx_jel_account",
            ),
            models.Index(
                fields=["counterparty", "account_code"],
                name="idx_jel_cp_account",
            ),
        ]

    def __str__(self):
        return f"{self.side} {self.account_code} {self.amount}"
    

class UserDKTemplate(models.Model):
    """
    Vartotojo susikurtas DK korespondencijos šablonas banko operacijoms.

    lines formatas toks pat kaip DK_TEMPLATES (bank_dk_register.py):
      [{"side":"debit","code":"6300","name":"Nuomos sąnaudos","amount_mode":"full"},
       {"side":"credit","code":"[bank]","name":"[bank_name]","amount_mode":"full"}]
    """

    DIRECTION_CHOICES = [
        ("outgoing", "Išlaidos"),
        ("incoming", "Įplaukos"),
        ("both", "Abi"),
    ]

    user = models.ForeignKey(
        "CustomUser", on_delete=models.CASCADE, related_name="dk_templates",
    )
    company_profile = models.ForeignKey(
        "CompanyProfile", on_delete=models.CASCADE, related_name="dk_templates",
    )

    name = models.CharField("Pavadinimas", max_length=120)
    direction = models.CharField(
        "Kryptis", max_length=10, choices=DIRECTION_CHOICES, default="both",
    )
    category = models.CharField(
        "Kategorija", max_length=40, blank=True, default="",
        help_text="Neprivaloma: susieja šabloną su transaction_category",
    )

    lines = models.JSONField("Korespondencijos eilutės", default=list)

    times_used = models.PositiveIntegerField(default=0)
    last_used_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-times_used", "name"]
        verbose_name = "DK šablonas"
        verbose_name_plural = "DK šablonai"
        constraints = [
            models.UniqueConstraint(
                fields=["company_profile", "name"], name="uq_dk_template_name",
            ),
        ]
        indexes = [
            models.Index(
                fields=["company_profile", "-times_used"],
                name="idx_dktpl_profile_used",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.company_profile_id})"

    def mark_used(self):
        from django.utils import timezone
        self.times_used += 1
        self.last_used_at = timezone.now()
        self.save(update_fields=["times_used", "last_used_at"])
        ordering = ["-times_used", "name"]
        constraints = [
            models.UniqueConstraint(fields=["company_profile", "name"],
                                    name="uq_dk_template_name"),
        ]
        indexes = [
            models.Index(fields=["company_profile", "-times_used"],
                         name="idx_dktpl_profile_used"),
        ]

# ========================================================
# END - DK
# ========================================================


# ========================================================
# Pradiniai likuciai
# ========================================================

class OpeningBalanceBatch(models.Model):
    """
    Pradinių likučių partija: viena įmonei.
    Sekcijos (balansas, bankai, kontrahentai) laikomos OpeningBalanceLine.section.
    """

    STATUS_DRAFT = "draft"
    STATUS_CONFIRMED = "confirmed"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Juodraštis"),
        (STATUS_CONFIRMED, "Patvirtinta"),
    ]

    DIFF_ASK = "ask"
    DIFF_UNASSIGNED = "unassigned"
    DIFF_CHOICES = [
        (DIFF_ASK, "Klausti"),
        (DIFF_UNASSIGNED, "Priskirti be kontrahento"),
    ]

    company_profile = models.OneToOneField(
        "CompanyProfile",
        on_delete=models.CASCADE,
        related_name="opening_balance_batch",
    )
    cutover_date = models.DateField(
        "Perėjimo data",
        help_text="Pirma diena, nuo kurios dirbama DokSkenas ERP",
    )
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)

    journal_entry = models.OneToOneField(
        "JournalEntry",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="opening_batch",
    )

    diff_policy = models.CharField(max_length=16, choices=DIFF_CHOICES, default=DIFF_ASK)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "docscanner_app"
        verbose_name = "Pradinių likučių partija"
        verbose_name_plural = "Pradinių likučių partijos"

    def __str__(self):
        return f"Pradiniai likučiai {self.company_profile_id} ({self.cutover_date})"

    @property
    def entry_date(self):
        """Likučiai įrašomi diena prieš perėjimą."""
        from datetime import timedelta
        return self.cutover_date - timedelta(days=1)

    @property
    def is_editable(self):
        return self.status == self.STATUS_DRAFT


class OpeningBalanceSection(models.Model):
    """Vienos sekcijos (failo) būsena partijoje."""

    BALANCE = "balance"
    BANK = "bank"
    BUYER = "buyer"
    SUPPLIER = "supplier"
    FIXED_ASSET = "fixed_asset"
    SECTION_CHOICES = [
        (BALANCE, "Balansas"),
        (BANK, "Banko sąskaitos"),
        (BUYER, "Pirkėjų skolos"),
        (SUPPLIER, "Tiekėjų skolos"),
        (FIXED_ASSET, "Ilgalaikis turtas"),
    ]

    batch = models.ForeignKey(
        OpeningBalanceBatch, on_delete=models.CASCADE, related_name="sections",
    )
    section = models.CharField(max_length=20, choices=SECTION_CHOICES)
    file_name = models.CharField(max_length=255, blank=True, default="")
    uploaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "docscanner_app"
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "section"], name="uq_opening_section_per_batch",
            ),
        ]

    def __str__(self):
        return f"{self.get_section_display()} ({self.batch_id})"


class OpeningBalanceLine(models.Model):
    """
    Viena importuoto failo eilutė.
    account_code — vartotojo kodas iš failo, mapped_account — mūsų sąskaita.
    """

    batch = models.ForeignKey(
        OpeningBalanceBatch, on_delete=models.CASCADE, related_name="lines",
    )
    section = models.CharField(
        max_length=20, choices=OpeningBalanceSection.SECTION_CHOICES,
    )

    # Iš failo
    account_code = models.CharField(max_length=40, blank=True, default="")
    account_name = models.CharField(max_length=255, blank=True, default="")
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="EUR")
    amount_currency = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True,
    )

    # Susiejimas su mūsų planu
    mapped_account = models.CharField(max_length=20, blank=True, default="")
    mapped_name = models.CharField(max_length=255, blank=True, default="")
    MATCH_EXACT = "exact"
    MATCH_PREFIX = "prefix"
    MATCH_NAME = "name"
    MATCH_SAVED = "saved"
    MATCH_MANUAL = "manual"
    MATCH_NONE = "none"
    MATCH_CHOICES = [
        (MATCH_EXACT, "Tikslus kodas"),
        (MATCH_PREFIX, "Pagal kodo pradžią"),
        (MATCH_NAME, "Pagal pavadinimą"),
        (MATCH_SAVED, "Iš ankstesnio susiejimo"),
        (MATCH_MANUAL, "Pasirinkta rankiniu būdu"),
        (MATCH_NONE, "Nesusieta"),
    ]
    match_type = models.CharField(max_length=10, choices=MATCH_CHOICES, default=MATCH_NONE)

    # Kontrahentų sekcijai
    counterparty = models.ForeignKey(
        "Counterparty", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    counterparty_name = models.CharField(max_length=255, blank=True, default="")
    counterparty_code = models.CharField(max_length=50, blank=True, default="")
    counterparty_vat_code = models.CharField(max_length=50, blank=True, default="")

    # Banko sekcijai + bet kokie papildomi stulpeliai ateityje
    extra = models.JSONField(default=dict, blank=True)

    row_number = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        app_label = "docscanner_app"
        ordering = ["section", "row_number", "id"]
        indexes = [
            models.Index(fields=["batch", "section"], name="idx_obline_batch_section"),
        ]

    def __str__(self):
        return f"{self.section} {self.account_code} {self.debit}/{self.credit}"

    @property
    def balance(self):
        return (self.debit or 0) - (self.credit or 0)


class AccountMapping(models.Model):
    """Įsimintas vartotojo kodo → mūsų sąskaitos susiejimas."""

    company_profile = models.ForeignKey(
        "CompanyProfile", on_delete=models.CASCADE, related_name="account_mappings",
    )
    external_code = models.CharField(max_length=40)
    external_name = models.CharField(max_length=255, blank=True, default="")
    account_code = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "docscanner_app"
        constraints = [
            models.UniqueConstraint(
                fields=["company_profile", "external_code"],
                name="uq_account_mapping_per_profile",
            ),
        ]

    def __str__(self):
        return f"{self.external_code} → {self.account_code}"


# ========================================================
# END - Pradiniai likuciai
# ========================================================

# ========================================================
# Ilgalaikis turtas
# ========================================================

class FixedAssetGroup(models.Model):
    """
    Ilgalaikio turto grupė konkrečiai įmonei.

    Kategorijos yra standartinės DokSkenas kategorijos,
    tačiau kiekviena įmonė gali turėti savo:
    - naudingo tarnavimo laiką;
    - DK sąskaitas.
    """

    company_profile = models.ForeignKey(
        CompanyProfile,
        on_delete=models.CASCADE,
        related_name="fixed_asset_groups",
    )

    category = models.CharField(
        max_length=64,
        choices=FixedAssetCategory.choices,
    )

    useful_life_months = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )

    # Пока храним номера счетов.
    # Когда будем подключать к вашему DK плану счетов,
    # при необходимости заменим на ForeignKey.
    asset_account = models.CharField(
        max_length=32,
        blank=True,
        default="",
    )

    accumulated_depreciation_account = models.CharField(
        max_length=32,
        blank=True,
        default="",
    )

    depreciation_expense_account = models.CharField(
        max_length=32,
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company_profile", "category"],
                name="unique_fixed_asset_group_per_company",
            ),
        ]
        ordering = ["category"]

    def save(self, *args, **kwargs):
        if self.useful_life_months is None:
            self.useful_life_months = ILT_MONTHS.get(self.category)

        super().save(*args, **kwargs)

    def __str__(self):
        return self.get_category_display()


class FixedAsset(models.Model):

    company_profile = models.ForeignKey(
        CompanyProfile,
        on_delete=models.CASCADE,
        related_name="fixed_assets",
    )

    group = models.ForeignKey(
        FixedAssetGroup,
        on_delete=models.PROTECT,
        related_name="assets",
        null=True,
        blank=True,
    )

    inventory_number = models.CharField(
        max_length=64,
        blank=True,
        default="",
    )

    name = models.CharField(
        max_length=255,
    )

    status = models.CharField(
        max_length=32,
        choices=FixedAssetStatus.choices,
        default=FixedAssetStatus.DRAFT,
    )

    purchase_date = models.DateField(
        null=True,
        blank=True,
    )

    operation_start_date = models.DateField(
        null=True,
        blank=True,
    )

    disposal_date = models.DateField(
        null=True,
        blank=True,
    )

    acquisition_cost = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    salvage_value = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    # Snapshot.
    # Даже если потом у группы изменится срок с 36 на 48,
    # уже созданный актив сам по себе не должен измениться.
    useful_life_months = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )

    description = models.TextField(
        blank=True,
        default="",
    )

    purchase = models.ForeignKey(
        "Purchase",
        on_delete=models.PROTECT,
        related_name="fixed_assets",
        null=True,
        blank=True,
    )

    purchase_line = models.ForeignKey(
        "PurchaseLine",
        on_delete=models.PROTECT,
        related_name="fixed_assets",
        null=True,
        blank=True,
    )

    sale_invoice = models.ForeignKey(
        "Invoice",
        on_delete=models.PROTECT,
        related_name="sold_fixed_assets",
        null=True,
        blank=True,
    )

    sale_invoice_line = models.ForeignKey(
        "InvoiceLineItem",
        on_delete=models.PROTECT,
        related_name="sold_fixed_assets",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company_profile", "inventory_number"],
                condition=~models.Q(inventory_number=""),
                name="unique_fixed_asset_inventory_number",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(purchase_line__isnull=True)
                    | models.Q(purchase__isnull=False)
                ),
                name="fixed_asset_line_requires_purchase",
            ),
        ]

        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if (
            self.useful_life_months is None
            and self.group_id
            and self.group.useful_life_months
        ):
            self.useful_life_months = self.group.useful_life_months

        super().save(*args, **kwargs)

    def __str__(self):
        if self.inventory_number:
            return f"{self.inventory_number} - {self.name}"

        return self.name


class FixedAssetOperation(models.Model):

    asset = models.ForeignKey(
        FixedAsset,
        on_delete=models.CASCADE,
        related_name="operations",
    )

    operation_type = models.CharField(
        max_length=32,
        choices=FixedAssetOperationType.choices,
    )

    operation_date = models.DateField()

    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    book = models.CharField(
        max_length=16,
        choices=DepreciationBook.choices,
        default=DepreciationBook.ACCOUNTING,
    )

    # Nusidėvėjimo periodas (pirmoji mėnesio diena), tik DEPRECIATION operacijoms
    period = models.DateField(
        null=True,
        blank=True,
    )

    reason = models.CharField(
        max_length=32,
        blank=True,
        default="",
    )

    # Pagerinimo šaltinis
    purchase = models.ForeignKey(
        "Purchase",
        on_delete=models.PROTECT,
        related_name="fixed_asset_improvements",
        null=True,
        blank=True,
    )

    purchase_line = models.ForeignKey(
        "PurchaseLine",
        on_delete=models.PROTECT,
        related_name="fixed_asset_improvements",
        null=True,
        blank=True,
    )

    extra_months = models.PositiveSmallIntegerField(default=0)

    journal_entry = models.ForeignKey(
        "JournalEntry",
        on_delete=models.SET_NULL,
        related_name="fixed_asset_operations",
        null=True,
        blank=True,
    )

    description = models.TextField(
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["asset", "book", "period"],
                condition=models.Q(operation_type="depreciation"),
                name="unique_fixed_asset_depreciation_period",
            ),
        ]
        ordering = [
            "operation_date",
            "created_at",
        ]

    def __str__(self):
        return (
            f"{self.asset} - "
            f"{self.get_operation_type_display()} - "
            f"{self.amount}"
        )

# ========================================================
# END - Ilgalaikis turtas
# ========================================================

# ============================================================
# DARBO UŽMOKESTIS (payroll)
# ============================================================

class PayrollParameter(models.Model):
    """DU parametrai pagal datas (MMA, VDU, NPD, tarifai...). Bendri visoms įmonėms."""
    key = models.CharField(max_length=40, db_index=True)
    value = models.DecimalField(max_digits=14, decimal_places=4)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    is_preliminary = models.BooleanField(default=False)
    source = models.CharField(max_length=255, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("key", "valid_from")
        ordering = ["key", "valid_from"]

    def __str__(self):
        return f"{self.key}={self.value} nuo {self.valid_from}"


class PayCode(models.Model):
    """DU kodas (priskaitymas / išskaita / darbdavio įmoka) su apmokestinimo vėliavomis."""

    CATEGORY_CHOICES = [
        ("earning", "Priskaitymas"),
        ("compensation", "Kompensacija / pašalpa"),
        ("in_kind", "Pajamos natūra"),
        ("deduction", "Išskaita"),
        ("employer", "Darbdavio įmoka"),
    ]
    CALC_CHOICES = [
        ("fixed", "Fiksuota suma"),
        ("hourly", "Valandinis"),
        ("multiplier", "Koeficientas"),
        ("vdu_pct", "% nuo VDU"),
        ("percent", "Procentas"),
        ("manual", "Rankinis"),
    ]
    GPM_CHOICES = [
        ("standard", "20 / 25 / 32 %"),
        ("sick_15", "15 % (ligos išmoka)"),
        ("exempt", "Neapmokestinama"),
        ("limit", "Neapmokestinama iki metinio limito"),
        ("dpn_rule", "Dienpinigių taisyklė"),
    ]
    SODRA_CHOICES = [
        ("yes", "Taip"),
        ("no", "Ne"),
        ("limit", "Iki metinio limito - ne"),
        ("aid_5mma", "Iki 5 MMA - ne"),
    ]
    VDU_CHOICES = [
        ("regular", "Įtraukiama"),
        ("quarterly_bonus", "Ketvirtinė premija"),
        ("annual_bonus", "Metinė premija"),
        ("excluded", "Neįtraukiama"),
    ]

    company = models.ForeignKey(
        "CompanyProfile", null=True, blank=True, on_delete=models.CASCADE,
        related_name="pay_codes", help_text="null = sisteminis kodas",
    )
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    calc_method = models.CharField(max_length=20, choices=CALC_CHOICES, default="manual")
    multiplier = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    vdu_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    gpm_mode = models.CharField(max_length=20, choices=GPM_CHOICES, default="standard")
    vmi_income_code = models.CharField(max_length=4, null=True, blank=True)
    in_monthly_npd_base = models.BooleanField(default=True)
    sodra_mode = models.CharField(max_length=20, choices=SODRA_CHOICES, default="yes")
    vdu_treatment = models.CharField(max_length=20, choices=VDU_CHOICES, default="regular")
    annual_limit_key = models.CharField(max_length=20, null=True, blank=True)
    declared_gpm313 = models.BooleanField(default=True)
    sdup_total = models.BooleanField(default=False)
    sdup_extra = models.BooleanField(default=False)
    sdup_hours = models.CharField(max_length=10, default="none")

    debit_account = models.CharField(max_length=10, null=True, blank=True)
    credit_account = models.CharField(max_length=10, null=True, blank=True)

    is_system = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "code"]
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="uniq_paycode_company_code"),
            models.UniqueConstraint(
                fields=["code"], condition=models.Q(company__isnull=True),
                name="uniq_paycode_system_code",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"





class PayrollSettings(models.Model):
    """Įmonės DU nustatymai (vienas CompanyProfile - vieni nustatymai)."""
    NA_GROUP_CHOICES = [("I", "I"), ("II", "II"), ("III", "III"), ("IV", "IV")]
 
    company = models.OneToOneField("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_settings")
    sodra_insurer_code = models.CharField(max_length=7, blank=True, default="")
    na_group = models.CharField(max_length=3, choices=NA_GROUP_CHOICES, default="I")
    na_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.14"))
    pays_gar_ilg = models.BooleanField(default=True)
    sick_pay_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("62.06"))
    vacation_pay_with_salary = models.BooleanField(default=True)   # atostoginiai su DU (darbuotojo prašymu); False - prieš atostogas
 
    advance_enabled = models.BooleanField(default=False)
    advance_day = models.PositiveSmallIntegerField(default=20)
    salary_day = models.PositiveSmallIntegerField(default=10)
    summed_period_months = models.PositiveSmallIntegerField(default=3)   # apskaitinis laikotarpis 1-3 mėn.
    summed_period_anchor = models.PositiveSmallIntegerField(default=1)   # nuo kurio mėnesio (1 = ketvirčiais)
    roster_publish_days = models.PositiveSmallIntegerField(default=10)   # juodraštis sudaromas likus N d.
    advance_percent = models.PositiveSmallIntegerField(default=50)
    payout_account = models.CharField(max_length=20, blank=True, default="")
    overtime_year_limit = models.PositiveSmallIntegerField(default=180)  # DK 119 str. 3 d. (kolektyvine sutartimi iki 260)
 
    default_expense_account = models.CharField(max_length=10, default="6304")
    collective_agreement = models.BooleanField(default=False)
 
    edas_username = models.CharField(max_length=100, blank=True, default="")
    edas_password = models.CharField(max_length=255, blank=True, default="")  # TODO: šifruoti
    manager_name = models.CharField(max_length=68, blank=True, default="")
    preparator_details = models.CharField(max_length=68, blank=True, default="")
    manager_position = models.CharField(max_length=100, blank=True, default="direktorius")
    representation_basis = models.CharField(max_length=150, blank=True, default="įmonės įstatai")
    contract_city = models.CharField(max_length=100, blank=True, default="")
    workplace_address = models.CharField(max_length=255, blank=True, default="")
    collective_agreement = models.CharField(max_length=255, blank=True, default="")
    training_info = models.TextField(blank=True, default="")
    social_protection_info = models.TextField(blank=True, default="")

    du_start = models.DateField(null=True, blank=True)   # DU DokSkenas pradžia (mėnesio 1 d.); ankstesni - kita programa

    vmi_ws_username = models.CharField(max_length=100, blank=True, default="")
    vmi_ws_password = models.TextField(blank=True, default="")   # užšifruotas

    # tiesioginio teikimo prisijungimo būsena: "" - nepatikrinta, "ok", "auth_failed" - slaptažodis atmestas
    edas_status = models.CharField(max_length=12, blank=True, default="")
    edas_checked_at = models.DateTimeField(null=True, blank=True)
    edas_fail_count = models.PositiveSmallIntegerField(default=0)      # iš eilės atmestos užklausos
    vmi_ws_status = models.CharField(max_length=12, blank=True, default="")
    vmi_ws_checked_at = models.DateTimeField(null=True, blank=True)
    vmi_ws_fail_count = models.PositiveSmallIntegerField(default=0)
 
    updated_at = models.DateTimeField(auto_now=True)
 
    def __str__(self):
        return f"DU nustatymai: {self.company_id}"
 
 
class WorkSchedule(models.Model):
    """Savaitės darbo grafikas (valandos Pr..Sk). MVP: standartinis 5x8."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="work_schedules")
    name = models.CharField(max_length=100)
    mon = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("8"))
    tue = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("8"))
    wed = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("8"))
    thu = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("8"))
    fri = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("8"))
    sat = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("0"))
    sun = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("0"))
    is_default = models.BooleanField(default=False)
 
    def week(self):
        return (self.mon, self.tue, self.wed, self.thu, self.fri, self.sat, self.sun)
 
    def __str__(self):
        return self.name
 
 
class Position(models.Model):
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="positions")
    name = models.CharField(max_length=150)
    lpk_code = models.CharField(max_length=6, blank=True, default="")  # 1-SD ima pirmus 4 skaitmenis
    expense_account = models.CharField(max_length=10, null=True, blank=True)
    group = models.ForeignKey("PositionGroup", null=True, blank=True, on_delete=models.SET_NULL, related_name="positions")
 
    class Meta:
        ordering = ["name"]
 
    def __str__(self):
        return self.name


class Employee(models.Model):
    NPD_CHOICES = [
        ("standard", "Taikyti (formulė)"),
        ("none", "Netaikyti"),
        ("d30_55", "30-55 % dalyvumo lygis"),
        ("d0_25", "0-25 % dalyvumo lygis"),
    ]
    GRINDYS_EXEMPT_CHOICES = [
        ("other_employer", "Dirba pas kitą darbdavį"),
        ("pension", "Gauna senatvės / netekto darbingumo pensiją"),
        ("under_24", "Jaunesnis nei 24 m."),
        ("participation", "0-55 % dalyvumo lygis"),
        ("childcare", "Gauna motinystės / tėvystės / vaiko priežiūros išmoką"),
    ]
    STATUS_CHOICES = [("active", "Dirba"), ("dismissed", "Atleistas")]
 
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="employees")
    first_name = models.CharField(max_length=68)
    last_name = models.CharField(max_length=68)
    personal_code = models.CharField(max_length=11, blank=True, default="")  # TODO: šifruoti
    birth_date = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=1, choices=[("M", "Vyras"), ("F", "Moteris")], blank=True, default="")

    is_foreigner = models.BooleanField(default=False)
    foreign_code = models.CharField(max_length=11, blank=True, default="")
    sd_series = models.CharField(max_length=2, blank=True, default="")
    sd_number = models.CharField(max_length=7, blank=True, default="")
 
    address = models.CharField(max_length=255, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    iban = models.CharField(max_length=34, blank=True, default="")
 
    npd_mode = models.CharField(max_length=10, choices=NPD_CHOICES, default="standard")
    npd_request_date = models.DateField(null=True, blank=True)
    progressive_gpm_request = models.BooleanField(default=False)
    pension_accumulation = models.BooleanField(default=False)
    grindys_exempt_reason = models.CharField(max_length=20, choices=GRINDYS_EXEMPT_CHOICES, null=True, blank=True)
    single_parent = models.BooleanField(default=False)   # vienas augina vaiką (pailgintos atostogos)
    has_disability = models.BooleanField(default=False)  # nustatytas dalyvumo lygis
    data_status = models.CharField(max_length=20, default="complete",
                                   choices=[("complete", "Užpildyta"), ("awaiting_employee", "Laukiama darbuotojo duomenų")])

    pay_once_a_month = models.BooleanField(default=False)
    payslip_email = models.BooleanField(default=True)
    advance_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    account = models.ForeignKey("EmployeeAccount", null=True, blank=True, on_delete=models.SET_NULL, related_name="employees")
    onboarding_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")
    tags = models.ManyToManyField("EmployeeTag", blank=True, related_name="employees")
    summed_overtime_to_vacation = models.BooleanField(default=False)   # suminė: viršytas laikas x1,5 prie atostogų
    vsd_cap_year = models.PositiveSmallIntegerField(null=True, blank=True)   # Sodra (S47): VSD lubos pasiektos šiais metais
    opening_vdu = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)   # VDU iš senos programos
    opening_vdu_unit = models.CharField(max_length=4, blank=True, default="")                   # day / hour
    opening_vdu_until = models.DateField(null=True, blank=True)                                  # naudojamas iki šios datos
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
 
    class Meta:
        ordering = ["last_name", "first_name"]
        indexes = [models.Index(fields=["company", "status"])]
 
    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()
 
    def __str__(self):
        return self.full_name
    
 
class EmployeeChild(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="children")
    first_name = models.CharField(max_length=68, blank=True, default="")
    birth_date = models.DateField()
    personal_code = models.CharField(max_length=11, blank=True, default="")
    has_disability = models.BooleanField(default=False)
 
    class Meta:
        ordering = ["birth_date"]
 
class EmploymentContract(models.Model):
    # Sodra 1-SD klasifikatorius (ReasonDetCode, kai ReasonCode = 01)
    SODRA_TYPE_CHOICES = [
        ("01", "Neterminuota"),
        ("02", "Terminuota"),
        ("03", "Laikinojo darbo"),
        ("04", "Pameistrystės"),
        ("05", "Projektinio darbo"),
        ("06", "Darbo vietos dalijimosi"),
        ("07", "Darbo keliems darbdaviams"),
        ("08", "Sezoninio darbo"),
    ]
    STATUS_CHOICES = [("draft", "Juodraštis"), ("active", "Galioja"), ("terminated", "Nutraukta")]
    # Nedarbo draudimas 2,03 %: terminuotos rūšys ir terminuoti potipiai (A40)
    FIXED_TERM_TYPES = {"02", "04", "05"}
    FIXED_TERM_SUBTYPES = {"031", "061", "071", "081"}
    OPEN_ENDED_SUBTYPES = {"032", "062", "072", "082"}
    SUBTYPE_REQUIRED = {"03", "06", "07", "08"}
 
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="contracts")
    number = models.CharField(max_length=50, blank=True, default="")
    signed_date = models.DateField(null=True, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    sodra_contract_type = models.CharField(max_length=2, choices=SODRA_TYPE_CHOICES, default="01")
    sodra_contract_subtype = models.CharField(max_length=3, blank=True, default="")
    probation_months = models.PositiveSmallIntegerField(default=0)
    annual_leave_days = models.PositiveSmallIntegerField(default=20)  # 20 (5 d./sav.), 24 (6 d./sav.), 25, 30...
    work_time_mode = models.CharField(max_length=2, default="01")  # SDUP: 01 nekintanti, 02 suminė, 03 lankstus, 04 suskaidyta, 05 individualus
    summed_period_months = models.PositiveSmallIntegerField(null=True, blank=True)  # None - pagal įmonės DU nustatymus
    summed_period_anchor = models.PositiveSmallIntegerField(null=True, blank=True)
    extra_leave_days = models.PositiveSmallIntegerField(default=0)            # papildomai pagal sutartį
    extended_leave_days = models.PositiveSmallIntegerField(null=True, blank=True)  # pailgintos pagal profesiją
    seniority_since = models.DateField(null=True, blank=True)                 # nepertraukiamas stažas nuo
    extra_terms = models.TextField(blank=True, default="")  # papildomos sutarties sąlygos (5 p.)
    is_company_head = models.BooleanField(default=False)    # juridinio asmens vienasmenis valdymo organas (1-SD - prieš 1 darbo val.)
    summed_period_months = models.PositiveSmallIntegerField(null=True, blank=True)   # suminė: jei kitoks nei įmonės
    summed_period_anchor = models.PositiveSmallIntegerField(null=True, blank=True)   # mėnuo (1-12), nuo kurio skaičiuojama
    summed_opening = models.JSONField(null=True, blank=True)    # perėjimas: {"start", "until", "worked", "absence", "paid_ot"}

    termination_date = models.DateField(null=True, blank=True)
    termination_basis = models.JSONField(null=True, blank=True)  # {"article": "57", "part": "1", "point": "1"}
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["-start_date"]
 
    @property
    def is_fixed_term(self):
        if self.sodra_contract_type in self.FIXED_TERM_TYPES:
            return True
        if self.sodra_contract_subtype in self.FIXED_TERM_SUBTYPES:
            return True
        if self.sodra_contract_subtype in self.OPEN_ENDED_SUBTYPES:
            return False
        if self.sodra_contract_type in self.SUBTYPE_REQUIRED:
            # potipis nenurodytas - sprendžiam pagal pabaigos datą
            return self.end_date is not None
        return False

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.sodra_contract_type in self.SUBTYPE_REQUIRED and not self.sodra_contract_subtype:
            raise ValidationError({"sodra_contract_subtype": "Šiai sutarties rūšiai būtina nurodyti potipį (terminuota / neterminuota)"})
 
    @property
    def effective_end(self):
        return self.termination_date or self.end_date
 
    def __str__(self):
        return f"{self.employee} nuo {self.start_date}"


    
 
class ContractTerms(models.Model):
    """Sutarties sąlygų versija (keičiasi nuo datos)."""
    PAY_FORM_CHOICES = [("monthly", "Mėnesinė alga"), ("hourly", "Valandinis")]
 
    contract = models.ForeignKey(EmploymentContract, on_delete=models.CASCADE, related_name="terms")
    valid_from = models.DateField()
    position = models.ForeignKey(Position, null=True, blank=True, on_delete=models.SET_NULL)
    pay_form = models.CharField(max_length=10, choices=PAY_FORM_CHOICES, default="monthly")
    base_amount = models.DecimalField(max_digits=12, decimal_places=2)
    workload = models.DecimalField(max_digits=4, decimal_places=3, default=Decimal("1"))
    full_time_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("40"))  # visas etatas, val./sav.
    schedule = models.ForeignKey(WorkSchedule, null=True, blank=True, on_delete=models.SET_NULL)
    WORK_REGIME_CHOICES = [("standard", "Standartinė"), ("summed", "Suminė darbo laiko apskaita")]
    work_regime = models.CharField(max_length=10, choices=WORK_REGIME_CHOICES, default="standard")
    week_hours = models.JSONField(null=True, blank=True)  # [Pr..S] faktinės val. per dieną; None - tolygiai Pr–Pn
    day_rules = models.JSONField(null=True, blank=True)   # tam tikromis mėnesio dienomis (payroll/day_rules.py)

    class Meta:
        ordering = ["valid_from"]
        unique_together = ("contract", "valid_from")


class AbsenceEvent(models.Model):
    KIND_CHOICES = [
        ("vacation", "Kasmetinės atostogos"),
        ("vacation_prepaid", "Kasmetinės atostogos (apmokėtos ankstesnėje programoje)"),
        ("sick", "Liga"),
        ("parent_day", "Mamadienis / tėvadienis"),
        ("unpaid", "Nemokamos atostogos"),
        ("truancy", "Pravaikšta"),
        ("downtime", "Prastova"),
        ("study", "Mokymosi atostogos"),
        ("donor", "Donorystė"),
        ("civic", "Valstybinės pareigos"),
        ("standby", "Pasyvus budėjimas"),
        ("paternity", "Tėvystės atostogos"),
        ("childcare", "Vaiko priežiūros atostogos"),
        ("maternity", "Nėštumo ir gimdymo atostogos"),
        ("suspension", "Nušalinimas"),
        ("business_trip", "Komandiruotė"),
        ("comp_rest", "Kompensacinis poilsis"),
    ]
    SOURCE_CHOICES = [("manual", "Rankinis"), ("request", "Prašymas"), ("sodra_xml", "Sodros XML")]
    STATUS_CHOICES = [("requested", "Pateiktas"), ("approved", "Patvirtintas"), ("cancelled", "Atšauktas")]
 
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="absences")
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    start_date = models.DateField()
    end_date = models.DateField()
    work_days = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))
    hours = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)   # pvz. kompensacinis poilsis valandomis
    pay_code = models.ForeignKey("PayCode", null=True, blank=True, on_delete=models.SET_NULL)
 
    source = models.CharField(max_length=12, choices=SOURCE_CHOICES, default="manual")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="approved")
 
    sick_leave_number = models.CharField(max_length=30, blank=True, default="")
    employer_pays_first_days = models.BooleanField(default=True)
    parent_event = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="continuations")
    sodra_reason = models.CharField(max_length=2, blank=True, default="")   # 12-SD / 9-SD priežasties kodas
    child = models.ForeignKey("EmployeeChild", null=True, blank=True, on_delete=models.SET_NULL)
    comment = models.CharField(max_length=255, blank=True, default="")
    prepaid_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)  # perėjimas: jau išmokėta
    sick_pay_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)    # liga: kitas % šiam nedarbingumui
    pay_before = models.BooleanField(default=False)   # atostoginiai išmokami prieš atostogas (DK 127 str. 5 d.)
    removed_shifts = models.JSONField(default=list, blank=True)   # neskelbto grafiko pamainos, pašalintos dėl šio nebuvimo 

    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["-start_date"]
        indexes = [models.Index(fields=["employee", "start_date", "end_date"])]
 
    def __str__(self):
        return f"{self.employee} {self.kind} {self.start_date}-{self.end_date}"
    
 
class VacationAdjustment(models.Model):
    """Rankinė atostogų likučio korekcija (pradinis likutis, pataisymai)."""
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="vacation_adjustments")
    date = models.DateField()
    days = models.DecimalField(max_digits=6, decimal_places=2)
    reason = models.CharField(max_length=255, blank=True, default="")
 
    class Meta:
        ordering = ["date"]
 
 

class TimesheetMonth(models.Model):
    STATUS_CHOICES = [("draft", "Juodraštis"), ("approved", "Patvirtintas"), ("locked", "Užrakintas")]
 
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="timesheets")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="draft")
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_note = models.CharField(max_length=500, blank=True, default="")   # kodėl patvirtinta su pažeidimais
    approval_issues = models.JSONField(default=list, blank=True)              # pažeidimai tvirtinimo metu (auditui)
    # suminės apskaitos laikotarpio pabaiga (paskutinio mėnesio įraše): kelionių komandiruotėse valandos -
    # {darbuotojo id: {"choice": "rest" | "overtime", "hours": "8"}}; numatyta - kompensuota poilsiu
    period_trip_choices = models.JSONField(default=dict, blank=True)
    approved_snapshot = models.JSONField(default=dict, blank=True)   # patvirtinto tabelio kopija palyginimui
    approved_version = models.PositiveIntegerField(default=0)        # kiek kartų patvirtintas
 
    class Meta:
        unique_together = ("company", "year", "month")
        ordering = ["-year", "-month"]

 
class TimesheetEntry(models.Model):
    HOUR_TYPE_CHOICES = [
        ("normal", "Įprastos"),
        ("night", "Naktis"),
        ("overtime", "Viršvalandžiai"),
        ("rest_day", "Poilsio diena"),
        ("holiday", "Švenčių diena"),
        ("ot_night", "Viršvalandžiai naktį"),
        ("ot_rest", "Viršvalandžiai poilsio dieną"),
        ("ot_holiday", "Viršvalandžiai švenčių dieną"),
    ]
 
    timesheet = models.ForeignKey(TimesheetMonth, on_delete=models.CASCADE, related_name="entries")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="timesheet_entries")
    date = models.DateField()
    code = models.CharField(max_length=5)       # DD, A, L, M, P, NA, PR ...
    hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    hour_type = models.CharField(max_length=12, choices=HOUR_TYPE_CHOICES, default="normal")
    is_manual = models.BooleanField(default=False)
    detail = models.JSONField(null=True, blank=True)      # faktinis laikas {"start", "end", "break"}
    event = models.ForeignKey(AbsenceEvent, null=True, blank=True, on_delete=models.SET_NULL)
 
    class Meta:
        ordering = ["employee", "date"]
        indexes = [models.Index(fields=["timesheet", "employee"])]


    @property
    def is_fixed_term(self):
        if self.sodra_contract_type in self.FIXED_TERM_TYPES:
            return True
        if self.sodra_contract_subtype in self.FIXED_TERM_SUBTYPES:
            return True
        if self.sodra_contract_subtype in self.OPEN_ENDED_SUBTYPES:
            return False
        if self.sodra_contract_type in self.SUBTYPE_REQUIRED:
            # potipis nenurodytas - sprendžiam pagal pabaigos datą
            return self.end_date is not None
        return False

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.sodra_contract_type in self.SUBTYPE_REQUIRED and not self.sodra_contract_subtype:
            raise ValidationError({"sodra_contract_subtype": "Šiai sutarties rūšiai būtina nurodyti potipį (terminuota / neterminuota)"})


# ============================================================
# DARBO UŽMOKESTIS - 4 dalis (skaičiavimas)
# ============================================================

class PayrollRun(models.Model):
    KIND_CHOICES = [
        ("regular", "Mėnesio DU"),
        ("advance", "Avansas"),
        ("final_settlement", "Galutinis atsiskaitymas"),
        ("correction", "Korekcija"),
    ]
    STATUS_CHOICES = [
        ("draft", "Juodraštis"),
        ("checked", "Patikrinta"),
        ("approved", "Patvirtinta"),
        ("paid", "Išmokėta"),
        ("closed", "Uždaryta"),
    ]

    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_runs")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="regular")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="draft")
    warnings = models.JSONField(default=list, blank=True)
    npd_overrides = models.JSONField(default=dict, blank=True)   # {"<employee_id>": {"mode": "none"|"amount", "amount": "123.45"}}
    journal_entry = models.ForeignKey("JournalEntry", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="payroll_runs")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="approved_payroll_runs")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-year", "-month", "-created_at"]
        indexes = [models.Index(fields=["company", "year", "month"])]
        constraints = [
            models.UniqueConstraint(fields=["company", "year", "month", "kind"],
                                    condition=models.Q(kind="regular"), name="uniq_payroll_regular_run"),
        ]

    def __str__(self):
        return f"DU {self.year}-{self.month:02d} ({self.kind})"


class PayrollLine(models.Model):
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="lines")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="payroll_lines")
    contract = models.ForeignKey("EmploymentContract", null=True, blank=True, on_delete=models.SET_NULL)
    pay_code = models.ForeignKey("PayCode", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    rate = models.DecimalField(max_digits=12, decimal_places=4, default=Decimal("0"))
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    sodra_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)  # Sodra apmokestinama dalis (SDUP)
    accrual_month = models.DateField()                    # -> SAM
    sodra_month = models.DateField(null=True, blank=True) # atostogos per mėnesių sandūrą
    event = models.ForeignKey("AbsenceEvent", null=True, blank=True, on_delete=models.SET_NULL)
    is_manual = models.BooleanField(default=False)
    comment = models.CharField(max_length=255, blank=True, default="")
    garnishment = models.ForeignKey("GarnishmentOrder", null=True, blank=True, on_delete=models.SET_NULL, related_name="lines")

    class Meta:
        ordering = ["employee", "pay_code__sort_order"]
        indexes = [models.Index(fields=["run", "employee"])]


class PayrollEmployeeResult(models.Model):
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="results")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="payroll_results")

    gross = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    sodra_base = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    npd_applied = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    npd_sick_part = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    gpm = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    gpm15 = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    vsd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    psd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    kaupimas = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    employer_vsd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    gar = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    ilg = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    grindys_vsd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    grindys_psd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    in_kind = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    deductions = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    advance_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    net = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    payable = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    daily_vdu = models.DecimalField(max_digits=12, decimal_places=4, default=Decimal("0"))
    sam_tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    sam_payment = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    warnings = models.JSONField(default=list, blank=True)
    calc_snapshot = models.JSONField(default=dict, blank=True)  # įvestis + parametrai - auditui / AI paaiškinimui
    payslip_sent_at = models.DateTimeField(null=True, blank=True)
    payslip_sent_to = models.CharField(max_length=254, blank=True, default="")

    class Meta:
        unique_together = ("run", "employee")


class EmployeeYearTotals(models.Model):
    """Metų kaupiniai (perskaičiuojami iš patvirtintų skaičiavimų + pradinių likučių)."""
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="year_totals")
    year = models.PositiveSmallIntegerField()
    gross = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    vsd_base = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    gpm_taxable = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    limits_used = models.JSONField(default=dict, blank=True)  # {"DOV": 250, "SVD": 0}
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("employee", "year")


from django.core.validators import RegexValidator


class PositionGroup(models.Model):
    """Pareigybių grupė darbo apmokėjimo sistemoje (SDUP profGroupNum)."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="position_groups")
    code = models.CharField(
        max_length=15,
        validators=[RegexValidator(r"^[a-zA-Z0-9.-]+$", "Tik lotyniškos raidės, skaičiai, taškas ir brūkšnys")],
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, default="")
    skills = models.PositiveSmallIntegerField(default=3)
    qualification = models.PositiveSmallIntegerField(default=3)
    effort = models.PositiveSmallIntegerField(default=3)
    responsibility = models.PositiveSmallIntegerField(default=3)
    cluster_key = models.CharField(max_length=10, blank=True, default="")   # lygiaverčių profesijų klasteris (lpk_groups.json)
    auto_range = models.BooleanField(default=True)                          # algų ribos pagal faktines algas visam etatui
    conditions = models.PositiveSmallIntegerField(default=3)
    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    hourly_min = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    hourly_max = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]
        unique_together = ("company", "code")

    @property
    def total_score(self):
        return self.skills + self.qualification + self.effort + self.responsibility + self.conditions

    def __str__(self):
        return f"{self.code} {self.name}"


class DasDocument(models.Model):
    """Patvirtinta darbo apmokėjimo sistemos versija."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="das_documents")
    version = models.PositiveIntegerField()
    approved_date = models.DateField()
    manager_name = models.CharField(max_length=150, blank=True, default="")
    manager_title = models.CharField(max_length=100, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    changes = models.JSONField(default=list, blank=True)     # kas pasikeitė nuo ankstesnės versijos
    html = models.TextField()
    groups_snapshot = models.JSONField(default=list)
    settings = models.JSONField(default=dict, blank=True)   # įsakymo Nr., premijų tvarka
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]
        unique_together = ("company", "version")



    extra_terms = models.TextField(blank=True, default="")  # papildomos sutarties sąlygos (5 p.)


class EmployeeDocument(models.Model):
    """Darbo sutartys, susitarimai, įsakymai: sugeneruotas HTML ir (arba) įkeltas pasirašytas failas."""
    KIND_CHOICES = [
        ("contract", "Darbo sutartis"),
        ("amendment", "Susitarimas dėl sutarties pakeitimo"),
        ("order", "Įsakymas"),
        ("request", "Prašymas"),
        ("other", "Kita"),
    ]
    SIGN_CHOICES = [
        ("paper", "Pasirašyta popieriuje"),
        ("electronic", "Elektroniniu parašu"),
        ("external", "Pasirašyta ne DokSkenas"),
    ]

    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="documents")
    contract = models.ForeignKey("EmploymentContract", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="documents")
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="contract")
    title = models.CharField(max_length=255, blank=True, default="")
    number = models.CharField(max_length=50, blank=True, default="")
    html = models.TextField(blank=True, default="")
    file = models.FileField(upload_to="payroll/documents/%Y/%m/", null=True, blank=True)
    file_name = models.CharField(max_length=255, blank=True, default="")
    sign_method = models.CharField(max_length=12, choices=SIGN_CHOICES, default="paper")
    employee_signed = models.BooleanField(default=False)
    employer_signed = models.BooleanField(default=False)
    signed_date = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def status(self):
        if self.employee_signed and self.employer_signed:
            return "signed"
        if self.employee_signed or self.employer_signed:
            return "partly_signed"
        return "ready"


class EmployeeAccount(models.Model):
    """Darbuotojo prisijungimas prie esavitarna.lt (NE CustomUser). Vienas asmuo - gali būti keliose įmonėse."""
    login = models.CharField(max_length=254, unique=True)   # el. paštas (mažosiomis) arba telefonas
    password = models.CharField(max_length=128, blank=True, default="")  # make_password
    is_active = models.BooleanField(default=True)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_login = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
 
    def __str__(self):
        return self.login
 
 
class EmployeeAccountToken(models.Model):
    """Vienkartiniai kvietimo / slaptažodžio atkūrimo žetonai (DB saugomas tik SHA-256)."""
    KIND_CHOICES = [("invite", "Kvietimas"), ("reset", "Slaptažodžio atkūrimas")]
 
    account = models.ForeignKey(EmployeeAccount, on_delete=models.CASCADE, related_name="tokens")
    employee = models.ForeignKey("Employee", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
 
 
class EmployeeSession(models.Model):
    """Ilgalaikė sesija (slapukas esv_session, DB - tik SHA-256)."""
    account = models.ForeignKey(EmployeeAccount, on_delete=models.CASCADE, related_name="sessions")
    token_hash = models.CharField(max_length=64, unique=True)
    active_employee = models.ForeignKey("Employee", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    expires_at = models.DateTimeField()
    last_seen = models.DateTimeField(auto_now=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True, default="")
    revoked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)



class EmployeeRequest(models.Model):
    KIND_CHOICES = [
        ("vacation", "Kasmetinės atostogos"),
        ("parent_day", "Mamadienis / tėvadienis"),
        ("unpaid", "Nemokamos atostogos"),
        ("dismissal", "Darbo sutarties nutraukimas darbuotojo iniciatyva"),
        ("pay_info", "Informacija apie darbo užmokestį"),
        ("paternity", "Tėvystės atostogos"),
        ("childcare", "Atostogos vaikui prižiūrėti"),
        ("study", "Mokymosi atostogos"),
    ]
    STATUS_CHOICES = [
        ("pending", "Laukia"),
        ("approved", "Patvirtinta"),
        ("rejected", "Atmesta"),
        ("cancelled", "Atšaukta"),
    ]
 
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="requests")
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    start_date = models.DateField()
    end_date = models.DateField()                      # nutraukimui = paskutinė darbo diena
    work_days = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))
    comment = models.CharField(max_length=500, blank=True, default="")
    pay_with_salary = models.BooleanField(default=True)   # atostogos: „atostogines prašau išmokėti su darbo užmokesčiu“
    answer = models.TextField(blank=True, default="")   # atsakymas į „pay_info“ prašymą
    child = models.ForeignKey("EmployeeChild", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    attachment = models.FileField(upload_to="employee_requests/%Y/%m/", null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    reject_reason = models.CharField(max_length=500, blank=True, default="")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    absence_event = models.ForeignKey("AbsenceEvent", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    html = models.TextField(blank=True, default="")     # prašymo tekstas (pateikimo metu)
    submitted_ip = models.GenericIPAddressField(null=True, blank=True)
    submitted_user_agent = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["employee", "status"])]




class PayrollDeclaration(models.Model):
    FORM_CHOICES = [("SAM", "SAM"), ("GPM313", "GPM313"), ("1-SD", "1-SD"), ("2-SD", "2-SD"),
                    ("9-SD", "9-SD"), ("12-SD", "12-SD"), ("GPM312", "GPM312"), ("NP-SD2", "NP-SD2"), ("SDUP", "SDUP")]
    STATUS_CHOICES = [
        ("ready", "Paruošta"),
        ("error", "Yra klaidų"),
        ("submitted", "Pateikta"),
        ("accepted", "Priimta"),
        ("rejected", "Atmesta"),
    ]
 
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_declarations")
    form = models.CharField(max_length=10, choices=FORM_CHOICES)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    month = models.PositiveSmallIntegerField(null=True, blank=True)
    contract = models.ForeignKey("EmploymentContract", null=True, blank=True, on_delete=models.CASCADE, related_name="declarations")
    absence_event = models.ForeignKey("AbsenceEvent", null=True, blank=True, on_delete=models.SET_NULL, related_name="declarations")
    variant = models.CharField(max_length=12, blank=True, default="")   # "" - pirminis, "change-1"... - patikslinimai
    meta = models.JSONField(default=dict, blank=True)                   # kokios datos / kodas deklaruoti
    content = models.TextField(blank=True, default="")          # .ffdata (UTF-8 XML)
    errors = models.JSONField(default=list, blank=True)
    manual_values = models.JSONField(default=dict, blank=True)  # GPM313 8-12 laukeliai
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="ready")
    deadline = models.DateField(null=True, blank=True)
    external_id = models.CharField(max_length=128, blank=True, default="")  # Sodra docUID / VMI FileId
    submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    external_status = models.CharField(max_length=100, blank=True, default="")
    external_message = models.TextField(blank=True, default="")
    last_checked_at = models.DateTimeField(null=True, blank=True)

    # tiesioginis teikimas (Sodra EDAS / VMI EDS)
    needs_signature = models.BooleanField(default=False)          # išsiųsta, bet dar nepasirašyta EDAS / nepatvirtinta EDS
    sign_url = models.TextField(blank=True, default="")           # Sodros pasirašymo nuoroda (galioja ribotą laiką)
    sign_url_at = models.DateTimeField(null=True, blank=True)
    send_unknown = models.BooleanField(default=False)             # siunčiant nutrūko ryšys - rezultatas nežinomas
    submitting_at = models.DateTimeField(null=True, blank=True)   # siuntimas vykdomas (apsauga nuo dvigubo siuntimo)
    next_check_at = models.DateTimeField(null=True, blank=True)   # kada fone vėl tikrinti būseną
    check_count = models.PositiveSmallIntegerField(default=0)
 
    class Meta:
        ordering = ["-year", "-month", "form"]
        indexes = [models.Index(fields=["company", "form", "year", "month"])]


class DeclarationCall(models.Model):
    """Užklausų į Sodros EDAS / VMI EDS žurnalas: iš jo skaičiuojami limitai ir pauzės, matomos naudotojų klaidos."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="declaration_calls")
    declaration = models.ForeignKey("PayrollDeclaration", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="calls")
    service = models.CharField(max_length=8)                     # sodra | vmi
    op = models.CharField(max_length=12)                         # upload | status | link | test
    ok = models.BooleanField(default=False)
    code = models.CharField(max_length=40, blank=True, default="")
    message = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["service", "created_at"]),
                   models.Index(fields=["company", "service", "created_at"])]


class SyncState(models.Model):
    """Išorinių duomenų sinchronizavimo būsena (pvz. "sodra_codes" - paskutinis apdorotas Sodros mėnuo)."""
    name = models.CharField(max_length=50, unique=True)
    last_year = models.PositiveSmallIntegerField(null=True, blank=True)
    last_month = models.PositiveSmallIntegerField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_changed_at = models.DateTimeField(null=True, blank=True)   # kada paskutinį kartą atsirado naujas mėnuo

    def __str__(self):
        return f"{self.name}: {self.last_year}-{self.last_month}"
    


class PayrollPayment(models.Model):
    """
    DU įsipareigojimas sumokėti: darbuotojui (atlyginimas / avansas), VMI (GPM), Sodrai, išskaitos gavėjui.
    Sukuriamas tvirtinant DU (avansai - mėnesio viduryje). Apmokama per PaymentAllocation (kind="payroll"):
    iš banko išrašo arba rankiniu būdu.
    """
    KIND_CHOICES = [
        ("employee", "Atlyginimas"),
        ("advance", "Avansas"),
        ("gpm", "GPM (VMI)"),
        ("sodra", "Sodra"),
        ("deduction", "Išskaita"),
        ("trip_advance", "Komandiruotės avansas"),
        ("vac_advance", "Atostoginiai prieš atostogas"),
    ]
    STATUS_CHOICES = [
        ("open", "Laukia"),
        ("sent", "Išsiųsta į banką"),
        ("partial", "Dalinai sumokėta"),
        ("paid", "Sumokėta"),
        ("cancelled", "Atšaukta"),
    ]
 
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_payments")
    run = models.ForeignKey("PayrollRun", null=True, blank=True, on_delete=models.CASCADE, related_name="payments")
    employee = models.ForeignKey("Employee", null=True, blank=True, on_delete=models.CASCADE, related_name="payroll_payments")
    absence_event = models.ForeignKey("AbsenceEvent", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="advance_payments")   # atostoginiai prieš atostogas
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
 
    recipient_name = models.CharField(max_length=255, blank=True, default="")
    recipient_iban = models.CharField(max_length=34, blank=True, default="")
    recipient_code = models.CharField(max_length=20, blank=True, default="")
    imokos_kodas = models.CharField(max_length=6, blank=True, default="")
    purpose = models.CharField(max_length=140, blank=True, default="")
    reference = models.CharField(max_length=35, blank=True, default="", db_index=True)
 
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    breakdown = models.JSONField(default=dict, blank=True)   # {"4480": .., "4484": ..} / {"4482": .., "4486": ..}
    due_date = models.DateField(null=True, blank=True)
    declare_gross = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)   # skola darbuotojui: į GPM313
    declare_gpm = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    batch = models.ForeignKey("PayrollPaymentBatch", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="payments")
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
 
    class Meta:
        ordering = ["due_date", "kind", "id"]
        indexes = [
            models.Index(fields=["company", "year", "month"]),
            models.Index(fields=["company", "status"]),
        ]
 
    def __str__(self):
        return f"{self.get_kind_display()} {self.year}-{self.month:02d}: {self.recipient_name} {self.amount}"
 
    @property
    def open_amount(self):
        return max(self.amount - self.paid_amount, Decimal("0"))
 
    def recalc(self, save=True):
        total = Decimal("0")
        for a in self.allocations.filter(status__in=("auto", "confirmed", "manual")):
            total += a.amount or Decimal("0")
        self.paid_amount = total
        if self.status != "cancelled":
            if total >= self.amount - Decimal("0.01"):
                self.status = "paid"
            elif total > 0:
                self.status = "partial"
            elif self.status not in ("sent",):
                self.status = "open"
        if save:
            self.save(update_fields=["paid_amount", "status", "updated_at"])
        return total
 
 
class PayrollPaymentBatch(models.Model):
    """Bankui paruoštas mokėjimų failas (pain.001) - auditui ir pakartotiniam atsisiuntimui."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_payment_batches")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    msg_id = models.CharField(max_length=35, unique=True)
    debtor_iban = models.CharField(max_length=34)
    debtor_account = models.CharField(max_length=20, blank=True, default="")   # 271x
    execution_date = models.DateField()
    count = models.PositiveIntegerField(default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    xml = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["-created_at"]



class EmployeeTag(models.Model):
    """Darbuotojų žymos grafikų taisyklėms: „Naujokai“, „Turi krautuvo teises“..."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="employee_tags")
    name = models.CharField(max_length=60)
    color = models.CharField(max_length=9, blank=True, default="")
 
    class Meta:
        ordering = ["name"]
        unique_together = ("company", "name")
 
    def __str__(self):
        return self.name
 
 
class ShiftType(models.Model):
    """Pamainos tipas: „Diena 7-19“, „Naktis 19-7“."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="shift_types")
    name = models.CharField(max_length=60)
    code = models.CharField(max_length=4)                 # grafike: D / N / R
    start_time = models.TimeField()
    end_time = models.TimeField()                         # <= start - baigiasi kitą dieną
    break_minutes = models.PositiveSmallIntegerField(default=0)
    color = models.CharField(max_length=9, blank=True, default="")
    is_active = models.BooleanField(default=True)
    default_staff_need_by_weekday = models.JSONField(default=default_weekday_need, blank=True)   # Pr..Sk, darbuotojų poreikis
    default_staff_max_by_weekday = models.JSONField(default=default_weekday_max, blank=True)     # Pr..Sk, daugiausia (None - be ribos)
    order = models.PositiveSmallIntegerField(default=0)
 
    class Meta:
        ordering = ["order", "start_time"]
 
    def __str__(self):
        return self.name
 
 
class ScheduleRule(models.Model):
    """Grafiko taisyklė iš katalogo (payroll/roster/catalog.py)."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="schedule_rules")
    kind = models.CharField(max_length=30)
    target = models.JSONField(default=dict, blank=True)    # {"employees": [], "positions": [], "position_groups": [], "tags": []}
    target2 = models.JSONField(default=dict, blank=True)   # poroms
    params = models.JSONField(default=dict, blank=True)    # n, min, max, shifts, weekdays, date_from...
    hard = models.BooleanField(default=True)               # Būtina / Pageidautina
    weight = models.PositiveSmallIntegerField(default=3)   # 1-5 pageidautinoms
    is_active = models.BooleanField(default=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["kind", "id"]
 
 
class ShiftPreference(models.Model):
    """Darbuotojo pageidavimas (savitarna arba buhalteris): nenori / nori dirbti, laisva diena."""
    KIND_CHOICES = [("avoid", "Nenori dirbti"), ("want", "Nori dirbti"), ("day_off", "Prašo laisvos dienos")]
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="shift_preferences")
    date = models.DateField()
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    shift_type = models.ForeignKey(ShiftType, null=True, blank=True, on_delete=models.CASCADE)
    comment = models.CharField(max_length=255, blank=True, default="")
    source = models.CharField(max_length=12, default="savitarna")
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["date"]
        indexes = [models.Index(fields=["employee", "date"])]
 
 
class Roster(models.Model):
    """Mėnesio pamainų grafikas."""
    STATUS_CHOICES = [("draft", "Juodraštis"), ("published", "Paskelbtas"), ("editing", "Keičiamas")]
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="rosters")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="draft")
    version = models.PositiveIntegerField(default=0)        # +1 kiekvieną kartą paskelbus
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    generated_at = models.DateTimeField(null=True, blank=True)
    cost = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    summary = models.JSONField(default=dict, blank=True)    # balansai, įspėjimai, kas neįvykdyta
    published_snapshot = models.JSONField(default=list, blank=True)   # paskutinė paskelbta versija
    pending_reason = models.CharField(max_length=255, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)
 
    class Meta:
        unique_together = ("company", "year", "month")
 
 
class RosterShift(models.Model):
    roster = models.ForeignKey(Roster, on_delete=models.CASCADE, related_name="shifts")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="roster_shifts")
    date = models.DateField()
    shift_type = models.ForeignKey(ShiftType, null=True, blank=True, on_delete=models.SET_NULL)
    start = models.DateTimeField()
    end = models.DateTimeField()
    break_minutes = models.PositiveSmallIntegerField(default=0)
    locked = models.BooleanField(default=False)             # perplanuojant nekeičiama
    source = models.CharField(max_length=10, default="manual")   # auto / manual
 
    class Meta:
        ordering = ["date", "start"]
        indexes = [models.Index(fields=["employee", "date"])]
 
 
class RosterAck(models.Model):
    """Darbuotojas susipažino su grafiku (savitarna) - įrodymas VDI."""
    roster = models.ForeignKey(Roster, on_delete=models.CASCADE, related_name="acks")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="roster_acks")
    version = models.PositiveIntegerField()
    acknowledged_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        unique_together = ("roster", "employee", "version")



class RosterSlot(models.Model):
    """Pamainų plano langelis: kurią dieną kokia pamaina ir kiek žmonių reikia."""
    roster = models.ForeignKey("Roster", on_delete=models.CASCADE, related_name="slots")
    date = models.DateField()
    shift_type = models.ForeignKey("ShiftType", on_delete=models.CASCADE)
    min_staff = models.PositiveSmallIntegerField(default=1)
    max_staff = models.PositiveSmallIntegerField(null=True, blank=True)
    source = models.CharField(max_length=10, default="auto")   # auto - iš numatyto poreikio / taisyklių, manual - rankiniu būdu
 
    class Meta:
        ordering = ["date", "shift_type__start_time"]
        unique_together = ("roster", "date", "shift_type")
 
 
class RosterWeekTemplate(models.Model):
    """Savaitės šablonas: [{weekday: 0-6, shift_type_id, min, max}]."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="roster_week_templates")
    name = models.CharField(max_length=80)
    items = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["name"]



class RosterChange(models.Model):
    """Paskelbto grafiko pakeitimas (istorija VDI): kas, kada, kodėl ir ką pakeitė."""
    roster = models.ForeignKey("Roster", on_delete=models.CASCADE, related_name="changes")
    version = models.PositiveIntegerField()                    # versija, kurioje pakeitimas paskelbtas
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="roster_changes")
    date = models.DateField()
    old = models.JSONField(null=True, blank=True)
    new = models.JSONField(null=True, blank=True)
    reason = models.CharField(max_length=255, blank=True, default="")
    late = models.BooleanField(default=False)                  # įspėta vėliau nei prieš 2 darbo dienas
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["-version", "employee_id", "date"]





class BusinessTrip(models.Model):
    """Komandiruotė: siunčia darbdavys (įsakymas), dienpinigiai pagal LRV nutarimą Nr. 526."""
    STATUS_CHOICES = [("draft", "Juodraštis"), ("approved", "Patvirtinta"), ("cancelled", "Atšaukta")]
    COMP_REST_CHOICES = [("accrue", "Kaupti"), ("vacation", "Prijungti prie kasmetinių atostogų")]
 
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="business_trips")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="business_trips")
    start_at = models.DateTimeField()                      # išvykimas
    end_at = models.DateTimeField()                        # grįžimas
    legs = models.JSONField(default=list)                  # [{"country", "date_from", "date_to"}]
    destination = models.CharField(max_length=255, blank=True, default="")   # miestas, įmonė
    purpose = models.CharField(max_length=500, blank=True, default="")
    per_diem_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("100"))
    advance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("50"))
    travel_out_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))    # kelionė pirmyn, val.
    travel_back_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))   # kelionė atgal, val.
    day_plan = models.JSONField(default=list, blank=True)        # darbo laikas pagal dienas (kelionė, darbas, poilsis)
    day_edits = models.JSONField(default=dict, blank=True)       # {"YYYY-MM-DD": {"travel": x, "work": y}} - pataisymai
    comp_rest_hours = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))     # DK 107 str. 4 d.
    comp_rest_mode = models.CharField(max_length=10, choices=COMP_REST_CHOICES, default="accrue")
    absence_cuts = models.JSONField(default=list, blank=True)
    order_number = models.CharField(max_length=30, blank=True, default="")
    order_date = models.DateField(null=True, blank=True)
    total = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    calc = models.JSONField(default=list, blank=True)      # dienų išklotinė
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="draft")
    absence_event = models.ForeignKey("AbsenceEvent", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    advance_payment = models.ForeignKey("PayrollPayment", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
 
    class Meta:
        ordering = ["-start_at"]
        indexes = [models.Index(fields=["company", "start_at"])]


class PayrollMigration(models.Model):
    """DU perėjimas: Sodros / VMI deklaracijos -> darbuotojai, istorija, likučiai."""
    STATUS_CHOICES = [("draft", "Juodraštis"), ("sdup_ready", "SDUP paruošta"), ("confirmed", "Patvirtinta")]
    GAP_CHOICES = [("auto", "Iš deklaracijų"), ("manual", "Rankiniu būdu")]
 
    company = models.OneToOneField("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_migration")
    du_start = models.DateField()                                    # pirmasis mėnuo DokSkenas DU (1 d.)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="draft")
    gap_mode = models.CharField(max_length=8, choices=GAP_CHOICES, default="auto")
    journal_entry_ids = models.JSONField(default=list, blank=True)
    mode = models.CharField(max_length=5, default="full")
    summary = models.JSONField(default=dict, blank=True)
    kind = models.CharField(max_length=8, default="initial")      # initial / resume (naujas perėjimas po pertraukos)
    history = models.JSONField(default=list, blank=True)          # ankstesni perėjimai: du_start, gap, journal_entry_ids
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
 
 
class PayrollMigrationFile(models.Model):
    migration = models.ForeignKey(PayrollMigration, on_delete=models.CASCADE, related_name="files")
    file_name = models.CharField(max_length=255)
    form = models.CharField(max_length=10)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    month = models.PositiveSmallIntegerField(null=True, blank=True)
    sha1 = models.CharField(max_length=40)
    content = models.TextField()
    uploaded_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        unique_together = ("migration", "sha1")
        ordering = ["form", "year", "month"]
 
class PayrollMigrationEmployee(models.Model):
    """Atpažintas darbuotojas; bukalteris patikslina pareigas, algą, atostogų likutį, neišmokėtą sumą."""
    migration = models.ForeignKey(PayrollMigration, on_delete=models.CASCADE, related_name="people")
    person_code = models.CharField(max_length=11)
    first_name = models.CharField(max_length=68, blank=True, default="")
    last_name = models.CharField(max_length=68, blank=True, default="")
    sd_series = models.CharField(max_length=2, blank=True, default="")
    sd_number = models.CharField(max_length=7, blank=True, default="")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    lpk4 = models.CharField(max_length=4, blank=True, default="")
    lpk_code = models.CharField(max_length=10, blank=True, default="")          # pasirinkta profesija (6 sk.)
    position_name = models.CharField(max_length=255, blank=True, default="")
    contract_type = models.CharField(max_length=2, blank=True, default="01")
    pension = models.BooleanField(default=False)
    npd_mode = models.CharField(max_length=10, default="standard")
    base_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    vacation_balance = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    unpaid_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    include = models.BooleanField(default=True)
    employed = models.BooleanField(default=True)                                # Dirba / Nedirba perėjimo dieną
    pay_form = models.CharField(max_length=10, default="monthly")               # monthly / hourly
    weekly_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("40"))
    annual_leave_days = models.PositiveSmallIntegerField(default=20)
    work_regime = models.CharField(max_length=10, default="standard")           # standard / summed
    work_time_mode = models.CharField(max_length=2, default="01")               # SDUP darbo laiko režimas (Sodros kodas 01-05)
    single_parent = models.BooleanField(default=False)
    has_disability = models.BooleanField(default=False)                         # dalyvumo lygis (atskirai nuo NPD)
    vdu_override = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)   # VDU iš senos programos    
    vdu_months = models.JSONField(null=True, blank=True)   # {"2026-09": {"rate": "79.50"}} / {"2026-08": {"ok": true}} 
    children = models.JSONField(default=list, blank=True)                       # [{"first_name", "birth_date"}]
    summed_period_months = models.PositiveSmallIntegerField(null=True, blank=True)
    summed_period_start = models.DateField(null=True, blank=True)               # dabartinio laikotarpio pradžia (1 d.)
    summed_worked_hours = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    summed_absence_hours = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    summed_paid_overtime = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    transition_state = models.CharField(max_length=12, default="work")          # work / vacation / sick / childcare / maternity / paternity / unpaid
    transition_until = models.DateField(null=True, blank=True)                  # nebuvimas perėjimo dieną - iki
    vacation_prepaid_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)  # atostoginiai jau išmokėti
    pay_once_a_month = models.BooleanField(default=False)
    advance_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    iban = models.CharField(max_length=34, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    source = models.CharField(max_length=10, default="files")                   # files / excel / manual
    edited = models.JSONField(default=list, blank=True)                         # rankiniu būdu keisti laukai
    employee = models.ForeignKey("Employee", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    gpm_ytd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)   # GPM nuo sausio iki perėjimo
    transition_from = models.DateField(null=True, blank=True)          # ligos pradžia (perėjimo dieną serga)
    week_hours = models.JSONField(null=True, blank=True)               # Pr–S valandos (standartinei apskaitai)
    day_rules = models.JSONField(null=True, blank=True)                # tam tikromis mėnesio dienomis
    is_foreigner = models.BooleanField(default=False)                  # be LT asmens kodo: person_code = "SD" + SD numeris
    birth_date = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=1, blank=True, default="")    # M / F
    grindys_exempt_reason = models.CharField(max_length=20, null=True, blank=True)   # Sodros minimalių įmokų išimtis

    class Meta:
        unique_together = ("migration", "person_code")
        ordering = ["last_name", "first_name"]

 
class PayrollHistoryMonth(models.Model):
    """Perkelta istorija iš ankstesnės programos: VDU, metų sumos, GPM312."""
    company = models.ForeignKey("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_history")
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="history_months")
    year = models.PositiveSmallIntegerField()                # priskaičiavimo mėnuo
    month = models.PositiveSmallIntegerField()
    income = models.DecimalField(max_digits=12, decimal_places=2)               # Sodros bazė (SAM / 2-SD)
    gpm = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    contributions = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    paid_year = models.PositiveSmallIntegerField()           # išmokėjimo mėnuo (GPM313 / GPM312)
    paid_month = models.PositiveSmallIntegerField()
    worked_days = models.PositiveSmallIntegerField(default=0)
    worked_hours = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))
    vdu_income = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)   # VDU uždarbis (perėjime / kortelėje)
    vdu_days = models.PositiveSmallIntegerField(null=True, blank=True)
    vdu_hours = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    vdu_meta = models.JSONField(null=True, blank=True)   # {"manual": "75.10", "flag": "...", "ok": true}    
    source = models.CharField(max_length=10, default="sam")
    unpaid_income = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))   # neišmokėta perėjimo dieną
    unpaid_gpm = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    payment = models.ForeignKey("PayrollPayment", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="history_months")   # GPM313 / GPM312 - kai faktiškai išmokėta
 
    class Meta:
        unique_together = ("employee", "year", "month")
        ordering = ["year", "month"]
 
 
class PayrollMigrationOtherPayment(models.Model):
    """Ne DU išmokos gyventojams (nuoma ir pan.) iki perėjimo - į GPM312."""
    migration = models.ForeignKey(PayrollMigration, on_delete=models.CASCADE, related_name="other_payments")
    person_code = models.CharField(max_length=11)
    name = models.CharField(max_length=68)
    year = models.PositiveSmallIntegerField()
    income_code = models.CharField(max_length=3)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    gpm = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))



class GarnishmentOrder(models.Model):
    """Išskaitų dokumentas: antstolio patvarkymas, alimentai, savanoriška išskaita (CPK 733-742)."""
    KIND_CHOICES = [
        ("ordinary", "Antstolio patvarkymas (skola)"),
        ("maintenance", "Išlaikymas (alimentai) per antstolį"),
        ("harm", "Žala sveikatai / maitintojo netekimas"),
        ("voluntary", "Alimentai darbuotojo prašymu"),
    ]
    METHOD_CHOICES = [("max", "Kiek leidžia įstatymas"), ("percent", "Procentas nuo DU po mokesčių"), ("fixed", "Fiksuota suma")]
    STATUS_CHOICES = [("active", "Vykdoma"), ("finished", "Įvykdyta"), ("cancelled", "Atšaukta")]
 
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="garnishments")
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="ordinary")
    document_no = models.CharField(max_length=60, blank=True, default="")
    received_date = models.DateField(null=True, blank=True)
    bailiff = models.CharField(max_length=150, blank=True, default="")          # antstolis
    case_no = models.CharField(max_length=60, blank=True, default="")           # vykdomosios bylos nr.
    method = models.CharField(max_length=8, choices=METHOD_CHOICES, default="max")
    percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    total_debt = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)   # tuščia - be ribos (periodinės išmokos)
    paid_before = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))  # išskaityta iki DokSkenas
    recipient_name = models.CharField(max_length=150, blank=True, default="")
    recipient_iban = models.CharField(max_length=34, blank=True, default="")
    payment_purpose = models.CharField(max_length=140, blank=True, default="")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")
    note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["employee", "valid_from"]
 
 
class RecurringPayItem(models.Model):
    """Nuolatinis priedas / priemoka: kas mėnesį automatiškai (fiksuota suma arba % nuo pareiginės algos)."""
    employee = models.ForeignKey("Employee", on_delete=models.CASCADE, related_name="recurring_items")
    pay_code = models.ForeignKey("PayCode", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    percent = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    comment = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ["employee", "valid_from"]


#Marketing experiment - konkursas
class PublicLead(models.Model):
    KIND_CHOICES = [
        ("email", "El. paštas"),
        ("url", "Nuoroda"),
        ("facebook", "Facebook"),
        ("other", "Kita"),
    ]
    value = models.CharField(max_length=500)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="other")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True, default="")
    page = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.value} ({self.ip_address})"



# DU - ADMIN

from django.core.files.storage import FileSystemStorage
 
 
def _private_storage():
    """Ne MEDIA_ROOT - failai neprieinami per /media/ (juose asmens kodai)."""
    return FileSystemStorage(location=os.path.join(settings.BASE_DIR, "private_media"))
 
 
def _archive_path(obj, filename):
    d = timezone.now()
    return f"payroll_archive/{obj.company_id or 0}/{d:%Y/%m}/{filename}"
 
 
class PayrollUploadArchive(models.Model):
    """Vartotojų įkelti failai (perėjimas, Excel, ligos S15, S47) - nesitrina su „Pradėti iš naujo“."""
    SOURCE_CHOICES = [
        ("migration", "Perėjimas: ataskaitos"),
        ("excel", "Perėjimas: Excel"),
        ("sick_import", "Tabelis: ligos (S15)"),
        ("s47", "Sodra S47 tarifai"),
        ("other", "Kita"),
    ]
    company = models.ForeignKey("CompanyProfile", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES)
    file_name = models.CharField(max_length=255, blank=True, default="")
    form = models.CharField(max_length=60, blank=True, default="")
    sha1 = models.CharField(max_length=40, db_index=True)
    size = models.PositiveIntegerField(default=0)
    file = models.FileField(storage=_private_storage, upload_to=_archive_path, max_length=255)
    parsed = models.BooleanField(default=True)
    error = models.TextField(blank=True, default="")
    meta = models.JSONField(default=dict, blank=True)
    times = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    last_uploaded_at = models.DateTimeField(default=timezone.now)
 
    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["company", "-created_at"]), models.Index(fields=["source", "parsed"])]
        constraints = [models.UniqueConstraint(fields=["company", "sha1", "source"], name="uniq_payroll_upload_archive")]
 
 
class PayrollErrorLog(models.Model):
    """DU API klaidos: 4xx (ValidationError ir kt. - tekstas) ir 500 (traceback)."""
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    impersonator = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    company = models.ForeignKey("CompanyProfile", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    method = models.CharField(max_length=8, blank=True, default="")
    path = models.CharField(max_length=500, blank=True, default="")
    status = models.PositiveSmallIntegerField(default=500)
    error_type = models.CharField(max_length=100, blank=True, default="")
    message = models.TextField(blank=True, default="")
    traceback = models.TextField(blank=True, default="")
    payload = models.JSONField(null=True, blank=True)
 
    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["company", "-created_at"]), models.Index(fields=["status"])]
 
 
class AdminViewAsLog(models.Model):
    """„Žiūrėti kaip“ su leidimu keisti - kiekvienas keitimas."""
    created_at = models.DateTimeField(auto_now_add=True)
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    target = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    company = models.ForeignKey("CompanyProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=500)
    body = models.TextField(blank=True, default="")
 
    class Meta:
        ordering = ["-id"]
 



class PayrollSubscription(models.Model):
    """DU planas įmonei: bandomasis laikotarpis ir Stripe prenumerata (kiekis = aktyvūs darbuotojai)."""
    STATUS_CHOICES = [("none", "Nepradėta"), ("trial", "Bandomasis"), ("active", "Aktyvi"),
                      ("past_due", "Nesumokėta"), ("canceled", "Atšaukta")]
    company = models.OneToOneField("CompanyProfile", on_delete=models.CASCADE, related_name="payroll_subscription")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="none")
    trial_started_at = models.DateTimeField(null=True, blank=True)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    stripe_subscription_id = models.CharField(max_length=64, blank=True, default="")
    stripe_item_id = models.CharField(max_length=64, blank=True, default="")
    billed_employees = models.PositiveIntegerField(default=0)
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
 
    def __str__(self):
        return f"{self.company} – {self.get_status_display()}"


# ============================================================
# Shopify integration
# ============================================================

from .shopify_integration.models import (  # noqa
    ShopifyDocument, ShopifyPrivacyRequest, ShopifyStore, ShopifySync,
)

# ============================================================
# END - Shopify integration
# ============================================================