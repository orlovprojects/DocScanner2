from rest_framework import serializers
from .models import CustomUser
from .models import ScannedDocument, LineItem, ProductAutocomplete, ClientAutocomplete, AdClick, GuideCategoryPage, GuidePage, MobileAccessKey, MobileInboxDocument
import json
from typing import Optional
from django.db.models import IntegerField, Value
from django.db.models.functions import Cast
from django.db.models import Case, When, Q
from .utils.password_encryption import encrypt_password
from django.urls import reverse
from datetime import date
from decimal import Decimal
from django.utils import timezone
from wagtail.rich_text import expand_db_html

from .models import Payments, MeasurementUnit, InvoiceSeries, Product, RecurringInvoice, RecurringInvoiceLineItem, Invoice, InvoiceEmail, InvoiceSettings, RivileGamaAPIKey, NewsletterCampaign, NewsletterRecipient, CompanyProfile, PurchaseLine, Purchase, JournalEntry, JournalEntryLine, BlogCategoryPage, BlogPostPage


from .utils.lineitem_rules import normalize_lineitem_rules
from .utils.invoice_math import apply_invoice_totals

def _build_pardavimas_summary(obj):
    from django.db.models import Sum, Count
    from .utils.journal_generators import derive_pardavimo

    doc_traded = getattr(obj, "traded_type", None)

    raw = (
        obj.line_items
        .values("pardavimo_saskaita", "pirkimo_saskaita", "preke_paslauga")
        .annotate(
            subtotal_sum=Sum("subtotal"),
            count=Count("id"),
        )
    )

    merged = {}
    for g in raw:
        override = (g["pardavimo_saskaita"] or "").strip()
        code = override or derive_pardavimo(
            g["pirkimo_saskaita"],
            preke_paslauga=g["preke_paslauga"],
            traded_type=doc_traded,
        )
        if code not in merged:
            merged[code] = {"subtotal_sum": 0, "count": 0}
        merged[code]["subtotal_sum"] += float(g["subtotal_sum"] or 0)
        merged[code]["count"] += g["count"]

    return [
        {
            "code": code,
            "subtotal_sum": str(round(v["subtotal_sum"], 2)),
            "count": v["count"],
        }
        for code, v in sorted(merged.items())
    ]

def _seller_from_profile(profile):
    """Seller-реквизиты из CompanyProfile (ветвление ИВ / юр.лицо)."""
    if profile is None:
        return {}
    is_iv = getattr(profile, "entity_type", None) == "iv"
    if is_iv:
        name = profile.owner_name or profile.name or ""
        code = profile.iv_certificate_nr or ""
    else:
        name = profile.name or ""
        code = profile.company_code or ""
    return {
        "seller_name": name,
        "seller_id": code,
        "seller_vat_code": profile.vat_code or "",
        "seller_address": profile.address or "",
        "seller_email": profile.email or "",
        "seller_phone": profile.phone or "",
        "seller_bank_name": profile.bank_name or "",
        "seller_iban": profile.iban or "",
        "seller_swift": profile.swift or "",
    }

def normalize_company_replace_rules(raw):
    """Нормализует входящий список company_replace_rules."""
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return []
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return raw


class LineItemSerializer(serializers.ModelSerializer):
    pvm_kodas_label = serializers.CharField(read_only=True, required=False)
    class Meta:
        model = LineItem
        fields = [
            'id',
            'line_id',
            'prekes_kodas',
            'prekes_barkodas',
            'prekes_pavadinimas',
            'prekes_tipas',
            'unit',
            'quantity',
            'price',
            'subtotal',
            'vat',
            'vat_percent',
            'total',
            'discount_wo_vat',
            'discount_with_vat',
            "pvm_kodas_label",
            'is_long_term_asset_candidate',
            'suggested_asset_type',
            'pirkimo_saskaita',
            "pardavimo_saskaita",

            # product autocomplete fields
            'sandelio_kodas',
            'sandelio_pavadinimas',
            'objekto_kodas',
            'objekto_pavadinimas',
            'padalinio_kodas',
            'padalinio_pavadinimas',
            'mokescio_kodas',
            'mokescio_pavadinimas',
            'atsakingo_asmens_kodas',
            'atsakingo_asmens_pavadinimas',
            'operacijos_kodas',
            'operacijos_pavadinimas',
            'islaidu_straipsnio_kodas',
            'islaidu_straipsnio_pavadinimas',
            'pvm_kodas',
            'pvm_pavadinimas',
            'tipo_kodas',
            'tipo_pavadinimas',
            'zurnalo_kodas',
            'zurnalo_pavadinimas',
            'projekto_kodas',
            'projekto_pavadinimas',
            'projekto_vadovo_kodas',
            'projekto_vadovo_pavadinimas',
            'skyrio_kodas',
            'skyrio_pavadinimas',
            'partijos_nr_kodas',
            'partijos_nr_pavadinimas',
            'korespondencijos_kodas',
            'korespondencijos_pavadinimas',
            'serijos_kodas',
            'serijos_pavadinimas',
            'centro_kodas',
            'centro_pavadinimas',
            "matched_prekes_pavadinimas",
            "matched_prekes_kodas", 
            "matched_prekes_barkodas",
            "matched_unit",
            "matched_preke_paslauga",
            "catalog_match_user_override",
        ]

class ScannedDocumentSerializer(serializers.ModelSerializer):
    line_items = LineItemSerializer(many=True, read_only=True)
    kor_summary = serializers.SerializerMethodField()
    perkelta_i_company_name = serializers.SerializerMethodField()


    class Meta:
        model = ScannedDocument
        fields = [
            'id',
            'original_filename',
            'status',
            'uploaded_at',
            'preview_url',
            'error_message',
            'similarity_percent',
            'scan_type',

            'document_type',
            'document_type_code',
            'seller_id_programoje',
            'seller_id',
            'seller_name',
            'seller_vat_code',
            'seller_address',
            'seller_country',
            'seller_country_iso',
            'seller_iban',
            'seller_is_person',
            'seller_vat_val',
            'buyer_id_programoje',
            'buyer_id',
            'buyer_name',
            'buyer_vat_code',
            'buyer_address',
            'buyer_country',
            'buyer_country_iso',
            'buyer_iban',
            'buyer_is_person',
            'buyer_vat_val',
            'invoice_date',
            'due_date',
            'operation_date',
            'document_series',
            'document_number',
            'order_number',
            'amount_wo_vat',
            'vat_amount',
            'vat_percent',
            'invoice_discount_with_vat',
            'invoice_discount_wo_vat',
            'amount_with_vat',
            'separate_vat',
            'currency',
            'with_receipt',
            'paid_by_cash',
            'note',
            'report_to_isaf',
            'xml_source',
            'pirkimas_pardavimas',
            'preke_paslauga',

            # product autocomplete fields
            'prekes_kodas',
            'prekes_barkodas',
            'prekes_pavadinimas',
            'prekes_tipas',
            'sandelio_kodas',
            'sandelio_pavadinimas',
            'objekto_kodas',
            'objekto_pavadinimas',
            'padalinio_kodas',
            'padalinio_pavadinimas',
            'mokescio_kodas',
            'mokescio_pavadinimas',
            'atsakingo_asmens_kodas',
            'atsakingo_asmens_pavadinimas',
            'operacijos_kodas',
            'operacijos_pavadinimas',
            'islaidu_straipsnio_kodas',
            'islaidu_straipsnio_pavadinimas',
            'pvm_kodas',
            'pvm_pavadinimas',
            'tipo_kodas',
            'tipo_pavadinimas',
            'zurnalo_kodas',
            'zurnalo_pavadinimas',
            'projekto_kodas',
            'projekto_pavadinimas',
            'projekto_vadovo_kodas',
            'projekto_vadovo_pavadinimas',
            'skyrio_kodas',
            'skyrio_pavadinimas',
            'partijos_nr_kodas',
            'partijos_nr_pavadinimas',
            'korespondencijos_kodas',
            'korespondencijos_pavadinimas',
            'serijos_kodas',
            'serijos_pavadinimas',
            'centro_kodas',
            'centro_pavadinimas',

            'pirkimo_saskaita',
            "pardavimo_saskaita",
            'kor_summary',
            'perkelta_i_apskaita',
            'perkelta_i_apskaita_at',
            'perkelta_i_company_profile',
            'perkelta_i_company_name',

            'catalog_unmatched_count',

            # lines
            'line_items',
        ]

    def get_perkelta_i_company_name(self, obj):
        return obj.perkelta_i_company_profile.name if obj.perkelta_i_company_profile else None

    def get_kor_summary(self, obj):
        if obj.scan_type != "detaliai":
            return None
        from django.db.models import Sum, Count

        return {
            "pirkimas": [
                {
                    "code": g["pirkimo_saskaita"] or "",
                    "subtotal_sum": str(g["subtotal_sum"] or 0),
                    "count": g["count"],
                }
                for g in obj.line_items
                    .values("pirkimo_saskaita")
                    .annotate(
                        subtotal_sum=Sum("subtotal"),
                        count=Count("id"),
                    )
                    .order_by("pirkimo_saskaita")
            ],
            "pardavimas": _build_pardavimas_summary(obj),
        }


#Dlia dashboarda - limited info
class ScannedDocumentListSerializer(serializers.ModelSerializer):
    perkelta_i_company_name = serializers.SerializerMethodField()

    class Meta:
        model = ScannedDocument
        fields = [
            'id',
            'original_filename',
            'status',
            'uploaded_at',
            'preview_url',
            # Добавь, если нужно для фильтрации или отрисовки:
            'document_number',
            # 'amount_with_vat',
            'seller_name',
            'seller_id',
            'seller_vat_code',
            'seller_vat_val',
            'buyer_name',
            'buyer_id',
            'buyer_vat_code',
            'buyer_vat_val',
            'separate_vat',
            # 'val_ar_sutapo',
            # 'val_subtotal_match',
            # 'val_vat_match',
            # 'val_total_match',
            'pirkimas_pardavimas',
            'scan_type',
            'ready_for_export',
            'math_validation_passed',
            'optimum_api_status',
            'optimum_last_try_date',
            'dineta_api_status',
            'dineta_last_try_date',
            "rivile_api_status",
            "rivile_api_last_try",
            'site_pro_api_status',
            'site_pro_last_try_date',
            'is_credit_invoice',
            'is_debit_invoice',
            'buyer_replaced_by_rule',
            'seller_replaced_by_rule',
            'is_long_term_asset_candidate',
            "perkelta_i_apskaita",
            "perkelta_i_apskaita_at",
            "perkelta_i_company_profile",
            "perkelta_i_company_name",
            # ...и т.п., без тяжелых полей и line_items
        ]

    def get_perkelta_i_company_name(self, obj):
        return obj.perkelta_i_company_profile.name if obj.perkelta_i_company_profile else None


# class ScannedDocumentDetailSerializer(serializers.ModelSerializer):
#     line_items = LineItemSerializer(many=True, read_only=True)

#     class Meta:
#         model = ScannedDocument
#         fields = "__all__"
#         extra_kwargs = {
#             "file": {"write_only": True},
#             "gpt_raw_json": {"write_only": True},
#             "raw_text": {"write_only": True},
#             "structured_json": {"write_only": True},
#             "glued_raw_text": {"write_only": True},
#         }

# class ScannedDocumentDetailSerializer(serializers.ModelSerializer):
#     line_items = serializers.SerializerMethodField()

#     class Meta:
#         model = ScannedDocument
#         fields = "__all__"
#         extra_kwargs = {
#             "file": {"write_only": True},
#             "gpt_raw_json": {"write_only": True},
#             "raw_text": {"write_only": True},
#             "structured_json": {"write_only": True},
#             "glued_raw_text": {"write_only": True},
#         }

#     def get_line_items(self, obj):
#         qs = obj.line_items.order_by("id")
#         return LineItemSerializer(qs, many=True).data



# class ScannedDocumentAdminDetailSerializer(serializers.ModelSerializer):
#     line_items = LineItemSerializer(many=True, read_only=True)

#     class Meta:
#         model = ScannedDocument
#         fields = "__all__"
#         extra_kwargs = {
#             "file": {"write_only": True},
#             # "gpt_raw_json": {"write_only": True},
#             "raw_text": {"write_only": True},
#             # ВАЖНО: НЕ помечаем как write_only, чтобы суперюзер их видел:
#             # "structured_json": {"write_only": True},   # ← не ставим
#             # "glued_raw_text": {"write_only": True},    # ← не ставим
#         }


class ScannedDocumentDetailSerializer(serializers.ModelSerializer):
    line_items_count = serializers.SerializerMethodField()
    kor_summary = serializers.SerializerMethodField()

    class Meta:
        model = ScannedDocument
        exclude = ("file", "gpt_raw_json", "raw_text", "structured_json", "glued_raw_text")

    def get_line_items_count(self, obj):
        return obj.line_items.count()

    def get_kor_summary(self, obj):
        if obj.scan_type != "detaliai":
            return None
        from django.db.models import Sum, Count

        return {
            "pirkimas": [
                {
                    "code": g["pirkimo_saskaita"] or "",
                    "subtotal_sum": str(g["subtotal_sum"] or 0),
                    "count": g["count"],
                }
                for g in obj.line_items
                    .values("pirkimo_saskaita")
                    .annotate(
                        subtotal_sum=Sum("subtotal"),
                        count=Count("id"),
                    )
                    .order_by("pirkimo_saskaita")
            ],
            "pardavimas": _build_pardavimas_summary(obj),
        }


class ScannedDocumentAdminDetailSerializer(serializers.ModelSerializer):
    line_items_count = serializers.SerializerMethodField()
    kor_summary = serializers.SerializerMethodField()

    class Meta:
        model = ScannedDocument
        exclude = ("file", "raw_text")

    def get_line_items_count(self, obj):
        return obj.line_items.count()

    def get_kor_summary(self, obj):
        if obj.scan_type != "detaliai":
            return None
        from django.db.models import Sum, Count

        return {
            "pirkimas": [
                {
                    "code": g["pirkimo_saskaita"] or "",
                    "subtotal_sum": str(g["subtotal_sum"] or 0),
                    "count": g["count"],
                }
                for g in obj.line_items
                    .values("pirkimo_saskaita")
                    .annotate(
                        subtotal_sum=Sum("subtotal"),
                        count=Count("id"),
                    )
                    .order_by("pirkimo_saskaita")
            ],
            "pardavimas": _build_pardavimas_summary(obj),
        }





# Autocomplete serializers

class AutocompleteProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductAutocomplete
        fields = [
            "id",
            "prekes_kodas",
            "prekes_barkodas",
            "prekes_pavadinimas",
            "prekes_tipas",
            "sandelio_kodas",
            "sandelio_pavadinimas",
            "objekto_kodas",
            "objekto_pavadinimas",
            "padalinio_kodas",
            "padalinio_pavadinimas",
            "mokescio_kodas",
            "mokescio_pavadinimas",
            "atsakingo_asmens_kodas",
            "atsakingo_asmens_pavadinimas",
            "operacijos_kodas",
            "operacijos_pavadinimas",
            "islaidu_straipsnio_kodas",
            "islaidu_straipsnio_pavadinimas",
            "pvm_kodas",
            "pvm_pavadinimas",
            "tipo_kodas",
            "tipo_pavadinimas",
            "zurnalo_kodas",
            "zurnalo_pavadinimas",
            "projekto_kodas",
            "projekto_pavadinimas",
            "projekto_vadovo_kodas",
            "projekto_vadovo_pavadinimas",
            "skyrio_kodas",
            "skyrio_pavadinimas",
            "partijos_nr_kodas",
            "partijos_nr_pavadinimas",
            "korespondencijos_kodas",
            "korespondencijos_pavadinimas",
            "serijos_kodas",
            "serijos_pavadinimas",
            "centro_kodas",
            "centro_pavadinimas",
        ]

class AutocompleteClientSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClientAutocomplete
        fields = [
            "id",
            "kodas_programoje",
            "imones_kodas",
            "pavadinimas",
            "pvm_kodas",
            "ibans",
            "address",
            "country_iso",
            "is_person",
        ]








































# Serializer dlia registracii, logina i xranenija zapisej o podpiskax
class DefaultsSerializer(serializers.Serializer):
    # --- Данные фирмы ---
    imones_pavadinimas = serializers.CharField(allow_blank=True, required=False)
    imones_kodas = serializers.CharField(allow_blank=True, required=False)
    imones_pvm_kodas = serializers.CharField(allow_blank=True, required=False)

    # --- Товарные дефолты ---
    pavadinimas = serializers.CharField(allow_blank=True, required=False)
    kodas = serializers.CharField(allow_blank=True, required=False)
    barkodas = serializers.CharField(allow_blank=True, required=False)

    # tipas может приходить как 1/2/3/4 или как "Preke"/"Paslauga"/"Kodas"
    tipas = serializers.CharField(required=False)

    def to_internal_value(self, data):
        d = super().to_internal_value(data)

        tipas = d.get("tipas", None)
        if tipas is not None:
            if isinstance(tipas, str):
                t = tipas.strip().lower()
                # строковые ярлыки по-прежнему мапим на 1/2/3
                mapping = {"preke": 1, "paslauga": 2, "kodas": 3}
                if t in mapping:
                    d["tipas"] = mapping[t]
                elif t.isdigit() and int(t) in (1, 2, 3, 4):
                    d["tipas"] = int(t)
                else:
                    raise serializers.ValidationError(
                        {"tipas": "Use 1/2/3/4 or 'Preke'/'Paslauga'/'Kodas'."}
                    )
            elif isinstance(tipas, int) and tipas in (1, 2, 3, 4):
                # уже валидное число (включая 4)
                pass
            else:
                raise serializers.ValidationError(
                    {"tipas": "Use 1/2/3/4 or 'Preke'/'Paslauga'/'Kodas'."}
                )
        return d


# Ваш основной сериализатор, дополненный полями дефолтов
from rest_framework import serializers
import json

FIRM_KEYS = ("imones_kodas", "imones_pvm_kodas", "imones_pavadinimas")

def _norm(s): return (str(s or "")).strip().upper()
def _firm_key_tuple(d): return tuple(_norm(d.get(k)) for k in FIRM_KEYS)

class CustomUserSerializer(serializers.ModelSerializer):
    credits = serializers.DecimalField(read_only=True, max_digits=7, decimal_places=2)

    is_superuser = serializers.BooleanField(read_only=True)
    is_staff     = serializers.BooleanField(read_only=True)

    inbox_email_address = serializers.SerializerMethodField()

    # ВАЖНО: JSONField вместо many=True, чтобы принимать и dict (delete-команды), и list
    purchase_defaults = serializers.JSONField(required=False)
    sales_defaults    = serializers.JSONField(required=False)

    lineitem_rules    = serializers.JSONField(required=False)
    company_replace_rules = serializers.JSONField(required=False)

    extra_settings    = serializers.JSONField(required=False, allow_null=True)

    rivile_erp_extra_fields = serializers.JSONField(required=False, allow_null=True)
    rivile_gama_extra_fields = serializers.JSONField(required=False, allow_null=True)
    butent_extra_fields      = serializers.JSONField(required=False, allow_null=True)
    finvalda_extra_fields    = serializers.JSONField(required=False, allow_null=True)
    centas_extra_fields      = serializers.JSONField(required=False, allow_null=True)
    agnum_extra_fields       = serializers.JSONField(required=False, allow_null=True)
    optimum_extra_fields       = serializers.JSONField(required=False, allow_null=True)
    dineta_extra_fields       = serializers.JSONField(required=False, allow_null=True)
    debetas_extra_fields       = serializers.JSONField(required=False, allow_null=True)
    site_pro_extra_fields       = serializers.JSONField(required=False, allow_null=True)
    pragma3_extra_fields       = serializers.JSONField(required=False, allow_null=True)
    pragma4_extra_fields       = serializers.JSONField(required=False, allow_null=True)

    class Meta:
        model = CustomUser
        fields = [
            'id','email','password','first_name','last_name',
            'stripe_customer_id','subscription_status','subscription_plan',
            'subscription_start_date','subscription_end_date',
            'credits','default_accounting_program',
            'company_name','company_code','vat_code',
            'company_iban','company_address','company_country_iso',
            'purchase_defaults','sales_defaults','view_mode',
            'extra_settings', 'is_superuser','is_staff', 'lineitem_rules',
            'rivile_erp_extra_fields', 'rivile_gama_extra_fields', 'butent_extra_fields','finvalda_extra_fields',
            'centas_extra_fields','agnum_extra_fields','debetas_extra_fields','site_pro_extra_fields',
            'pragma3_extra_fields', 'pragma4_extra_fields', 'optimum_extra_fields', 'dineta_extra_fields',
            'inbox_email_address', 'has_waybill_access', 'company_replace_rules', 'min_ilgalaikis_turtas_amount'
        ]
        read_only_fields = ('credits', 'has_waybill_access')
        extra_kwargs = {
            'password': {'write_only': True, 'required': True},
            'email':    {'required': True},
            'company_name': {'required': False},
            'company_code': {'required': False},
            'company_country_iso': {'required': False},
            'view_mode': {'required': False},
        }

    # --------- validators ----------
    def validate_view_mode(self, value):
        if value is None: return value
        v = str(value).lower()
        allowed = {CustomUser.VIEW_MODE_SINGLE, CustomUser.VIEW_MODE_MULTI}
        if v not in allowed:
            raise serializers.ValidationError("view_mode must be 'single' or 'multi'.")
        return v
    
    def get_inbox_email_address(self, obj):
        if obj.email_inbox_token:
            return f"{obj.email_inbox_token}@in.atlyginimoskaiciuokle.com"
        return None

    def validate_extra_settings(self, value):
        if value in (None, ""): return None
        if isinstance(value, str):
            try: value = json.loads(value)
            except Exception: raise serializers.ValidationError("extra_settings must be valid JSON")
        if not isinstance(value, dict):
            raise serializers.ValidationError("extra_settings must be a JSON object")
        return value

    def _validate_extra_dict(self, value, field_name):
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except Exception:
                raise serializers.ValidationError(f"{field_name} must be valid JSON")
        if not isinstance(value, dict):
            raise serializers.ValidationError(f"{field_name} must be a JSON object")
    
        # ── Защита nested структуры ──
        # Если пришёл плоский dict (старый фронтенд), а на сервере уже nested —
        # оборачиваем в __all__, сохраняя остальные per-company профили.
        incoming_is_flat = (
            "__all__" not in value
            and any("_" in k and not k.startswith("__") for k in value)
        )
    
        if incoming_is_flat and self.instance:
            current = getattr(self.instance, field_name, None)
            if isinstance(current, dict) and "__all__" in current:
                # Сервер уже nested, а фронтенд шлёт плоский → wrap в __all__
                merged = dict(current)  # копия со всеми per-company профилями
                merged["__all__"] = value  # обновляем только __all__
                return merged
    
        return value


    def validate_rivile_erp_extra_fields(self, value):
        return self._validate_extra_dict(value, "rivile_erp_extra_fields")

    def validate_rivile_gama_extra_fields(self, value):
        return self._validate_extra_dict(value, "rivile_gama_extra_fields")

    def validate_butent_extra_fields(self, value):
        return self._validate_extra_dict(value, "butent_extra_fields")

    def validate_finvalda_extra_fields(self, value):
        return self._validate_extra_dict(value, "finvalda_extra_fields")

    def validate_centas_extra_fields(self, value):
        return self._validate_extra_dict(value, "centas_extra_fields")

    def validate_agnum_extra_fields(self, value):
        return self._validate_extra_dict(value, "agnum_extra_fields")
    
    def validate_optimum_extra_fields(self, value):
        return self._validate_extra_dict(value, "optimum_extra_fields")
    
    def validate_dineta_extra_fields(self, value):
        return self._validate_extra_dict(value, "dineta_extra_fields")
    
    def validate_debetas_extra_fields(self, value):
        return self._validate_extra_dict(value, "debetas_extra_fields")
    
    def validate_site_pro_extra_fields(self, value):
        return self._validate_extra_dict(value, "site_pro_extra_fields")
    
    def validate_pragma3_extra_fields(self, value):
        return self._validate_extra_dict(value, "pragma3_extra_fields")
    
    def validate_pragma4_extra_fields(self, value):
        return self._validate_extra_dict(value, "pragma4_extra_fields")



    # --------- helpers ----------
    def _coerce_defaults_input(self, incoming, field_name):
        """
        Принимает то, что пришло в purchase_defaults / sales_defaults:
        - строка JSON -> парсим
        - dict c командами удаления -> вернём (None, delete_index, delete_match)
        - обычный dict -> завернём в список
        - список -> как есть
        """
        if incoming is None:
            return (None, None, None)

        if isinstance(incoming, str):
            try:
                incoming = json.loads(incoming)
            except Exception:
                raise serializers.ValidationError({field_name: "must be valid JSON"})

        # delete по индексу
        if isinstance(incoming, dict) and "__delete_index__" in incoming:
            di = incoming["__delete_index__"]
            if not isinstance(di, int) or di < 0:
                raise serializers.ValidationError({field_name: {"__delete_index__": "must be non-negative integer"}})
            return (None, di, None)

        # delete по совпадению фирмы
        if isinstance(incoming, dict) and "__delete_match__" in incoming:
            dm = incoming["__delete_match__"]
            if not isinstance(dm, dict):
                raise serializers.ValidationError({field_name: {"__delete_match__": "must be object"}})
            dm = {k: dm.get(k) for k in FIRM_KEYS if dm.get(k)}
            if not dm:
                raise serializers.ValidationError({field_name: {"__delete_match__": f"provide at least one of {FIRM_KEYS}"}})
            return (None, None, dm)

        # обычные данные
        if isinstance(incoming, dict):
            return ([incoming], None, None)
        if isinstance(incoming, list):
            return (incoming, None, None)

        raise serializers.ValidationError({field_name: "must be an object or an array"})

    def _validate_profile_list(self, lst, field_name):
        """
        Валидируем каждый профиль через DefaultsSerializer (нормализует tipas и пр.).
        """
        out = []
        for i, item in enumerate(lst or []):
            ser = DefaultsSerializer(data=item)
            ser.is_valid(raise_exception=True)
            out.append(ser.validated_data)
        return out

    def _apply_delete_to_list(self, cur_list, delete_index=None, delete_match=None):
        if delete_index is not None:
            if delete_index >= len(cur_list):
                raise serializers.ValidationError({"__delete_index__": "index out of range"})
            del cur_list[delete_index]
            return
        if delete_match is not None:
            goal = {k: _norm(v) for k, v in delete_match.items()}
            def _matches(item): return all(_norm(item.get(k)) == v for k, v in goal.items())
            cur_list[:] = [it for it in cur_list if not _matches(it)]

    def _merge_defaults_list(self, instance_list, incoming_list):
        """
        PATCH-мердж по фирме: если совпал ключ (имя/код/PVM-код) — обновляем, иначе добавляем.
        """
        index = {_firm_key_tuple(it): i for i, it in enumerate(instance_list)}
        for item in incoming_list:
            k = _firm_key_tuple(item)
            if any(k):
                if k in index:
                    instance_list[index[k]].update(item)
                else:
                    instance_list.append(item)
            else:
                instance_list.append(item)




    def create(self, validated_data):
        password = validated_data.pop('password')

        # забираем «сырые» payload (могут содержать команды удаления)
        raw_pd = self.initial_data.get('purchase_defaults', None)
        raw_sd = self.initial_data.get('sales_defaults', None)

        # 🔹 НОВОЕ: сырые правила по строкам
        raw_lr = self.initial_data.get('lineitem_rules', None)

        raw_crr = self.initial_data.get('company_replace_rules', None)

        # extra_settings уже провалидирован
        extra   = validated_data.pop('extra_settings', None)

        rivile_extra = validated_data.pop('rivile_erp_extra_fields', None)
        rivile_gama_extra = validated_data.pop('rivile_gama_extra_fields', None)
        butent_extra   = validated_data.pop('butent_extra_fields', None)
        finvalda_extra = validated_data.pop('finvalda_extra_fields', None)
        centas_extra   = validated_data.pop('centas_extra_fields', None)
        agnum_extra    = validated_data.pop('agnum_extra_fields', None)
        optimum_extra    = validated_data.pop('optimum_extra_fields', None)
        dineta_extra    = validated_data.pop('dineta_extra_fields', None)
        debetas_extra    = validated_data.pop('debetas_extra_fields', None)
        site_pro_extra    = validated_data.pop('site_pro_extra_fields', None)
        pragma3_extra    = validated_data.pop('pragma3_extra_fields', None)
        pragma4_extra    = validated_data.pop('pragma4_extra_fields', None)

        validated_data.pop('company_replace_rules', None)

        user = CustomUser.objects.create_user(password=password, **validated_data)
        user.credits = 50

        if raw_crr is not None:
            user.company_replace_rules = normalize_company_replace_rules(raw_crr)
        else:
            user.company_replace_rules = []

        # стартуем со списков
        user.purchase_defaults = []
        user.sales_defaults = []

        # обработка purchase_defaults
        lst, di, dm = self._coerce_defaults_input(raw_pd, 'purchase_defaults')
        if lst is not None:
            lst = self._validate_profile_list(lst, 'purchase_defaults')
            user.purchase_defaults = lst

        # обработка sales_defaults
        lst, di, dm = self._coerce_defaults_input(raw_sd, 'sales_defaults')
        if lst is not None:
            lst = self._validate_profile_list(lst, 'sales_defaults')
            user.sales_defaults = lst

        # 🔹 НОВОЕ: lineitem_rules — полная замена/установка списка
        if raw_lr is not None:
            user.lineitem_rules = normalize_lineitem_rules(raw_lr)
        else:
            user.lineitem_rules = []

        if extra is not None:
            user.extra_settings = extra   # ПОЛНАЯ ЗАМЕНА

        if rivile_extra is not None:
            user.rivile_erp_extra_fields = rivile_extra

        if rivile_gama_extra is not None:
            user.rivile_gama_extra_fields = rivile_gama_extra

        if butent_extra is not None:
            user.butent_extra_fields = butent_extra

        if finvalda_extra is not None:
            user.finvalda_extra_fields = finvalda_extra

        if centas_extra is not None:
            user.centas_extra_fields = centas_extra

        if agnum_extra is not None:
            user.agnum_extra_fields = agnum_extra

        if optimum_extra is not None:
            user.optimum_extra_fields = optimum_extra

        if dineta_extra is not None:
            user.agnum_dineta_fields = dineta_extra

        if debetas_extra is not None:
            user.debetas_extra_fields = debetas_extra

        if site_pro_extra is not None:
            user.site_pro_extra_fields = site_pro_extra

        if pragma3_extra is not None:
            user.pragma3_extra_fields = pragma3_extra

        if pragma4_extra is not None:
            user.pragma4_extra_fields = pragma4_extra

        user.save(update_fields=[
            'credits','purchase_defaults','sales_defaults',
            'extra_settings','lineitem_rules',
            'rivile_erp_extra_fields', 'rivile_gama_extra_fields',
            'butent_extra_fields','finvalda_extra_fields',
            'centas_extra_fields','agnum_extra_fields', 'debetas_extra_fields',
            'site_pro_extra_fields', 'pragma3_extra_fields', 'pragma4_extra_fields', 
            'optimum_extra_fields', 'dineta_extra_fields', 'company_replace_rules',
        ])
        return user
    




    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)

        # текущие списки
        cur_pd = list(instance.purchase_defaults or [])
        cur_sd = list(instance.sales_defaults or [])

        # сырые входные (могут быть delete-команды) для sumiskai defaults
        raw_pd = self.initial_data.get('purchase_defaults', None)
        raw_sd = self.initial_data.get('sales_defaults', None)

        # 🔹 для lineitem_rules НИКАКИХ спец-команд — только список целиком
        raw_lr = self.initial_data.get('lineitem_rules', None)

        raw_crr = self.initial_data.get('company_replace_rules', None)
        validated_data.pop('company_replace_rules', None)

        if raw_crr is not None:
            instance.company_replace_rules = normalize_company_replace_rules(raw_crr)

        # какой метод
        method = (self.context.get('request').method.upper()
                if self.context.get('request') else 'PATCH')

        # --- purchase_defaults ---
        lst, di, dm = self._coerce_defaults_input(raw_pd, 'purchase_defaults')
        if di is not None or dm is not None:
            self._apply_delete_to_list(cur_pd, di, dm)
        elif lst is not None:
            lst = self._validate_profile_list(lst, 'purchase_defaults')
            if method == 'PATCH':
                self._merge_defaults_list(cur_pd, lst)
            else:
                cur_pd = lst

        # --- sales_defaults ---
        lst, di, dm = self._coerce_defaults_input(raw_sd, 'sales_defaults')
        if di is not None or dm is not None:
            self._apply_delete_to_list(cur_sd, di, dm)
        elif lst is not None:
            lst = self._validate_profile_list(lst, 'sales_defaults')
            if method == 'PATCH':
                self._merge_defaults_list(cur_sd, lst)
            else:
                cur_sd = lst

        # extra_settings — ПОЛНАЯ ЗАМЕНА
        if 'extra_settings' in validated_data:
            instance.extra_settings = validated_data.pop('extra_settings')

        if 'rivile_erp_extra_fields' in validated_data:
            instance.rivile_erp_extra_fields = validated_data.pop('rivile_erp_extra_fields')

        if 'rivile_gama_extra_fields' in validated_data:
            instance.rivile_gama_extra_fields = validated_data.pop('rivile_gama_extra_fields')

        if 'butent_extra_fields' in validated_data:
            instance.butent_extra_fields = validated_data.pop('butent_extra_fields')

        if 'finvalda_extra_fields' in validated_data:
            instance.finvalda_extra_fields = validated_data.pop('finvalda_extra_fields')

        if 'centas_extra_fields' in validated_data:
            instance.centas_extra_fields = validated_data.pop('centas_extra_fields')

        if 'agnum_extra_fields' in validated_data:
            instance.agnum_extra_fields = validated_data.pop('agnum_extra_fields')

        if 'optimum_extra_fields' in validated_data:
            instance.optimum_extra_fields = validated_data.pop('optimum_extra_fields')

        if 'dineta_extra_fields' in validated_data:
            instance.dineta_extra_fields = validated_data.pop('dineta_extra_fields')

        if 'debetas_extra_fields' in validated_data:
            instance.debetas_extra_fields = validated_data.pop('debetas_extra_fields')

        if 'site_pro_extra_fields' in validated_data:
            instance.site_pro_extra_fields = validated_data.pop('site_pro_extra_fields')

        if 'pragma3_extra_fields' in validated_data:
            instance.pragma3_extra_fields = validated_data.pop('pragma3_extra_fields')

        if 'pragma4_extra_fields' in validated_data:
            instance.pragma4_extra_fields = validated_data.pop('pragma4_extra_fields')

        # 🔹 lineitem_rules — ПОЛНАЯ ЗАМЕНА СПИСКА
        # фронт всегда шлёт текущий список (с нужным правилом удалённым/изменённым)
        if raw_lr is not None:
            instance.lineitem_rules = normalize_lineitem_rules(raw_lr)

        # остальные поля
        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        if password:
            instance.set_password(password)

        instance.purchase_defaults = cur_pd
        instance.sales_defaults = cur_sd

        instance.save()
        return instance


class CompanyProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanyProfile
        fields = [
            "id",
            "entity_type",
            "name",
            "company_code",
            "vat_code",
            "iban",
            "bank_name",
            "swift",
            "phone",
            "email",
            "address",
            "country_iso",
            "owner_name",
            "iv_certificate_nr",
            "accounting_program",
            "uses_inventory",
            "payment_providers",
            "is_active",
            "archived_at",
            "created_at",
        ]
        read_only_fields = ["id", "created_at", "archived_at"]

    def validate(self, data):
        entity_type = data.get(
            "entity_type",
            self.instance.entity_type if self.instance else None,
        )

        # --- обязательные поля ---
        if entity_type == CompanyProfile.ENTITY_IMONE:
            if not data.get(
                "company_code",
                getattr(self.instance, "company_code", None),
            ):
                raise serializers.ValidationError(
                    {"company_code": "Įmonės kodas privalomas."}
                )
        elif entity_type == CompanyProfile.ENTITY_IV:
            owner = data.get("owner_name", getattr(self.instance, "owner_name", None))
            iv_nr = data.get(
                "iv_certificate_nr",
                getattr(self.instance, "iv_certificate_nr", None),
            )
            if not owner and not iv_nr:
                raise serializers.ValidationError(
                    "Nurodykite savininko vardą arba IV pažymėjimo nr."
                )

        # --- проверка на дубли (в рамках одного юзера) ---
        request = self.context.get("request")
        user = getattr(request, "user", None)

        if user and user.is_authenticated:
            qs = CompanyProfile.objects.filter(user=user, entity_type=entity_type)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)

            def _val(field):
                return str(
                    data.get(field, getattr(self.instance, field, None)) or ""
                ).strip()

            if entity_type == CompanyProfile.ENTITY_IMONE:
                # дубль, если совпал ХОТЯ БЫ один из: kodas / PVM kodas / pavadinimas
                code = _val("company_code")
                vat = _val("vat_code")
                name = _val("name")

                match = Q()
                has_criteria = False
                if code:
                    match |= Q(company_code__iexact=code)
                    has_criteria = True
                if vat:
                    match |= Q(vat_code__iexact=vat)
                    has_criteria = True
                if name:
                    match |= Q(name__iexact=name)
                    has_criteria = True

                if has_criteria and qs.filter(match).exists():
                    raise serializers.ValidationError(
                        "Toks įmonės profilis jau egzistuoja "
                        "(sutampa įmonės kodas, PVM kodas arba pavadinimas)."
                    )

            elif entity_type == CompanyProfile.ENTITY_IV:
                # дубль, если совпали pavadinimas И owner_name
                name = _val("name")
                owner = _val("owner_name")
                if name and owner and qs.filter(
                    name__iexact=name, owner_name__iexact=owner
                ).exists():
                    raise serializers.ValidationError(
                        "Tokia individuali veikla jau egzistuoja."
                    )

        return data

    def create(self, validated_data):
        validated_data["user"] = self.context["request"].user
        profile = super().create(validated_data)
        profile.sync_to_user_billing()

        user = profile.user
        if user.active_company_profile is None:
            user.active_company_profile = profile
            if profile.accounting_program:
                user.default_accounting_program = profile.accounting_program
            user.onboarding_completed = True
            user.save(update_fields=[
                "active_company_profile",
                "default_accounting_program",
                "onboarding_completed",
            ])

            # Osiruoti dokumentai (išrašyti be profilio) → priskirti pirmam profiliui
            from .models import Invoice
            orphan_qs = Invoice.objects.filter(user=user, company_profile__isnull=True)
            updated = orphan_qs.update(company_profile=profile)
            if updated:
                logger.info(
                    "[CompanyProfile] Priskirta %d osiruotų sąskaitų user=%s → profile=%s",
                    updated, user.id, profile.id,
                )

        # Засеваем дефолтные единицы и серии новому профилю (per-company)
        from .models import MeasurementUnit, InvoiceSeries
        MeasurementUnit.create_defaults_for_user(user, profile.id)
        InvoiceSeries.create_defaults_for_user(user, profile.id)

        # Настройки инвойсов для новой фирмы (дефолты из модели)
        InvoiceSettings.objects.get_or_create(user=user, company_profile=profile)

        return profile


class CustomUserAdminListSerializer(CustomUserSerializer):
    """
    Упрощённый сериалайзер для страницы суперюзера:
    без подписочных и Stripe-полей, без password.
    """
    last_payment_date = serializers.SerializerMethodField()
    inv_subscription_status = serializers.SerializerMethodField()
    total_spent = serializers.SerializerMethodField()

    company_profiles_count = serializers.IntegerField(read_only=True)
    credits_this_month = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    credits_prev_month = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    credits_90d = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    invoices_this_month = serializers.IntegerField(read_only=True)
    invoices_prev_month = serializers.IntegerField(read_only=True)
    invoices_90d = serializers.IntegerField(read_only=True)
    same_ip_user_ids = serializers.ListField(child=serializers.IntegerField(), read_only=True, allow_null=True)

    class Meta(CustomUserSerializer.Meta):
        model = CustomUser
        fields = [
            'id', 'email', 'first_name', 'last_name',
            'is_active', 'is_staff', 'is_superuser',
            'date_joined', 'last_login',
            'credits', 'default_accounting_program',
            'company_name', 'company_code', 'vat_code',
            'company_iban', 'company_address', 'company_country_iso',
            'purchase_defaults', 'sales_defaults',
            'extra_settings', 'lineitem_rules',
            # Новые поля:
            'last_payment_date',
            'inv_subscription_status',
            'total_spent',
            'company_profiles_count',
            'credits_this_month',
            'credits_prev_month',
            'credits_90d',
            'invoices_this_month',
            'invoices_prev_month',
            'invoices_90d',
            'registration_ip',
            'same_ip_user_ids',
        ]
        read_only_fields = getattr(CustomUserSerializer.Meta, 'read_only_fields', ('credits',))

    def get_last_payment_date(self, obj):
        """Дата последнего платежа за credits (skaitmenizavimas)"""
        last = obj.payments.filter(
            payment_status='paid',
            payment_type='credits'
        ).order_by('-paid_at').first()
        return last.paid_at.isoformat() if last else None

    def get_inv_subscription_status(self, obj):
        """Статус подписки Išrašymas"""
        from .inv_plan import inv_best_sub
        sub = inv_best_sub(obj)
        if sub is None:
            return None
        
        if sub.status == 'trial':
            return 'trial_active'
        elif sub.status == 'active':
            plan = (sub.plan or '').lower()
            if 'yearly' in plan or 'annual' in plan or 'metinis' in plan:
                return 'yearly'
            return 'monthly'
        elif sub.trial_used:
            return 'trial_expired'
        return None

    def get_total_spent(self, obj):
        """Сколько user всего потратил (EUR)"""
        from django.db.models import Sum
        total = obj.payments.filter(
            payment_status='paid'
        ).aggregate(total=Sum('amount_total'))['total']
        
        if total:
            return round(total / 100, 2)  # cents -> EUR
        return None




# Wagtail serializers
# ---------- helpers ----------
def rendition_url(img, spec="fill-800x450|jpegquality-70") -> str:
    """
    Безопасно вернуть URL рендишна Wagtail Image.
    """
    if not img:
        return ""
    try:
        return img.get_rendition(spec).url
    except Exception:
        try:
            return img.file.url
        except Exception:
            return ""
        


def _get_category_of(obj) -> Optional[GuideCategoryPage]:
    try:
        parent = obj.get_parent().specific
    except Exception:
        return None
    return parent if isinstance(parent, GuideCategoryPage) else None


# ==========================
# 1) СПИСОК КАТЕГОРИЙ
# ==========================
class GuideCategoryListSerializer(serializers.ModelSerializer):
    cat_image_url = serializers.SerializerMethodField()
    articles_count = serializers.SerializerMethodField()

    class Meta:
        model = GuideCategoryPage
        fields = (
            "title",
            "slug",
            "description",
            "order",
            "cat_image_url",
            "articles_count",
        )

    def get_cat_image_url(self, obj):
        return rendition_url(obj.cat_image, spec="fill-800x450|jpegquality-70")

    def get_articles_count(self, obj):
        return GuidePage.objects.child_of(obj).live().public().count()


# ==========================
# 2) СПИСОК СТАТЕЙ (карточки)
# ==========================
class GuideArticleListSerializer(serializers.ModelSerializer):
    main_image_url = serializers.SerializerMethodField()
    # 🔹 ново:
    category_slug = serializers.SerializerMethodField()
    category_title = serializers.SerializerMethodField()

    class Meta:
        model = GuidePage
        fields = (
            "id",
            "title",
            "slug",
            "author_name",
            "first_published_at",
            "last_published_at",
            "main_image_url",
            # 🔹 ново:
            "category_slug",
            "category_title",
        )

    def get_main_image_url(self, obj):
        return rendition_url(obj.main_image, spec="fill-800x450|jpegquality-70")

    # 🔹 ново:
    def get_category_slug(self, obj):
        cat = _get_category_of(obj)
        return cat.slug if cat else None

    def get_category_title(self, obj):
        cat = _get_category_of(obj)
        return cat.title if cat else None



# (опционально) Детальная категория с вшитыми статьями
# Можно использовать для эндпоинта /guide-categories/<slug>/
class GuideCategoryDetailSerializer(GuideCategoryListSerializer):
    articles = serializers.SerializerMethodField()

    class Meta(GuideCategoryListSerializer.Meta):
        fields = GuideCategoryListSerializer.Meta.fields + ("articles",)

    def get_articles(self, obj):
        request = self.context.get("request")
        limit = int(request.query_params.get("limit", 100)) if request else 100
        offset = int(request.query_params.get("offset", 0)) if request else 0

        qs = (
            GuidePage.objects.child_of(obj)
            .live()
            .public()
            .specific()
            .order_by("-first_published_at")
        )
        items = qs[offset : offset + limit]
        return GuideArticleListSerializer(items, many=True, context=self.context).data


# ==========================
# 3) ДЕТАЛЬ СТАТЬИ
# ==========================

def _rendition_url(img, spec="fill-1200x675|jpegquality-70"):
    if not img:
        return ""
    try:
        return img.get_rendition(spec).url
    except Exception:
        try:
            return img.file.url
        except Exception:
            return ""

class GuideArticleDetailSerializer(serializers.ModelSerializer):
    main_image_url = serializers.SerializerMethodField()
    body = serializers.SerializerMethodField()
    # 🔹 ново:
    category_slug = serializers.SerializerMethodField()
    category_title = serializers.SerializerMethodField()

    class Meta:
        model = GuidePage
        fields = (
            "id",
            "title",
            "slug",
            "seo_title",
            "search_description",
            "author_name",
            "first_published_at",
            "last_published_at",
            "main_image_url",
            "body",
            # 🔹 ново:
            "category_slug",
            "category_title",
        )

    def get_main_image_url(self, obj):
        return _rendition_url(obj.main_image)

    def get_body(self, obj):
        """
        Возвращаем body как list[{'type': ..., 'value': ...}],
        убирая несериализуемые внутренние объекты Wagtail.
        """
        val = obj.body

        # 1) Обычный StreamValue у Wagtail
        if hasattr(val, "stream_data"):
            try:
                return val.stream_data  # уже список словарей
            except Exception:
                pass
            try:
                # форсируем в prep_value
                return [b.get_prep_value() for b in val]
            except Exception:
                pass

        # 2) Уже list
        if isinstance(val, list):
            return val

        # 3) Обёртка dict ({'stream': [...]} или {'blocks': [...]})
        if isinstance(val, dict):
            stream = val.get("stream")
            blocks = val.get("blocks")
            if isinstance(stream, list):
                return stream
            if isinstance(blocks, list):
                return blocks

        # 4) Бывает RawDataView в raw_data → приводим к dict
        if hasattr(val, "raw_data"):
            try:
                return [dict(item) for item in val.raw_data]
            except Exception:
                try:
                    return [b.get_prep_value() for b in val]
                except Exception:
                    pass

        # 5) Строка → параграф
        if isinstance(val, str) and val.strip():
            return [{"type": "paragraph", "value": val}]

        # 6) Ничего
        return []
    

    def get_category_slug(self, obj):
        cat = _get_category_of(obj)
        return cat.slug if cat else None

    def get_category_title(self, obj):
        cat = _get_category_of(obj)
        return cat.title if cat else None


# ==========================
# Wagtails serializers dlia tinklarastis
# ==========================

def _get_blog_category_of(obj):
    try:
        parent = obj.get_parent().specific
    except Exception:
        return None
    return parent if isinstance(parent, BlogCategoryPage) else None


def streamfield_to_blocks(val):
    """StreamField → list[{'type','value'}] (та же логика, что в гиде)."""
    if hasattr(val, "stream_data"):
        try:
            return val.stream_data
        except Exception:
            pass
        try:
            return [b.get_prep_value() for b in val]
        except Exception:
            pass
    if isinstance(val, list):
        return val
    if isinstance(val, dict):
        stream = val.get("stream")
        blocks_ = val.get("blocks")
        if isinstance(stream, list):
            return stream
        if isinstance(blocks_, list):
            return blocks_
    if hasattr(val, "raw_data"):
        try:
            return [dict(item) for item in val.raw_data]
        except Exception:
            try:
                return [b.get_prep_value() for b in val]
            except Exception:
                pass
    if isinstance(val, str) and val.strip():
        return [{"type": "paragraph", "value": val}]
    return []


class BlogCategoryListSerializer(serializers.ModelSerializer):
    cat_image_url = serializers.SerializerMethodField()
    articles_count = serializers.SerializerMethodField()

    class Meta:
        model = BlogCategoryPage
        fields = (
            "title",
            "slug",
            "description",
            "order",
            "cat_image_url",
            "articles_count",
        )

    def get_cat_image_url(self, obj):
        return rendition_url(obj.cat_image, spec="fill-800x450|jpegquality-70")

    def get_articles_count(self, obj):
        return BlogPostPage.objects.child_of(obj).live().public().count()


class BlogArticleListSerializer(serializers.ModelSerializer):
    main_image_url = serializers.SerializerMethodField()
    category_slug = serializers.SerializerMethodField()
    category_title = serializers.SerializerMethodField()

    class Meta:
        model = BlogPostPage
        fields = (
            "id",
            "title",
            "slug",
            "author_name",
            "first_published_at",
            "last_published_at",
            "main_image_url",
            "category_slug",
            "category_title",
        )

    def get_main_image_url(self, obj):
        return rendition_url(obj.main_image, spec="fill-800x450|jpegquality-70")

    def get_category_slug(self, obj):
        cat = _get_blog_category_of(obj)
        return cat.slug if cat else None

    def get_category_title(self, obj):
        cat = _get_blog_category_of(obj)
        return cat.title if cat else None


class BlogCategoryDetailSerializer(BlogCategoryListSerializer):
    articles = serializers.SerializerMethodField()

    class Meta(BlogCategoryListSerializer.Meta):
        fields = BlogCategoryListSerializer.Meta.fields + ("articles",)

    def get_articles(self, obj):
        request = self.context.get("request")
        limit = int(request.query_params.get("limit", 100)) if request else 100
        offset = int(request.query_params.get("offset", 0)) if request else 0
        qs = (
            BlogPostPage.objects.child_of(obj)
            .live()
            .public()
            .specific()
            .order_by("-first_published_at")
        )
        items = qs[offset : offset + limit]
        return BlogArticleListSerializer(items, many=True, context=self.context).data


class BlogArticleDetailSerializer(serializers.ModelSerializer):
    main_image_url = serializers.SerializerMethodField()
    body = serializers.SerializerMethodField()
    category_slug = serializers.SerializerMethodField()
    category_title = serializers.SerializerMethodField()

    class Meta:
        model = BlogPostPage
        fields = (
            "id",
            "title",
            "slug",
            "seo_title",
            "search_description",
            "author_name",
            "first_published_at",
            "last_published_at",
            "main_image_url",
            "body",
            "category_slug",
            "category_title",
        )

    def get_main_image_url(self, obj):
        return rendition_url(obj.main_image, spec="fill-1200x675|jpegquality-70")

    def get_body(self, obj):
        blocks = streamfield_to_blocks(obj.body)
        for b in blocks:
            if isinstance(b, dict) and b.get("type") == "paragraph" and isinstance(b.get("value"), str):
                b["value"] = expand_db_html(b["value"])
        return blocks

    def get_category_slug(self, obj):
        cat = _get_blog_category_of(obj)
        return cat.slug if cat else None

    def get_category_title(self, obj):
        cat = _get_blog_category_of(obj)
        return cat.title if cat else None





class DinetaSettingsSerializer(serializers.Serializer):
    # --- Фронт отправляет url, мы парсим в server + client ---
    url = serializers.CharField(
        max_length=200,
        required=False,        # не требуется при GET (to_representation)
        allow_blank=True,
        help_text="Dineta URL, pvz.: https://lt4.dineta.eu/dokskenas/login.php",
    )
    username = serializers.CharField(max_length=100)
    password = serializers.CharField(
        write_only=True,
        required=False,        # при повторном PUT можно не менять пароль
        allow_blank=True,
        style={"input_type": "password"},
    )

    storeid = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True,
    )
    posid = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True,
    )

    def validate_url(self, value):
        """Проверяем что URL содержит .dineta.eu и из него можно извлечь server/client."""
        if not value:
            return value
        from docscanner_app.exports.dineta import parse_dineta_url, DinetaError
        try:
            server, client = parse_dineta_url(value)
        except DinetaError as e:
            raise serializers.ValidationError(str(e))
        # Сохраняем разобранные значения для build_settings_dict
        self._parsed_server = server
        self._parsed_client = client
        return value

    def to_representation(self, instance):
        if instance is None:
            return {}
        data = dict(instance)

        # Password masking
        if data.get("password"):
            data["password"] = "••••••••"
        else:
            data["password"] = ""

        server = data.pop("server", "")
        client = data.pop("client", "")
        if server and client:
            if server.startswith("http"):
                data["url"] = f"{server}/{client}/"
            else:
                data["url"] = f"https://{server}.dineta.eu/{client}/"
        else:
            data["url"] = ""

        return data

    def build_settings_dict(self):
        """
        Вызываем после is_valid().
        Возвращает dict для CustomUser.dineta_settings:
        {
            "server": "lt4",
            "client": "ivesklt",
            "username": "...",
            "password": "<encrypted>",
            "storeid": "",
            "posid": "",
        }
        """
        data = dict(self.validated_data)

        # URL → server + client
        url = data.pop("url", "")
        if url:
            data["server"] = getattr(self, "_parsed_server", "")
            data["client"] = getattr(self, "_parsed_client", "")
        else:
            # Если url не передан (повторный PUT без смены URL) —
            # сохраняем старые server/client из текущих настроек
            raise serializers.ValidationError(
                {"url": "Dineta URL yra privalomas"}
            )

        # Пароль
        raw_password = data.pop("password", None)
        if raw_password and raw_password != "••••••••":
            data["password"] = encrypt_password(raw_password)
        else:
            # Пароль не передан — оставляем старый из текущих настроек
            current = getattr(self, "instance", None)
            if isinstance(current, dict) and current.get("password"):
                data["password"] = current["password"]
            else:
                raise serializers.ValidationError(
                    {"password": "Slaptažodis yra privalomas"}
                )

        return data

    


class OptimumSettingsSerializer(serializers.Serializer):
    key = serializers.CharField(write_only=True)

    # метаданные (возвращаем наружу, key не возвращаем)
    verified_at = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    last_ok = serializers.BooleanField(required=False)
    last_error_at = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    last_error = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def to_representation(self, instance):
        """
        instance — dict из user.optimum_settings.
        key наружу не отдаём.
        """
        if instance is None:
            return None
        data = dict(instance)
        if data.get("password"):
            data["password"] = "••••••••"
        else:
            data["password"] = ""
        return data

    def build_success_settings_dict(self, *, verified_at: str):
        """
        После is_valid(): строим dict для сохранения при SUCCESS.
        """
        raw_key = (self.validated_data.get("key") or "").strip()
        if not raw_key:
            raise serializers.ValidationError({"key": "Key is required"})

        return {
            "key": encrypt_password(raw_key),
            "verified_at": verified_at,
            "last_ok": True,
            # очищаем ошибку
            "last_error_at": None,
            "last_error": "",
        }

    @staticmethod
    def build_error_patch(*, error_at: str, error_msg: str):
        """
        Patch для сохранения при ERROR (key не трогаем!).
        """
        return {
            "last_ok": False,
            "last_error_at": error_at,
            "last_error": (error_msg or "")[:300],  # коротко, чтобы не раздувать JSON
        }
    


class MobileAccessKeySerializer(serializers.ModelSerializer):
    # фронт шлёт "email", а в модели sender_email – мапим через source
    email = serializers.EmailField(source="sender_email")

    class Meta:
        model = MobileAccessKey
        fields = [
            "id",
            "email",        # -> sender_email
            "label",
            "key_last4",
            "is_active",
            "created_at",
            "last_used_at",
            "revoked_at",
        ]
        read_only_fields = [
            "id",
            "key_last4",
            "created_at",
            "last_used_at",
            "revoked_at",
        ]



class MobileInboxDocumentSerializer(serializers.ModelSerializer):
    scanned_document_id = serializers.IntegerField(
        source="processed_document_id",
        read_only=True,
    )
    sender_label = serializers.CharField(
        source="access_key.label",
        read_only=True,
    )

    class Meta:
        model = MobileInboxDocument
        fields = [
            "id",
            "original_filename",
            "size_bytes",
            "page_count",
            "sender_email",
            "sender_label",
            "created_at",
            "preview_url",      
            "is_processed",     
            "scanned_document_id",
            "source",
        ]



class PaymentSerializer(serializers.ModelSerializer):
    invoice_url = serializers.SerializerMethodField()
    item = serializers.SerializerMethodField()

    class Meta:
        model = Payments
        fields = [
            'id',
            'paid_at',
            'payment_type',
            'item',
            'credits_purchased',
            'amount_total',
            'net_amount',
            'currency',
            'dok_number',
            'invoice_url',
        ]

    def get_item(self, obj):
        from docscanner_app.payment_lines import payment_line
        return payment_line(obj)

    def get_invoice_url(self, obj):
        """
        Вернём абсолютный URL до API-эндпоинта PDF/данных для PDF.
        Пока сделаем URL вида /api/payments/<id>/invoice/
        """
        request = self.context.get('request')
        if not request:
            return None

        url = reverse('payments-invoice', kwargs={'pk': obj.pk})
        return request.build_absolute_uri(url)






# class GuideCategorySerializer(serializers.ModelSerializer):
#     cat_image_url = serializers.SerializerMethodField()

#     class Meta:
#         model = GuideCategoryPage
#         fields = ("title", "slug", "description", "order", "cat_image_url")

#     def get_cat_image_url(self, obj):
#         # Если есть картинка — вернём удобный рендишн (быстрее и легче),
#         # иначе пустую строку.
#         if getattr(obj, "cat_image", None):
#             try:
#                 # Подбери размер под карточку (16:9). Можно 800x450.
#                 rendition = obj.cat_image.get_rendition("fill-800x450|jpegquality-70")
#                 return rendition.url
#             except Exception:
#                 # Fallback на оригинал (редко потребуется)
#                 try:
#                     return obj.cat_image.file.url
#                 except Exception:
#                     return ""
#         return ""

# class GuideCategoryViewSet(viewsets.ReadOnlyModelViewSet):
#     """
#     Публичный read-only список категорий гида.
#     Возвращает только опубликованные страницы.
#     """
#     queryset = GuideCategoryPage.objects.live().public().order_by("order", "title")
#     serializer_class = GuideCategorySerializer











# class CustomUserSerializer(serializers.ModelSerializer):
#     credits = serializers.DecimalField(read_only=True, max_digits=7, decimal_places=2)
#     purchase_defaults = DefaultsSerializer(required=False)
#     sales_defaults = DefaultsSerializer(required=False)
#     extra_settings = serializers.JSONField(required=False, allow_null=True)

#     class Meta:
#         model = CustomUser
#         fields = [
#             'id', 'email', 'password', 'first_name', 'last_name',
#             'stripe_customer_id', 'subscription_status', 'subscription_plan',
#             'subscription_start_date', 'subscription_end_date',
#             'credits', 'default_accounting_program',
#             'company_name', 'company_code', 'vat_code',
#             'company_iban', 'company_address', 'company_country_iso',
#             'purchase_defaults', 'sales_defaults', 'view_mode',
#             'extra_settings',
#         ]
#         read_only_fields = ('credits',)
#         extra_kwargs = {
#             'password': {'write_only': True, 'required': True},
#             'email':    {'required': True},
#             'company_name': {'required': False},
#             'company_code': {'required': False},
#             'company_country_iso': {'required': False},
#             'view_mode': {'required': False},
#         }

#     def validate_extra_settings(self, value):
#         """
#         Принимаем dict или JSON-строку.
#         Храним как dict, где ключи = активные флаги.
#         Пример: {"operation_date=document_date": 1}
#         """
#         if value in (None, ""):
#             return None
#         if isinstance(value, str):
#             import json
#             try:
#                 value = json.loads(value)
#             except Exception:
#                 raise serializers.ValidationError("extra_settings must be valid JSON")
#         if not isinstance(value, dict):
#             raise serializers.ValidationError("extra_settings must be a JSON object")
#         return value

#     def _merge_defaults(self, instance, validated_data, key):
#         if key not in validated_data:
#             return
#         cur = getattr(instance, key, {}) or {}
#         new = validated_data.pop(key) or {}
#         cur.update(new)
#         setattr(instance, key, cur)

#     def _merge_extra_settings(self, instance, validated_data):
#         if 'extra_settings' not in validated_data:
#             return
#         new = validated_data.pop('extra_settings')
#         request = self.context.get('request')
#         method = (request.method.upper() if request else 'PATCH')

#         if method == 'PATCH':
#             cur = instance.extra_settings or {}
#             if isinstance(cur, dict) and isinstance(new, dict):
#                 cur.update(new)
#                 instance.extra_settings = cur
#                 return
#         instance.extra_settings = new

#     def create(self, validated_data):
#         password = validated_data.pop('password')
#         purchase_defaults = validated_data.pop('purchase_defaults', None)
#         sales_defaults    = validated_data.pop('sales_defaults', None)
#         extra_settings    = validated_data.pop('extra_settings', None)

#         user = CustomUser.objects.create_user(password=password, **validated_data)
#         user.credits = 50
#         if purchase_defaults:
#             base = user.purchase_defaults or {}
#             base.update(purchase_defaults)
#             user.purchase_defaults = base
#         if sales_defaults:
#             base = user.sales_defaults or {}
#             base.update(sales_defaults)
#             user.sales_defaults = base
#         if extra_settings is not None:
#             user.extra_settings = extra_settings
#         user.save(update_fields=['credits', 'purchase_defaults', 'sales_defaults', 'extra_settings'])
#         return user

#     def update(self, instance, validated_data):
#         password = validated_data.pop('password', None)
#         self._merge_defaults(instance, validated_data, 'purchase_defaults')
#         self._merge_defaults(instance, validated_data, 'sales_defaults')
#         self._merge_extra_settings(instance, validated_data)
#         for attr, value in validated_data.items():
#             setattr(instance, attr, value)
#         if password:
#             instance.set_password(password)
#         instance.save()
#         return instance



class ViewModeSerializer(serializers.Serializer):
    view_mode = serializers.ChoiceField(choices=[
        (CustomUser.VIEW_MODE_SINGLE, 'single'),
        (CustomUser.VIEW_MODE_MULTI, 'multi'),
    ])





# class CustomUserSerializer(serializers.ModelSerializer):
#     credits = serializers.DecimalField(read_only=True, max_digits=7, decimal_places=2)
#     purchase_defaults = DefaultsSerializer(required=False)
#     sales_defaults = DefaultsSerializer(required=False)

#     class Meta:
#         model = CustomUser
#         fields = [
#             'id', 'email', 'password', 'first_name', 'last_name',
#             'stripe_customer_id', 'subscription_status', 'subscription_plan',
#             'subscription_start_date', 'subscription_end_date',
#             'credits', 'default_accounting_program',
#             'company_name', 'company_code', 'vat_code',
#             'company_iban', 'company_address', 'company_country_iso',
#             'purchase_defaults', 'sales_defaults', 'view_mode',
#         ]
#         read_only_fields = ('credits',)
#         extra_kwargs = {
#             'password': {'write_only': True, 'required': True},
#             'email':    {'required': True},
#             'company_name': {'required': False},
#             'company_code': {'required': False},
#             'company_country_iso': {'required': False},
#         }

#     # Хелпер: аккуратно мерджим JSON-дефолты, не затирая отсутствующие ключи
#     def _merge_defaults(self, instance, validated_data, key):
#         if key not in validated_data:
#             return
#         cur = getattr(instance, key, {}) or {}
#         new = validated_data.pop(key) or {}
#         cur.update(new)  # обновляем только переданные поля
#         setattr(instance, key, cur)

#     def create(self, validated_data):
#         password = validated_data.pop('password')
#         # вытащим дефолты (если пришли) до create_user
#         purchase_defaults = validated_data.pop('purchase_defaults', None)
#         sales_defaults = validated_data.pop('sales_defaults', None)

#         user = CustomUser.objects.create_user(password=password, **validated_data)

#         # стартовые кредиты (как у вас)
#         user.credits = 50

#         # применим дефолты, если прислали
#         if purchase_defaults:
#             base = user.purchase_defaults or {}
#             base.update(purchase_defaults)
#             user.purchase_defaults = base
#         if sales_defaults:
#             base = user.sales_defaults or {}
#             base.update(sales_defaults)
#             user.sales_defaults = base

#         user.save(update_fields=['credits', 'purchase_defaults', 'sales_defaults'])
#         return user

#     def update(self, instance, validated_data):
#         password = validated_data.pop('password', None)

#         # сначала мерджим JSON-дефолты (если пришли)
#         self._merge_defaults(instance, validated_data, 'purchase_defaults')
#         self._merge_defaults(instance, validated_data, 'sales_defaults')

#         # остальные простые поля
#         for attr, value in validated_data.items():
#             setattr(instance, attr, value)

#         if password:
#             instance.set_password(password)

#         instance.save()
#         return instance

#     def validate(self, attrs):
#         # При PATCH требуем обязательные поля (ваша логика)
#         request = self.context.get('request')
#         if request and request.method == 'PATCH':
#             required = ['company_name', 'company_code', 'company_country_iso']
#             for field in required:
#                 if field in attrs and not attrs[field]:
#                     raise serializers.ValidationError({field: 'This field is required.'})
#         return attrs















# class CustomUserSerializer(serializers.ModelSerializer):
#     credits = serializers.DecimalField(read_only=True, max_digits=7, decimal_places=2)

#     class Meta:
#         model = CustomUser
#         fields = [
#             'id', 'email', 'password', 'first_name', 'last_name',
#             'stripe_customer_id', 'subscription_status', 'subscription_plan',
#             'subscription_start_date', 'subscription_end_date',
#             'credits', 'default_accounting_program',
#             'company_name', 'company_code', 'vat_code',
#             'company_iban', 'company_address', 'company_country_iso'
#         ]
#         read_only_fields = ('credits',)
#         extra_kwargs = {
#             'password': {'write_only': True, 'required': True},
#             'email':    {'required': True},
#             'company_name': {'required': False},
#             'company_code': {'required': False},
#             'company_country_iso': {'required': False},
#         }

#     def create(self, validated_data):
#         password = validated_data.pop('password')
#         user = CustomUser.objects.create_user(password=password, **validated_data)
#         user.credits = 50
#         user.save(update_fields=['credits'])
#         return user

#     def update(self, instance, validated_data):
#         password = validated_data.pop('password', None)
#         for attr, value in validated_data.items():
#             setattr(instance, attr, value)
#         if password:
#             instance.set_password(password)
#         instance.save()
#         return instance

#     def validate(self, attrs):
#         # При PATCH требуем обязательные поля
#         request = self.context.get('request')
#         if request and request.method == 'PATCH':
#             required = ['company_name', 'company_code', 'company_country_iso']
#             for field in required:
#                 # Если явно приходит None или пустая строка, это ошибка
#                 if field in attrs and not attrs[field]:
#                     raise serializers.ValidationError({field: 'This field is required.'})
#         return attrs
    


class AdClickSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdClick
        fields = "__all__"
        read_only_fields = ("user", "ip_address", "user_agent", "created_at")





# class CustomUserSerializer(serializers.ModelSerializer):
#     credits = serializers.DecimalField(read_only=True, max_digits=7, decimal_places=2)

#     class Meta:
#         model = CustomUser
#         fields = [
#             'id', 'email', 'password', 'first_name', 'last_name',
#             'stripe_customer_id', 'subscription_status', 'subscription_plan',
#             'subscription_start_date', 'subscription_end_date',
#             'credits', 'default_accounting_program', 'company_name', 'company_code', 'vat_code'
#         ]
#         read_only_fields = ('credits',)
#         extra_kwargs = {
#             'password': {'write_only': True, 'required': True},
#             'email':    {'required': True},
#         }

#     def create(self, validated_data):
#         password = validated_data.pop('password')
#         # 1) Создаём пользователя
#         user = CustomUser.objects.create_user(password=password, **validated_data)
#         # 2) Начисляем ему 300 кредитов
#         user.credits = 300
#         user.save(update_fields=['credits'])
#         return user
    
#     def update(self, instance, validated_data):
#         password = validated_data.pop('password', None)
#         for attr, value in validated_data.items():
#             setattr(instance, attr, value)
#         if password:
#             instance.set_password(password)
#         instance.save()
#         return instance



# Optimizacija skorosti zagruzki

class CounterpartySerializer(serializers.Serializer):
    key = serializers.CharField()
    id = serializers.CharField(allow_null=True, required=False)
    name = serializers.CharField(allow_blank=True, required=False)
    vat = serializers.CharField(allow_blank=True, required=False)
    docs_count = serializers.IntegerField()






#NEW - dlia israsymas
"""
DokSkenas — Sąskaitų išrašymas
Serializers for Counterparty, InvoiceSettings, Invoice, InvoiceLineItem.
"""

from rest_framework import serializers
from django.db import transaction

from .models import Counterparty, InvoiceSettings, Invoice, InvoiceLineItem


# ────────────────────────────────────────────────────────────
# Counterparty
# ────────────────────────────────────────────────────────────

class InvoiceCounterpartySerializer(serializers.ModelSerializer):
    class Meta:
        model = Counterparty
        fields = [
            "id",
            "name",
            "name_normalized",
            "company_code",
            "vat_code",
            "address",
            "country",
            "country_iso",
            "phone",
            "email",
            "bank_name",
            "iban",
            "swift",
            "is_person",
            "default_role",
            "id_programoje",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "name_normalized", "created_at", "updated_at"]


class InvoiceCounterpartyListSerializer(serializers.ModelSerializer):
    """Лёгкая версия для списков и автозаполнения."""

    class Meta:
        model = Counterparty
        fields = [
            "id",
            "name",
            "company_code",
            "vat_code",
            "address",
            "country",
            "country_iso",
            "phone",
            "email",
            "bank_name",
            "iban",
            "swift",
            "is_person",
            "default_role",
            "id_programoje",
            "extra_info",       
            "delivery_address",
        ]


# ────────────────────────────────────────────────────────────
# InvoiceSettings
# ────────────────────────────────────────────────────────────

class InvoiceSettingsSerializer(serializers.ModelSerializer):
    logo_url = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceSettings
        fields = [
            "logo", "logo_url",
            "default_currency", "default_vat_percent", "default_payment_days",
            "email_subject_template", "email_body_template",
        ]
        read_only_fields = ["id", "logo_url"]
        extra_kwargs = {
            "logo": {"write_only": True, "required": False},
        }

    def get_logo_url(self, obj):
        if obj.logo and hasattr(obj.logo, "url"):
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.logo.url)
            return obj.logo.url
        return None


# ────────────────────────────────────────────────────────────
# InvoiceLineItem
# ────────────────────────────────────────────────────────────

class InvoiceLineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLineItem
        fields = [
            "id",
            "line_id",
            # Продукт
            "prekes_kodas",
            "prekes_barkodas",
            "prekes_pavadinimas",
            "prekes_tipas",
            "preke_paslauga",
            # Количество / цена
            "unit",
            "quantity",
            "price",
            "price_with_vat",
            "subtotal",
            "vat",
            "vat_percent",
            "total",
            "discount_with_vat",
            "discount_wo_vat",
            "discount_percent",
            "sort_order",
            "kredito_saskaita",
            "pvm_saskaita",
            "fixed_asset",
        ]
        read_only_fields = ["id"]


class InvoiceScanPreviewMixin(serializers.Serializer):
    source_document_id = serializers.IntegerField(
        source="scanned_document_id",
        read_only=True,
    )
    source_document_preview_url = serializers.SerializerMethodField()
    source_document_original_filename = serializers.SerializerMethodField()

    def get_source_document_original_filename(self, obj):
        doc = getattr(obj, "scanned_document", None)
        return getattr(doc, "original_filename", "") if doc else ""

    def get_source_document_preview_url(self, obj):
        doc = getattr(obj, "scanned_document", None)
        if not doc:
            return ""

        request = self.context.get("request")

        if doc.preview_url:
            return doc.preview_url

        if doc.file and hasattr(doc.file, "url"):
            url = doc.file.url
            return request.build_absolute_uri(url) if request else url

        return ""


# ────────────────────────────────────────────────────────────
# Invoice — List (лёгкий, для таблицы)
# ────────────────────────────────────────────────────────────

class InvoiceListSerializer(InvoiceScanPreviewMixin, serializers.ModelSerializer):
    """Для списка счетов — без autocomplete полей, без line items."""

    full_number = serializers.ReadOnlyField()
    is_from_scan = serializers.ReadOnlyField()
    can_create_credit = serializers.ReadOnlyField()
    can_delete = serializers.ReadOnlyField()
    line_items_count = serializers.IntegerField(read_only=True)
    buyer_display = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()
    paid_amount = serializers.DecimalField(
        max_digits=12, decimal_places=4, read_only=True,
    )
    last_payment_date = serializers.DateField(read_only=True)
    has_proposed_payments = serializers.SerializerMethodField()
    email_sent_count = serializers.IntegerField(read_only=True)
    email_last_status = serializers.CharField(read_only=True)
    has_fixed_asset = serializers.BooleanField(read_only=True, default=False)
    is_etsy = serializers.BooleanField(read_only=True, default=False)
    is_woo = serializers.BooleanField(read_only=True, default=False)
    is_shopify = serializers.BooleanField(read_only=True, default=False)

    def get_has_proposed_payments(self, obj):
        if hasattr(obj, '_has_proposed'):
            return obj._has_proposed
        return obj.payment_allocations.filter(status="proposed").exists()

    class Meta:
        model = Invoice
        fields = [
            "id",
            "uuid",
            "invoice_type",
            "status",
            "full_number",
            "document_series",
            "document_number",
            "invoice_date",
            "due_date",
            "buyer_name",
            "buyer_display",
            "currency",
            "amount_wo_vat",
            "vat_amount",
            "amount_with_vat",
            "pvm_tipas",
            "sent_at",
            "paid_at",
            "line_items_count",
            "source_invoice",
            "exported",         
            "exported_at",
            "rivile_api_status",
            "dineta_api_status",
            "optimum_api_status",
            'site_pro_api_status',
            'site_pro_last_try_date',      
            "is_overdue",
            "can_create_pvm_sf",  
            "can_create_credit",
            "is_from_scan",
            "source_document_id",
            "source_document_preview_url",
            "can_delete",
            "source_document_original_filename",
            "created_at",
            "updated_at",
            "paid_amount",
            "last_payment_date",
            "has_proposed_payments",
            "email_sent_count",
            "email_last_status",
            "has_fixed_asset",
            "is_etsy",
            "is_woo",
            "is_shopify",       
        ]

    def get_is_overdue(self, obj):
        if obj.status in ("issued", "sent") and obj.due_date:
            return obj.due_date < date.today()
        return False

    def get_buyer_display(self, obj):
        """Покупатель: имя + код компании."""
        if obj.buyer_id:
            return f"{obj.buyer_name} ({obj.buyer_id})"
        return obj.buyer_name or ""


# ────────────────────────────────────────────────────────────
# Invoice — Detail (полный, с line items)
# ────────────────────────────────────────────────────────────

class InvoiceDetailSerializer(InvoiceScanPreviewMixin, serializers.ModelSerializer):
    """Полный сериализатор для просмотра и редактирования."""

    line_items = InvoiceLineItemSerializer(many=True, read_only=True)
    full_number = serializers.ReadOnlyField()
    is_editable = serializers.ReadOnlyField()
    can_be_sent = serializers.ReadOnlyField()
    can_create_pvm_sf = serializers.ReadOnlyField()
    can_create_credit = serializers.ReadOnlyField()
    is_from_scan = serializers.ReadOnlyField()
    can_delete = serializers.ReadOnlyField()
    public_url = serializers.ReadOnlyField()
    pdf_url = serializers.SerializerMethodField()
    paid_amount = serializers.DecimalField(
        max_digits=12, decimal_places=4, read_only=True,
    )
    last_payment_date = serializers.DateField(read_only=True)
    has_proposed_payments = serializers.SerializerMethodField()
    payment_link_url = serializers.URLField(read_only=True)
    payment_link_provider = serializers.CharField(read_only=True)
    payment_link_created_at = serializers.DateTimeField(read_only=True)

    def get_has_proposed_payments(self, obj):
        return obj.payment_allocations.filter(status="proposed").exists()

    class Meta:
        model = Invoice
        fields = [
            "id",
            "uuid",
            "invoice_type",
            "status",
            "full_number",
            "is_editable",
            "can_be_sent",
            "can_create_pvm_sf",
            "public_url",
            "pdf_url",
            "source_invoice",
            # Нумерация / даты
            "document_series",
            "document_number",
            "invoice_date",
            "due_date",
            "operation_date",
            "order_number",
            # Seller
            "seller_counterparty",
            "seller_id_programoje",
            "seller_name",
            "seller_id",
            "seller_vat_code",
            "seller_address",
            "seller_country",
            "seller_country_iso",
            "seller_phone",
            "seller_email",
            "seller_bank_name",
            "seller_iban",
            "seller_swift",
            "seller_is_person",
            "seller_vat_val",
            "seller_extra_info",
            # Buyer
            "buyer_counterparty",
            "buyer_id_programoje",
            "buyer_name",
            "buyer_id",
            "buyer_vat_code",
            "buyer_address",
            "buyer_country",
            "buyer_country_iso",
            "buyer_phone",
            "buyer_email",
            "buyer_bank_name",
            "buyer_iban",
            "buyer_swift",
            "buyer_is_person",
            "buyer_vat_val",
            "buyer_extra_info", 
            "buyer_delivery_address",
            # Суммы
            "currency",
            "language",
            "pvm_tipas",
            "vat_percent",
            "price_input_mode",
            "amount_wo_vat",
            "vat_amount",
            "amount_with_vat",
            "invoice_discount_with_vat",
            "invoice_discount_wo_vat",
            "invoice_discount_percent",
            "delivery_fee",
            "separate_vat",
            "doc_96_str",
            # Мета
            "document_type",
            "document_type_code",
            "pirkimas_pardavimas",
            "note",
            "report_to_isaf",
            "issued_by",
            "received_by",
            # Autocomplete для экспорта
            "prekes_kodas",
            "prekes_barkodas",
            "prekes_pavadinimas",
            "prekes_tipas",
            "preke_paslauga",
            # Экспорт
            "optimum_api_status",
            "optimum_last_try_date",
            "dineta_api_status",
            "dineta_last_try_date",
            "rivile_api_status",
            "rivile_api_last_try",
            'site_pro_api_status',
            'site_pro_last_try_date',
            # PDF / отправка
            "pdf_file",
            "sent_at",
            "sent_to_email",
            "paid_at",
            "cancelled_at",
            "public_link_enabled",
            "payment_link_url",
            "payment_link_provider",
            "payment_link_created_at",
            # Line items
            "line_items",
            # Timestamps
            "created_at",
            "updated_at",
            "auto_create_sf_on_paid",
            "auto_sf_series",
            "auto_sf_send",
            "send_payment_reminders",
            "paid_amount",
            "last_payment_date",
            "has_proposed_payments",
            "can_create_credit",
            "is_from_scan",
            "source_document_id",
            "source_document_preview_url",
            "can_delete",
            "source_document_original_filename",
            "debeto_saskaita",
            "kredito_saskaita",
            "pvm_saskaita",
            "logo_url",
        ]
        read_only_fields = [
            "id",
            "uuid",
            "full_number",
            "logo_url",
            "is_editable",
            "can_be_sent",
            "can_create_pvm_sf",
            "public_url",
            "pdf_url",
            "sent_at",
            "source_document_id",
            "source_document_preview_url",
            "source_document_original_filename",
            "paid_at",
            "cancelled_at",
            "optimum_api_status",
            "optimum_last_try_date",
            "dineta_api_status",
            "dineta_last_try_date",
            "rivile_api_status",
            "rivile_last_try_date",
            'site_pro_api_status',
            'site_pro_last_try_date',
            "created_at",
            "updated_at",
        ]
        extra_kwargs = {
            "pdf_file": {"read_only": True},
        }

    logo_url = serializers.SerializerMethodField()

    def get_logo_url(self, obj):
        try:
            from .utils.invoice_pdf import get_invoice_settings_for
            s = get_invoice_settings_for(obj)
            if s and s.logo and s.logo.storage.exists(s.logo.name):
                request = self.context.get("request")
                if request:
                    return request.build_absolute_uri(s.logo.url)
                return s.logo.url
        except Exception:
            pass
        return None

    def get_pdf_url(self, obj):
        if obj.pdf_file and hasattr(obj.pdf_file, "url"):
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.pdf_file.url)
            return obj.pdf_file.url
        return None


# ────────────────────────────────────────────────────────────
# Invoice — Create / Update (с nested line items)
# ────────────────────────────────────────────────────────────

def _apply_credit_signs(doc_data, lines_data, force=False):
    """
    Kreditinei sąskaitai visos sumos ir kiekiai BD saugomi neigiami.
    Editorius siunčia teigiamas reikšmes — verčiame čia.
    Price ir vat_percent lieka teigiami.
    """
    from decimal import Decimal, InvalidOperation

    if not force and doc_data.get("invoice_type") != "kreditine":
        return

    def _neg(v):
        if v in (None, ""):
            return v
        try:
            d = Decimal(str(v))
        except (InvalidOperation, TypeError, ValueError):
            return v
        return -abs(d) if d != 0 else d

    NEG_DOC_FIELDS = (
        "amount_wo_vat", "vat_amount", "amount_with_vat",
        "invoice_discount_wo_vat", "invoice_discount_with_vat",
    )
    NEG_LINE_FIELDS = (
        "quantity", "subtotal", "vat", "total",
        "discount_wo_vat", "discount_with_vat",
    )

    for f in NEG_DOC_FIELDS:
        if f in doc_data:
            doc_data[f] = _neg(doc_data[f])

    for line in lines_data:
        for f in NEG_LINE_FIELDS:
            if f in line:
                line[f] = _neg(line[f])

class InvoiceWriteSerializer(serializers.ModelSerializer):
    """
    Для создания и обновления Invoice вместе с line items.

    Фронтенд отправляет:
    {
        "invoice_type": "isankstine",
        "buyer_name": "UAB Testas",
        ...
        "line_items": [
            {"prekes_pavadinimas": "Paslauga", "quantity": 1, "price": "100.00", ...},
            ...
        ]
    }
    """

    line_items = InvoiceLineItemSerializer(many=True, required=False)
    seller_type = serializers.CharField(required=False, write_only=True)
    buyer_type = serializers.CharField(required=False, write_only=True)

    class Meta:
        model = Invoice
        fields = [
            "invoice_type",
            "source_invoice",
            # Нумерация
            "document_series",
            "document_number",      
            # Даты
            "invoice_date",
            "due_date",
            "operation_date",
            "order_number",
            # Seller
            "seller_type",
            "seller_counterparty",
            "seller_id_programoje",
            "seller_name",
            "seller_id",
            "seller_vat_code",
            "seller_address",
            "seller_country",       
            "seller_country_iso",   
            "seller_phone",
            "seller_email",
            "seller_bank_name",
            "seller_iban",
            "seller_swift",
            "seller_is_person",
            "seller_vat_val",
            "seller_extra_info",
            # Buyer
            "buyer_type",          
            "buyer_counterparty",
            "buyer_id_programoje",
            "buyer_name",
            "buyer_id",
            "buyer_vat_code",
            "buyer_address",
            "buyer_country",        
            "buyer_country_iso",    
            "buyer_phone",
            "buyer_email",
            "buyer_bank_name",
            "buyer_iban",
            "buyer_swift",
            "buyer_is_person",
            "buyer_vat_val",
            "buyer_extra_info",
            "buyer_delivery_address",
            # Суммы
            "currency",
            "language",
            "pvm_tipas",
            "vat_percent",
            "price_input_mode",
            "amount_wo_vat",
            "vat_amount",
            "amount_with_vat",
            "invoice_discount_with_vat",
            "invoice_discount_wo_vat",
            "invoice_discount_percent",
            "delivery_fee",
            "separate_vat",
            "doc_96_str",
            # Мета
            "document_type",
            "document_type_code",
            "note",
            "report_to_isaf",
            "public_link_enabled",
            "issued_by", "received_by",
            # Line items
            "line_items",
            "auto_create_sf_on_paid",
            "auto_sf_series",
            "auto_sf_send",
            "send_payment_reminders",
            "debeto_saskaita",
            "kredito_saskaita",
            "pvm_saskaita",
        ]

    def validate(self, data):
        if self.instance and self.instance.status == 'cancelled':
            raise serializers.ValidationError(
                "Negalima redaguoti anuliuotos sąskaitos."
            )

        # seller_type → seller_is_person
        seller_type = data.pop('seller_type', None)
        if seller_type is not None:
            data['seller_is_person'] = seller_type == 'fizinis'

        # buyer_type → buyer_is_person
        buyer_type = data.pop('buyer_type', None)
        if buyer_type is not None:
            data['buyer_is_person'] = buyer_type == 'fizinis'

        errors = {}

        # ---- Документ ----
        if not data.get('invoice_type'):
            errors['invoice_type'] = 'Privalomas laukas.'
        if not data.get('document_series'):
            errors['document_series'] = 'Privalomas laukas.'
        if not data.get('currency'):
            errors['currency'] = 'Privalomas laukas.'

        # Проверка уникальности номера
        doc_number = data.get('document_number', '')
        doc_series = data.get('document_series', '')
        if doc_number and doc_series:
            qs = Invoice.objects.filter(
                user=self.context["request"].user,
                document_series=doc_series,
                document_number=doc_number,
            ).exclude(status="cancelled")
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                errors['document_number'] = f'Numeris {doc_series}-{doc_number} jau užimtas.'

        # ---- Seller (при update) ----
        if self.instance:
            if not data.get('seller_name', self.instance.seller_name):
                errors['seller_name'] = 'Privalomas laukas.'
            if not data.get('seller_id', self.instance.seller_id):
                errors['seller_id'] = 'Privalomas laukas.'
            if not (data.get('seller_country') or data.get('seller_country_iso') or self.instance.seller_country_iso):
                errors['seller_country'] = 'Privalomas laukas.'
            seller_is_person = data.get('seller_is_person', self.instance.seller_is_person)
            if seller_is_person is None:
                errors['seller_is_person'] = 'Privalomas laukas.'

        # ---- Buyer ----
        if not data.get('buyer_name'):
            errors['buyer_name'] = 'Privalomas laukas.'
        if not data.get('buyer_id'):
            errors['buyer_id'] = 'Privalomas laukas.'
        if not data.get('buyer_country') and not data.get('buyer_country_iso'):
            errors['buyer_country'] = 'Privalomas laukas.'
        if data.get('buyer_is_person') is None:
            errors['buyer_is_person'] = 'Privalomas laukas.'

        # ---- Line items ----
        # Redaguojant esamą sąskaitą be eilučių pakeitimų frontas eilučių nesiunčia -
        # eilutės ir sumos lieka kaip išsaugotos
        lines_sent = 'line_items' in data or not self.instance
        line_items = data.get('line_items', [])
        if lines_sent and not line_items:
            errors['line_items'] = 'Turi būti bent viena eilutė.'
        elif line_items:
            line_errors = []
            for idx, li in enumerate(line_items):
                li_err = {}
                if not li.get('prekes_pavadinimas'):
                    li_err['prekes_pavadinimas'] = 'Privalomas laukas.'
                if not li.get('prekes_kodas'):
                    li_err['prekes_kodas'] = 'Privalomas laukas.'
                if not li.get('quantity') or li['quantity'] <= 0:
                    li_err['quantity'] = 'Turi būti > 0.'
                if li.get('price') is None:
                    li_err['price'] = 'Privalomas laukas.'
                if not li.get('unit'):
                    li_err['unit'] = 'Privalomas laukas.'
                if li_err:
                    line_errors.append({str(idx): li_err})
            if line_errors:
                errors['line_items'] = line_errors

        # ---- PVM ----
        pvm_tipas = data.get('pvm_tipas', 'taikoma')
        if pvm_tipas == 'taikoma':
            separate_vat = data.get('separate_vat', False)
            if separate_vat:
                for idx, li in enumerate(line_items):
                    if li.get('vat_percent') is None:
                        errors.setdefault('line_items_vat', []).append(
                            f'Eilutė {idx + 1}: PVM % privalomas.'
                        )
            else:
                if data.get('vat_percent') is None:
                    errors['vat_percent'] = 'PVM % privalomas.'

        if errors:
            raise serializers.ValidationError(errors)

        return data

    def validate_seller_counterparty(self, value):
        if value and value.user != self.context["request"].user:
            raise serializers.ValidationError("Kontrahento nerastas.")
        return value

    def validate_buyer_counterparty(self, value):
        if value and value.user != self.context["request"].user:
            raise serializers.ValidationError("Kontrahento nerastas.")
        return value

    @transaction.atomic
    def create(self, validated_data):
        line_items_data = validated_data.pop("line_items", [])
        user = self.context["request"].user

        # Автозаполнение seller из активного профиля (если не передан)
        if not validated_data.get("seller_name"):
            active_profile = None
            active_id = getattr(user, "active_company_profile_id", None)
            if active_id:
                active_profile = CompanyProfile.objects.filter(id=active_id).first()
            for _k, _v in _seller_from_profile(active_profile).items():
                validated_data.setdefault(_k, _v)

        # Country defaults
        validated_data.setdefault("seller_country", "Lietuva")
        validated_data.setdefault("seller_country_iso", "LT")
        validated_data.setdefault("buyer_country", "Lietuva")
        validated_data.setdefault("buyer_country_iso", "LT")

        # Проверка seller после автозаполнения
        if not validated_data.get("seller_name"):
            raise serializers.ValidationError({"seller_name": "Pardavėjo vardas privalomas. Užpildykite nustatymuose."})
        if not validated_data.get("seller_id"):
            raise serializers.ValidationError({"seller_id": "Pardavėjo įmonės kodas privalomas."})
        if validated_data.get("seller_is_person") is None:
            raise serializers.ValidationError({"seller_is_person": "Nurodykite pardavėjo tipą."})

        # Автозаполнение buyer из counterparty (если выбран)
        buyer_cp = validated_data.get("buyer_counterparty")
        if buyer_cp and not validated_data.get("buyer_name"):
            validated_data.setdefault("buyer_name", buyer_cp.name)
            validated_data.setdefault("buyer_id", buyer_cp.company_code)
            validated_data.setdefault("buyer_vat_code", buyer_cp.vat_code)
            validated_data.setdefault("buyer_address", buyer_cp.address)
            validated_data.setdefault("buyer_phone", buyer_cp.phone)
            validated_data.setdefault("buyer_email", buyer_cp.email)
            validated_data.setdefault("buyer_bank_name", buyer_cp.bank_name)
            validated_data.setdefault("buyer_iban", buyer_cp.iban)
            validated_data.setdefault("buyer_swift", buyer_cp.swift)
            validated_data.setdefault("buyer_is_person", buyer_cp.is_person)
            validated_data.setdefault("buyer_id_programoje", buyer_cp.id_programoje)

        # Normalized names
        if validated_data.get("seller_name"):
            validated_data["seller_name_normalized"] = validated_data["seller_name"].strip().upper()
        if validated_data.get("buyer_name"):
            validated_data["buyer_name_normalized"] = validated_data["buyer_name"].strip().upper()

        # Defaults
        validated_data.setdefault("pirkimas_pardavimas", "pardavimas")
        validated_data["status"] = "draft"

        # Visos išrašytos sąskaitos priskiriamos vartotojo aktyviam company profile.
        if not validated_data.get("company_profile_id") and not validated_data.get("company_profile"):
            active_id = getattr(user, "active_company_profile_id", None)
            if active_id:
                validated_data["company_profile_id"] = active_id

        invoice = Invoice.objects.create(user=user, **validated_data)

        # Line items
        for idx, li_data in enumerate(line_items_data):
            li_data.pop("id", None)
            li_data.pop("sort_order", None)
            InvoiceLineItem.objects.create(
                invoice=invoice,
                sort_order=idx,
                **li_data,
            )

        apply_invoice_totals(invoice)

        return invoice

    @transaction.atomic
    def update(self, instance, validated_data):
        line_items_data = validated_data.pop("line_items", None)

        # Pagal sąskaitą parduotas IT: eilutės ir sumos neliečiamos
        from .models import FixedAsset

        if FixedAsset.objects.filter(sale_invoice=instance).exists():
            line_items_data = None
            for field in (
                "amount_wo_vat", "vat_amount", "amount_with_vat",
                "invoice_discount_wo_vat", "invoice_discount_with_vat",
                "currency", "vat_percent", "pvm_tipas", "invoice_type",
                "invoice_date", "operation_date",
            ):
                validated_data.pop(field, None)

        # Draft kreditinė lieka teigiama.
        # Išrašyta kreditinė BD turi likti neigiama.
        effective_type = validated_data.get(
            "invoice_type",
            instance.invoice_type,
        )

        if (
            effective_type == "kreditine"
            and instance.status != "draft"
        ):
            _apply_credit_signs(
                validated_data,
                line_items_data or [],
                force=True,
            )

        # Normalized names
        if validated_data.get("seller_name"):
            validated_data["seller_name_normalized"] = (
                validated_data["seller_name"].strip().upper()
            )
        
        if validated_data.get("buyer_name"):
            validated_data["buyer_name_normalized"] = (
                validated_data["buyer_name"].strip().upper()
            )

        # Update invoice fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if line_items_data is not None:
            instance.line_items.all().delete()
            for idx, li_data in enumerate(line_items_data):
                li_data.pop("id", None)
                li_data.pop("sort_order", None)
                InvoiceLineItem.objects.create(
                    invoice=instance,
                    sort_order=idx,
                    **li_data,
                )

        # Perskaičiuoti PVM kodus, kredito sąskaitas ir vat sumas eilutėms
        if line_items_data is not None:
            instance.assign_pvm_codes()
            instance.save(update_fields=[
                "pvm_kodas", "amount_wo_vat", "vat_amount", "amount_with_vat",
            ])
            apply_invoice_totals(instance)

            # Regeneruoti DK įrašą, jei sąskaita jau išrašyta
            if instance.status == "issued" and instance.invoice_type != "isankstine":
                try:
                    from .utils.journal_generators import sync_invoice_journal_entry
                    sync_invoice_journal_entry(instance)
                except Exception as e:
                    logger.warning("[InvoiceUpdate] DK sync failed for %s: %s", instance.id, e)

        return instance

    def to_representation(self, instance):
        """После create/update возвращаем полный detail."""
        return InvoiceDetailSerializer(instance, context=self.context).data


# ────────────────────────────────────────────────────────────
# Invoice — Public (для покупателя по uuid, без лишних полей)
# ────────────────────────────────────────────────────────────

class InvoicePublicSerializer(serializers.ModelSerializer):
    """Для public page /sf/{uuid} — только то что нужно покупателю."""

    line_items = InvoiceLineItemSerializer(many=True, read_only=True)
    full_number = serializers.ReadOnlyField()
    logo_url = serializers.SerializerMethodField()

    def get_logo_url(self, obj):
            try:
                from .utils.invoice_pdf import get_invoice_settings_for
                inv_settings = get_invoice_settings_for(obj)
                if not inv_settings:
                    return None
                if inv_settings.logo and inv_settings.logo.storage.exists(inv_settings.logo.name):
                    request = self.context.get('request')
                    if request:
                        return request.build_absolute_uri(inv_settings.logo.url)
                    # Fallback: use SITE_URL_BACKEND
                    from django.conf import settings as django_settings
                    backend_url = getattr(django_settings, 'SITE_URL_BACKEND', '')
                    return f"{backend_url}{inv_settings.logo.url}" if backend_url else inv_settings.logo.url
            except Exception:
                pass
            return None

    class Meta:
        model = Invoice
        fields = [
            "uuid",
            "invoice_type",
            "status",
            "full_number",
            "document_series",
            "document_number",
            "invoice_date",
            "due_date",
            # Seller (покупатель видит кто выставил)
            "seller_name",
            "seller_id",
            "seller_vat_code",
            "seller_address",
            "seller_phone",
            "seller_email",
            "seller_bank_name",
            "seller_iban",
            "seller_swift",
            # Buyer
            "buyer_name",
            "buyer_id",
            "buyer_vat_code",
            "buyer_address",
            # Суммы
            "currency",
            "language",
            "pvm_tipas",
            "vat_percent",
            "amount_wo_vat",
            "vat_amount",
            "amount_with_vat",
            "delivery_fee",
            "invoice_discount_with_vat",
            "note",
            # Line items
            "line_items",

            "logo_url",
            "payment_link_url",
            "payment_link_provider",
            "paid_amount",
            "paid_at",
            "seller_extra_info",
            "seller_is_person",
            "buyer_phone",
            "buyer_email",
            "issued_by",
            "received_by",
        ]







class MeasurementUnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = MeasurementUnit
        fields = ["id", "code", "name", "sort_order", "is_active", "is_default"]


class InvoiceSeriesSerializer(serializers.ModelSerializer):
    preview = serializers.SerializerMethodField()
    invoice_type_display = serializers.CharField(
        source="get_invoice_type_display", read_only=True
    )

    class Meta:
        model = InvoiceSeries
        fields = [
            "id", "invoice_type", "invoice_type_display", "prefix",
            "next_number", "padding", "is_default", "is_active",
            "preview", "created_at",
        ]
        read_only_fields = ["created_at"]

    def get_preview(self, obj):
        return obj.preview()
    



class ProductListSerializer(serializers.ModelSerializer):
    """Лёгкий сериализатор для списка."""
    measurement_unit_code = serializers.CharField(
        source="measurement_unit.code", read_only=True, default=""
    )

    class Meta:
        model = Product
        fields = [
            "id", "preke_paslauga", "pavadinimas", "kodas", "barkodas",
            "measurement_unit", "measurement_unit_code",
            "pardavimo_kaina", "pvm_procentas",
            "created_at",
        ]


class ProductSerializer(serializers.ModelSerializer):
    """Полный сериализатор для CRUD."""
    measurement_unit_code = serializers.CharField(
        source="measurement_unit.code", read_only=True, default=""
    )

    class Meta:
        model = Product
        fields = [
            "id", "preke_paslauga", "pavadinimas", "kodas", "barkodas",
            "measurement_unit", "measurement_unit_code",
            "pardavimo_kaina", "pvm_procentas",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_kodas(self, value):
        user = self.context["request"].user
        if self.instance:
            profile_id = self.instance.company_profile_id
        else:
            profile_id = getattr(user, "active_company_profile_id", None)
        qs = Product.objects.filter(user=user, company_profile_id=profile_id, kodas=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Toks kodas jau egzistuoja.")
        return value

    def validate_measurement_unit(self, value):
        if value and value.user != self.context["request"].user:
            raise serializers.ValidationError("Matavimo vienetas nerastas.")
        return value
    



# ═══════════════════════════════════════════════════════════
# Periodines saskaitos
# ═══════════════════════════════════════════════════════════

class RecurringInvoiceLineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecurringInvoiceLineItem
        fields = [
            "prekes_pavadinimas", "prekes_kodas", "prekes_barkodas",
            "preke_paslauga", "unit", "quantity", "price",
            "price_with_vat", "total",
            "vat_percent", "discount_wo_vat", "discount_with_vat",
            "discount_percent", "sort_order",
        ]


class RecurringInvoiceListSerializer(serializers.ModelSerializer):
    """Для списка — лёгкий."""
    next_run_date = serializers.SerializerMethodField()
    estimated_amount = serializers.SerializerMethodField()

    class Meta:
        model = RecurringInvoice
        fields = [
            "id", "uuid", "status", "invoice_type", "document_series",
            "currency", "buyer_name", "buyer_id",
            "frequency", "interval", "first_day_of_month", "last_day_of_month",
            "start_date", "end_date", "max_count", "generation_count",
            "next_run_at", "next_run_date", "created_at", "estimated_amount",
        ]

    def get_next_run_date(self, obj):
        if obj.next_run_at:
            return obj.next_run_at.date().isoformat()
        return None

    def get_estimated_amount(self, obj):
        from .utils.invoice_math import recurring_estimated_total
        return str(recurring_estimated_total(obj))


class RecurringInvoiceDetailSerializer(serializers.ModelSerializer):
    line_items = RecurringInvoiceLineItemSerializer(many=True, read_only=True)

    class Meta:
        model = RecurringInvoice
        fields = [
            "id", "uuid", "status",
            # Что создавать
            "invoice_type", "document_series", "currency", "language",
            "pvm_tipas", "vat_percent", "note", "order_number",
            "public_link_enabled",
            "price_input_mode", "invoice_discount_wo_vat", "invoice_discount_percent",
            # Расписание
            "start_date", "end_date", "frequency", "interval",
            "first_day_of_month", "last_day_of_month",
            "day_of_month", "weekday",
            "payment_term_days", "max_count",
            # Автодействия
            "auto_issue", "auto_send", "send_to_email", "send_payment_reminders", "auto_create_sf_on_paid", "auto_sf_series", "auto_sf_send",
            "payment_link_provider",
            # Seller
            "seller_counterparty", "seller_name", "seller_id",
            "seller_vat_code", "seller_address",
            "seller_country", "seller_country_iso",
            "seller_phone", "seller_email",
            "seller_bank_name", "seller_iban", "seller_swift",
            "seller_is_person", "seller_extra_info",
            # Buyer
            "buyer_counterparty", "buyer_name", "buyer_id",
            "buyer_vat_code", "buyer_address",
            "buyer_country", "buyer_country_iso",
            "buyer_phone", "buyer_email",
            "buyer_bank_name", "buyer_iban", "buyer_swift",
            "buyer_is_person", "buyer_extra_info",
            "buyer_delivery_address",
            # Подписи
            "issued_by", "received_by",
            # Служебные
            "next_run_at", "last_run_at", "generation_count",
            "created_at", "updated_at",
            # Line items
            "line_items",
        ]


class RecurringInvoiceWriteSerializer(serializers.ModelSerializer):
    line_items = RecurringInvoiceLineItemSerializer(many=True, required=False)
    seller_type = serializers.CharField(required=False, write_only=True)
    buyer_type = serializers.CharField(required=False, write_only=True)

    class Meta:
        model = RecurringInvoice
        fields = [
            # Что создавать
            "invoice_type", "document_series", "currency", "language",
            "pvm_tipas", "vat_percent", "note", "order_number",
            "public_link_enabled",
            "price_input_mode", "invoice_discount_wo_vat", "invoice_discount_percent",
            # Расписание
            "start_date", "end_date", "frequency", "interval",
            "first_day_of_month", "last_day_of_month",
            "payment_term_days", "max_count",
            # Автодействия
            "auto_issue", "auto_send", "send_to_email", "send_payment_reminders", "auto_create_sf_on_paid", "auto_sf_series", "auto_sf_send",
            "payment_link_provider",
            # Seller
            "seller_type",
            "seller_counterparty", "seller_name", "seller_id",
            "seller_vat_code", "seller_address",
            "seller_country", "seller_country_iso",
            "seller_phone", "seller_email",
            "seller_bank_name", "seller_iban", "seller_swift",
            "seller_extra_info",
            # Buyer
            "buyer_type",
            "buyer_counterparty", "buyer_name", "buyer_id",
            "buyer_vat_code", "buyer_address",
            "buyer_country", "buyer_country_iso",
            "buyer_phone", "buyer_email",
            "buyer_bank_name", "buyer_iban", "buyer_swift",
            "buyer_extra_info", "buyer_delivery_address",
            # Подписи
            "issued_by", "received_by",
            # Line items
            "line_items",
        ]

    def validate(self, data):
        # seller_type → seller_is_person
        seller_type = data.pop("seller_type", None)
        if seller_type is not None:
            data["seller_is_person"] = seller_type == "fizinis"

        # buyer_type → buyer_is_person
        buyer_type = data.pop("buyer_type", None)
        if buyer_type is not None:
            data["buyer_is_person"] = buyer_type == "fizinis"

        errors = {}

        # ---- Документ ----
        if not data.get("invoice_type"):
            errors["invoice_type"] = "Privalomas laukas."
        if not data.get("document_series"):
            errors["document_series"] = "Privalomas laukas."
        if not data.get("currency"):
            errors["currency"] = "Privalomas laukas."

        # ---- Расписание ----
        if not data.get("start_date"):
            errors["start_date"] = "Privalomas laukas."
        if not data.get("frequency"):
            errors["frequency"] = "Privalomas laukas."

        end_date = data.get("end_date")
        start_date = data.get("start_date")
        if end_date and start_date and end_date < start_date:
            errors["end_date"] = "Pabaigos data negali būti ankstesnė už pradžios datą."
        
        if start_date and start_date < timezone.localdate():
            errors["start_date"] = "Pradžios data negali būti praeityje."

        interval = data.get("interval", 1)
        if interval is not None and interval < 1:
            errors["interval"] = "Turi būti >= 1."

        # ---- Seller ----
        if self.instance:
            if not data.get("seller_name", self.instance.seller_name):
                errors["seller_name"] = "Privalomas laukas."
            if not data.get("seller_id", self.instance.seller_id):
                errors["seller_id"] = "Privalomas laukas."

        # ---- Buyer ----
        if not data.get("buyer_name"):
            errors["buyer_name"] = "Privalomas laukas."
        if not data.get("buyer_id"):
            errors["buyer_id"] = "Privalomas laukas."
        if not data.get("buyer_country") and not data.get("buyer_country_iso"):
            errors["buyer_country"] = "Privalomas laukas."
        if data.get("buyer_is_person") is None:
            errors["buyer_is_person"] = "Privalomas laukas."

        # ---- auto_send → email ----
        if data.get("auto_send") and not data.get("send_to_email"):
            # fallback на buyer_email
            buyer_email = data.get("buyer_email", "")
            if buyer_email:
                data["send_to_email"] = buyer_email
            else:
                errors["send_to_email"] = "El. paštas privalomas automatiniam siuntimui."

        # ---- Line items ----
        line_items = data.get("line_items", [])
        if not line_items:
            errors["line_items"] = "Turi būti bent viena eilutė."
        else:
            line_errors = []
            for idx, li in enumerate(line_items):
                li_err = {}
                if not li.get("prekes_pavadinimas"):
                    li_err["prekes_pavadinimas"] = "Privalomas laukas."
                if not li.get("quantity") or li["quantity"] <= 0:
                    li_err["quantity"] = "Turi būti > 0."
                if li.get("price") is None:
                    li_err["price"] = "Privalomas laukas."
                if not li.get("unit"):
                    li_err["unit"] = "Privalomas laukas."
                if li_err:
                    line_errors.append({str(idx): li_err})
            if line_errors:
                errors["line_items"] = line_errors

        # ---- PVM ----
        pvm_tipas = data.get("pvm_tipas", "taikoma")
        if pvm_tipas == "taikoma" and data.get("vat_percent") is None:
            errors["vat_percent"] = "PVM % privalomas."

        if errors:
            raise serializers.ValidationError(errors)

        return data

    def _normalize_schedule(self, instance):
        """Установить day_of_month/frequency на основе toggles."""
        if instance.first_day_of_month:
            instance.frequency = "monthly"
            instance.interval = 1
            instance.day_of_month = 1
            instance.weekday = None
        elif instance.last_day_of_month:
            instance.frequency = "monthly"
            instance.interval = 1
            instance.day_of_month = 31  # compute_next_run_after обработает через min(target, last_day)
            instance.weekday = None
        else:
            instance.clean_schedule_fields()

    @transaction.atomic
    def create(self, validated_data):
        line_items_data = validated_data.pop("line_items", [])

        user = self.context["request"].user

        # Kreditinė: sumos ir kiekiai iš editoriaus ateina teigiami — verčiame į neigiamus.
        _apply_credit_signs(validated_data, line_items_data)

        # Country defaults
        validated_data.setdefault("seller_country", "Lietuva")
        validated_data.setdefault("seller_country_iso", "LT")
        validated_data.setdefault("buyer_country", "Lietuva")
        validated_data.setdefault("buyer_country_iso", "LT")

        # Автозаполнение seller из активного профиля (если не передан)
        if not validated_data.get("seller_name"):
            active_profile = None
            active_id = getattr(user, "active_company_profile_id", None)
            if active_id:
                active_profile = CompanyProfile.objects.filter(id=active_id).first()
            for _k, _v in _seller_from_profile(active_profile).items():
                validated_data.setdefault(_k, _v)

        if not validated_data.get("seller_name"):
            raise serializers.ValidationError(
                {"seller_name": "Pardavėjo vardas privalomas. Užpildykite nustatymuose."}
            )

        validated_data["status"] = "active"

        if not validated_data.get("company_profile_id") and not validated_data.get("company_profile"):
            active_id = getattr(user, "active_company_profile_id", None)
            if active_id:
                validated_data["company_profile_id"] = active_id

        instance = RecurringInvoice.objects.create(user=user, **validated_data)

        # ── Kontrahentas: pirkėjo kortelė kataloge ──
        if instance.company_profile_id:
            from .services.counterparties import ensure_party_counterparty
            _cp = ensure_party_counterparty(
                instance.company_profile_id, user, instance, "buyer",
                role="buyer", source="israsymas",
            )
            if _cp and _cp.pk != instance.buyer_counterparty_id:
                instance.buyer_counterparty = _cp
                instance.save(update_fields=["buyer_counterparty"])

        # Line items
        for idx, li_data in enumerate(line_items_data):
            li_data.pop("id", None)
            li_data.pop("sort_order", None)
            RecurringInvoiceLineItem.objects.create(
                recurring_invoice=instance,
                sort_order=idx,
                **li_data,
            )

        # Нормализация расписания + первый запуск
        self._normalize_schedule(instance)
        instance.next_run_at = instance.compute_first_run_at()
        instance.mark_finished_if_needed()
        instance.save(update_fields=[
            "frequency", "interval", "day_of_month", "weekday",
            "next_run_at", "status", "updated_at",
        ])

        # ── Если next_run_at сегодня — генерируем сразу ──
        instance._first_invoice_generated = False
        instance._first_invoice_sent = False
        if instance.status == "active" and instance.next_run_at:
            from django.utils import timezone as tz
            if instance.next_run_at <= tz.now():
                try:
                    from .services.recurring_generator import generate_invoice_from_recurring
                    invoice = generate_invoice_from_recurring(instance)
                    instance._first_invoice_generated = True
                    instance._first_invoice_sent = bool(invoice.sent_at)
                except Exception as e:
                    import logging
                    logging.getLogger("docscanner_app").warning(
                        "Immediate generation failed for recurring %d: %s", instance.id, e
                    )

        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        line_items_data = validated_data.pop("line_items", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        self._normalize_schedule(instance)

        # Пересчитать next_run если расписание менялось
        if instance.status == "active":
            instance.next_run_at = instance.compute_first_run_at()
            instance.mark_finished_if_needed()

        # ── Kontrahentas: jei pirkėjas pasikeitė arba kortelės nėra ──
        if instance.company_profile_id:
            from .services.counterparties import ensure_party_counterparty
            instance.buyer_counterparty = ensure_party_counterparty(
                instance.company_profile_id, self.context["request"].user, instance, "buyer",
                role="buyer", source="israsymas",
            )

        instance.save()

        if line_items_data is not None:
            instance.line_items.all().delete()
            for idx, li_data in enumerate(line_items_data):
                li_data.pop("id", None)
                li_data.pop("sort_order", None)
                RecurringInvoiceLineItem.objects.create(
                    recurring_invoice=instance,
                    sort_order=idx,
                    **li_data,
                )

        return instance

    def to_representation(self, instance):
        data = RecurringInvoiceDetailSerializer(instance, context=self.context).data
        if hasattr(instance, '_first_invoice_generated'):
            data['first_invoice_generated'] = instance._first_invoice_generated
            data['first_invoice_sent'] = getattr(instance, '_first_invoice_sent', False)
        return data
    









"""
DRF Serializers для банковского импорта и платежей.
"""

from decimal import Decimal

from rest_framework import serializers

from .models import BankStatement, IncomingTransaction, OutgoingTransaction, PaymentAllocation, BankTransactionRule, BaseTransaction

# ────────────────────────────────────────────────────────────
# BankStatement
# ────────────────────────────────────────────────────────────


class BankStatementListSerializer(serializers.ModelSerializer):
    bank_display = serializers.CharField(source="get_bank_name_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    bank_account_info = serializers.SerializerMethodField()
    duplicate_details = serializers.JSONField(read_only=True)

    def get_bank_account_info(self, obj):
        """Grąžina banko sąskaitos mapping info."""
        if not obj.account_iban and not obj.bank_name:
            return None

        try:
            from .models import CompanyProfile

            cp = CompanyProfile.objects.filter(
                user=obj.user,
                is_active=True,
            ).first()

            if not cp:
                return None

            currency = (obj.currency or "EUR").strip().upper()

            key = CompanyProfile._bank_mapping_key(
                obj.account_iban or "",
                obj.bank_name or "",
                currency,
            )

            mapping = cp.bank_accounts_mapping or {}
            entry = mapping.get(key, {})

            return {
                "iban": obj.account_iban or "",
                "chart_account": entry.get("account", "2711"),
                "bank_label": entry.get("label", obj.get_bank_name_display()),
                "currency": entry.get("currency", currency),
                "key": key,
            }

        except Exception:
            return None

    class Meta:
        model = BankStatement
        fields = [
            "id", "uuid", "bank_name", "bank_display",
            "original_filename", "file_format",
            "account_iban", "currency",
            "period_from", "period_to",
            "total_entries", "credit_entries", "debit_entries",
            "duplicates_skipped",
            "auto_matched_count", "likely_matched_count", "unmatched_count",
            "status", "status_display", "error_message",
            "created_at",
            "bank_account_info", "duplicate_details",
        ]
        read_only_fields = fields


class BankStatementUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    bank_name = serializers.ChoiceField(
        choices=[("", "Automatinis")] + BankStatement.BANK_CHOICES,
        required=False, default="", allow_blank=True,
    )
    file_format = serializers.ChoiceField(
        choices=[("", "Automatinis")] + BankStatement.FORMAT_CHOICES,
        required=False, default="", allow_blank=True,
    )

    def validate_file(self, value):
        """Validate file extension and size before processing."""
        import os
    
        ALLOWED_EXT = {".csv", ".xml", ".xlsx"}
        MAX_SIZE = 20 * 1024 * 1024  # 10 MB
    
        filename = getattr(value, "name", "")
        ext = os.path.splitext(filename)[1].lower()
    
        if ext and ext not in ALLOWED_EXT:
            raise serializers.ValidationError(
                f"Netinkamas failo formatas: {ext}. Priimami tik CSV, XLSX ir XML failai."
            )
    
        if value.size > MAX_SIZE:
            raise serializers.ValidationError(
                f"Failas per didelis ({value.size // 1024 // 1024} MB). "
                f"Maksimalus dydis: 20 MB."
            )
    
        return value


class TransactionListSerializer(serializers.Serializer):
    """Light serializer — без allocations, без payment_purpose."""
    id = serializers.IntegerField()
    direction = serializers.CharField()
    transaction_date = serializers.DateField()
    counterparty_name = serializers.CharField(allow_blank=True)
    counterparty_code = serializers.CharField(allow_blank=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    amount_eur = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    fee_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    tx_type = serializers.CharField(allow_blank=True)
    match_status = serializers.CharField()
    transaction_category = serializers.CharField(allow_blank=True)
    category_display = serializers.CharField(allow_blank=True)
    statement_id = serializers.IntegerField(allow_null=True)
    bank_name = serializers.CharField(allow_blank=True)
    matched_document_number = serializers.CharField(allow_blank=True)


class TransactionDetailSerializer(serializers.Serializer):
    """Full serializer для drawer — все поля."""
    id = serializers.IntegerField()
    direction = serializers.CharField()
    uuid = serializers.UUIDField()
    transaction_date = serializers.DateField()
    value_date = serializers.DateField(allow_null=True)
    counterparty_name = serializers.CharField(allow_blank=True)
    counterparty_code = serializers.CharField(allow_blank=True)
    counterparty_account = serializers.CharField(allow_blank=True)
    payment_purpose = serializers.CharField(allow_blank=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    amount_eur = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    exchange_rate = serializers.DecimalField(max_digits=12, decimal_places=6, allow_null=True)
    exchange_rate_date = serializers.DateField(allow_null=True)
    fee_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    fee_amount_eur = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    bank_operation_code = serializers.CharField(allow_blank=True)
    doc_number = serializers.CharField(allow_blank=True)
    reference_number = serializers.CharField(allow_blank=True)
    tx_type = serializers.CharField(allow_blank=True)

    match_status = serializers.CharField()
    match_confidence = serializers.DecimalField(max_digits=3, decimal_places=2)
    match_details = serializers.DictField()
    allocated_amount = serializers.DecimalField(max_digits=12, decimal_places=2)

    transaction_category = serializers.CharField(allow_blank=True)
    category_display = serializers.CharField(allow_blank=True)
    category_account_debit = serializers.CharField(allow_blank=True)
    category_account_credit = serializers.CharField(allow_blank=True)

    statement_id = serializers.IntegerField(allow_null=True)
    bank_name = serializers.CharField(allow_blank=True)

    allocations = serializers.ListField(child=serializers.DictField())


class TransactionClassifySerializer(serializers.Serializer):
    """Для ручной классификации транзакции."""
    category = serializers.ChoiceField(
        choices=BaseTransaction.TRANSACTION_CATEGORY_CHOICES,
    )
    debit_account = serializers.CharField(max_length=20, required=False, default="")
    credit_account = serializers.CharField(max_length=20, required=False, default="")
    create_rule = serializers.BooleanField(required=False, default=False)
    rule_name = serializers.CharField(max_length=255, required=False, default="")
    apply_to_similar = serializers.BooleanField(required=False, default=False)


class TransactionManualMatchSerializer(serializers.Serializer):
    """Для ручной привязки транзакции к документу."""
    invoice_id = serializers.IntegerField(required=False, allow_null=True)
    purchase_id = serializers.IntegerField(required=False, allow_null=True)
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True,
    )
    amount_txn = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True,
    )


class BankTransactionRuleSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(
        source="get_category_display", read_only=True,
    )
    match_field_display = serializers.CharField(
        source="get_match_field_display", read_only=True,
    )

    class Meta:
        model = BankTransactionRule
        fields = [
            "id", "name",
            "match_field", "match_field_display",
            "match_operator", "match_value", "direction",
            "category", "category_display",
            "debit_account", "credit_account",
            "description_template",
            "priority", "is_active", "auto_create_je",
            "times_applied", "last_applied_at",
            "created_at",
        ]
        read_only_fields = [
            "id", "times_applied", "last_applied_at", "created_at",
        ]

# ────────────────────────────────────────────────────────────
# Payment Proof (для модалки в InvoiceListPage)
# ────────────────────────────────────────────────────────────


class TransactionInfoSerializer(serializers.Serializer):
    """Данные транзакции внутри allocation — для отображения в модалке."""
    id = serializers.IntegerField()
    transaction_date = serializers.DateField()
    counterparty_name = serializers.CharField()
    counterparty_code = serializers.CharField()
    counterparty_account = serializers.CharField()
    payment_purpose = serializers.CharField()
    bank_operation_code = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    source = serializers.CharField()
    source_display = serializers.CharField()
    bank_name = serializers.CharField()
    bank_period = serializers.CharField()


class PaymentAllocationDetailSerializer(serializers.Serializer):
    """Одна allocation — один платёж/матч для invoice или purchase."""
    id = serializers.IntegerField()
    source = serializers.CharField()
    source_display = serializers.CharField()
    status = serializers.CharField()
    status_display = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    amount_eur = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True,
    )
    payment_account = serializers.CharField(required=False, allow_blank=True, default="")
    needs_account = serializers.BooleanField(required=False, default=False)
    journal_entry_id = serializers.IntegerField(required=False, allow_null=True)
    is_manual = serializers.BooleanField(required=False, default=False)
    payment_date = serializers.DateField()
    confidence = serializers.DecimalField(max_digits=3, decimal_places=2)
    match_reasons = serializers.DictField()
    note = serializers.CharField(allow_blank=True)
    direction = serializers.CharField()
    created_at = serializers.DateTimeField()
    transaction = TransactionInfoSerializer(allow_null=True)
    invoice_id = serializers.IntegerField(allow_null=True)
    purchase_id = serializers.IntegerField(allow_null=True)


class InvoicePaymentDetailsSerializer(serializers.Serializer):
    """
    Полная информация о платежах invoice — для PaymentProofDialog.
    Endpoint: GET /api/bank-import/invoice/{id}/payments/
    """
    invoice_id = serializers.IntegerField()
    invoice_number = serializers.CharField()
    currency = serializers.CharField(required=False, default="EUR")
    invoice_total = serializers.DecimalField(max_digits=12, decimal_places=4)
    paid_amount = serializers.DecimalField(max_digits=12, decimal_places=4)
    remaining = serializers.DecimalField(max_digits=12, decimal_places=4)
    payment_status = serializers.CharField()
    allocations = PaymentAllocationDetailSerializer(many=True)


# ────────────────────────────────────────────────────────────
# Mark Paid (для диалога ручной пометки)
# ────────────────────────────────────────────────────────────


class MarkPaidSerializer(serializers.Serializer):
    """Данные из MarkPaidDialog."""
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    payment_date = serializers.DateField()
    note = serializers.CharField(required=False, default="", allow_blank=True)
    payment_account = serializers.CharField(required=False, allow_blank=True, default="")


# ────────────────────────────────────────────────────────────
# Actions
# ────────────────────────────────────────────────────────────


class ConfirmAllocationSerializer(serializers.Serializer):
    allocation_id = serializers.IntegerField()


class BulkConfirmSerializer(serializers.Serializer):
    allocation_ids = serializers.ListField(
        child=serializers.IntegerField(), min_length=1,
    )


class ManualMatchSerializer(serializers.Serializer):
    transaction_id = serializers.IntegerField()
    invoice_id = serializers.IntegerField()
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True,
    )


# ────────────────────────────────────────────────────────────
# Invoice List additions (миксин для существующего serializer)
# ────────────────────────────────────────────────────────────

# Добавить в существующий InvoiceListSerializer / InvoiceDetailSerializer:
#
#   paid_amount = serializers.DecimalField(max_digits=12, decimal_places=4, read_only=True)
#   last_payment_date = serializers.DateField(read_only=True)
#   has_proposed_payments = serializers.SerializerMethodField()
#
#   def get_has_proposed_payments(self, obj):
#       return obj.payment_allocations.filter(status="proposed").exists()





class InvoiceEmailSerializer(serializers.ModelSerializer):
    email_type_display = serializers.CharField(
        source="get_email_type_display", read_only=True
    )

    class Meta:
        model = InvoiceEmail
        fields = [
            "id",
            "email_type",
            "email_type_display",
            "to_email",
            "subject",
            "sent_at",
            "status",
            "reminder_day",
            "opened_at",
            "open_count",
            "error_text",
        ]
        read_only_fields = fields


class ReminderSettingsSerializer(serializers.Serializer):
    reminder_enabled = serializers.BooleanField(required=False)
    invoice_reminder_days = serializers.ListField(
        child=serializers.IntegerField(), required=False
    )

    def validate_invoice_reminder_days(self, value):
        if not value:
            return [-7, -1, 3]
        if len(value) > 10:
            raise serializers.ValidationError("Per daug priminimų (maks. 10).")
        for d in value:
            if abs(d) > 365:
                raise serializers.ValidationError("Priminimo diena negali viršyti 365.")
            if d == 0:
                raise serializers.ValidationError("Priminimo diena negali būti 0.")
        return sorted(value)
    





# ────────────────────────────────────────────────────────────
# ─── Rivile GAMA API Key Serializers ───
# ────────────────────────────────────────────────────────────
class RivileGamaAPIKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = RivileGamaAPIKey
        fields = [
            "id", "label", "company_code", "key_suffix",
            "is_active", "verified_at", "last_ok", "last_error",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "key_suffix", "verified_at", "last_ok", "last_error",
            "created_at", "updated_at",
        ]


class RivileGamaAPIKeyCreateSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=150, required=False, default="", allow_blank=True)
    company_code = serializers.CharField(max_length=50, required=True)
    api_key = serializers.CharField(max_length=500, required=True, write_only=True)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_company_code(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Įmonės kodas yra privalomas.")
        return value

    def validate_api_key(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("API raktas yra privalomas.")
        if len(value) < 10:
            raise serializers.ValidationError("API raktas per trumpas.")
        return value


class RivileGamaAPIKeyUpdateSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=150, required=False, allow_blank=True)
    company_code = serializers.CharField(max_length=50, required=False)
    api_key = serializers.CharField(max_length=500, required=False, write_only=True, allow_blank=True)
    is_active = serializers.BooleanField(required=False)

# ────────────────────────────────────────────────────────────
# END ─── Rivile GAMA API Key Serializers ───
# ────────────────────────────────────────────────────────────


# ────────────────────────────────────────────────────────────
# ─── Dlia ADMIN israsymas ───
# ────────────────────────────────────────────────────────────

class InvoiceAdminListSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    owner_email = serializers.EmailField(source="user.email", read_only=True)
    full_number = serializers.CharField(read_only=True)
    can_create_pvm_sf = serializers.BooleanField(read_only=True)
    has_proposed_payments = serializers.BooleanField(read_only=True)
    is_overdue = serializers.SerializerMethodField()
 
    class Meta:
        model = Invoice
        fields = [
            "id",
            "user_id",
            "owner_email",
            "uuid",
            "invoice_type",
            "status",
            "document_series",
            "document_number",
            "full_number",
            "invoice_date",
            "due_date",
            "buyer_name",
            "buyer_email",
            "seller_name",
            "currency",
            "pvm_tipas",
            "amount_wo_vat",
            "vat_amount",
            "amount_with_vat",
            "paid_amount",
            "exported",
            "exported_at",
            "email_sent_count",
            "email_last_status",
            "can_create_pvm_sf",
            "has_proposed_payments",
            "is_overdue",
            "source_invoice",
            "created_at",
        ]
 
    def get_is_overdue(self, obj):
        if obj.status not in ("issued", "sent"):
            return False
        if not obj.due_date:
            return False
        from datetime import date
        return obj.due_date < date.today()


class RecurringInvoiceAdminListSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    owner_email = serializers.EmailField(source="user.email", read_only=True)
    estimated_amount = serializers.SerializerMethodField()
 
    class Meta:
        model = RecurringInvoice
        fields = [
            "id",
            "user_id",
            "owner_email",
            "uuid",
            "status",
            "invoice_type",
            "document_series",
            "currency",
            "buyer_name",
            "buyer_email",
            "seller_name",
            "frequency",
            "interval",
            "first_day_of_month",
            "last_day_of_month",
            "start_date",
            "end_date",
            "next_run_at",
            "last_run_at",
            "generation_count",
            "max_count",
            "auto_issue",
            "auto_send",
            "created_at",
            "estimated_amount",
        ]
 
    def get_estimated_amount(self, obj):
        """Būsimos sąskaitos suma su PVM, identiška sugeneruotai."""
        from .utils.invoice_math import recurring_estimated_total
        return str(recurring_estimated_total(obj))


# ────────────────────────────────────────────────────────────
# END ─── Dlia ADMIN israsymas ───
# ────────────────────────────────────────────────────────────

# ────────────────────────────────────────────────────────────
# ─── Dlia frontend newsletter ───
# ────────────────────────────────────────────────────────────

class NewsletterCampaignCreateSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=255)
    body = serializers.CharField()
    exclude_user_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list,
    )
    registration_sources = serializers.ListField(
        child=serializers.ChoiceField(choices=["skaitmenizavimas", "israsymas", "null"]),
        required=False, default=list,
        help_text="Filtras pagal registration_source. 'null' = be šaltinio.",
    )
    batch_size = serializers.IntegerField(
        required=False, min_value=1, max_value=500, allow_null=True, default=190,
    )


class NewsletterRecipientSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsletterRecipient
        fields = ["id", "email", "status", "sent_at", "error_message"]


class NewsletterCampaignSerializer(serializers.ModelSerializer):
    sender_email = serializers.EmailField(source="sender.email", read_only=True, default=None)
    progress = serializers.SerializerMethodField()

    class Meta:
        model = NewsletterCampaign
        fields = [
            "id", "subject", "body", "status",
            "sender_email", "batch_size",
            "total_recipients", "sent_count", "failed_count",
            "celery_task_id", "error_message",
            "created_at", "started_at", "finished_at",
            "progress",
        ]

    def get_progress(self, obj):
        if obj.total_recipients == 0:
            return 0
        return round((obj.sent_count + obj.failed_count) / obj.total_recipients * 100, 1)

# ────────────────────────────────────────────────────────────
# END ─── Dlia frontend newsletter ───
# ────────────────────────────────────────────────────────────


# ────────────────────────────────────────────────────────────
# ─── Waybill scan ───
# ────────────────────────────────────────────────────────────

"""
Обновлённые сериализаторы для важтарашчей - 38 доменных полей.
Заменяет предыдущую версию.
"""
from decimal import Decimal
from rest_framework import serializers
from .models import ScannedWaybill, WaybillUploadSession, WaybillChunkedUpload, WAYBILL_CREDIT_COST


# ============================================================
# Upload Session (bez izmainam)
# ============================================================

class WaybillSessionCreateSerializer(serializers.Serializer):
    client_total_files = serializers.IntegerField(min_value=1, max_value=2000)
    archive_formats = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    multi_doc = serializers.BooleanField(required=False, default=False)


class WaybillSessionStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = WaybillUploadSession
        fields = [
            "id", "stage", "client_total_files",
            "uploaded_files", "uploaded_bytes",
            "expected_items", "actual_items",
            "processed_items", "done_items", "failed_items",
            "pending_archives", "reserved_credits", "reserved_items",
            "error_message", "created_at", "started_at", "finished_at", "multi_doc",
        ]


class WaybillSessionFinalizeSerializer(serializers.Serializer):
    pass


# ============================================================
# Chunked Upload (bez izmainam)
# ============================================================

class WaybillChunkedUploadInitSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    filename = serializers.CharField(max_length=255)
    total_size = serializers.IntegerField(min_value=1)
    chunk_size = serializers.IntegerField(min_value=1)
    total_chunks = serializers.IntegerField(min_value=1)


class WaybillChunkedUploadStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = WaybillChunkedUpload
        fields = ["id", "filename", "status", "total_chunks", "received"]


# ============================================================
# List - kompaktnyj dlia tablicy
# ============================================================

class ScannedWaybillListSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScannedWaybill
        fields = [
            "id", "original_filename", "status",
            "error_message", "uploaded_at", "preview_url",
        ]




# ============================================================
# Detail - polnaja info
# ============================================================

# class ScannedWaybillDetailSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = ScannedWaybill
#         exclude = [
#             "user", "file",
#             "raw_text", "glued_raw_text", "gpt_raw_json",
#             "enhanced_ocr_text", "enhanced_ocr_source", "pre_extracted_ocr_text",
#             "upload_session", "counted_in_session", "uploaded_size_bytes",
#             "is_archive_container", "archive_file_count",
#             "parent_document", "upload_batch_index",
#             "is_multi_doc_container", "source_pages",
#         ]


class ScannedWaybillDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScannedWaybill
        exclude = [
            # User / file
            "user",
            "file",

            # Internal OCR / AI fields
            "raw_text",
            "glued_raw_text",
            "gpt_raw_json",
            "enhanced_ocr_text",
            "enhanced_ocr_source",
            "pre_extracted_ocr_text",

            # Upload infrastructure
            "upload_session",
            "counted_in_session",
            "uploaded_size_bytes",
            "is_archive_container",
            "archive_file_count",
            "parent_document",
            "upload_batch_index",
            "is_multi_doc_container",
            "source_pages",
        ]


# ============================================================
# Update - vse redaktiruemyje polja
# ============================================================

class ScannedWaybillUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScannedWaybill
        fields = [
            # Dokumentas
            "airport", "document_number", "document_date",
            "payment_type", "delivery_receipt", "defuelling_receipt",
            # Pirkejas
            "buyer_iata_code", "buyer_name", "buyer_address",
            "buyer_vat_code", "buyer_remark_half_income", "buyer_remark_other",
            # Orlaivis
            "aircraft_type", "flight_type", "outside_eu", "flight_nature",
            # Laikas
            "time_departure", "time_arrival", "time_start", "time_finish", "time_return",
            # Marsrutas
            "from_city", "from_airport_code", "from_country_iso",
            "to_city", "to_airport_code", "to_country_iso",
            # Skaitikliai
            "refueller_number", "reading_before", "reading_after", "reading_difference",
            # Operatorius
            "company_representative",
            # Matavimai - faktinis
            "density_observed", "temperature_observed",
            "quantity_liters_observed", "quantity_kg_observed",
            # Matavimai - standartinis
            "density_standard", "temperature_standard", "quantity_liters_standard",
        ]

# ────────────────────────────────────────────────────────────
# END ─── Waybill scan ───
# ────────────────────────────────────────────────────────────

# ────────────────────────────────────────────────────────────
# Pirkimai ───
# ────────────────────────────────────────────────────────────

class PurchaseLineSerializer(serializers.ModelSerializer):
    effective_debeto_saskaita = serializers.SerializerMethodField()
    effective_kredito_saskaita = serializers.SerializerMethodField()
    effective_pvm_saskaita = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseLine
        fields = [
            "id",
            "source_line_item_id",

            "prekes_kodas",
            "prekes_barkodas",
            "prekes_pavadinimas",
            "preke_paslauga",

            "unit",
            "quantity",
            "price",
            "subtotal",
            "vat",
            "vat_percent",
            "total",
            "discount_with_vat",
            "discount_wo_vat",

            "is_long_term_asset_candidate",
            "suggested_asset_type",

            "pvm_kodas",

            # Redaguojamos line-level korespondencijos
            "debeto_saskaita",
            "kredito_saskaita",
            "pvm_saskaita",

            # Tik preview/summary patogumui
            "effective_debeto_saskaita",
            "effective_kredito_saskaita",
            "effective_pvm_saskaita",

            "sort_order",
        ]
        read_only_fields = [
            "id",
            "source_line_item_id",
            "effective_debeto_saskaita",
            "effective_kredito_saskaita",
            "effective_pvm_saskaita",
        ]

    def get_effective_debeto_saskaita(self, obj):
        if obj.debeto_saskaita:
            return obj.debeto_saskaita
        return obj.purchase.debeto_saskaita

    def get_effective_kredito_saskaita(self, obj):
        if obj.kredito_saskaita:
            return obj.kredito_saskaita
        return obj.purchase.kredito_saskaita

    def get_effective_pvm_saskaita(self, obj):
        if obj.pvm_saskaita:
            return obj.pvm_saskaita
        return obj.purchase.pvm_saskaita


class PurchaseSerializer(serializers.ModelSerializer):
    line_items = PurchaseLineSerializer(many=True, read_only=True)

    company_profile_name = serializers.CharField(
        source="company_profile.name",
        read_only=True,
    )

    preview_url = serializers.SerializerMethodField()
    original_filename = serializers.SerializerMethodField()
    line_items_count = serializers.SerializerMethodField()

    class Meta:
        model = Purchase
        fields = [
            "id",
            "company_profile",
            "company_profile_name",

            "scanned_document_id",
            "preview_url",
            "original_filename",

            "status",
            "exported",
            "exported_at",

            "payment_status",
            "paid_amount",
            "last_payment_date",
            "pvm_kodas",
            "scan_type",
            "order_number",
            "paid_by_cash",
            "is_long_term_asset_candidate",
            "suggested_asset_type",
            "ready_for_export",
            "math_validation_passed",

            "period",
            "debeto_saskaita",
            "kredito_saskaita",
            "pvm_saskaita",
            "kor_balanced",

            "document_type",
            "is_credit_invoice",
            "is_debit_invoice",

            "document_series",
            "document_number",
            "invoice_date",
            "due_date",
            "operation_date",

            "seller_name",
            "seller_id",
            "seller_vat_code",
            "seller_address",
            "seller_country_iso",
            "seller_iban",

            "buyer_name",
            "buyer_id",
            "buyer_vat_code",
            "buyer_address",
            "buyer_country_iso",
            "buyer_iban",

            "currency",
            "amount_wo_vat",
            "vat_amount",
            "vat_percent",
            "amount_with_vat",
            "separate_vat",

            "pirkimas_pardavimas",
            "report_to_isaf",
            "document_type_code",
            "seller_vat_val",

            "notes",

            "line_items",
            "line_items_count",

            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "scanned_document_id",
            "preview_url",
            "original_filename",
            "line_items",
            "line_items_count",
            "created_at",
            "updated_at",
            "seller_vat_val",
            "company_profile",
        ]

    def get_preview_url(self, obj):
        """
        Preview reikia naujam PurchasePreviewDialog.
        Geriausia paimti tą patį preview_url, kurį jau grąžina ScannedDocumentSerializer.
        """

        doc = obj.scanned_document
        if not doc:
            return None

        # Jei ScannedDocumentSerializer jau yra šiame serializers.py ir grąžina preview_url,
        # čia nebereikia dubliuoti preview logikos.
        try:
            data = ScannedDocumentSerializer(
                doc,
                context=self.context,
            ).data
            return data.get("preview_url")
        except Exception:
            return None

    def get_original_filename(self, obj):
        doc = obj.scanned_document
        if not doc:
            return None
        return getattr(doc, "original_filename", None)

    def get_line_items_count(self, obj):
        if hasattr(obj, "line_items_count"):
            return obj.line_items_count
        return obj.line_items.count()


# ────────────────────────────────────────────────────────────
# END - Pirkimai ───
# ────────────────────────────────────────────────────────────

# ────────────────────────────────────────────────────────────
# END - Pirkimai ───
# ────────────────────────────────────────────────────────────

# ────────────────────────────────────────────────────────────
# DK
# ────────────────────────────────────────────────────────────

LOCKED_CODES = {"2410", "2441", "4430", "4492"}
LOCKED_PREFIXES = ("271", "272")


class JournalEntryLineSerializer(serializers.ModelSerializer):
    is_editable = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntryLine
        fields = [
            "id", "side", "account_code", "account_name",
            "amount", "description", "sort_order", "is_editable",
            "is_user_modified", 
        ]

    def get_is_editable(self, obj):
        if obj.entry.source_type == JournalEntry.SOURCE_MANUAL:
            return False

        code = str(obj.account_code or "").strip()

        return not (
            code in LOCKED_CODES
            or any(
                code.startswith(prefix)
                for prefix in LOCKED_PREFIXES
            )
        )
    


class JournalEntrySerializer(serializers.ModelSerializer):
    lines = JournalEntryLineSerializer(many=True, read_only=True)
    source_type_display = serializers.CharField(source="get_source_type_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    # Ссылки на исходные документы
    purchase_scanned_document_id = serializers.IntegerField(
        source="purchase.scanned_document_id", read_only=True, allow_null=True,
    )
    invoice_scanned_document_id = serializers.IntegerField(
        source="invoice.scanned_document_id", read_only=True, allow_null=True,
    )

    document_preview_url = serializers.SerializerMethodField()
    is_credit = serializers.SerializerMethodField()

    def get_is_credit(self, obj):
        try:
            if obj.source_type == "sale" and obj.invoice_id and obj.invoice:
                return obj.invoice.invoice_type == "kreditine"
            if obj.source_type == "purchase" and obj.purchase_id and obj.purchase:
                return bool(getattr(obj.purchase, "is_credit_invoice", False))
        except Exception:
            pass
        return False

    def get_document_preview_url(self, obj):
        try:
            if obj.purchase_id and obj.purchase:
                scan = getattr(obj.purchase, "scanned_document", None)
                if scan:
                    if getattr(scan, "preview_url", None):
                        return scan.preview_url
                    if getattr(scan, "file", None):
                        return scan.file.url
            if obj.invoice_id and obj.invoice:
                if getattr(obj.invoice, "pdf_file", None):
                    return obj.invoice.pdf_file.url
                scan = getattr(obj.invoice, "scanned_document", None)
                if scan:
                    if getattr(scan, "preview_url", None):
                        return scan.preview_url
                    if getattr(scan, "file", None):
                        return scan.file.url
        except Exception:
            pass
        return None

    class Meta:
        model = JournalEntry
        fields = [
            "id", "source_type", "source_type_display",
            "purchase", "invoice",
            "purchase_scanned_document_id", "invoice_scanned_document_id",
            "entry_date", "period",
            "document_number", "counterparty_name", "counterparty_code", "counterparty_vat_code",
            "description", "status", "status_display",
            "total_debit", "total_credit", "difference",
            "currency", "original_amount", "original_currency",
            "exchange_rate", "exchange_rate_date",
            "document_preview_url",
            "is_credit",
            "created_at", "updated_at",
            "lines",
        ]


# ────────────────────────────────────────────────────────────
# END - DK
# ────────────────────────────────────────────────────────────
