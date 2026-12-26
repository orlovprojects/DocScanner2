# tasks.py
import os
import time
import uuid
import json
import re
import logging
import logging.config
from django.db.models import F
from decimal import Decimal
import fitz
from django.db.models import Count


from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from datetime import timedelta

from .models import (
    ScannedDocument,
    CustomUser,
    UploadSession,
    CreditUsageLog,
    ProductAutocomplete,
)

from .utils.ocr import get_ocr_text as get_ocr_text_gcv
from .utils.gemini_ocr import get_ocr_text_gemini
from .utils.doc_type import detect_doc_type

from .utils.gpt import ask_gpt_with_retry

from .utils.kie import (
    ask_gemini_with_retry,
    ask_llm_with_fallback as kie_ask_llm_with_fallback,
    ask_catalog_matching_kie,
    repair_truncated_json_with_gemini_lite,
    request_full_json_with_gemini_lite,
    is_truncated_json,
    GEMINI_DEFAULT_PROMPT,
    GEMINI_DETAILED_PROMPT,
)

DEFAULT_PROMPT = GEMINI_DEFAULT_PROMPT
DETAILED_PROMPT = GEMINI_DETAILED_PROMPT
from .utils.mercury import ask_mercury_with_retry

from .utils.grok import (
    ask_grok_with_retry,
    repair_truncated_json_with_grok,
    request_full_json_with_grok,
)
from .utils.mimo import (
    ask_mimo_with_retry,
)
from .utils.novita import ask_novita_with_retry

from .utils.similarity import calculate_max_similarity_percent
from .utils.save_document import update_scanned_document, _apply_sumiskai_defaults_from_user
from .utils.company_replace_rules_applier import apply_company_replace_rules
from .utils.llm_json import parse_llm_json_robust
from .utils.duplicates import is_duplicate_by_series_number
from .utils.parsers import normalize_code_field
from .utils.file_converter import normalize_any, ArchiveLimitError, MAX_SINGLE_FILE_BYTES

from .validators.required_fields_checker import check_required_fields_for_export
from .validators.company_matcher import update_seller_buyer_info
from .validators.verify_lt_company_match import update_seller_buyer_info_from_companies
from .validators.vat_validator import validate_vat, normalize_vat_ocr
from .services.sync_lt_companies import sync_companies_from_vmi, sync_addresses_from_jar
from .celery_signals import _send_telegram
from .models import ExportSession

from .utils.pdf_splitter import (
    get_pdf_page_count,
    extract_pages_as_pdf_bytes,
    split_pdf_document,
    separate_docs_on_single_page,
    pre_classify_pdf,
    is_pdf_file,
)
 
MIN_CREDITS_FOR_SPLIT = Decimal("10")




logging.config.dictConfig(settings.LOGGING)
logger = logging.getLogger('docscanner_app')


COST = {
    "sumiskai": Decimal("1.00"),
    "detaliai": Decimal("1.30"),
}

REJECTED_UNASSIGNED_KINDS = ("fragment", "unreadable")

UNASSIGNED_LABELS = {
    "blank": "tusti",
    "separator": "skirtukas",
    "fragment": "fragmentas",
    "unreadable": "nenuskaitomas",
}

UNASSIGNED_ERRORS = {
    "blank": "Tušti puslapiai",
    "separator": "Skirtuko puslapiai",
    "fragment": "Nepilnas dokumentas — trūksta puslapių",
    "unreadable": "Nenuskaitomi puslapiai",
}

def _doc_cost(scan_type: str) -> Decimal:
    return COST.get((scan_type or "").strip(), Decimal("1.00"))

@transaction.atomic
def settle_session_for_doc(doc_id: int):
    # Сначала получаем doc БЕЗ select_for_update на связанных таблицах
    doc = ScannedDocument.objects.select_for_update().get(id=doc_id)

    if not doc.upload_session_id:
        return
    if doc.counted_in_session:
        return

    # Отдельно блокируем session и user
    s = UploadSession.objects.select_for_update().get(id=doc.upload_session_id)
    u = CustomUser.objects.select_for_update().get(id=doc.user_id)

    cost = _doc_cost(doc.scan_type)

    # === 1) архив-контейнер ===
    if doc.is_archive_container:
        s.pending_archives = max((s.pending_archives or 0) - 1, 0)

        if doc.status in ("rejected", "failed"):
            actual_children = ScannedDocument.objects.filter(
                parent_document=doc,
            ).count()

            unrealized = max((doc.archive_file_count or 0) - actual_children, 0)
            release = _doc_cost(doc.scan_type) * Decimal(unrealized)

            if release > 0:
                u.credits_reserved = max(
                    (u.credits_reserved or Decimal("0")) - release,
                    Decimal("0")
                )
                s.reserved_credits = max(
                    (s.reserved_credits or Decimal("0")) - release,
                    Decimal("0")
                )
                u.save(update_fields=["credits_reserved"])

        doc.counted_in_session = True
        s.save(update_fields=["pending_archives", "reserved_credits", "updated_at"])
        doc.save(update_fields=["counted_in_session"])
        return
    
    # === 1b) multi-doc контейнер ===
    if doc.is_multi_doc_container:
        # Контейнер был посчитан в actual_items при старте сессии,
        # но он не настоящий документ — убираем из счётчика
        s.actual_items = max((s.actual_items or 0) - 1, 0)
        s.save(update_fields=["actual_items", "updated_at"])
        doc.counted_in_session = True
        doc.save(update_fields=["counted_in_session"])
        return

    # === 2) обычный документ (включая распакованные из архива) ===
    s.processed_items = (s.processed_items or 0) + 1

    # Успех = статус completed/exported И прошла валидация И готов к экспорту
    success = (
        doc.status in ("completed", "exported")
        and getattr(doc, 'math_validation_passed', None) is True
        # and getattr(doc, 'ready_for_export', None) is True
    )
    
    if success:
        s.done_items = (s.done_items or 0) + 1
        u.credits = (u.credits or Decimal("0")) - cost
        # --- audit log ---
        CreditUsageLog.objects.create(
            user=u,
            scanned_document=doc,
            credits_used=cost,
            document_filename=doc.original_filename or '',
        )

        # --- upsert контрагентов в autocomplete ---
        try:
            from .utils.client_autocomplete_upsert import upsert_client_from_document

            if doc.seller_name or doc.seller_id:
                upsert_client_from_document(u, {
                    "name": doc.seller_name,
                    "company_code": doc.seller_id,
                    "vat_code": doc.seller_vat_code,
                    "address": doc.seller_address,
                    "country_iso": doc.seller_country_iso,
                    "iban": doc.seller_iban,
                    "is_person": doc.seller_is_person,
                })

            if doc.buyer_name or doc.buyer_id:
                upsert_client_from_document(u, {
                    "name": doc.buyer_name,
                    "company_code": doc.buyer_id,
                    "vat_code": doc.buyer_vat_code,
                    "address": doc.buyer_address,
                    "country_iso": doc.buyer_country_iso,
                    "iban": doc.buyer_iban,
                    "is_person": doc.buyer_is_person,
                })
        except Exception as e:
            logger.warning("[SETTLE] Client autocomplete upsert failed: %s", e)

    else:
        s.failed_items = (s.failed_items or 0) + 1

    u.credits_reserved = max((u.credits_reserved or Decimal("0")) - cost, Decimal("0"))
    s.reserved_credits = max((s.reserved_credits or Decimal("0")) - cost, Decimal("0"))

    doc.counted_in_session = True

    u.save(update_fields=["credits", "credits_reserved"])
    s.save(update_fields=["processed_items", "done_items", "failed_items", "reserved_credits", "updated_at"])
    doc.save(update_fields=["counted_in_session"])






def maybe_finish_session_async(session_id):
    if not session_id:
        return
    finish_session_task.delay(str(session_id))

@shared_task
def finish_session_task(session_id: str):
    _maybe_finish_session(session_id)

@transaction.atomic
def _maybe_finish_session(session_id: str):
    s = UploadSession.objects.select_for_update().get(id=session_id)

    if s.stage != "processing":
        return

    pending = s.pending_archives or 0
    actual = s.actual_items or 0
    processed = s.processed_items or 0

    normal_done = (pending == 0 and actual > 0 and processed >= actual)
    empty_done = (pending == 0 and actual == 0)

    if normal_done or empty_done:
        s.stage = "done" if normal_done else "failed"
        s.finished_at = timezone.now()

        if s.reserved_credits > 0:
            u = CustomUser.objects.select_for_update().get(id=s.user_id)
            u.credits_reserved = max(
                (u.credits_reserved or Decimal("0")) - s.reserved_credits,
                Decimal("0")
            )
            u.save(update_fields=["credits_reserved"])
            s.reserved_credits = Decimal("0")

        s.save(update_fields=[
            "stage", "finished_at", "reserved_credits", "updated_at"
        ])
        kick_next_session_task.delay(s.user_id)

@shared_task
def kick_next_session_task(user_id: int):
    maybe_start_next_session(user_id)

@transaction.atomic
def maybe_start_next_session(user_id: int):
    # если уже есть processing — ничего не делаем
    if UploadSession.objects.filter(user_id=user_id, stage="processing").exists():
        return

    nxt = (
        UploadSession.objects
        .select_for_update()
        .filter(user_id=user_id, stage="queued")
        .order_by("created_at")
        .first()
    )
    if not nxt:
        return

    nxt.stage = "processing"
    if not nxt.started_at:
        nxt.started_at = timezone.now()
    nxt.save(update_fields=["stage", "started_at", "updated_at"])

    # запускаем обработку
    start_session_processing.delay(str(nxt.id))


def _settle_and_finish_if_session(doc: ScannedDocument):
    if not doc:
        return
    if not getattr(doc, "upload_session_id", None):
        return
    try:
        settle_session_for_doc(doc.id)
    finally:
        maybe_finish_session_async(doc.upload_session_id)

def _archive_math_failed_file(doc, data: bytes):
    try:
        doc.refresh_from_db(fields=["math_validation_passed"])
        if doc.math_validation_passed is True:
            return
        base_dir = os.path.join(settings.MEDIA_ROOT, "math_failed")
        os.makedirs(base_dir, exist_ok=True)
        prefix = timezone.now().strftime("%Y_%m_%d")
        fname = f"{prefix}_{doc.pk}_{os.path.basename(doc.file.name)}"
        with open(os.path.join(base_dir, fname), "wb") as f:
            f.write(data)
    except Exception as e:
        logger.warning("[MATH-ARCHIVE] Failed doc_id=%s: %s", doc.pk, e)

def _count_line_items(structured: dict) -> int:
    try:
        docs = structured.get("documents") or []
        cnt = 0
        for d in docs:
            li = d.get("line_items") or []
            cnt += sum(1 for it in li if isinstance(it, dict))
        return cnt
    except Exception:
        return 0

def _is_response_truncated(resp: str) -> bool:
    if not resp or not resp.strip():
        return False
    s = resp.strip()
    if '{' not in s and '[' not in s:
        return True
    if s[0] not in ('{', '['):
        return True
    if s[-1] not in ('}', ']'):
        return True
    return False

def _t():
    return time.perf_counter()

def _log_t(label: str, t0: float):
    logger.info(f"[TIME] {label}: {time.perf_counter() - t0:.2f}s")

def _is_pdf_multi_page(file_path: str) -> int:
    if not file_path.lower().endswith('.pdf'):
        return 0
    try:
        return get_pdf_page_count(file_path)
    except Exception:
        return 0


def _original_vat_codes_from_llm(raw_json):
    """Get original VAT codes from gpt_raw_json."""
    try:
        if isinstance(raw_json, str):
            parsed = parse_llm_json_robust(raw_json)
        else:
            parsed = raw_json

        if isinstance(parsed, list):
            parsed = parsed[0] if parsed else {}

        if isinstance(parsed, dict) and isinstance(
            parsed.get("documents"), list
        ):
            docs = parsed["documents"]
            parsed = docs[0] if docs else {}

        if not isinstance(parsed, dict):
            return {}

        return {
            side: parsed.get(f"{side}_vat_code")
            for side in ("seller", "buyer")
        }

    except Exception as exc:
        logger.warning(
            "[VAT] Unable to parse original LLM VAT: %s", exc
        )
        return {}


def _validate_final_vat_party(
    doc,
    side: str,
    raw_llm_vat: str | None,
    audit: list,
):
    """
    Validate current VAT and fallback to Gemini only on invalid.
    Log OCR corrections and VAT replacements.
    """
    vat_field = f"{side}_vat_code"
    country = getattr(doc, f"{side}_country_iso", None)

    initial_vat = getattr(doc, vat_field, None)

    normalized_vat, correction = normalize_vat_ocr(
        initial_vat, country
    )

    # Log OCR correction
    if correction and normalized_vat != initial_vat:
        audit.append(
            f"{side}: {correction}; "
            f"{initial_vat!r} -> {normalized_vat!r}"
        )

    if normalized_vat != initial_vat:
        setattr(doc, vat_field, normalized_vat)

    # Validate current/enriched VAT
    primary = validate_vat(
        raw_code=normalized_vat,
        country_iso=country,
    )

    primary_status = primary.get("status")
    final_status = primary_status

    # Gemini fallback ONLY when current VAT is invalid
    if (
        primary_status == "invalid"
        and raw_llm_vat
        and str(raw_llm_vat).strip()
    ):
        gemini_vat, gemini_fix = normalize_vat_ocr(
            raw_llm_vat, country
        )

        if gemini_fix and gemini_vat != str(raw_llm_vat).strip():
            audit.append(
                f"{side}: Gemini {gemini_fix}; "
                f"{raw_llm_vat!r} -> {gemini_vat!r}"
            )

        if gemini_vat and gemini_vat != normalized_vat:
            fallback = validate_vat(
                raw_code=gemini_vat,
                country_iso=country,
            )

            final_status = fallback.get("status")

            # Use VAT from original invoice
            setattr(doc, vat_field, gemini_vat)

            audit.append(
                f"{side}: Company/final VAT "
                f"{normalized_vat!r}: {primary_status}; "
                f"Gemini VAT {gemini_vat!r}: {final_status}; "
                "selected Gemini VAT from invoice"
            )

    return final_status


def _extract_json_object(s: str) -> dict:
    """
    Достаёт первый JSON-объект из строки:
    - срезает markdown-код-блоки ```...```
    - ищет первой парой фигурных скобок { ... }
    - возвращает dict (или {} если не получилось)
    """
    if not s:
        return {}

    # убираем тройные кавычки кода ```...``` и префиксы типа "```json"
    s = s.strip()
    if s.startswith("```"):
        # срежем обрамление ```...```
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)  # уберём ``` или ```json
        s = re.sub(r"\s*```$", "", s)

    # найдём первый блок {...}
    m = re.search(r"\{.*\}", s, flags=re.DOTALL)
    if not m:
        return {}

    try:
        return json.loads(m.group(0))
    except Exception:
        return {}
    
CATALOG_UNKNOWN_CODE = "UKN0"

CATALOG_MATCHING_SETTING_KEY = (
    "match_catalog_items_on_detailed_scan"
)

def _catalog_matching_enabled(user: CustomUser) -> bool:
    extra_settings = getattr(user, "extra_settings", None)

    if not isinstance(extra_settings, dict):
        return False

    value = extra_settings.get(
        CATALOG_MATCHING_SETTING_KEY
    )

    if isinstance(value, bool):
        return value

    if isinstance(value, (int, float)):
        return value == 1

    if isinstance(value, str):
        return value.strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }

    return False

CATALOG_MATCHED_FIELDS = [
    "matched_prekes_pavadinimas",
    "matched_prekes_kodas",
    "matched_prekes_barkodas",
    "matched_unit",
    "matched_preke_paslauga",
]


def _clean_catalog_value(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _set_line_item_unknown(line_item) -> None:
    line_item.matched_prekes_pavadinimas = ""
    line_item.matched_prekes_kodas = CATALOG_UNKNOWN_CODE
    line_item.matched_prekes_barkodas = ""
    line_item.matched_unit = ""
    line_item.matched_preke_paslauga = ""


def _set_line_item_catalog_product(line_item, product) -> None:
    """
    Matched reikšmes kopijuojame tik iš DB katalogo.

    Gemini grąžina tik kodą. Gemini grąžintų pavadinimų,
    barkodų ar mato vienetų nepasitikime.
    """
    line_item.matched_prekes_pavadinimas = _clean_catalog_value(
        getattr(product, "prekes_pavadinimas", "")
    )
    line_item.matched_prekes_kodas = _clean_catalog_value(
        getattr(product, "prekes_kodas", "")
    )
    line_item.matched_prekes_barkodas = _clean_catalog_value(
        getattr(product, "prekes_barkodas", "")
    )
    line_item.matched_unit = _clean_catalog_value(
        getattr(product, "unit", "")
    )
    line_item.matched_preke_paslauga = _clean_catalog_value(
        getattr(product, "preke_paslauga", "")
    )

def _match_document_line_items_with_catalog(
    *,
    doc: ScannedDocument,
    user: CustomUser,
) -> bool:
    """
    Susieja ScannedDocument LineItem eilutes su vartotojo
    ProductAutocomplete katalogu.

    Matching paleidžiamas tik jeigu:
    1. CustomUser.extra_settings turi įjungtą
       match_catalog_items_on_detailed_scan
    2. dokumentas skaitmenizuotas detaliai
    3. math_validation_passed yra True
    4. dokumentas turi LineItem eilučių
    5. vartotojas turi importuotų katalogo prekių

    Gemini grąžina tik katalogo prekes_kodas arba UKN0.
    Kitus matched_* laukus užpildome tik duomenimis iš DB katalogo.

    Matching klaida neturi atmesti jau sėkmingai apdoroto dokumento.
    Todėl šios funkcijos išimtį turi pagauti ją kviečiantis kodas.
    """

    setting_key = "match_catalog_items_on_detailed_scan"
    unknown_code = "UKN0"

    matched_fields = [
        "matched_prekes_pavadinimas",
        "matched_prekes_kodas",
        "matched_prekes_barkodas",
        "matched_unit",
        "matched_preke_paslauga",
    ]

    def clean(value) -> str:
        if value is None:
            return ""
        return str(value).strip()

    # ─────────────────────────────────────────────────────
    # 1. Tikriname CustomUser.extra_settings
    # ─────────────────────────────────────────────────────
    extra_settings = getattr(user, "extra_settings", None)

    if not isinstance(extra_settings, dict):
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: "
            "extra_settings is not a dict",
            doc.pk,
        )
        return False

    raw_setting_value = extra_settings.get(setting_key)

    if isinstance(raw_setting_value, bool):
        matching_enabled = raw_setting_value
    elif isinstance(raw_setting_value, (int, float)):
        matching_enabled = raw_setting_value == 1
    elif isinstance(raw_setting_value, str):
        matching_enabled = (
            raw_setting_value.strip().lower()
            in {"1", "true", "yes", "on"}
        )
    else:
        matching_enabled = False

    if not matching_enabled:
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: "
            "extra_settings.%s disabled or missing",
            doc.pk,
            setting_key,
        )
        return False

    # ─────────────────────────────────────────────────────
    # 2. Atnaujiname dokumento validacijos būseną iš DB
    # ─────────────────────────────────────────────────────
    doc.refresh_from_db(
        fields=[
            "scan_type",
            "math_validation_passed",
        ]
    )

    if clean(doc.scan_type).lower() != "detaliai":
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: scan_type=%r",
            doc.pk,
            doc.scan_type,
        )
        return False

    if doc.math_validation_passed is not True:
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: "
            "math_validation_passed=%r",
            doc.pk,
            doc.math_validation_passed,
        )
        return False

    # ─────────────────────────────────────────────────────
    # 3. Gauname visas dokumento eilutes
    # ─────────────────────────────────────────────────────
    line_items = list(
        doc.line_items
        .all()
        .only(
            "id",
            "prekes_pavadinimas",
            "prekes_kodas",
            "prekes_barkodas",
            "unit",
            "matched_prekes_pavadinimas",
            "matched_prekes_kodas",
            "matched_prekes_barkodas",
            "matched_unit",
            "matched_preke_paslauga",
        )
        .order_by("line_id", "id")
    )

    if not line_items:
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: no line items",
            doc.pk,
        )
        return False

    # ─────────────────────────────────────────────────────
    # 4. Gauname visą vartotojo prekių katalogą
    # ─────────────────────────────────────────────────────
    products = list(
        ProductAutocomplete.objects
        .filter(user_id=user.pk)
        .only(
            "id",
            "prekes_pavadinimas",
            "prekes_kodas",
            "prekes_barkodas",
            "unit",
            "preke_paslauga",
        )
        .order_by("id")
    )

    if not products:
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: catalog is empty",
            doc.pk,
        )
        return False

    catalog_payload = []
    catalog_by_code = {}

    for product in products:
        product_code = clean(product.prekes_kodas)

        # Be kodo produkto negalima pasirinkti iš Gemini atsakymo
        if not product_code:
            continue

        # UKN0 yra rezervuotas nežinomo rezultato kodas
        if product_code.upper() == unknown_code:
            logger.warning(
                "[CATALOG MATCH] Ignore reserved catalog code "
                "user_id=%s product_id=%s code=%r",
                user.pk,
                product.pk,
                product_code,
            )
            continue

        # Jei kataloge netyčia yra pasikartojantis kodas,
        # naudojame pirmą įrašą.
        if product_code in catalog_by_code:
            logger.warning(
                "[CATALOG MATCH] Duplicate catalog code "
                "user_id=%s code=%r existing_product_id=%s "
                "ignored_product_id=%s",
                user.pk,
                product_code,
                catalog_by_code[product_code].pk,
                product.pk,
            )
            continue

        catalog_by_code[product_code] = product

        catalog_row = {
            "pav": clean(product.prekes_pavadinimas),
            "kod": product_code,
        }

        product_barcode = clean(product.prekes_barkodas)
        if product_barcode:
            catalog_row["bar"] = product_barcode

        product_unit = clean(product.unit)
        if product_unit:
            catalog_row["unit"] = product_unit

        catalog_payload.append(catalog_row)

    if not catalog_payload:
        logger.info(
            "[CATALOG MATCH] Skip doc_id=%s: "
            "catalog has no products with valid codes",
            doc.pk,
        )
        return False
    
    # После формирования catalog_payload, перед шагом 5:
    MAX_CATALOG_ITEMS = 1500
    if len(catalog_payload) > MAX_CATALOG_ITEMS:
        logger.info(
            "[CATALOG MATCH] Truncating catalog: %d → %d items",
            len(catalog_payload), MAX_CATALOG_ITEMS,
        )
        catalog_payload = catalog_payload[:MAX_CATALOG_ITEMS]

    # ─────────────────────────────────────────────────────
    # 5. Formuojame LineItem sąrašą Gemini užklausai
    # ─────────────────────────────────────────────────────
    line_items_payload = []
    line_items_by_id = {}

    for line_item in line_items:
        line_item_id = str(line_item.pk)
        line_items_by_id[line_item_id] = line_item

        line_row = {
            "id": line_item.pk,
            "pav": clean(line_item.prekes_pavadinimas),
            "kod": clean(line_item.prekes_kodas),
            "unit": clean(line_item.unit),
        }

        line_barcode = clean(line_item.prekes_barkodas)
        if line_barcode:
            line_row["bar"] = line_barcode

        line_items_payload.append(line_row)

    logger.info(
        "[CATALOG MATCH] Start doc_id=%s user_id=%s "
        "catalog=%d line_items=%d",
        doc.pk,
        user.pk,
        len(catalog_payload),
        len(line_items_payload),
    )

    # ─────────────────────────────────────────────────────
    # 6. Vienas papildomas KIE Gemini 2.5 Flash request
    # ─────────────────────────────────────────────────────

    response_text = ask_catalog_matching_kie(
        catalog=catalog_payload,
        line_items=line_items_payload,
        logger=logger,
    )

    # Сохраняем сырой ответ в ScannedDocument
    try:
        doc.matched_catalog_json = response_text or ""
        doc.save(update_fields=["matched_catalog_json"])
    except Exception as e:
        logger.warning("[CATALOG MATCH] Failed to save matched_catalog_json doc_id=%s: %s", doc.pk, e)

    if not response_text or not response_text.strip():
        raise ValueError(
            "Catalog matching returned an empty response"
        )

    parsed_response = _extract_json_object(
        response_text
    )

    if not isinstance(parsed_response, dict):
        raise ValueError(
            "Catalog matching response is not a JSON object"
        )

    matches = parsed_response.get("matches")

    if not isinstance(matches, list):
        raise ValueError(
            "Catalog matching response has no matches list"
        )

    # ─────────────────────────────────────────────────────
    # 7. Validuojame Gemini atsakymą
    # ─────────────────────────────────────────────────────
    result_by_line_item_id = {}

    for result in matches:
        if not isinstance(result, dict):
            logger.warning(
                "[CATALOG MATCH] Ignore non-dict result "
                "doc_id=%s result=%r",
                doc.pk,
                result,
            )
            continue

        returned_line_item_id = clean(
            result.get("id")
            if "id" in result
            else result.get("line_item_id")
        )

        if not returned_line_item_id:
            logger.warning(
                "[CATALOG MATCH] Ignore result without "
                "line_item_id doc_id=%s result=%r",
                doc.pk,
                result,
            )
            continue

        # Neleidžiame modeliui atnaujinti kito dokumento eilutės
        if returned_line_item_id not in line_items_by_id:
            logger.warning(
                "[CATALOG MATCH] Ignore unknown line_item_id "
                "doc_id=%s line_item_id=%r",
                doc.pk,
                returned_line_item_id,
            )
            continue

        returned_code = clean(
            result.get("kod")
            if "kod" in result
            else result.get("prekes_kodas")
        )

        if not returned_code:
            returned_code = unknown_code

        if returned_line_item_id in result_by_line_item_id:
            logger.warning(
                "[CATALOG MATCH] Duplicate result for line_item_id=%s "
                "doc_id=%s. Last result will be used.",
                returned_line_item_id,
                doc.pk,
            )

        result_by_line_item_id[
            returned_line_item_id
        ] = returned_code

    # ─────────────────────────────────────────────────────
    # 8. Užpildome matched_* laukus
    # ─────────────────────────────────────────────────────
    matched_count = 0
    unknown_count = 0
    invalid_code_count = 0
    missing_result_count = 0

    for line_item_id, line_item in line_items_by_id.items():
        returned_code = result_by_line_item_id.get(
            line_item_id
        )

        # Gemini privalo grąžinti atsakymą kiekvienai eilutei.
        # Jei negrąžino, saugiai laikome UKN0.
        if returned_code is None:
            returned_code = unknown_code
            missing_result_count += 1

            logger.warning(
                "[CATALOG MATCH] Missing result "
                "doc_id=%s line_item_id=%s",
                doc.pk,
                line_item_id,
            )

        if returned_code.upper() == unknown_code:
            line_item.matched_prekes_pavadinimas = ""
            line_item.matched_prekes_kodas = unknown_code
            line_item.matched_prekes_barkodas = ""
            line_item.matched_unit = ""
            line_item.matched_preke_paslauga = ""

            unknown_count += 1
            continue

        product = catalog_by_code.get(
            returned_code
        )

        # Gemini grąžino kodą, kurio nėra vartotojo kataloge
        if product is None:
            logger.warning(
                "[CATALOG MATCH] Invalid returned catalog code "
                "doc_id=%s line_item_id=%s code=%r",
                doc.pk,
                line_item_id,
                returned_code,
            )

            line_item.matched_prekes_pavadinimas = ""
            line_item.matched_prekes_kodas = unknown_code
            line_item.matched_prekes_barkodas = ""
            line_item.matched_unit = ""
            line_item.matched_preke_paslauga = ""

            unknown_count += 1
            invalid_code_count += 1
            continue

        # Visas matched reikšmes kopijuojame tik iš DB katalogo
        line_item.matched_prekes_pavadinimas = clean(
            product.prekes_pavadinimas
        )
        line_item.matched_prekes_kodas = clean(
            product.prekes_kodas
        )
        line_item.matched_prekes_barkodas = clean(
            product.prekes_barkodas
        )
        line_item.matched_unit = clean(
            product.unit
        )
        line_item.matched_preke_paslauga = clean(
            product.preke_paslauga
        )

        matched_count += 1

    # ─────────────────────────────────────────────────────
    # 9. Vienas bulk update vietoje atskirų save()
    # ─────────────────────────────────────────────────────
    line_item_model = line_items[0].__class__

    line_item_model.objects.bulk_update(
        line_items,
        matched_fields,
        batch_size=500,
    )

    logger.info(
        "[CATALOG MATCH] Finished doc_id=%s "
        "matched=%d unknown=%d invalid_codes=%d "
        "missing_results=%d total=%d",
        doc.pk,
        matched_count,
        unknown_count,
        invalid_code_count,
        missing_result_count,
        len(line_items),
    )

    # 9.1 Обновляем счётчик незамэтченных строк на документе
    doc.catalog_unmatched_count = unknown_count
    doc.save(update_fields=["catalog_unmatched_count"])

    return True


def ask_llm_with_fallback(raw_text: str, scan_type: str, user=None, logger=None):
    """
    Routing:
    - Если detaliai И текст > 5000 chars → primary: gemini-3.1-flash-lite-preview
    - Иначе → primary: gemini-2.5-flash
    - Secondary всегда: gemini-3.1-flash-lite-preview (кроме случая когда он уже primary, тогда gemini-2.5-flash-lite)
    - Final fallback: GPT
    """
    try:
        gemini_prompt = GEMINI_DETAILED_PROMPT if scan_type == "detaliai" else GEMINI_DEFAULT_PROMPT
    except NameError:
        gemini_prompt = DETAILED_PROMPT if scan_type == "detaliai" else DEFAULT_PROMPT

    # ── Ilgalaikis turtas: подставляем порог ──
    ilt_min = str(int(user.min_ilgalaikis_turtas_amount)) if user and hasattr(user, "min_ilgalaikis_turtas_amount") else "500"
    gemini_prompt = gemini_prompt.replace("{long_term_asset_min_value}", ilt_min)

    text_len = len(raw_text or "")

    text_len = len(raw_text or "")
    use_31_as_primary = (scan_type == "detaliai" and text_len > 5000)

    if use_31_as_primary:
        primary_model   = "gemini-3.1-flash-lite-preview"
        secondary_model = "gemini-2.5-flash-lite"
    else:
        primary_model   = "gemini-2.5-flash"
        secondary_model = "gemini-3.1-flash-lite-preview"

    logger.info(
        "[LLM] Routing: scan_type=%s text_len=%d → primary=%s secondary=%s",
        scan_type, text_len, primary_model, secondary_model,
    )

    # 1) Primary
    try:
        t0 = _t()
        logger.info(f"[LLM] Try primary model={primary_model}")
        resp = ask_gemini_with_retry(
            text=raw_text,
            prompt=gemini_prompt,
            model=primary_model,
            logger=logger,
        )
        _log_t("LLM (primary)", t0)
        logger.info(f"[LLM] Primary OK: len={len(resp or '')} preview={repr((resp or '')[:200])}")
        if resp and resp.strip():
            return resp, primary_model
        logger.warning("[LLM] Primary returned empty → try secondary")
    except Exception as e:
        logger.warning(f"[LLM] Primary failed: {e} → try secondary")

    # 2) Secondary
    try:
        t0 = _t()
        logger.info(f"[LLM] Try secondary model={secondary_model}")
        resp2 = ask_gemini_with_retry(
            text=raw_text,
            prompt=gemini_prompt,
            model=secondary_model,
            logger=logger,
        )
        _log_t("LLM (secondary)", t0)
        logger.info(f"[LLM] Secondary OK: len={len(resp2 or '')} preview={repr((resp2 or '')[:200])}")
        if resp2 and resp2.strip():
            return resp2, secondary_model
        logger.warning("[LLM] Secondary returned empty → fallback to GPT")
    except Exception as e:
        logger.warning(f"[LLM] Secondary failed: {e} → fallback to GPT")

    # 3) GPT
    gpt_prompt = DETAILED_PROMPT if scan_type == "detaliai" else DEFAULT_PROMPT
    t0 = _t()
    gpt_resp = ask_gpt_with_retry(raw_text, prompt=gpt_prompt)
    _log_t("LLM (GPT fallback)", t0)
    logger.info(f"[LLM] GPT fallback OK: len={len(gpt_resp or '')} preview={repr((gpt_resp or '')[:200])}")
    return gpt_resp, "gpt"


@shared_task
def start_session_processing(session_id: str):
    to_process = []
    scan_type = None

    with transaction.atomic():
        s = UploadSession.objects.select_for_update().get(id=session_id)
        scan_type = s.scan_type

        qs = (
            ScannedDocument.objects
            .select_for_update()
            .filter(upload_session=s, status="pending")
            .only("id", "user_id")
        )
        docs = list(qs)

        if not docs:
            return

        doc_ids = [d.id for d in docs]

        total_cnt = len(doc_ids)
        arch_cnt = ScannedDocument.objects.filter(id__in=doc_ids, is_archive_container=True).count()
        normal_cnt = total_cnt - arch_cnt

        # чтобы не запустить повторно
        ScannedDocument.objects.filter(id__in=doc_ids).update(status="processing")

        if arch_cnt:
            UploadSession.objects.filter(id=s.id).update(pending_archives=F("pending_archives") + arch_cnt)

        if normal_cnt:
            UploadSession.objects.filter(id=s.id).update(actual_items=F("actual_items") + normal_cnt)


        to_process = [(d.user_id, d.id) for d in docs]

    # вне транзакции
    for user_id, doc_id in to_process:
        process_uploaded_file_task.delay(user_id, doc_id, scan_type)





@shared_task(bind=True, soft_time_limit=450, time_limit=480, acks_late=True, reject_on_worker_lost=True)
def process_uploaded_file_task(self, user_id, doc_id, scan_type, split_depth=0, skip_ocr=False):
    """
    Полный пайплайн:
    - OCR: Google Vision (компактный JSON параграфов + склеенный текст) → fallback Gemini OCR (только текст)
    - Ранний reject по типу документа
    - Сохранение raw_text (JSON/текст) и glued_raw_text (строчный текст)
    - Подсчёт похожести
    - LLM: Gemini → GPT fallback
    - Парсинг JSON, валидации, сохранение
    """

    from django.core.cache import cache

    # ── Guard: hard-limit requeue → reject на 2-й попытке ──
    attempt_key = f"proc_attempt:{doc_id}"
    attempt = cache.get(attempt_key, 0)
    if attempt >= 1:
        cache.delete(attempt_key)
        logger.error("[TASK] Requeued after hard kill (attempt=%d), rejecting doc_id=%s", attempt, doc_id)
        try:
            doc = ScannedDocument.objects.filter(pk=doc_id).first()
            if doc and doc.status == "processing":
                doc.status = "rejected"
                doc.error_message = "Operacija nutraukta: viršytas laiko limitas"
                if not doc.preview_url:
                    try:
                        doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                    except Exception:
                        pass
                doc.save(update_fields=["status", "error_message", "preview_url"])
                _settle_and_finish_if_session(doc)
        except Exception as e:
            logger.exception("[TASK] Failed to reject requeued doc_id=%s: %s", doc_id, e)
        return
    cache.set(attempt_key, attempt + 1, timeout=600)  # TTL 10 мин

    total_start = _t()
    logger.info(
        "[TASK] Celery limits: soft=%ss hard=%ss",
        getattr(self.request, "soft_time_limit", None),
        getattr(self.request, "time_limit", None),
    )
    try:
        # 1) Загрузка пользователя и документа
        t0 = _t()
        user = CustomUser.objects.get(pk=user_id)
        doc = ScannedDocument.objects.get(pk=doc_id)
        _log_t("Fetch user & doc", t0)

        file_path = doc.file.path
        original_filename = doc.original_filename

        logger.info(f"[TASK] Starting for doc_id={doc_id}, file={original_filename}, path={file_path}")
        logger.info(f"[TASK] File exists at start? {os.path.exists(file_path)}")

        # 2) Чтение файла
        t0 = _t()
        with open(file_path, 'rb') as f:
            file_bytes = f.read()
        _log_t("Read file from disk", t0)


        # 3) content_type (грубое определение по расширению как fallback)
        t0 = _t()
        content_type = getattr(doc.file.file, 'content_type', None)
        if not content_type:
            low = file_path.lower()
            if low.endswith('.pdf'): content_type = 'application/pdf'
            elif low.endswith(('.jpg', '.jpeg')): content_type = 'image/jpeg'
            elif low.endswith('.png'): content_type = 'image/png'
            elif low.endswith('.webp'): content_type = 'image/webp'
            elif low.endswith(('.tif', '.tiff')): content_type = 'image/tiff'
            elif low.endswith(('.doc', '.docx')): content_type = 'application/msword'
            elif low.endswith(('.xls', '.xlsx')): content_type = 'application/vnd.ms-excel'
        logger.info(f"[TASK] Detected content_type={content_type} for {original_filename}")
        _log_t("Detect content_type", t0)

        # ── EARLY PDF PRE-CLASSIFICATION BEFORE normalize_any ──
        # ВАЖНО:
        # normalize_any может превратить multi-page PDF в PNG.
        # Поэтому multi-page PDF нужно проверять ДО нормализации и ДО удаления оригинального PDF.
        pre_classify_result = None

        if split_depth == 0 and file_path.lower().endswith(".pdf"):
            pdf_page_count_before_normalize = get_pdf_page_count(file_path)

            if pdf_page_count_before_normalize >= 2:
                t_pre = _t()
                try:
                    pre_classify_result = pre_classify_pdf(file_path)
                    _log_t("Pre-classify PDF before normalize", t_pre)

                    try:
                        total_docs = int(pre_classify_result.get("total_docs") or 1)
                    except Exception:
                        total_docs = 1

                    pre_docs = pre_classify_result.get("documents") or []
                    needs_full_split = pre_classify_result.get("needs_full_split") is True

                    logger.info(
                        "[TASK] Early pre-classify: pages=%d visible_docs=%d needs_full_split=%s",
                        pdf_page_count_before_normalize,
                        total_docs,
                        needs_full_split,
                    )

                    if needs_full_split:
                        logger.info("[TASK] Early pre-classify requires full batched split")
                        _save_multi_doc_debug_copy(doc)
                        doc.pre_extracted_ocr_text = json.dumps(pre_classify_result)
                        doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                        doc.save(update_fields=["pre_extracted_ocr_text", "preview_url"])
                        split_multi_doc_task.delay(doc.id, scan_type, 1)
                        _log_t("TOTAL (redirected to batched split before normalize)", total_start)
                        return

                    if total_docs == 1 and pre_docs:
                        pre_doc = pre_docs[0]
                        pre_number = normalize_code_field(pre_doc.get("number") or "") or None
                        pre_series = normalize_code_field(pre_doc.get("series") or "") or None
                        pre_invoice_date = pre_doc.get("invoice_date") or None

                        if pre_number:
                            t_dup = _t()
                            is_dup = is_duplicate_by_series_number(
                                user,
                                pre_number,
                                pre_series,
                                exclude_doc_id=doc.pk,
                                check_parties=False,
                                invoice_date=pre_invoice_date,
                            )
                            _log_t("Early pre-classify dup check", t_dup)

                            logger.info(
                                "[TASK] Early pre-classify duplicate check: number=%s series=%s invoice_date=%s dup=%s",
                                pre_number,
                                pre_series,
                                pre_invoice_date,
                                is_dup,
                            )

                            if is_dup:
                                doc.status = "rejected"
                                doc.error_message = (
                                    "Dublikatas: dokumentas su tokia serija ir numeriu jau buvo įkeltas"
                                    if pre_series else
                                    "Dublikatas: dokumentas su tokiu numeriu jau buvo įkeltas"
                                )
                                doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                                doc.save(update_fields=["status", "error_message", "preview_url"])
                                _settle_and_finish_if_session(doc)

                                logger.info(
                                    "[TASK] Early duplicate rejection before normalize: number=%s series=%s invoice_date=%s",
                                    pre_number,
                                    pre_series,
                                    pre_invoice_date,
                                )
                                _log_t("TOTAL", total_start)
                                return

                    elif total_docs > 1:
                        logger.info("[TASK] Early pre-classify found %d docs → split", total_docs)
                        _save_multi_doc_debug_copy(doc)
                        doc.pre_extracted_ocr_text = json.dumps(pre_classify_result)
                        doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                        doc.save(update_fields=["pre_extracted_ocr_text", "preview_url"])
                        split_multi_doc_task.delay(doc.id, scan_type, 1)
                        _log_t("TOTAL (redirected to split before normalize)", total_start)
                        return

                except Exception as e:
                    _log_t("Pre-classify PDF before normalize failed", t_pre)
                    logger.warning(
                        "[TASK] Early pre-classify failed before normalize: %s — continuing normal pipeline",
                        e,
                    )
                    pre_classify_result = None

        # 4) Нормализация через улучшенный file_converter
        class FakeUpload:
            def __init__(self, name, content, content_type):
                self.name = name
                self._content = content
                self.content_type = content_type
                self._read = False
            def read(self):
                if not self._read:
                    self._read = True
                    return self._content
                return b''

        fake_file = FakeUpload(original_filename, file_bytes, content_type or "")
        t0 = _t()
        
        try:
            from .utils.file_converter import normalize_any, ArchiveLimitError
            normalized_result = normalize_any(fake_file)
            _log_t("Normalize uploaded file", t0)
            
        except ArchiveLimitError as e:
            # НОВОЕ: Слишком много файлов в архиве — критическая ошибка
            _log_t("Normalize failed (archive limit)", t0)
            t1 = _t()
            doc.status = 'rejected'
            doc.error_message = str(e)  # "Per daug failų archyve: 2500 (max 2000)"
            doc.preview_url = None
            doc.save(update_fields=['status', 'error_message', 'preview_url'])
            _settle_and_finish_if_session(doc)
            _log_t("Save rejected (archive limit)", t1)
            logger.info(f"[TASK] Rejected archive limit exceeded: {original_filename} - {str(e)}")
            _log_t("TOTAL", total_start)
            return
            
        except ValueError as e:
            # Неподдерживаемый формат
            _log_t("Normalize failed (unsupported format)", t0)
            t1 = _t()
            doc.status = 'rejected'
            doc.error_message = f"Nepalaikomas failo formatas: {str(e)}"
            doc.preview_url = None
            doc.save(update_fields=['status', 'error_message', 'preview_url'])
            _settle_and_finish_if_session(doc)
            _log_t("Save rejected (unsupported format)", t1)
            logger.info(f"[TASK] Rejected unsupported format: {original_filename} - {str(e)}")
            _log_t("TOTAL", total_start)
            return
            
        except Exception as e:
            # Другие ошибки нормализации
            _log_t("Normalize failed (error)", t0)
            logger.exception(f"[TASK] Failed to normalize: {original_filename}")
            t1 = _t()
            doc.status = 'rejected'
            doc.error_message = f"Klaida apdorojant failą: {str(e)}"
            doc.preview_url = None
            doc.save(update_fields=['status', 'error_message', 'preview_url'])
            _settle_and_finish_if_session(doc)
            _log_t("Save rejected (normalize error)", t1)
            _log_t("TOTAL", total_start)
            return

        # 5) Обработка результата нормализации
        if isinstance(normalized_result, list):
            # ============================================================
            # АРХИВ С МНОЖЕСТВЕННЫМИ ФАЙЛАМИ
            # ============================================================
            file_count = len(normalized_result)
            logger.info(f"[TASK] Archive contains {file_count} processable files")
            archive_skipped_data = {}
            if normalized_result and '_archive_skipped' in normalized_result[0]:
                archive_skipped_data = normalized_result[0].pop('_archive_skipped', {})

            skipped_too_large = archive_skipped_data.get('too_large', [])
            skipped_unsupported = archive_skipped_data.get('unsupported', [])

            has_skipped = len(skipped_too_large) > 0 or len(skipped_unsupported) > 0

            if has_skipped:
                logger.info(f"[TASK] Archive skipped: {len(skipped_too_large)} too large, {len(skipped_unsupported)} unsupported")
            
            if file_count == 0:
                # Пустой архив
                t1 = _t()
                doc.status = 'rejected'
                doc.error_message = "Archyve nerasta palaikomų failų"
                doc.preview_url = None
                doc.save(update_fields=['status', 'error_message', 'preview_url'])
                _settle_and_finish_if_session(doc)
                _log_t("Save rejected (empty archive)", t1)
                logger.info(f"[TASK] Rejected empty archive: {original_filename}")
                _log_t("TOTAL", total_start)
                return
            
            # УДАЛЯЕМ исходный архив из БД (он больше не нужен)
            t1 = _t()
            if doc.file and os.path.exists(file_path):
                try:
                    doc.file.delete(save=False)
                    logger.info(f"[TASK] Archive file deleted: {file_path}")
                except Exception as e:
                    logger.warning(f"[TASK] Couldn't delete archive: {file_path}: {e}")
                if os.path.exists(file_path):
                    try:
                        os.remove(file_path)
                        logger.info(f"[TASK] Archive manually deleted: {file_path}")
                    except Exception as e:
                        logger.warning(f"[TASK] Couldn't manually delete archive: {file_path}: {e}")
            _log_t("Delete archive file", t1)
            
            # Генерируем batch_id для группировки документов из одного архива
            batch_id = uuid.uuid4()
            logger.info(f"[TASK] Created batch_id={batch_id} for {file_count} files from archive")
            
            doc.is_archive_container = True

            if has_skipped:
                doc.status = "rejected"
                
                # Формируем сообщение об ошибках
                error_parts = []
                
                if skipped_too_large:
                    count = len(skipped_too_large)
                    names = [f['name'] for f in skipped_too_large[:3]]
                    names_str = ', '.join(names)
                    if count > 3:
                        names_str += f" ir dar {count - 3}..."
                    error_parts.append(f"{count} per didelių failų (>{MAX_SINGLE_FILE_BYTES // (1024*1024)} MB): {names_str}")
                
                if skipped_unsupported:
                    count = len(skipped_unsupported)
                    names = [f['name'] for f in skipped_unsupported[:3]]
                    names_str = ', '.join(names)
                    if count > 3:
                        names_str += f" ir dar {count - 3}..."
                    error_parts.append(f"{count} nepalaikomų failų: {names_str}")
                
                doc.error_message = "Praleista: " + "; ".join(error_parts)
            else:
                doc.status = "completed"
                doc.error_message = None

            doc.preview_url = None
            doc.save(update_fields=["is_archive_container", "status", "error_message", "preview_url"])
            
            # Создаём отдельные ScannedDocument для каждого файла
            created_docs = []
            for i, normalized_file in enumerate(normalized_result, start=1):
                try:
                    t2 = _t()
                    
                    # Исправляем расширение: PDF→PNG после нормализации
                    orig_name = normalized_file.get('original_filename', f'file_{i}.bin')
                    new_ext = os.path.splitext(normalized_file['filename'])[1]
                    base_name = os.path.splitext(orig_name)[0]
                    corrected_filename = f"{base_name}{new_ext}"

                    # Создаём новый документ
                    new_doc = ScannedDocument.objects.create(
                        user=user,
                        original_filename=corrected_filename,  # ← ЗДЕСЬ используем corrected_filename
                        status='processing',
                        scan_type=scan_type,
                        upload_session=doc.upload_session,       
                        parent_document=doc,                     
                        is_archive_container=False,              
                    )
                    
                    # Сохраняем нормализованный файл
                    new_doc.file.save(
                        normalized_file['filename'],
                        ContentFile(normalized_file['data']),
                        save=True
                    )
                    new_doc.save(update_fields=['file'])
                    new_doc.refresh_from_db()
                    
                    created_docs.append(new_doc.id)
                    _log_t(f"Created document {i}/{file_count}", t2)
                    
                    logger.info(
                        f"[TASK] Created doc_id={new_doc.id} for file {i}/{file_count}: "
                        f"{corrected_filename} (original: {orig_name})"
                    )
                    
                except Exception as e:
                    logger.error(f"[TASK] Failed to create document for file {i}/{file_count}: {e}")
                    continue
            
            if not created_docs:
                logger.error(f"[TASK] Failed to create ANY documents from archive {original_filename}")

                doc.status = "rejected"
                doc.error_message = "Nepavyko sukurti dokumentų iš archyvo"
                doc.preview_url = None
                doc.save(update_fields=["status", "error_message", "preview_url"])

                _settle_and_finish_if_session(doc)
                _log_t("TOTAL (archive processing failed)", total_start)
                return
            
            if doc.upload_session_id:
                UploadSession.objects.filter(id=doc.upload_session_id).update(
                    actual_items=F("actual_items") + len(created_docs)
                )

            _settle_and_finish_if_session(doc)

            
            logger.info(
                f"[TASK] Successfully created {len(created_docs)} documents from archive. "
                f"batch_id={batch_id}, doc_ids={created_docs}"
            )
            
            # Запускаем обработку каждого документа асинхронно
            for i, new_doc_id in enumerate(created_docs, start=1):
                try:
                    # Небольшая задержка между запусками для равномерной нагрузки
                    process_uploaded_file_task.apply_async(
                        args=[user_id, new_doc_id, scan_type],
                        countdown=i * 2,  # 2 секунды между запусками
                    )
                    logger.info(f"[TASK] Scheduled processing for doc_id={new_doc_id} (delay={i*2}s)")
                except Exception as e:
                    logger.error(f"[TASK] Failed to schedule processing for doc_id={new_doc_id}: {e}")
            
            _log_t("TOTAL (archive unpacked)", total_start)
            return  # Завершаем обработку архива
        
        else:
            # ОДИНОЧНЫЙ ФАЙЛ
            normalized = normalized_result
            logger.info(f"[TASK] Processing single file: {normalized['filename']}, size: {len(normalized['data'])}")



        # Удалить исходный файл
        t0 = _t()
        if doc.file and os.path.exists(file_path):
            try:
                doc.file.delete(save=False)
                logger.info(f"[TASK] Original deleted via .delete(): {file_path}")
            except Exception as e:
                logger.warning(f"[TASK] Couldn't delete via delete(): {file_path}: {e}")
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                    logger.info(f"[TASK] Original deleted manually: {file_path}")
                except Exception as e:
                    logger.warning(f"[TASK] Couldn't manually delete original: {file_path}: {e}")
        _log_t("Delete original", t0)

        # Сохранить нормализованный файл
        t0 = _t()
        doc.file.save(normalized['filename'], ContentFile(normalized['data']), save=True)
        doc.save(update_fields=['file'])
        doc.refresh_from_db()
        logger.info(f"[TASK] After save: {doc.file.name}, exists? {os.path.exists(doc.file.path)}")
        _log_t("Save normalized to model field", t0)

        file_path = doc.file.path
        original_filename = doc.file.name
        data = normalized['data']

        preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
        logger.info(f"[TASK] Preview URL: {preview_url}")


        # ── SKIP OCR: текст уже извлечён сплиттером ──
        if skip_ocr and doc.pre_extracted_ocr_text:
            logger.info(
                "[TASK] skip_ocr=True, using pre_extracted_ocr_text (len=%d)",
                len(doc.pre_extracted_ocr_text),
            )
            raw_json_for_db = doc.pre_extracted_ocr_text
            glued_text_for_db = doc.pre_extracted_ocr_text
            doc.raw_text = raw_json_for_db
            doc.glued_raw_text = glued_text_for_db
            doc.preview_url = preview_url
            doc.save(update_fields=['raw_text', 'glued_raw_text', 'preview_url'])

        else:

            # ── OCR: GCV → повтор GCV через 2с → enhanced OCR (Gemini) ──
            def _gcv_attempt(attempt_no: int):
                t_g = _t()
                try:
                    # get_ocr_text_gcv возвращает: raw_json, joined_text, paragraphs, error
                    r_json, r_text, _, r_err = get_ocr_text_gcv(data, original_filename, logger)
                except SoftTimeLimitExceeded:
                    raise
                except Exception as e:
                    r_json, r_text, r_err = None, None, f"exception: {e}"
                _log_t(f"OCR (Google Vision, attempt {attempt_no})", t_g)
                logger.info("[TASK] GCV attempt %d: err=%s, raw_len=%s, text_len=%s",
                    attempt_no, r_err, len(r_json or ''), len(r_text or ''))
                r_failed = bool(r_err) or (not r_json and not r_text)
                return r_json, r_text, r_err, r_failed

            gcv_raw_json, gcv_joined_text, gcv_err, gcv_failed = _gcv_attempt(1)

            if gcv_failed:
                logger.warning("[TASK] GCV attempt 1 failed (%s) → retry in 2s", gcv_err or "empty result")
                time.sleep(2)
                gcv_raw_json, gcv_joined_text, gcv_err, gcv_failed = _gcv_attempt(2)

            ocr_fallback_used = False

            if gcv_failed:
                logger.error("[TASK] GCV failed twice (%s) → enhanced OCR fallback", gcv_err or "empty result")
                try:
                    _send_telegram(
                        f"🚨 <b>GCV failed twice → enhanced OCR fallback</b>\n"
                        f"<b>Doc:</b> {doc.pk}\n"
                        f"<b>File:</b> <code>{original_filename}</code>\n"
                        f"<b>Error:</b> {str(gcv_err or 'empty result')[:300]}",
                        dedup_key="gcv_double_fail",
                        dedup_ttl=300,
                    )
                except Exception as tg_err:
                    logger.warning("[TASK] Telegram alert (GCV double fail) failed: %s", tg_err)

                enhanced_text, enhanced_err = None, None
                t_m = _t()
                try:
                    from .utils.enhanced_ocr import get_enhanced_ocr_text
                    enhanced_text, enhanced_err = get_enhanced_ocr_text(
                        data, original_filename, logger
                    )
                except SoftTimeLimitExceeded:
                    raise
                except Exception as e:
                    enhanced_err = f"exception: {e}"
                _log_t("OCR (Enhanced Gemini, GCV fallback)", t_m)

                if not enhanced_text or enhanced_err:
                    t0 = _t()
                    doc.status = 'rejected'
                    doc.error_message = (
                        f"OCR klaida: GCV ({str(gcv_err or 'empty result')[:150]}), "
                        f"Gemini ({str(enhanced_err or 'empty result')[:150]})"
                    )
                    doc.preview_url = preview_url
                    doc.save(update_fields=['status', 'error_message', 'preview_url'])
                    _settle_and_finish_if_session(doc)
                    _log_t("Save rejected (GCV x2 + enhanced OCR failed)", t0)
                    logger.error("[TASK] OCR FAILED: GCV=%s, enhanced=%s", gcv_err, enhanced_err)
                    _log_t("TOTAL", total_start)
                    return

                ocr_fallback_used = True
                gcv_raw_json = json.dumps(
                    {
                        "pages": [],
                        "meta": {
                            "mode": "ENHANCED_FALLBACK",
                            "gcv_error": str(gcv_err or "empty result")[:500],
                        },
                    },
                    ensure_ascii=False,
                )
                gcv_joined_text = enhanced_text

                doc.enhanced_ocr_text = enhanced_text
                doc.enhanced_ocr_source = "gemini-flash-lite-latest (gcv-fallback)"
                doc.save(update_fields=["enhanced_ocr_text", "enhanced_ocr_source"])
                logger.info("[TASK] Using enhanced OCR as GCV fallback (len=%d)", len(enhanced_text))

            raw_json_for_db = gcv_raw_json
            glued_text_for_db = gcv_joined_text

            logger.info("[TASK] OCR lengths: raw=%s, glued=%s",
                        len(raw_json_for_db or ""), len(glued_text_for_db or ""))

            ocr_mode = "UNKNOWN"
            line_collision = 0.0
            try:
                _meta = json.loads(gcv_raw_json or "{}").get("meta", {})
                ocr_mode = _meta.get("mode", "UNKNOWN")
                line_collision = float(_meta.get("metrics", {}).get("line_collision_ratio", 0))
            except Exception:
                pass
            logger.info("[TASK] GCV OCR mode=%s, line_collision=%.1f", ocr_mode, line_collision)

            need_enhanced_ocr = (not ocr_fallback_used) and (
                (ocr_mode == "FULLTEXT") or (line_collision > 22)
            )

            if need_enhanced_ocr and data:
                t_m = _t()
                try:
                    from .utils.enhanced_ocr import get_enhanced_ocr_text
                    enhanced_text, enhanced_err = get_enhanced_ocr_text(
                        data, original_filename, logger
                    )
                    _log_t("OCR (Enhanced Gemini)", t_m)

                    if enhanced_text and not enhanced_err:
                        doc.enhanced_ocr_text = enhanced_text
                        doc.enhanced_ocr_source = "gemini-flash-lite-latest"
                        doc.save(update_fields=["enhanced_ocr_text", "enhanced_ocr_source"])

                        glued_text_for_db = enhanced_text
                        logger.info(
                            "[TASK] Using enhanced OCR (gemini-flash-lite) for LLM (len=%d)",
                            len(enhanced_text),
                        )
                    else:
                        logger.warning(
                            "[TASK] Enhanced OCR failed: %s — using GCV text",
                            enhanced_err,
                        )
                except SoftTimeLimitExceeded:
                    raise
                except Exception as e:
                    _log_t("OCR (Enhanced Gemini, failed)", t_m)
                    logger.warning("[TASK] Enhanced OCR exception: %s", e)
            else:
                logger.info("[TASK] No enhanced OCR needed: mode=%s collision=%.1f", ocr_mode, line_collision)

            # # 7) Ранний reject по типу документа (по склеенному тексту)
            # t0 = _t()
            # found_type = detect_doc_type(glued_text_for_db or "")
            # _log_t("Detect doc type", t0)
            # if found_type:
            #     t0 = _t()
            #     doc.status = 'rejected'
            #     doc.error_message = f"Potenciali {found_type}"
            #     doc.raw_text = raw_json_for_db
            #     doc.glued_raw_text = gcv_joined_text
            #     doc.preview_url = preview_url
            #     doc.save(update_fields=['status', 'error_message', 'raw_text', 'glued_raw_text', 'preview_url'])
            #     _settle_and_finish_if_session(doc)
            #     _log_t("Save rejected (doc type)", t0)
            #     logger.info(f"[TASK] Rejected due to type: {found_type}")
            #     _log_t("TOTAL", total_start)
            #     return

            # 8) Сохранить OCR результаты
            t0 = _t()
            doc.raw_text = raw_json_for_db
            doc.glued_raw_text = gcv_joined_text   
            doc.preview_url = preview_url
            doc.save(update_fields=['raw_text', 'glued_raw_text', 'preview_url'])
            _log_t("Save OCR results", t0)

        # 9) Похожесть и дубликат-проверка
        # Если pre-classify уже проверил дубликат — пропускаем
        _pre_checked_dup = False

        try:
            _pre_checked_dup = bool(
                pre_classify_result is not None
                and int(pre_classify_result.get("total_docs") or 0) == 1
                and not (pre_classify_result.get("needs_full_split") is True)
                and pre_classify_result.get("documents")
                and normalize_code_field(
                    pre_classify_result["documents"][0].get("number") or ""
                )
                and (pre_classify_result["documents"][0].get("invoice_date") or None)
            )
        except Exception:
            _pre_checked_dup = False

        if _pre_checked_dup:
            logger.info(
                "[TASK] Skipping similarity & dup-check (pre-classify already checked with number/series/date)"
            )
            similarity_percent = 0
            doc.similarity_percent = 0
            doc.save(update_fields=['similarity_percent'])
        else:
            t0 = _t()
            similarity_percent, similar_doc_id = calculate_max_similarity_percent(
                doc.glued_raw_text or "",
                user=user,
                exclude_doc_id=doc.pk
            )
            _log_t("Calculate similarity", t0)

            t0 = _t()
            doc.similarity_percent = similarity_percent
            doc.save(update_fields=['similarity_percent'])
            _log_t("Save similarity", t0)

            # Если похожесть высокая (>=95%), вытаскиваем серию/номер
            if similarity_percent >= 95:
                t0 = _t()
                logger.info("[DUP-CHECK] High-sim %.1f%% → extracting series/number/date via gemini-lite", similarity_percent)
                prompt = (
                    "You are given OCRed text of a single Lithuanian accounting document (invoice/receipt).\n"
                    "Extract three fields ONLY and return STRICT JSON with EXACT keys:\n"
                    '{\n  "document_series": string|null,\n  "document_number": string|null,\n  "invoice_date": string|null\n}\n'
                    "Rules:\n"
                    "- invoice_date must be in YYYY-MM-DD format if visible, otherwise null.\n"
                    "- If series is absent, set document_series to null.\n"
                    "- If number is absent, set document_number to null.\n"
                    "- Respond with pure JSON. Do NOT use markdown code fences."
                )
                try:
                    from .utils.gemini import ask_gemini_lite_with_model_fallback
                    resp = ask_gemini_lite_with_model_fallback(
                        text=doc.glued_raw_text or "",
                        prompt=prompt,
                        primary_model="gemini-2.5-flash-lite",
                        fallback_model="gemini-3.1-flash-lite",
                        timeout_seconds=60,
                        logger=logger,
                    )
                    _log_t("Gemini-lite extract (series/number/date, high-sim)", t0)

                    data = _extract_json_object(resp or "")
                    series_ex = normalize_code_field((data.get("document_series") or "")) or None
                    number_ex = normalize_code_field((data.get("document_number") or "")) or None
                    invoice_date_ex = data.get("invoice_date") or None
                    logger.info(
                        "[DUP-CHECK] high-sim extracted: number=%s series=%s invoice_date=%s similarity=%s",
                        number_ex,
                        series_ex,
                        invoice_date_ex,
                        similarity_percent,
                    )

                    if not series_ex and not number_ex:
                        logger.info("[DUP-CHECK] gemini-lite returned empty → skip duplicate check")
                    else:
                        t1 = _t()
                        is_dup = is_duplicate_by_series_number(
                            user,
                            number_ex,
                            series_ex,
                            exclude_doc_id=doc.pk,
                            check_parties=False,
                            invoice_date=invoice_date_ex,
                        )

                        if is_dup:
                            doc.status = 'rejected'
                            doc.error_message = (
                                "Dublikatas: dokumentas su tokia serija ir numeriu jau buvo įkeltas"
                                if series_ex else
                                "Dublikatas: dokumentas su tokiu numeriu jau buvo įkeltas"
                            )
                            if not getattr(doc, "preview_url", None):
                                doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                            doc.save(update_fields=['status', 'error_message', 'preview_url'])
                            _settle_and_finish_if_session(doc)
                            _log_t("Duplicate check (series/number/date @95%+)", t1)
                            _log_t("TOTAL", total_start)
                            return
                        _log_t("Duplicate check (series/number/date passed @95%+)", t1)

                except Exception as e:
                    logger.warning(f"[DUP-CHECK] gemini-lite extract failed: {e}")


        # 10) LLM: Gemini → GPT fallback (скармливаем склеенный текст)
        t0 = _t()
        try:
            llm_resp, source_model = kie_ask_llm_with_fallback(glued_text_for_db or "", scan_type, user=user, logger=logger)
        except SoftTimeLimitExceeded:
            raise
        except Exception as e:
            logger.warning(f"[TASK] Gemini request failed: {e}")
            llm_resp = None
            source_model = "gemini-error"
        _log_t("LLM wrapper (with fallback)", t0)

        # ── RETRY если ответ обрезан (начало или конец потеряны) ──
        if llm_resp and _is_response_truncated(llm_resp):
            logger.warning(
                "[TASK] LLM response looks truncated (len=%d, start=%.40s…, end=…%.40s), retrying once",
                len(llm_resp),
                llm_resp.strip()[:40],
                llm_resp.strip()[-40:],
            )
            t_retry = _t()
            try:
                llm_resp2, source_model2 = kie_ask_llm_with_fallback(glued_text_for_db or "", scan_type, user=user, logger=logger)
                if llm_resp2 and not _is_response_truncated(llm_resp2):
                    llm_resp = llm_resp2
                    source_model = source_model2
                    logger.info("[TASK] Retry succeeded, got valid response (len=%d)", len(llm_resp))
                else:
                    logger.warning("[TASK] Retry also truncated/empty, keeping original")
            except SoftTimeLimitExceeded:
                raise
            except Exception as e:
                logger.warning("[TASK] Retry failed: %s, keeping original", e)
            _log_t("LLM retry (truncated response)", t_retry)

        if not llm_resp:
            # Доп. попытка GPT (одна быстрая)
            t1 = _t()
            prompt = DETAILED_PROMPT if scan_type == "detaliai" else DEFAULT_PROMPT
            llm_resp = ask_gpt_with_retry(glued_text_for_db or "", prompt, max_retries=1, wait_seconds=30)
            source_model = "gpt-4.1"
            _log_t("LLM (GPT final attempt)", t1)

        # # 11) Сохранить сырой JSON от LLM
        # t0 = _t()
        # doc.gpt_raw_json = llm_resp
        # doc.save(update_fields=['gpt_raw_json'])
        # _log_t("Save gpt_raw_json", t0)

        # 11) Сохранить сырой JSON от LLM
        t0 = _t()
        doc.gpt_raw_json = llm_resp
        doc.save(update_fields=['gpt_raw_json'])      
        _log_t("Save gpt_raw_json", t0)

        # 12) Парсинг JSON + ретрай на gemini-2.5-lite при ОБРЫВЕ
        t0 = _t()
        try:
            structured = parse_llm_json_robust(llm_resp)
        except Exception as parse_err:
            _log_t("Parse JSON (failed)", t0)
            logger.warning(f"[TASK] JSON parse failed from {source_model}: {parse_err}")

            did_repair = False

            # Если ответ выглядит как ОБРЫВ — пробуем починить через gemini-2.5-lite
            if is_truncated_json(llm_resp or "") and (glued_text_for_db or ""):
                try:
                    t_fix = _t()
                    fixed_json = repair_truncated_json_with_gemini_lite(
                        broken_json=llm_resp or "",
                        glued_raw_text=glued_text_for_db or "",
                        logger=logger,
                    )
                    _log_t("Gemini-2.5-lite repair (retry on truncated)", t_fix)

                    # сохраним отремонтированный сырец
                    t_sv = _t()
                    doc.gpt_raw_json = fixed_json
                    doc.save(update_fields=['gpt_raw_json'])
                    _log_t("Save gpt_raw_json (repaired)", t_sv)

                    # парсим починенный JSON
                    t_px = _t()
                    structured = parse_llm_json_robust(fixed_json)
                    _log_t("Parse JSON (after repair)", t_px)

                    source_model = "gemini-2.5-flash-lite"
                    did_repair = True

                except Exception as fix_err:
                    logger.warning(f"[TASK] Repair with gemini-2.5-lite failed: {fix_err}")

            # Если не обрыв или ремонт не удался — идём по прежнему GPT-фолбэку
            if not did_repair:
                if source_model != "gpt-4.1":
                    t1 = _t()
                    prompt = DETAILED_PROMPT if scan_type == "detaliai" else DEFAULT_PROMPT
                    gpt_resp = ask_gpt_with_retry(glued_text_for_db or "", prompt, max_retries=1, wait_seconds=30)
                    _log_t("LLM (GPT retry after parse fail)", t1)

                    t2 = _t()
                    doc.gpt_raw_json = gpt_resp
                    doc.save(update_fields=['gpt_raw_json'])
                    _log_t("Save gpt_raw_json (after GPT retry)", t2)

                    t3 = _t()
                    structured = parse_llm_json_robust(gpt_resp)
                    _log_t("Parse JSON (retry GPT)", t3)
                    source_model = "gpt-4.1"
                else:
                    t1 = _t()
                    doc.status = 'rejected'
                    doc.error_message = "JSON klaida iš LLM"
                    doc.preview_url = preview_url
                    doc.save(update_fields=["status", "error_message", "preview_url"])
                    _settle_and_finish_if_session(doc)
                    _log_t("Save rejected (JSON parse error)", t1)
                    _log_t("TOTAL", total_start)
                    return
        else:
            _log_t("Parse JSON", t0)

        # truncated_json=true lineitems=20 total_lines >20, otsylajem povtorno v gemini 2.5 lite

        # === ДОБАВИТЬ ЗДЕСЬ: авто-достройка при truncated_json ===
        try:
            # безопасно читаем truncated_json (поддержим bool/строку)
            tj = structured.get("truncated_json")
            truncated_flag = (tj is True) or (isinstance(tj, str) and tj.strip().lower() == "true")

            # total_lines может быть str/None → приводим к int
            try:
                total_lines = int(structured.get("total_lines") or 0)
            except Exception:
                total_lines = 0

            # фактическое количество line_items, уже извлечённых в текущем JSON
            current_items_count = _count_line_items(structured)

            # повторим в Lite, если ХОТЯ БЫ ОДНО условие истинно:
            # 1) модель явно поставила truncated_json:true
            # ИЛИ
            # 2) total_lines > фактического числа line_items
            need_full = False
            if truncated_flag:
                need_full = True
            elif total_lines > 0 and total_lines > current_items_count:
                need_full = True

            # (опционально) ограничим абсурдные значения total_lines
            MAX_ALLOWED_LINES = 500
            if total_lines > MAX_ALLOWED_LINES:
                logger.warning("[LLM] total_lines=%s exceeds sanity limit=%s → skip full request",
                            total_lines, MAX_ALLOWED_LINES)
                need_full = False

            if need_full:
                logger.info(
                    "[LLM] Need full JSON via gemini-2.5-flash-lite: truncated=%s items=%s total_lines=%s",
                    truncated_flag, current_items_count, total_lines
                )
                t_full = _t()
                full_json_resp = request_full_json_with_gemini_lite(
                    glued_raw_text=glued_text_for_db or "",
                    previous_json=doc.gpt_raw_json or llm_resp or "",
                    logger=logger,
                )
                _log_t("Gemini-2.5-lite full JSON (follow-up)", t_full)

                if full_json_resp and full_json_resp.strip():
                    # сохраним сырец и перепарсим
                    t_sv = _t()
                    doc.gpt_raw_json = full_json_resp
                    doc.save(update_fields=['gpt_raw_json'])
                    _log_t("Save gpt_raw_json (full)", t_sv)

                    t_px = _t()
                    structured = parse_llm_json_robust(full_json_resp)
                    _log_t("Parse JSON (full)", t_px)

                    # финальный контроль — теперь должно совпадать
                    final_count = _count_line_items(structured)
                    logger.info("[LLM] After full request: items=%s total_lines=%s",
                                final_count, int(structured.get("total_lines") or 0))
                else:
                    logger.warning("[LLM] Empty response from gemini-2.5-lite full JSON request; keep truncated result as-is.")
            else:
                logger.info("[LLM] No full-json re-request: truncated=%s items=%s total_lines=%s",
                            truncated_flag, current_items_count, total_lines)

        except Exception as e:
            logger.warning(f"[LLM] Full JSON re-request skipped due to error: {e}")



        # 13) Проверка результата LLM и количества документов
        t0 = _t()

        if isinstance(structured, list):
            structured = {"docs": len(structured), "documents": structured}

        try:
            docs_count = int(structured.get("docs") or 1)
        except Exception:
            docs_count = 1

        docs_count = max(1, docs_count)

        documents = structured.get("documents")

        if documents is None:
            documents = [structured]

        if not isinstance(documents, list):
            documents = []

        netinkamas_dokumentas = structured.get("netinkamas_dokumentas")

        if isinstance(netinkamas_dokumentas, str):
            netinkamas_dokumentas = netinkamas_dokumentas.strip().lower() in (
                "true",
                "1",
                "yes",
                "y",
                "taip",
            )

        netinkamas_dokumentas = bool(netinkamas_dokumentas)

        _log_t("Check docs count", t0)

        if netinkamas_dokumentas:
            t1 = _t()
            doc.status = "rejected"
            doc.error_message = "Netinkamas dokumentas"
            doc.preview_url = preview_url
            doc.save(update_fields=["status", "error_message", "preview_url"])
            _settle_and_finish_if_session(doc)
            _log_t("Save rejected (netinkamas_dokumentas)", t1)
            _log_t("TOTAL", total_start)
            return

        if docs_count == 1 and not documents:
            t1 = _t()
            doc.status = "rejected"
            doc.error_message = "Nepavyko atpažinti dokumento"
            doc.preview_url = preview_url
            doc.save(update_fields=["status", "error_message", "preview_url"])
            _settle_and_finish_if_session(doc)
            _log_t("Save rejected (empty documents)", t1)
            _log_t("TOTAL", total_start)
            return

        if docs_count != 1:
            if split_depth >= 2:
                # Уже прошли 2 попытки сплита, reject
                t1 = _t()
                doc.status = "rejected"
                doc.error_message = "Daugiau nei 1 dokumentas faile"
                doc.preview_url = preview_url
                doc.save(update_fields=["status", "error_message", "preview_url"])
                _settle_and_finish_if_session(doc)
                _log_t("Save rejected (multi-docs, split_depth=%d)" % split_depth, t1)
                _log_t("TOTAL", total_start)
                return

            logger.info("[TASK] docs=%d, split_depth=%d → redirecting to split", docs_count, split_depth)
            _save_multi_doc_debug_copy(doc, file_bytes=file_bytes)

            _fp = doc.file.path
            _is_pdf = _fp.lower().endswith(".pdf")
            _total_pages = 0

            if _is_pdf and os.path.exists(_fp):
                try:
                    _total_pages = get_pdf_page_count(_fp)
                except Exception:
                    pass

            if _is_pdf and _total_pages >= 2:
                split_multi_doc_task.delay(doc.id, scan_type, split_depth + 1)
            else:
                split_single_page_multi_doc_task.delay(doc.id, scan_type, docs_count, split_depth + 1)

            _log_t("TOTAL (redirected to split, depth=%d)" % split_depth, total_start)
            return
        

        # 13.1) Проверка дублей по номеру/серии (НОВОЕ)
        # Логика:
        #   - если серия НЕ пуста → сравниваем (номер + серия) после очистки
        #   - если серия пуста → сравниваем только номер
        # Очистка: оставляем только буквы и цифры (игнорируем пробелы, дефисы, символы '/')
        # Если найден дубликат → документ помечается как rejected и кредиты НЕ списываются
        doc_struct = documents[0]
        number = doc_struct.get("document_number")
        series = doc_struct.get("document_series")
        invoice_date_for_dup = doc_struct.get("invoice_date") or None

        t0 = _t()
        if is_duplicate_by_series_number(user, number, series, exclude_doc_id=doc.pk, check_parties=False, invoice_date=invoice_date_for_dup):
            doc.status = 'rejected'
            if (series or "").strip():
                doc.error_message = "Dublikatas: dokumentas su tokia serija ir numeriu jau buvo įkeltas"
            else:
                doc.error_message = "Dublikatas: dokumentas su tokiu numeriu jau buvo įkeltas"
            doc.preview_url = preview_url
            doc.save(update_fields=['status', 'error_message', 'preview_url'])
            _settle_and_finish_if_session(doc)
            _log_t("Duplicate check (number/series/date)", t0)
            logger.info(
                "[TASK] Rejected as duplicate by number/series/date: number=%s series=%s invoice_date=%s",
                number,
                series,
                invoice_date_for_dup,
            )
            _log_t("TOTAL", total_start)
            return
        _log_t("Duplicate check (number/series/date, passed)", t0)

        # # 13.2) Если отдельный VAT выключен, а у строк VAT пустой — раздать документный VAT по строкам
        # from .validators.amount_validator import distribute_vat_from_document

        # t0 = _t()
        # doc_struct = documents[0]
        # doc_struct = distribute_vat_from_document(doc_struct)
        # _log_t("Distribute VAT from document to line_items", t0)


        # 14) Обновление документа
        doc_struct = documents[0]
        doc_struct["similarity_percent"] = similarity_percent

        t0 = _t()
        # update_scanned_document(
        #     db_doc=doc,
        #     doc_struct=doc_struct,
        #     raw_text=raw_json_for_db,         # <-- ВАЖНО: оставляем JSON/текст OCR
        #     preview_url=preview_url,
        #     user=user,
        #     structured=structured,
        #     glued_raw_text=glued_text_for_db  # <-- и передаём склейку отдельно
        # )
        # _log_t("update_scanned_document()", t0)

        update_scanned_document(
            db_doc=doc,
            doc_struct=doc_struct,
            raw_text=raw_json_for_db,
            preview_url=preview_url,
            user=user,
            structured=structured,
            glued_raw_text=glued_text_for_db
        )
        _log_t("update_scanned_document()", t0)

        _archive_math_failed_file(doc, data)

        # 14.1) Automatinis LineItem susiejimas su vartotojo katalogu
        #
        # Matching выполняется только когда:
        # - у CustomUser включён catalog_matching_enabled
        # - math_validation_passed строго True
        #
        # Ошибка matching не должна отклонять уже корректно
        # распознанный документ.
        t0 = _t()
        catalog_matched = False
        try:
            catalog_matched = _match_document_line_items_with_catalog(
                doc=doc,
                user=user,
            )
        except SoftTimeLimitExceeded:
            logger.warning(
                "[CATALOG MATCH] Soft time limit hit doc_id=%s — skip matching, finishing document",
                doc.pk,
            )
        except Exception as e:
            logger.exception(
                "[CATALOG MATCH] Failed doc_id=%s: %s",
                doc.pk,
                e,
            )
        _log_t("Catalog line-item matching", t0)

        # 14.2) Списание дополнительных 0.50 кредита за каталог-matching
        if catalog_matched:
            try:
                extra_cost = Decimal("0.50")
                with transaction.atomic():
                    u = CustomUser.objects.select_for_update().get(pk=user.id)
                    u.credits = (u.credits or Decimal("0")) - extra_cost
                    u.save(update_fields=["credits"])
                    CreditUsageLog.objects.create(
                        user=u,
                        scanned_document=doc,
                        credits_used=extra_cost,
                        document_filename=doc.original_filename or '',
                    )
                logger.info(
                    "[CATALOG MATCH] Charged extra %.2f credits for doc_id=%s",
                    extra_cost, doc.pk,
                )
            except Exception as e:
                logger.warning(
                    "[CATALOG MATCH] Failed to charge extra credits for doc_id=%s: %s",
                    doc.pk, e,
                )


        # 15) Сопоставление продавца/покупателя

        t0 = _t()
        update_seller_buyer_info_from_companies(doc)
        _log_t("update_seller_buyer_info_from_companies()", t0)

        # 15.05) Правила замены контрагентов — ПОСЛЕ обогащения из справочника,
        # иначе update_seller_buyer_info_from_companies затирает замену обратно.
        t0 = _t()
        try:
            crr_count = apply_company_replace_rules(doc, user)
            if crr_count:
                logger.info("apply_company_replace_rules applied %d replacement(s)", crr_count)

                # Синхронизируем structured_json, чтобы фронт получил заменённых контрагентов
                sj = doc.structured_json
                if isinstance(sj, dict):
                    sj.update({
                        "buyer_name": doc.buyer_name,
                        "buyer_id": doc.buyer_id,
                        "buyer_vat_code": doc.buyer_vat_code,
                        "buyer_country_iso": doc.buyer_country_iso,
                        "buyer_is_person": doc.buyer_is_person,
                        "seller_name": doc.seller_name,
                        "seller_id": doc.seller_id,
                        "seller_vat_code": doc.seller_vat_code,
                        "seller_country_iso": doc.seller_country_iso,
                        "seller_is_person": doc.seller_is_person,
                    })
                    doc.structured_json = sj

                doc.save(update_fields=[
                    "buyer_name", "buyer_id", "buyer_vat_code", "buyer_country_iso", "buyer_is_person",
                    "seller_name", "seller_id", "seller_vat_code", "seller_country_iso", "seller_is_person",
                    "buyer_name_normalized", "seller_name_normalized",
                    "buyer_replaced_by_rule", "seller_replaced_by_rule",
                    "structured_json",
                ])
        except Exception as e:
            logger.exception("Failed to apply company_replace_rules (post-enrich): %s", e)
        _log_t("apply_company_replace_rules (post-enrich)", t0)

        # 15.055) VAT OCR correction + VIES + Gemini fallback
        t0 = _t()

        try:
            doc.refresh_from_db(fields=[
                "seller_vat_code",
                "seller_country_iso",
                "buyer_vat_code",
                "buyer_country_iso",
                "structured_json",
            ])

            # Original VAT codes before company enrichment
            llm_vats = _original_vat_codes_from_llm(
                doc.gpt_raw_json
            )

            sj = (
                doc.structured_json
                if isinstance(doc.structured_json, dict)
                else {}
            )

            audit = list(sj.get("_vat_validation_log") or [])

            for side in ("seller", "buyer"):
                try:
                    vat_status = _validate_final_vat_party(
                        doc,
                        side,
                        llm_vats.get(side),
                        audit,
                    )

                    setattr(
                        doc,
                        f"{side}_vat_val",
                        vat_status,
                    )

                except Exception as e:
                    logger.warning(
                        "[VAT] %s validation failed: %s",
                        side,
                        e,
                    )
                    setattr(
                        doc,
                        f"{side}_vat_val",
                        "unavailable",
                    )

            # Synchronize final VAT values
            sj["seller_vat_code"] = doc.seller_vat_code
            sj["buyer_vat_code"] = doc.buyer_vat_code

            # Save audit only if changes occurred
            if audit:
                sj["_vat_validation_log"] = audit

            doc.structured_json = sj

            doc.save(update_fields=[
                "seller_vat_code",
                "buyer_vat_code",
                "seller_vat_val",
                "buyer_vat_val",
                "structured_json",
            ])

        except Exception as e:
            logger.exception(
                "Final VAT validation failed: %s", e
            )

        _log_t(
            "VIES final VAT check + audit (post-enrich)",
            t0,
        )

        # 15.06) Пересчёт готовности к экспорту после обогащения контрагентов
        t0 = _t()
        try:
            doc.ready_for_export = check_required_fields_for_export(doc)
            doc.save(update_fields=["ready_for_export"])
        except Exception as e:
            logger.warning("Failed to recheck ready_for_export (post-enrich): %s", e)
        _log_t("recheck ready_for_export (post-enrich)", t0)

        # 15.1) Применяем дефолты один раз — теперь, когда контрагенты уточнены
        t0 = _t()
        if _apply_sumiskai_defaults_from_user(doc, user):
            doc.save(update_fields=[
                'prekes_pavadinimas',
                'prekes_kodas',
                'prekes_barkodas',
                'preke_paslauga',
            ])
        _log_t("apply defaults (post party enrichment)", t0)

        # 16) НОВОЕ: Оптимизация preview
        t0 = _t()
        try:
            from .utils.preview_optimizer import optimize_preview_for_document
            
            if doc.file and os.path.exists(doc.file.path):
                file_size = os.path.getsize(doc.file.path)
                if file_size > 150_000:  # > 150KB
                    logger.info(f"[TASK] Optimizing preview: {file_size} bytes")
                    optimize_preview_for_document(doc)
                    # ВАЖНО: обновляем preview_url после оптимизации
                    preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                    doc.preview_url = preview_url
                    doc.save(update_fields=['preview_url'])
                    logger.info(f"[TASK] Updated preview_url after optimization: {preview_url}")
        except Exception as e:
            logger.warning(f"[TASK] Preview optimization failed: {e}")
        _log_t("Optimize preview", t0)                          

        # 17) Списание/освобождение резервов + финализация сессии
        t0 = _t()
        doc.refresh_from_db(fields=["id", "status", "upload_session_id"])  # чтобы видеть финальный статус
        if doc.upload_session_id:
            _settle_and_finish_if_session(doc)
        else:
            # legacy режим без upload_session
            credits_per_doc = Decimal("1.3") if scan_type == "detaliai" else Decimal("1")
            user.credits -= credits_per_doc
            user.save(update_fields=["credits"])
            CreditUsageLog.objects.create(
                user=user,
                scanned_document=doc,
                credits_used=credits_per_doc,
                document_filename=doc.original_filename or '',
            )
        _log_t("Finalize credits/session", t0)

        _log_t("TOTAL", total_start)

    except SoftTimeLimitExceeded as e:
        logger.error(
            "[TASK] Soft time limit exceeded for doc_id=%s (soft=%ss, hard=%ss): %s",
            doc_id,
            getattr(self.request, "soft_time_limit", None),
            getattr(self.request, "time_limit", None),
            e,
        )
        try:
            t0 = _t()
            doc = ScannedDocument.objects.filter(pk=doc_id).first()
            if doc:
                doc.status = 'rejected'
                doc.error_message = "Operacija nutraukta: viršytas užduoties laiko limitas (soft time limit)."
                if not getattr(doc, "preview_url", None):
                    try:
                        doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                    except Exception:
                        pass
                doc.save(update_fields=['status', 'error_message', 'preview_url'])
                _settle_and_finish_if_session(doc)
            _log_t("Save rejected (soft time limit)", t0)
        finally:
            _log_t("TOTAL (soft time limit path)", total_start)
        return

    except Exception as e:
        logger.exception(f"[TASK] Error processing document ID: {doc_id}")
        try:
            t0 = _t()
            doc = ScannedDocument.objects.filter(pk=doc_id).first()
            if doc:
                doc.status = 'rejected'
                doc.error_message = "Dokumento apdorojimo klaida. Bandykite ištrinti ir įkelti pakartotinai"
                doc.save(update_fields=["status", "error_message"])
                _settle_and_finish_if_session(doc)
            _log_t("Save rejected (exception path)", t0)
        finally:
            _log_t("TOTAL (exception path)", total_start)









#FUNKICII dlia exporta cerez API
@shared_task(bind=True, max_retries=0)
def export_to_optimum_task(self, session_id: int, api_key_id: int):
    """
    Экспортирует все документы из ExportSession в Optimum API.
    """
    from docscanner_app.models import ExportSession, ScannedDocument, APIProviderKey
    from docscanner_app.exports.optimum import export_document_to_optimum, save_export_result

    try:
        session = ExportSession.objects.get(pk=session_id)
    except ExportSession.DoesNotExist:
        logger.error("[OPTIMUM_TASK] ExportSession %s not found", session_id)
        return

    session.stage = ExportSession.Stage.PROCESSING
    session.started_at = timezone.now()
    session.save(update_fields=["stage", "started_at"])

    # API ключ из универсальной модели
    try:
        api_key_obj = APIProviderKey.objects.get(pk=api_key_id)
    except APIProviderKey.DoesNotExist:
        logger.error("[OPTIMUM_TASK] session=%s API key %s not found", session_id, api_key_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    creds = api_key_obj.get_credentials()
    key = creds.get("api_key", "")

    if not key:
        logger.error("[OPTIMUM_TASK] session=%s Optimum API key empty", session_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    user = session.user
    if session.invoice_documents.exists():
        documents = list(session.invoice_documents.all().prefetch_related("line_items"))
    else:
        documents = list(session.documents.all())
    session.total_documents = len(documents)
    session.save(update_fields=["total_documents"])

    start_time = time.time()

    success_count = 0
    partial_count = 0
    error_count = 0

    for doc in documents:
        doc_id = doc.pk

        try:
            result = export_document_to_optimum(
                doc=doc,
                key=key,
                customuser=user,
            )

            save_export_result(
                export_result=result,
                user=user,
                session=session,
                program=session.program,
            )

            if result.overall_status == "success":
                success_count += 1
            elif result.overall_status == "partial_success":
                partial_count += 1
            else:
                error_count += 1

            if result.overall_status in ("success", "partial_success"):
                updated = ScannedDocument.objects.filter(pk=doc_id).update(status="exported")
                if not updated:
                    from docscanner_app.models import Invoice
                    Invoice.objects.filter(pk=doc_id).update(exported=True, exported_at=timezone.now())

        except Exception as e:
            logger.exception(
                "[OPTIMUM_TASK] session=%s doc=%s error: %s",
                session_id, doc_id, e,
            )
            error_count += 1

            updated = ScannedDocument.objects.filter(pk=doc_id).update(
                optimum_api_status="error",
                optimum_last_try_date=timezone.now(),
            )
            if not updated:
                from docscanner_app.models import Invoice
                Invoice.objects.filter(pk=doc_id).update(
                    optimum_api_status="error",
                    optimum_last_try_date=timezone.now(),
                )

        session.processed_documents += 1
        session.success_count = success_count
        session.partial_count = partial_count
        session.error_count = error_count
        session.save(update_fields=[
            "processed_documents",
            "success_count",
            "partial_count",
            "error_count",
        ])

    total_time = time.time() - start_time
    session.stage = ExportSession.Stage.DONE
    session.finished_at = timezone.now()
    session.save(update_fields=["stage", "finished_at"])

    logger.info(
        "[OPTIMUM_TASK] session=%s DONE total_docs=%d time=%.1fs "
        "success=%d partial=%d error=%d",
        session_id, len(documents), total_time,
        success_count, partial_count, error_count,
    )


@shared_task(bind=True, max_retries=0)
def export_to_dineta_task(self, session_id: int, api_key_id: int):
    """
    Экспортирует все документы из ExportSession в Dineta API.
    """
    from docscanner_app.models import ExportSession, ScannedDocument, APIProviderKey
    from docscanner_app.exports.dineta import (
        export_document_to_dineta,
        save_dineta_export_result,
        parse_dineta_url,
        build_api_base_url,
        build_auth_header,
        DinetaError,
    )

    try:
        session = ExportSession.objects.get(pk=session_id)
    except ExportSession.DoesNotExist:
        logger.error("[DINETA_TASK] ExportSession %s not found", session_id)
        return

    session.stage = ExportSession.Stage.PROCESSING
    session.started_at = timezone.now()
    session.save(update_fields=["stage", "started_at"])

    # API ключ из универсальной модели
    try:
        api_key_obj = APIProviderKey.objects.get(pk=api_key_id)
    except APIProviderKey.DoesNotExist:
        logger.error("[DINETA_TASK] session=%s API key %s not found", session_id, api_key_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    creds = api_key_obj.get_credentials()
    url = creds.get("url", "")
    username = creds.get("username", "")
    password = creds.get("password", "")

    if not all([url, username, password]):
        logger.error(
            "[DINETA_TASK] session=%s Dineta credentials incomplete (url=%s, user=%s, pass=%s)",
            session_id, bool(url), bool(username), bool(password),
        )
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    server, client = parse_dineta_url(url)
    base_url = build_api_base_url(server, client)
    headers = build_auth_header(username, password)

    user = session.user
    if session.invoice_documents.exists():
        documents = list(session.invoice_documents.all().prefetch_related("line_items"))
    else:
        documents = list(session.documents.all())
    session.total_documents = len(documents)
    session.save(update_fields=["total_documents"])

    start_time = time.time()

    success_count = 0
    partial_count = 0
    error_count = 0
    used_ids: set = set()

    for doc in documents:
        doc_id = doc.pk

        try:
            result = export_document_to_dineta(
                doc=doc,
                base_url=base_url,
                headers=headers,
                customuser=user,
                used_ids=used_ids,
            )

            save_dineta_export_result(
                export_result=result,
                user=user,
                session=session,
                program=session.program,
            )

            if result.overall_status == "success":
                success_count += 1
            elif result.overall_status == "partial_success":
                partial_count += 1
            else:
                error_count += 1

            if result.overall_status in ("success", "partial_success"):
                updated = ScannedDocument.objects.filter(pk=doc_id).update(status="exported")
                if not updated:
                    from docscanner_app.models import Invoice
                    Invoice.objects.filter(pk=doc_id).update(exported=True, exported_at=timezone.now())

        except Exception as e:
            logger.exception(
                "[DINETA_TASK] session=%s doc=%s klaida: %s",
                session_id, doc_id, e,
            )
            error_count += 1

            updated = ScannedDocument.objects.filter(pk=doc_id).update(
                dineta_api_status="error",
                dineta_last_try_date=timezone.now(),
            )
            if not updated:
                from docscanner_app.models import Invoice
                Invoice.objects.filter(pk=doc_id).update(
                    dineta_api_status="error",
                    dineta_last_try_date=timezone.now(),
                )

        session.processed_documents += 1
        session.success_count = success_count
        session.partial_count = partial_count
        session.error_count = error_count
        session.save(update_fields=[
            "processed_documents",
            "success_count",
            "partial_count",
            "error_count",
        ])

    total_time = time.time() - start_time
    session.stage = ExportSession.Stage.DONE
    session.finished_at = timezone.now()
    session.save(update_fields=["stage", "finished_at"])

    logger.info(
        "[DINETA_TASK] session=%s BAIGTA total_docs=%d time=%.1fs "
        "success=%d partial=%d error=%d",
        session_id, len(documents), total_time,
        success_count, partial_count, error_count,
    )


@shared_task(bind=True, max_retries=0)
def export_to_rivile_gama_api_task(self, session_id: int, api_key_id: int, own_company_code: str):
    """
    Экспортирует документы из ExportSession в Rivile GAMA через REST API.
    """
    from docscanner_app.models import ExportSession, ScannedDocument, APIProviderKey
    from docscanner_app.exports.rivile_gama_api import (
        export_documents_to_rivile_api,
        save_export_results,
    )

    try:
        session = ExportSession.objects.get(pk=session_id)
    except ExportSession.DoesNotExist:
        logger.error("[RIVILE_API_TASK] ExportSession %s not found", session_id)
        return

    session.stage = ExportSession.Stage.PROCESSING
    session.started_at = timezone.now()
    session.save(update_fields=["stage", "started_at"])

    # API ключ из универсальной модели
    try:
        api_key_obj = APIProviderKey.objects.get(pk=api_key_id)
    except APIProviderKey.DoesNotExist:
        logger.error("[RIVILE_API_TASK] session=%s API key %s not found", session_id, api_key_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    user = session.user

    if session.invoice_documents.exists():
        documents = list(
            session.invoice_documents.all().prefetch_related("line_items")
        )
    else:
        documents = list(
            session.documents.all().prefetch_related("line_items")
        )
    session.total_documents = len(documents)
    session.save(update_fields=["total_documents"])

    if not documents:
        logger.warning("[RIVILE_API_TASK] session=%s no documents", session_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    start_time = time.time()

    try:
        rivile_session = export_documents_to_rivile_api(
            documents=documents,
            user=user,
            api_key_obj=api_key_obj,
            own_company_code=own_company_code,
        )
    except Exception as e:
        logger.exception("[RIVILE_API_TASK] session=%s export failed: %s", session_id, e)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.error_count = len(documents)
        session.processed_documents = len(documents)
        session.save(update_fields=[
            "stage", "finished_at", "error_count", "processed_documents",
        ])
        return

    try:
        save_export_results(rivile_session, user, api_key_obj, export_session=session)
    except Exception as e:
        logger.exception("[RIVILE_API_TASK] session=%s save_export_results failed: %s", session_id, e)

    success_count = 0
    partial_count = 0
    error_count = 0

    for doc_result in rivile_session.i06_results:
        if doc_result.overall_status == "success":
            success_count += 1
            updated = ScannedDocument.objects.filter(pk=doc_result.doc_id).update(status="exported")
            if not updated:
                from docscanner_app.models import Invoice
                Invoice.objects.filter(pk=doc_result.doc_id).update(exported=True, exported_at=timezone.now())
        elif doc_result.overall_status == "partial_success":
            partial_count += 1
            updated = ScannedDocument.objects.filter(pk=doc_result.doc_id).update(status="exported")
            if not updated:
                from docscanner_app.models import Invoice
                Invoice.objects.filter(pk=doc_result.doc_id).update(exported=True, exported_at=timezone.now())
        else:
            error_count += 1

    # Если обработано меньше документов чем отправлено — остаток = ошибки
    processed_count = success_count + partial_count + error_count
    if processed_count < len(documents):
        error_count += len(documents) - processed_count

    total_time = time.time() - start_time

    session.stage = ExportSession.Stage.DONE
    session.finished_at = timezone.now()
    session.processed_documents = len(rivile_session.i06_results)
    session.success_count = success_count
    session.partial_count = partial_count
    session.error_count = error_count
    session.save(update_fields=[
        "stage", "finished_at", "processed_documents",
        "success_count", "partial_count", "error_count",
    ])

    logger.info(
        "[RIVILE_API_TASK] session=%s DONE total_docs=%d time=%.1fs "
        "requests=%d success=%d partial=%d error=%d infra=%r",
        session_id, len(documents), total_time,
        rivile_session.total_requests,
        success_count, partial_count, error_count,
        rivile_session.infra_error or "",
    )


@shared_task(bind=True, max_retries=0)
def export_to_site_pro_task(self, session_id: int, api_key_id: int, own_company_code: str = None):
    """Экспорт ExportSession в Site.pro (B1) через REST API. Ключ из APIProviderKey."""
    from docscanner_app.models import ExportSession, ScannedDocument, Invoice, APIProviderKey
    from docscanner_app.exports.site_pro_api import (
        export_document_to_site_pro,
        save_site_pro_export_result,
        build_auth_headers,
        SiteProResolver,
    )

    try:
        session = ExportSession.objects.get(pk=session_id)
    except ExportSession.DoesNotExist:
        logger.error("[SITE_PRO_TASK] ExportSession %s not found", session_id)
        return

    session.stage = ExportSession.Stage.PROCESSING
    session.started_at = timezone.now()
    session.save(update_fields=["stage", "started_at"])

    try:
        api_key_obj = APIProviderKey.objects.get(pk=api_key_id)
    except APIProviderKey.DoesNotExist:
        logger.error("[SITE_PRO_TASK] session=%s API key %s not found", session_id, api_key_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    api_key = api_key_obj.get_api_key()
    if not api_key:
        logger.error("[SITE_PRO_TASK] session=%s Site.pro API key empty", session_id)
        session.stage = ExportSession.Stage.DONE
        session.finished_at = timezone.now()
        session.save(update_fields=["stage", "finished_at"])
        return

    user = session.user
    if session.invoice_documents.exists():
        documents = list(session.invoice_documents.all().prefetch_related("line_items"))
    else:
        documents = list(session.documents.all().prefetch_related("line_items"))
    session.total_documents = len(documents)
    session.save(update_fields=["total_documents"])

    start_time = time.time()
    success_count = 0
    partial_count = 0
    error_count = 0

    # ОДИН resolver на весь прогон: кэш справочников + code→id клиентов/товаров (дедуп по пачке)
    resolver = SiteProResolver(build_auth_headers(api_key))

    for doc in documents:
        doc_id = doc.pk
        try:
            result = export_document_to_site_pro(
                doc=doc,
                api_key=api_key,
                user=user,
                own_company_code=own_company_code,
                resolver=resolver,
            )
            save_site_pro_export_result(
                export_result=result,
                user=user,
                session=session,
                program=session.program,
            )

            if result.overall_status == "success":
                success_count += 1
            elif result.overall_status == "partial_success":
                partial_count += 1
            else:
                error_count += 1

            if result.overall_status in ("success", "partial_success"):
                updated = ScannedDocument.objects.filter(pk=doc_id).update(status="exported")
                if not updated:
                    Invoice.objects.filter(pk=doc_id).update(exported=True, exported_at=timezone.now())

        except Exception as e:
            logger.exception("[SITE_PRO_TASK] session=%s doc=%s klaida: %s", session_id, doc_id, e)
            error_count += 1
            updated = ScannedDocument.objects.filter(pk=doc_id).update(
                site_pro_api_status="error", site_pro_last_try_date=timezone.now(),
            )
            if not updated:
                Invoice.objects.filter(pk=doc_id).update(
                    site_pro_api_status="error", site_pro_last_try_date=timezone.now(),
                )

        session.processed_documents += 1
        session.success_count = success_count
        session.partial_count = partial_count
        session.error_count = error_count
        session.save(update_fields=[
            "processed_documents", "success_count", "partial_count", "error_count",
        ])

    total_time = time.time() - start_time
    session.stage = ExportSession.Stage.DONE
    session.finished_at = timezone.now()
    session.save(update_fields=["stage", "finished_at"])

    logger.info(
        "[SITE_PRO_TASK] session=%s DONE total_docs=%d time=%.1fs success=%d partial=%d error=%d",
        session_id, len(documents), total_time, success_count, partial_count, error_count,
    )



#Integracii s Google Drive i DropBox

# ════════════════════════════════════════════════
#  Cloud sync limits
# ════════════════════════════════════════════════

CLOUD_MAX_SINGLE_FILE_BYTES    = 50 * 1024 * 1024      # 50 MB
CLOUD_MAX_FILES_PER_SYNC       = 500
CLOUD_MAX_TOTAL_BYTES_PER_SYNC = 1 * 1024 * 1024 * 1024  # 1 GB
CLOUD_RETRY_DELAY_SECONDS      = 300                      # 5 min

# Поддерживаемые форматы (всё что умеет normalize_any, БЕЗ архивов)
CLOUD_ALLOWED_EXT = {
    ".pdf",
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".tiff", ".tif",
    ".webp", ".bmp", ".heic", ".heif", ".avif", ".gif",
    ".doc", ".docx", ".xls", ".xlsx",
}

CLOUD_ARCHIVE_EXT = {
    ".zip", ".rar", ".7z", ".tar", ".tgz",
    ".tar.gz", ".tar.bz2", ".tar.xz", ".tbz2",
}


def _cloud_ext(name: str) -> str:
    """Расширение файла (с поддержкой .tar.gz и т.п.)."""
    n = (name or "").lower()
    if n.endswith(".tar.gz"):  return ".tar.gz"
    if n.endswith(".tar.bz2"): return ".tar.bz2"
    if n.endswith(".tar.xz"):  return ".tar.xz"
    import os
    return os.path.splitext(n)[1]


def _safe_rename(service, connection, file_id, new_name, logger):
    """Rename с обрезкой до 250 символов."""
    if len(new_name) > 250:
        base, fext = (new_name.rsplit(".", 1) if "." in new_name else (new_name, ""))
        new_name = f"{base[:250 - len(fext) - 1]}.{fext}" if fext else base[:250]
    try:
        service.rename_file(connection, file_id, new_name)
    except Exception as e:
        logger.warning("Rename failed for %s: %s", file_id, e)


@shared_task(bind=True, max_retries=3, default_retry_delay=60,
             soft_time_limit=900, time_limit=960)
def sync_cloud_folder(self, cloud_folder_id, event_type="webhook"):
    from .models import CloudClientFolder, MobileInboxDocument
    from .cloud_services import get_cloud_service

    try:
        folder = CloudClientFolder.objects.select_related(
            "connection", "connection__user", "cloud_client"
        ).get(id=cloud_folder_id, is_active=True)
    except CloudClientFolder.DoesNotExist:
        logger.warning("CloudClientFolder %s not found", cloud_folder_id)
        return

    connection = folder.connection
    if not connection.is_active:
        return

    user = connection.user
    service = get_cloud_service(connection.provider)

    has_remaining = False  # True если остались файлы (лимиты/время)

    try:
        service.refresh_token_if_needed(connection)
        new_files = service.list_new_files(connection, folder.remote_folder_id)

        logger.info(
            "Folder %s (%s): %d new files",
            folder.cloud_client.name, connection.provider, len(new_files),
        )

        downloaded_count = 0
        total_downloaded_bytes = 0
        date_str = timezone.now().strftime("%Y%m%d")

        for cloud_file in new_files:
            try:
                # ── Лимит количества файлов ──
                if downloaded_count >= CLOUD_MAX_FILES_PER_SYNC:
                    logger.info(
                        "Sync file limit reached (%d). Remaining files will be picked up next sync.",
                        CLOUD_MAX_FILES_PER_SYNC,
                    )
                    has_remaining = True
                    break

                # ── Дедупликация ──
                if MobileInboxDocument.objects.filter(
                    user=user, remote_file_id=cloud_file.file_id,
                ).exists():
                    continue

                # ── Проверка расширения ──
                ext = _cloud_ext(cloud_file.name)

                if ext in CLOUD_ARCHIVE_EXT:
                    # Архив → не поддерживается в sync
                    logger.info("Skipping archive: %s", cloud_file.name)
                    _safe_rename(
                        service, connection, cloud_file.file_id,
                        f"KLAIDA_BLOGAS_FORMATAS_{date_str}_{cloud_file.name}",
                        logger,
                    )
                    continue

                if ext not in CLOUD_ALLOWED_EXT:
                    # Неподдерживаемый формат
                    logger.info("Skipping unsupported format: %s", cloud_file.name)
                    _safe_rename(
                        service, connection, cloud_file.file_id,
                        f"KLAIDA_BLOGAS_FORMATAS_{date_str}_{cloud_file.name}",
                        logger,
                    )
                    continue

                # ── Проверка размера до скачивания ──
                file_size = cloud_file.size or 0

                if file_size > CLOUD_MAX_SINGLE_FILE_BYTES:
                    logger.warning(
                        "File too large: %s (%d bytes, limit %d)",
                        cloud_file.name, file_size, CLOUD_MAX_SINGLE_FILE_BYTES,
                    )
                    _safe_rename(
                        service, connection, cloud_file.file_id,
                        f"KLAIDA_PER_DIDELIS_{date_str}_{cloud_file.name}",
                        logger,
                    )
                    continue

                # ── Лимит суммарного объёма (проверка до скачивания) ──
                if file_size > 0 and (total_downloaded_bytes + file_size) > CLOUD_MAX_TOTAL_BYTES_PER_SYNC:
                    logger.info(
                        "Sync bytes limit would be exceeded (%d + %d > %d). Stopping.",
                        total_downloaded_bytes, file_size, CLOUD_MAX_TOTAL_BYTES_PER_SYNC,
                    )
                    has_remaining = True
                    break

                # ── Скачиваем ──
                content_bytes, filename = service.download_file(
                    connection, cloud_file.file_id
                )
                actual_size = len(content_bytes)

                # Перепроверка размера после скачивания (на случай если size был 0 в метаданных)
                if actual_size > CLOUD_MAX_SINGLE_FILE_BYTES:
                    logger.warning(
                        "Downloaded file too large: %s (%d bytes). Discarding.",
                        cloud_file.name, actual_size,
                    )
                    _safe_rename(
                        service, connection, cloud_file.file_id,
                        f"KLAIDA_PER_DIDELIS_{date_str}_{cloud_file.name}",
                        logger,
                    )
                    continue

                # Перепроверка суммарного объёма после скачивания
                if (total_downloaded_bytes + actual_size) > CLOUD_MAX_TOTAL_BYTES_PER_SYNC:
                    logger.info(
                        "Sync bytes limit exceeded after download (%d + %d > %d). Stopping.",
                        total_downloaded_bytes, actual_size, CLOUD_MAX_TOTAL_BYTES_PER_SYNC,
                    )
                    # Файл уже скачан но не сохраним — переименуем обратно? Нет.
                    # Лучше сохраним, раз уже скачали. Но пометим has_remaining.
                    # (не break'аем — сохраняем этот файл, потом break)

                # ── Сохраняем в MobileInboxDocument ──
                doc = MobileInboxDocument(
                    user=user,
                    original_filename=filename,
                    size_bytes=actual_size,
                    source=connection.provider,
                    cloud_client=folder.cloud_client,
                    remote_file_id=cloud_file.file_id,
                    rename_status="pending",
                )
                doc.uploaded_file.save(filename, ContentFile(content_bytes), save=False)
                doc.save()

                downloaded_count += 1
                total_downloaded_bytes += actual_size

                # ── Rename в облаке → ISSIUSTA_ ──
                new_name = f"ISSIUSTA_{date_str}_{filename}"
                try:
                    ok = service.rename_file(connection, cloud_file.file_id, new_name)
                    doc.rename_status = "done" if ok else "failed"
                    doc.save(update_fields=["rename_status"])
                except Exception as rename_err:
                    logger.warning("Rename failed for %s: %s", filename, rename_err)
                    doc.rename_status = "failed"
                    doc.save(update_fields=["rename_status"])

                logger.info(
                    "Downloaded + renamed: %s -> doc %d (%d/%d, %d bytes total)",
                    filename, doc.id, downloaded_count, CLOUD_MAX_FILES_PER_SYNC,
                    total_downloaded_bytes,
                )

                # Проверяем суммарный лимит после сохранения
                if total_downloaded_bytes >= CLOUD_MAX_TOTAL_BYTES_PER_SYNC:
                    logger.info("Sync bytes limit reached after save. Stopping.")
                    has_remaining = True
                    break

            except Exception as e:
                # Скачивание не удалось → KLAIDA_ в облаке
                try:
                    _safe_rename(
                        service, connection, cloud_file.file_id,
                        f"KLAIDA_{date_str}_{cloud_file.name}",
                        logger,
                    )
                except Exception:
                    pass
                logger.error("Error downloading %s: %s", cloud_file.name, e, exc_info=True)

        # ── Обновляем timestamps ──
        folder.last_polled_at = timezone.now()
        folder.save(update_fields=["last_polled_at"])
        connection.last_synced_at = timezone.now()
        connection.save(update_fields=["last_synced_at"])

        logger.info(
            "Sync complete: folder=%s, downloaded=%d, bytes=%d, has_remaining=%s",
            folder.cloud_client.name, downloaded_count, total_downloaded_bytes, has_remaining,
        )

    except SoftTimeLimitExceeded:
        logger.warning(
            "Sync soft time limit (15min) for folder %s. "
            "Already downloaded files are saved. Scheduling retry in %ds.",
            cloud_folder_id, CLOUD_RETRY_DELAY_SECONDS,
        )
        has_remaining = True

    except Exception as e:
        logger.error("Sync failed for folder %s: %s", cloud_folder_id, e, exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return

    # ── Если остались файлы — повторный sync через 5 минут ──
    if has_remaining:
        logger.info(
            "Scheduling follow-up sync for folder %s in %ds",
            cloud_folder_id, CLOUD_RETRY_DELAY_SECONDS,
        )
        sync_cloud_folder.apply_async(
            args=[cloud_folder_id, "follow_up"],
            countdown=CLOUD_RETRY_DELAY_SECONDS,
        )



"""
Cloud Sync Tasks (Celery)
Файлы сохраняются в MobileInboxDocument с source="google_drive"/"dropbox".

CELERY_BEAT_SCHEDULE:
    "cloud-fallback-poll": {
        "task": "docscanner_app.tasks.fallback_poll_all",
        "schedule": crontab(minute=0, hour="*/2"),
    },
    "cloud-renew-gdrive-watches": {
        "task": "docscanner_app.tasks.renew_gdrive_watches",
        "schedule": crontab(minute=0, hour="*/12"),
    },
"""


WEBHOOK_DEBOUNCE_SECONDS = 5 * 60


# ════════════════════════════════════════════════
#  Webhook debounce — 5 мин после последнего webhook
# ════════════════════════════════════════════════

@shared_task
def schedule_sync_after_webhook(connection_id):
    from django.core.cache import cache
    from .models import CloudClientFolder

    folders = CloudClientFolder.objects.filter(
        connection_id=connection_id, is_active=True,
    ).values_list("id", flat=True)

    for folder_id in folders:
        debounce_key = f"cloud_sync:{connection_id}:{folder_id}"

        prev_task_id = cache.get(debounce_key)
        if prev_task_id:
            try:
                from celery.result import AsyncResult
                AsyncResult(prev_task_id).revoke()
            except Exception:
                pass

        task = sync_cloud_folder.apply_async(
            args=[folder_id, "webhook"],
            countdown=WEBHOOK_DEBOUNCE_SECONDS,
        )
        cache.set(debounce_key, task.id, timeout=WEBHOOK_DEBOUNCE_SECONDS + 60)

    logger.info(
        "Webhook debounce: %d folders, connection %s, sync in %ds",
        len(folders), connection_id, WEBHOOK_DEBOUNCE_SECONDS,
    )


# ════════════════════════════════════════════════
#  Fallback polling — каждые 2 часа
# ════════════════════════════════════════════════

@shared_task
def fallback_poll_all():
    from .models import CloudClientFolder

    folders = CloudClientFolder.objects.filter(
        is_active=True, connection__is_active=True,
    )
    count = 0
    for folder in folders:
        if folder.last_polled_at and (timezone.now() - folder.last_polled_at) < timedelta(hours=1):
            continue
        sync_cloud_folder.delay(folder.id, event_type="poll")
        count += 1

    logger.info("Fallback poll: %d folders", count)


# ════════════════════════════════════════════════
#  Google Drive watch renewal — каждые 12 часов
# ════════════════════════════════════════════════

@shared_task
def renew_gdrive_watches():
    from .models import CloudConnection, CloudClientFolder
    from .cloud_services import GoogleDriveService

    service = GoogleDriveService()
    connections = CloudConnection.objects.filter(provider="google_drive", is_active=True)

    for conn in connections:
        if (conn.gdrive_channel_expiration and
                conn.gdrive_channel_expiration > timezone.now() + timedelta(hours=6)):
            continue

        folders = CloudClientFolder.objects.filter(connection=conn, is_active=True)
        for folder in folders:
            try:
                webhook_url = f"{settings.CLOUD_WEBHOOK_BASE_URL}/api/cloud/webhook/google/"
                service.setup_push_notifications(conn, folder.remote_folder_id, webhook_url)
            except Exception as e:
                logger.error("Failed to renew watch folder %s: %s", folder.id, e)


# # ════════════════════════════════════════════════
# #  Recurring invoices
# # ════════════════════════════════════════════════


@shared_task(name="process_recurring_invoices")
def process_recurring_invoices():
    """
    Запускается каждый день в 8:55.
    Находит все active recurring где next_run_at <= сегодня 23:59
    и генерирует из них инвойсы.
    """
    from .models import RecurringInvoice, InvSubscription
    from .services.recurring_generator import generate_invoice_from_recurring
    from django.db import transaction

    today_end = timezone.now().replace(hour=23, minute=59, second=59)

    count = 0
    errors = 0
    paused = 0

    with transaction.atomic():
        recurring_qs = RecurringInvoice.objects.filter(
            status="active",
            next_run_at__isnull=False,
            next_run_at__lte=today_end,
        ).select_for_update(skip_locked=True)

        for recurring in recurring_qs:
            # --- Inv subscription: check if recurring is allowed ---
            try:
                from .inv_plan import inv_sub
                sub = inv_sub(recurring.user, recurring.company_profile_id)
                if sub:
                    sub.check_and_expire()
                    if sub.status == "free":
                        recurring.status = "paused"
                        recurring.save(update_fields=["status"])
                        paused += 1
                        logger.info(
                            "[Recurring] Paused recurring %d for user %s (free plan)",
                            recurring.id, recurring.user.email,
                        )
                        continue
            except Exception as e:
                logger.warning("[Recurring] Subscription check failed for %d: %s", recurring.id, e)

            try:
                generate_invoice_from_recurring(recurring)
                count += 1
                logger.info(f"Generated invoice for recurring {recurring.id}")
            except Exception as e:
                errors += 1
                logger.error(f"Failed recurring {recurring.id}: {e}")

    logger.info(
        "Recurring invoices: %d generated, %d paused (free), %d failed",
        count, paused, errors,
    )
    return {"generated": count, "paused": paused, "errors": errors}


# ════════════════════════════════════════════════════════════
#  Invoice email tasks
# ════════════════════════════════════════════════════════════

@shared_task(name="send_invoice_email_task", bind=True, max_retries=3)
def send_invoice_email_task(self, invoice_id, email_type, recipient_email=None, reminder_day=None, days_context=None):
    """Универсальная задача отправки email для счёта."""
    try:
        from .services.invoice_email_service import send_invoice_email
        from .models import Invoice

        # --- Inv subscription: email limit check for free users ---
        try:
            inv = Invoice.objects.select_related("user").get(id=invoice_id)
            from .views import check_inv_email_limit, record_inv_email
            allowed, err = check_inv_email_limit(inv.user, invoice_id)
            if not allowed:
                logger.warning(
                    "[EmailTask] Blocked by inv limit: invoice=%s, %s",
                    invoice_id, err.get("message", ""),
                )
                return {"invoice_id": invoice_id, "status": "limit_reached"}
        except Exception as e:
            logger.warning("[EmailTask] Subscription check failed: %s", e)

        result = send_invoice_email(
            invoice_id=invoice_id,
            email_type=email_type,
            recipient_email=recipient_email,
            reminder_day=reminder_day,
            days_context=days_context,
        )

        if result and result.status == "failed":
            raise self.retry(countdown=300)

        # --- Record inv email usage ---
        if result and result.status == "sent":
            try:
                record_inv_email(inv.user, invoice_id)
            except Exception as e:
                logger.warning("[EmailTask] Failed to record usage: %s", e)

        return {
            "invoice_id": invoice_id,
            "email_type": email_type,
            "status": result.status if result else "skipped",
        }
    except self.MaxRetriesExceededError:
        logger.error(f"Max retries for invoice {invoice_id} email_type={email_type}")

        from .celery_signals import _send_telegram
        _send_telegram(
            f"📧 <b>Email max retries exceeded</b>\n"
            f"Invoice: {invoice_id}\n"
            f"Type: {email_type}"
        )

        return {"invoice_id": invoice_id, "status": "max_retries_exceeded"}
    except Exception as e:
        logger.error(f"send_invoice_email_task error: {e}")
        raise self.retry(countdown=300, exc=e)
    



@shared_task(name="send_payment_reminders")
def send_payment_reminders():
    """Ежедневная проверка — автоматические напоминания по invoice_reminder_days."""
    from .models import Invoice, InvoiceSettings, InvSubscription, InvoiceEmail

    today = timezone.localdate()
    count = 0
    errors = 0
    skipped_free = 0

    invoices = Invoice.objects.filter(
        send_payment_reminders=True,
        status__in=["issued", "sent", "partially_paid"],
        due_date__isnull=False,
        buyer_email__gt="",
    ).select_related("user")

    user_settings_cache = {}
    user_sub_cache = {}

    for inv in invoices:
        try:
            user_id = inv.company_profile_id or f"u{inv.user_id}"

            # --- Inv subscription check (cached per user) ---
            if user_id not in user_sub_cache:
                from .inv_plan import inv_sub_for_invoice
                sub = inv_sub_for_invoice(inv)
                if sub:
                    sub.check_and_expire()
                    user_sub_cache[user_id] = sub.status
                else:
                    user_sub_cache[user_id] = None

            if user_sub_cache[user_id] == "free":
                Invoice.objects.filter(id=inv.id).update(send_payment_reminders=False)
                skipped_free += 1
                continue

            reminder_days = [-7, -1, 3]
            diff = (inv.due_date - today).days

            for rd in reminder_days:
                if diff != -rd:
                    continue

                if rd < 0:
                    email_type = "reminder_before"
                    days_context = abs(rd)
                else:
                    email_type = "reminder_overdue"
                    days_context = rd

                send_invoice_email_task.delay(
                    invoice_id=inv.id,
                    email_type=email_type,
                    reminder_day=rd,
                    days_context=days_context,
                )
                count += 1

        except Exception as e:
            errors += 1
            logger.error(f"Reminder check error for invoice {inv.id}: {e}")

    sent_today = InvoiceEmail.objects.filter(
        email_type__in=["reminder_before", "reminder_overdue"],
        status="sent",
        sent_at__date=today,
    ).count()

    logger.info(
        "Payment reminders: %d queued, %d skipped (free), %d errors, %d sent today",
        count, skipped_free, errors, sent_today,
    )
    return {"queued": count, "skipped_free": skipped_free, "errors": errors, "sent_today": sent_today}


# ════════════════════════════════════════════════════════════
#  Get daily currency rates
# ════════════════════════════════════════════════════════════

@shared_task(name="docscanner_app.tasks.fetch_daily_currency_rates")
def fetch_daily_currency_rates():
    """Ежедневное обновление курсов валют с Lietuvos Bankas."""
    from .utils.update_currency_rates import update_currency_rates
    result = update_currency_rates()
    logger.info("Currency rates: %s", result)
    return result







# ════════════════════════════════════════════════════════════
#  HEALTH MONITORING
# ════════════════════════════════════════════════════════════

@shared_task
def monitor_stuck_sessions():
    """
    Мониторинг + авто-починка зависших сессий и документов.
    Запускается каждые 10 минут через Celery Beat.
    """
    now = timezone.now()
    alerts = []
    fixes = []

    # ─── 0. Проверка: система вообще обрабатывает? ───
    recent_activity = UploadSession.objects.filter(
        stage__in=["processing", "done"],
        updated_at__gte=now - timedelta(minutes=30),
    ).exists()

    # ─── 1. uploading > 1 часа — авто-фейл ───
    stuck_uploading = UploadSession.objects.filter(
        stage="uploading",
        updated_at__lt=now - timedelta(hours=1),
    )
    for s in stuck_uploading:
        try:
            with transaction.atomic():
                ss = UploadSession.objects.select_for_update().get(id=s.id)
                if ss.stage != "uploading":
                    continue
                ss.stage = "failed"
                ss.error_message = "Automatiškai atšaukta (neužbaigtas įkėlimas)"
                ss.save(update_fields=["stage", "error_message", "updated_at"])

                failed_count = ScannedDocument.objects.filter(
                    upload_session=ss,
                    status__in=["pending", "processing"],
                ).update(status="rejected", error_message="Neužbaigtas įkėlimas")

            fixes.append(
                f"🗑 Session <code>{str(s.id)[:8]}</code> → failed\n"
                f"   uploading >2h, {failed_count} docs rejected, user_id={s.user_id}"
            )
        except Exception as e:
            alerts.append(
                f"📤 Session <code>{str(s.id)[:8]}</code> stuck uploading >1h\n"
                f"   fix failed: {str(e)[:200]}"
            )

    # ─── 1b. ПРИЗРАЧНЫЕ сессии: processing/queued > 20 мин, но 0 документов ───
    # Файл не загрузился до конца → ScannedDocument не создался → сессия висит вечно
    # и блокирует очередь юзера (секция 5 видит has_active=True).
    ghost_sessions = (
        UploadSession.objects
        .filter(
            stage__in=["processing", "queued"],
            updated_at__lt=now - timedelta(minutes=20),
        )
        .annotate(doc_count=Count("documents"))
        .filter(doc_count=0)
    )
    ghost_user_ids = set()
    for s in ghost_sessions:
        try:
            with transaction.atomic():
                ss = UploadSession.objects.select_for_update().get(id=s.id)
                if ss.stage not in ("processing", "queued"):
                    continue

                if ss.reserved_credits > 0:
                    u = CustomUser.objects.select_for_update().get(id=ss.user_id)
                    u.credits_reserved = max(
                        (u.credits_reserved or Decimal("0")) - ss.reserved_credits,
                        Decimal("0"),
                    )
                    u.save(update_fields=["credits_reserved"])
                    ss.reserved_credits = Decimal("0")

                ss.stage = "failed"
                ss.finished_at = now
                ss.error_message = (
                    "Automatiškai atšaukta: failas nepasiekė serverio "
                    "(įkėlimas nutrūko)"
                )
                ss.save(update_fields=[
                    "stage", "finished_at", "error_message",
                    "reserved_credits", "updated_at",
                ])
                ghost_user_ids.add(ss.user_id)

            fixes.append(
                f"👻 Ghost session <code>{str(s.id)[:8]}</code> → failed\n"
                f"   {s.stage} >20min with 0 docs, user_id={s.user_id}"
            )
        except Exception as e:
            alerts.append(
                f"👻 Ghost session <code>{str(s.id)[:8]}</code> fix failed: "
                f"{str(e)[:200]}"
            )

    # Сразу пинаем queued сессии юзеров, чьи призраки закрыли
    for uid in ghost_user_ids:
        try:
            kick_next_session_task.delay(uid)
            fixes.append(f"🚀 Kicked user {uid} after ghost cleanup")
        except Exception as e:
            logger.error("[WATCHDOG] Kick after ghost cleanup user %s: %s", uid, e)

    # ─── 2. processing > 30 мин — WATCHDOG ───
    stuck_processing = UploadSession.objects.filter(
        stage="processing",
        updated_at__lt=now - timedelta(minutes=30),
    )
    for s in stuck_processing:
        pending_docs = ScannedDocument.objects.filter(
            upload_session=s,
            status__in=["processing", "pending"],
        )
        pending_count = pending_docs.count()

        if pending_count == 0:
            # Все доки обработаны — закрываем сессию
            try:
                with transaction.atomic():
                    ss = UploadSession.objects.select_for_update().get(id=s.id)
                    if ss.stage != "processing":
                        continue

                    released = Decimal("0")
                    if ss.reserved_credits > 0:
                        released = ss.reserved_credits
                        u = CustomUser.objects.select_for_update().get(id=ss.user_id)
                        u.credits_reserved = max(
                            (u.credits_reserved or Decimal("0")) - ss.reserved_credits,
                            Decimal("0"),
                        )
                        u.save(update_fields=["credits_reserved"])
                        ss.reserved_credits = Decimal("0")

                    ss.stage = "done"
                    ss.finished_at = now
                    ss.save(update_fields=[
                        "stage", "finished_at", "reserved_credits", "updated_at",
                    ])

                kick_next_session_task.delay(s.user_id)
                fixes.append(
                    f"✅ Session <code>{str(s.id)[:8]}</code> → done\n"
                    f"   done={s.done_items}/{s.actual_items}"
                    + (f", released {released} credits" if released > 0 else "")
                )
            except Exception as e:
                alerts.append(
                    f"⚙️ Session <code>{str(s.id)[:8]}</code> stuck, 0 pending\n"
                    f"   fix failed: {str(e)[:200]}"
                )
        else:
            if recent_activity:
                # Воркеры живы, просто очередь длинная — не трогаем
                wait_min = int((now - s.updated_at).total_seconds() // 60)
                if wait_min > 60:
                    alerts.append(
                        f"⏳ Session <code>{str(s.id)[:8]}</code> waiting {wait_min}m\n"
                        f"   {pending_count} pending, workers busy with other sessions"
                    )
            else:
                # Воркеры мертвы 30+ мин — reject зависшие доки
                stale_docs = pending_docs.filter(
                    counted_in_session=False,
                )
                rejected = 0
                for d in stale_docs:
                    try:
                        d.status = "rejected"
                        d.error_message = "Automatiškai atšaukta: dokumentas užstrigo apdorojimo eilėje"
                        d.save(update_fields=["status", "error_message"])
                        _settle_and_finish_if_session(d)
                        rejected += 1
                    except Exception as e:
                        logger.error("[WATCHDOG] Reject stuck doc %s: %s", d.id, e)

                if rejected:
                    fixes.append(
                        f"🧟 Session <code>{str(s.id)[:8]}</code>: "
                        f"rejected {rejected}/{pending_count} stuck docs (no worker activity)"
                    )

    # ─── 2b. Документы completed/exported но не settled ───
    unsettled_docs = ScannedDocument.objects.filter(
        status__in=["completed", "exported"],
        counted_in_session=False,
        upload_session__isnull=False,
        uploaded_at__lt=now - timedelta(minutes=15),
    )
    for d in unsettled_docs:
        try:
            _settle_and_finish_if_session(d)
            fixes.append(f"🔗 Doc {d.id} settled (completed but unsettled)")
        except Exception as e:
            logger.error("[WATCHDOG] Settle unsettled doc %s: %s", d.id, e)

    # ─── 3. Сиротские доки (processing > 20 мин, сессия не active) ───
    orphan_docs = ScannedDocument.objects.filter(
        status="processing",
        uploaded_at__lt=now - timedelta(minutes=20),
    ).exclude(
        upload_session__stage="processing",
    )
    orphan_fixed = 0
    for d in orphan_docs[:50]:
        try:
            d.status = "rejected"
            d.error_message = "Automatiškai atšaukta: dokumentas liko be aktyvios sesijos"
            d.save(update_fields=["status", "error_message"])
            _settle_and_finish_if_session(d)
            orphan_fixed += 1
        except Exception as e:
            logger.error("[WATCHDOG] Fix orphan doc %s: %s", d.id, e)
    if orphan_fixed:
        fixes.append(f"📄 Fixed {orphan_fixed} orphan docs → rejected")

    # ─── 4. Утечка credits_reserved ───
    leaked = CustomUser.objects.filter(
        credits_reserved__gt=0,
    ).exclude(
        upload_sessions__stage__in=[
            "processing", "queued", "blocked",
            "credit_check", "uploading",
        ],
    ).distinct()
    if leaked.exists():
        for u in leaked[:5]:
            alerts.append(
                f"💰 Leaked credits: {u.email}\n"
                f"   reserved={u.credits_reserved}"
            )

    # ─── 5. queued > 10 мин без processing у юзера ───
    stuck_queued = UploadSession.objects.filter(
        stage="queued",
        updated_at__lt=now - timedelta(minutes=10),
    )
    for sq in stuck_queued:
        # Уже пнули после очистки призрака — пропускаем
        if sq.user_id in ghost_user_ids:
            continue
        has_active = UploadSession.objects.filter(
            user_id=sq.user_id,
            stage="processing",
        ).exists()
        if not has_active:
            try:
                kick_next_session_task.delay(sq.user_id)
                wait_min = (now - sq.updated_at).seconds // 60
                fixes.append(
                    f"🚀 Kicked queued session <code>{str(sq.id)[:8]}</code>\n"
                    f"   waiting {wait_min}m, user_id={sq.user_id}"
                )
            except Exception as e:
                alerts.append(
                    f"📋 Queued session <code>{str(sq.id)[:8]}</code> stuck\n"
                    f"   kick failed: {str(e)[:200]}"
                )

    # ─── 6. ExportSession stuck processing > 30 мин ───
    stuck_exports = ExportSession.objects.filter(
        stage__in=["processing", "queued"],
        created_at__lt=now - timedelta(minutes=30),
    )
    for se in stuck_exports:
        try:
            se.stage = ExportSession.Stage.DONE
            se.finished_at = now
            se.save(update_fields=["stage", "finished_at"])
            fixes.append(
                f"📦 ExportSession #{se.pk} ({se.program}) → done\n"
                f"   stuck >30min, user_id={se.user_id}"
            )
        except Exception as e:
            alerts.append(
                f"📦 ExportSession #{se.pk} stuck\n"
                f"   fix failed: {str(e)[:200]}"
            )

    # ─── 7. blocked > 2 часа → failed ───
    stuck_blocked = UploadSession.objects.filter(
        stage="blocked",
        updated_at__lt=now - timedelta(hours=2),
    )
    for s in stuck_blocked:
        try:
            with transaction.atomic():
                ss = UploadSession.objects.select_for_update().get(id=s.id)
                if ss.stage != "blocked":
                    continue

                if ss.reserved_credits > 0:
                    u = CustomUser.objects.select_for_update().get(id=ss.user_id)
                    u.credits_reserved = max(
                        (u.credits_reserved or Decimal("0")) - ss.reserved_credits,
                        Decimal("0"),
                    )
                    u.save(update_fields=["credits_reserved"])
                    ss.reserved_credits = Decimal("0")

                ss.stage = "failed"
                ss.finished_at = now
                ss.error_message = "Automatiškai atšaukta: nepapildyti kreditai per 2 val."
                ss.save(update_fields=[
                    "stage", "finished_at", "error_message",
                    "reserved_credits", "updated_at",
                ])

            fixes.append(
                f"🚫 Blocked session <code>{str(s.id)[:8]}</code> → failed (>2h)"
            )
        except Exception as e:
            alerts.append(
                f"🚫 Blocked session <code>{str(s.id)[:8]}</code> fix failed: {str(e)[:200]}"
            )

    # ─── Telegram ───
    from .celery_signals import _send_telegram

    if fixes and not alerts:
        msg = (
            f"🔧 <b>Watchdog auto-fix</b>\n\n"
            + "\n\n".join(fixes)
            + "\n\n✅ <i>Action not needed — all issues resolved automatically</i>"
        )
        _send_telegram(msg)
        logger.info("[WATCHDOG] %d fixes applied, 0 alerts", len(fixes))

    elif fixes and alerts:
        msg = (
            f"🔧 <b>Watchdog auto-fix</b>\n\n"
            + "\n\n".join(fixes)
            + "\n\n✅ <i>Action not needed — resolved automatically</i>"
        )
        _send_telegram(msg)

        msg = (
            f"⚠️ <b>System health alert</b>\n\n"
            + "\n\n".join(alerts)
            + "\n\n🚨 <i>Manual action needed — check pgAdmin / shell</i>"
        )
        _send_telegram(msg)
        logger.warning("[MONITOR] %d fixes, %d alerts", len(fixes), len(alerts))

    elif alerts:
        msg = (
            f"⚠️ <b>System health alert</b>\n\n"
            + "\n\n".join(alerts)
            + "\n\n🚨 <i>Manual action needed — check pgAdmin / shell</i>"
        )
        _send_telegram(msg)
        logger.warning("[MONITOR] %d alerts", len(alerts))

    return {"alerts": len(alerts), "fixes": len(fixes)}



# ══════════════════════════════════════════════════════════
#  Fetch LT companies + addresses -> import to Company model
# ══════════════════════════════════════════════════════════

@shared_task
def sync_lt_companies_weekly():
    """Weekly sync: companies (incremental) + addresses."""
    logger.info("sync_lt_companies_weekly: start")
    results = []
    errors = []

    try:
        result1 = sync_companies_from_vmi(full=False)
        results.append(result1)
    except Exception as e:
        logger.error(f"sync_lt_companies_weekly: companies error: {e}")
        errors.append(f"Companies: {e}")

    try:
        result2 = sync_addresses_from_jar()
        results.append(result2)
    except Exception as e:
        logger.error(f"sync_lt_companies_weekly: addresses error: {e}")
        errors.append(f"Addresses: {e}")

    # Telegram notification
    if errors:
        msg = (
            "<b>LT Companies Sync FAILED</b>\n\n"
            + "\n".join(f"✅ {r}" for r in results)
            + ("\n" if results else "")
            + "\n".join(f"❌ {e}" for e in errors)
        )
    else:
        msg = (
            "<b>LT Companies Sync OK</b>\n\n"
            + "\n".join(f"✅ {r}" for r in results)
        )

    _send_telegram(msg)
    logger.info("sync_lt_companies_weekly: done")





@shared_task(name="docscanner_app.tasks.send_onboarding_emails")
def send_onboarding_emails():
    from .emails import send_onboarding_emails as _send
    return _send()


@shared_task(name="docscanner_app.tasks.send_trial_expired_emails")
def send_trial_expired_emails():
    from .emails import send_trial_expired_emails as _send
    return _send()




# # ════════════════════════════════════════════════
# #  Синхронизация одной папки
# # ════════════════════════════════════════════════

# @shared_task(bind=True, max_retries=3, default_retry_delay=60)
# def sync_cloud_folder(self, cloud_folder_id, event_type="webhook"):
#     from .models import CloudClientFolder, MobileInboxDocument
#     from .cloud_services import get_cloud_service

#     try:
#         folder = CloudClientFolder.objects.select_related(
#             "connection", "connection__user", "cloud_client"
#         ).get(id=cloud_folder_id, is_active=True)
#     except CloudClientFolder.DoesNotExist:
#         logger.warning("CloudClientFolder %s not found", cloud_folder_id)
#         return

#     connection = folder.connection
#     if not connection.is_active:
#         return

#     user = connection.user
#     service = get_cloud_service(connection.provider)

#     ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".tiff", ".tif"}

#     try:
#         service.refresh_token_if_needed(connection)
#         new_files = service.list_new_files(connection, folder.remote_folder_id)

#         logger.info(
#             "Folder %s (%s): %d new files",
#             folder.cloud_client.name, connection.provider, len(new_files),
#         )

#         for cloud_file in new_files:
#             try:
#                 # Дедупликация
#                 if MobileInboxDocument.objects.filter(
#                     user=user, remote_file_id=cloud_file.file_id,
#                 ).exists():
#                     continue

#                 # Проверка расширения
#                 ext = ""
#                 if "." in cloud_file.name:
#                     ext = "." + cloud_file.name.rsplit(".", 1)[-1].lower()
#                 if ext not in ALLOWED_EXT:
#                     continue

#                 # Скачиваем
#                 content_bytes, filename = service.download_file(
#                     connection, cloud_file.file_id
#                 )

#                 # Сохраняем в MobileInboxDocument
#                 doc = MobileInboxDocument(
#                     user=user,
#                     original_filename=filename,
#                     size_bytes=len(content_bytes),
#                     source=connection.provider,
#                     cloud_client=folder.cloud_client,
#                     remote_file_id=cloud_file.file_id,
#                     rename_status="pending",
#                 )
#                 doc.uploaded_file.save(filename, ContentFile(content_bytes), save=False)
#                 doc.save()

#                 # Сразу ренеймим в облаке → ISSIUSTA_ = файл доставлен в DokSkenas
#                 date_str = timezone.now().strftime("%Y%m%d")
#                 new_name = f"ISSIUSTA_{date_str}_{filename}"
#                 if len(new_name) > 250:
#                     base, fext = (new_name.rsplit(".", 1) if "." in new_name else (new_name, ""))
#                     new_name = f"{base[:250 - len(fext) - 1]}.{fext}" if fext else base[:250]

#                 try:
#                     ok = service.rename_file(connection, cloud_file.file_id, new_name)
#                     doc.rename_status = "done" if ok else "failed"
#                     doc.save(update_fields=["rename_status"])
#                 except Exception as rename_err:
#                     logger.warning("Rename failed for %s: %s", filename, rename_err)
#                     doc.rename_status = "failed"
#                     doc.save(update_fields=["rename_status"])

#                 logger.info("Downloaded + renamed: %s -> doc %d", filename, doc.id)

#             except Exception as e:
#                 # Скачивание не удалось → помечаем файл как KLAIDA_ в облаке
#                 try:
#                     date_str = timezone.now().strftime("%Y%m%d")
#                     err_name = f"KLAIDA_{date_str}_{cloud_file.name}"
#                     if len(err_name) > 250:
#                         base, fext = (err_name.rsplit(".", 1) if "." in err_name else (err_name, ""))
#                         err_name = f"{base[:250 - len(fext) - 1]}.{fext}" if fext else base[:250]
#                     service.rename_file(connection, cloud_file.file_id, err_name)
#                 except Exception:
#                     pass
#                 logger.error("Error downloading %s: %s", cloud_file.name, e, exc_info=True)

#         folder.last_polled_at = timezone.now()
#         folder.save(update_fields=["last_polled_at"])
#         connection.last_synced_at = timezone.now()
#         connection.save(update_fields=["last_synced_at"])

#     except Exception as e:
#         logger.error("Sync failed for folder %s: %s", cloud_folder_id, e, exc_info=True)
#         if self.request.retries < self.max_retries:
#             raise self.retry(exc=e)



# ═══════════════════════════════════════════════════════════════════════════════
# PDF splitter
# ═══════════════════════════════════════════════════════════════════════════════

import os
import logging
import logging.config
from decimal import Decimal
 
from celery import shared_task
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F
 
from .models import ScannedDocument, CustomUser, UploadSession
from .utils.pdf_splitter import (
    get_pdf_page_count,
    extract_pages_as_pdf_bytes,
    split_pdf_document,
    separate_docs_on_single_page,
    is_pdf_file,
)
 
logging.config.dictConfig(settings.LOGGING)
logger = logging.getLogger('docscanner_app')
 
 
# ═══════════════════════════════════════════════════════════════════════════════
# CONSTANTS
# ═══════════════════════════════════════════════════════════════════════════════
 
MIN_CREDITS_FOR_SPLIT = Decimal("10")
 
COST = {
    "sumiskai": Decimal("1.00"),
    "detaliai": Decimal("1.30"),
}
 
def _doc_cost(scan_type: str) -> Decimal:
    return COST.get((scan_type or "").strip(), Decimal("1.00"))
 
 
def _get_mime_type(filename: str) -> str:
    ext = (filename.rsplit(".", 1)[-1] if "." in (filename or "") else "").lower()
    mime_map = {
        "jpg": "image/jpeg", "jpeg": "image/jpeg",
        "png": "image/png", "webp": "image/webp",
        "tiff": "image/tiff", "tif": "image/tiff",
        "pdf": "application/pdf",
    }
    return mime_map.get(ext, "image/jpeg")
 
 
# ═══════════════════════════════════════════════════════════════════════════════
# SPLIT TASK: PDF с 2+ страницами
# ═══════════════════════════════════════════════════════════════════════════════
 
def _reject_split_parent_doc(doc_id: int, message: str):
    """
    Fail-safe для split task.
    Главное правило: parent PDF не должен оставаться processing.
    """
    try:
        doc = ScannedDocument.objects.filter(pk=doc_id).first()
        if not doc:
            return

        doc.status = "rejected"
        doc.error_message = (message or "Dokumentų atskyrimo klaida")[:500]
        doc.save(update_fields=["status", "error_message"])

        _settle_and_finish_if_session(doc)

    except Exception:
        logger.exception("[MULTI-DOC] Failed to reject split parent doc_id=%s", doc_id)


@shared_task(bind=True, soft_time_limit=300, time_limit=330, reject_on_worker_lost=True)
def split_multi_doc_task(self, doc_id: int, scan_type: str, split_depth: int = 1):
    """
    Разбивает multi-doc PDF на отдельные документы.

    Safe rules:
    - parent PDF never stays processing forever
    - all split errors reject parent and settle session
    - page map is verified inside pdf_splitter.py
    """
    t0 = _t()
    logger.info("[MULTI-DOC] Starting split for doc_id=%d, depth=%d", doc_id, split_depth)

    try:
        try:
            doc = ScannedDocument.objects.get(pk=doc_id)
            user = CustomUser.objects.get(pk=doc.user_id)
        except (ScannedDocument.DoesNotExist, CustomUser.DoesNotExist) as e:
            logger.warning(
                "[MULTI-DOC] Doc or user not found. Probably deleted while split task was queued. doc_id=%s error=%s",
                doc_id,
                e,
            )
            return

        session = doc.upload_session

        if user.credits < MIN_CREDITS_FOR_SPLIT:
            doc.status = "rejected"
            doc.error_message = (
                "Kelių dokumentų atpažinimui reikia bent 10 kreditų. "
                "Šiuo metu turite: {:.1f}".format(user.credits)
            )
            doc.save(update_fields=["status", "error_message"])
            _settle_and_finish_if_session(doc)
            return

        pdf_path = doc.file.path

        if not os.path.exists(pdf_path):
            doc.status = "rejected"
            doc.error_message = "Failas nerastas"
            doc.save(update_fields=["status", "error_message"])
            _settle_and_finish_if_session(doc)
            return

        pre_classify_groups = None
        needs_full_split = False

        if doc.pre_extracted_ocr_text:
            try:
                cached = json.loads(doc.pre_extracted_ocr_text)
                if isinstance(cached, dict) and "documents" in cached:
                    pre_classify_groups = cached.get("documents") or []
                    needs_full_split = bool(cached.get("needs_full_split", False))

                    logger.info(
                        "[MULTI-DOC] Cached pre-classify: groups=%d needs_full_split=%s",
                        len(pre_classify_groups),
                        needs_full_split,
                    )

                    doc.pre_extracted_ocr_text = None
                    doc.save(update_fields=["pre_extracted_ocr_text"])
            except Exception as e:
                logger.warning("[MULTI-DOC] Failed to read cached pre-classify: %s", e)

        try:
            total_pages = get_pdf_page_count(pdf_path)
            logger.info("[MULTI-DOC] PDF has %d pages", total_pages)

            if total_pages < 2:
                split_single_page_multi_doc_task.delay(doc_id, scan_type, 0, split_depth)
                return

            if pre_classify_groups and not needs_full_split:
                groups = pre_classify_groups
                logger.info("[MULTI-DOC] Using pre-classify groups without full split")
            else:
                groups = split_pdf_document(pdf_path)

            if len(groups) <= 1 and not any(g.get("multiple_on_page") for g in groups):
                logger.info("[MULTI-DOC] Only 1 document found, processing normally")
                doc.status = "processing"
                doc.save(update_fields=["status"])
                process_uploaded_file_task.delay(doc.user_id, doc_id, scan_type, split_depth, False)
                return

        except Exception as e:
            logger.exception("[MULTI-DOC] Classification failed for doc_id=%d", doc_id)
            doc.status = "rejected"
            doc.error_message = f"Dokumentų atskyrimo klaida: {str(e)[:200]}"
            doc.save(update_fields=["status", "error_message"])
            _settle_and_finish_if_session(doc)
            return

        total_doc_count = 0

        for g in groups:
            if g.get("unassigned_kind"):
                continue
            if g.get("multiple_on_page"):
                total_doc_count += max(int(g.get("documents_on_page") or 1), 1)
            else:
                total_doc_count += 1

        logger.info(
            "[MULTI-DOC] Billable docs=%d, unassigned groups=%d",
            total_doc_count,
            sum(1 for g in groups if g.get("unassigned_kind")),
        )

        if total_doc_count <= 1:
            logger.info("[MULTI-DOC] total_doc_count<=1, processing normally")
            doc.status = "processing"
            doc.save(update_fields=["status"])
            process_uploaded_file_task.delay(doc.user_id, doc_id, scan_type, split_depth, False)
            return

        cost = _doc_cost(scan_type)
        needed = cost * Decimal(total_doc_count)

        original_reserved = cost if session else Decimal("0")

        available = (
            (user.credits or Decimal("0"))
            - (user.credits_reserved or Decimal("0"))
            + original_reserved
        )

        logger.info(
            "[MULTI-DOC] Found %d documents, need %.2f credits, available %.2f",
            total_doc_count,
            needed,
            available,
        )

        if available < needed and session:
            with transaction.atomic():
                s = UploadSession.objects.select_for_update().get(id=session.id)
                s.stage = "blocked"
                s.error_message = (
                    f"Rasta {total_doc_count} dokumentų. "
                    f"Nepakanka kreditų. Turite: {available:.0f} | Reikia: {needed:.0f}"
                )
                s.save(update_fields=["stage", "error_message", "updated_at"])

                doc.status = "rejected"
                doc.error_message = s.error_message
                doc.save(update_fields=["status", "error_message"])

            _settle_and_finish_if_session(doc)
            return

        doc.is_multi_doc_container = True
        doc.status = "completed"
        doc.error_message = None
        doc.save(update_fields=["is_multi_doc_container", "status", "error_message"])

        created_docs = _create_children_from_groups_with_dup_check(
            groups=groups,
            parent_doc=doc,
            pdf_path=pdf_path,
            user=user,
            scan_type=scan_type,
        )

        all_children = list(created_docs)
        processable = [
            (cid, skip)
            for cid, skip, is_dup, is_rejected in created_docs
            if not is_dup and not is_rejected
        ]
        non_processable_ids = [
            cid
            for cid, skip, is_dup, is_rejected in created_docs
            if is_dup or is_rejected
        ]

        if not all_children:
            doc.status = "rejected"
            doc.error_message = "Nepavyko sukurti dokumentų iš PDF"
            doc.is_multi_doc_container = False
            doc.save(update_fields=["status", "error_message", "is_multi_doc_container"])
            _settle_and_finish_if_session(doc)
            return

        if session:
            with transaction.atomic():
                u = CustomUser.objects.select_for_update().get(pk=user.id)
                s = UploadSession.objects.select_for_update().get(id=session.id)

                original_reserve = cost
                child_reserve = cost * Decimal(len(all_children))

                u.credits_reserved = max(
                    (u.credits_reserved or Decimal("0")) - original_reserve,
                    Decimal("0"),
                )
                s.reserved_credits = max(
                    (s.reserved_credits or Decimal("0")) - original_reserve,
                    Decimal("0"),
                )

                u.credits_reserved = (u.credits_reserved or Decimal("0")) + child_reserve
                s.reserved_credits = (s.reserved_credits or Decimal("0")) + child_reserve

                s.actual_items = (s.actual_items or 0) + len(all_children)

                s.save(update_fields=["actual_items", "reserved_credits", "updated_at"])
                u.save(update_fields=["credits_reserved"])

        _settle_and_finish_if_session(doc)

        for child_id in non_processable_ids:
            try:
                skipped_doc = ScannedDocument.objects.get(pk=child_id)
                _settle_and_finish_if_session(skipped_doc)
            except Exception as e:
                logger.warning("[MULTI-DOC] Failed to settle skipped child %d: %s", child_id, e)

        for child_id, skip_ocr in processable:
            # Обычный PDF-child ещё не считается второй попыткой split:
            # он лишь результат текущего split.
            #
            # Если skip_ocr=True, значит документ уже был дополнительно
            # разделён внутри одной страницы через separate_docs_on_single_page(),
            # поэтому повышаем depth, чтобы не резать исходную страницу повторно.
            child_split_depth = split_depth + 1 if skip_ocr else split_depth

            process_uploaded_file_task.apply_async(
                args=[
                    user.id,
                    child_id,
                    scan_type,
                    child_split_depth,
                    skip_ocr,
                ],
            )

            logger.info(
                "[MULTI-DOC] Scheduled doc_id=%d depth=%d skip_ocr=%s",
                child_id,
                child_split_depth,
                skip_ocr,
            )

        _log_t("[MULTI-DOC] TOTAL", t0)

        logger.info(
            "[MULTI-DOC] Done: %d children, %d processable, %d skipped (dup/rejected) from doc_id=%d",
            len(all_children),
            len(processable),
            len(non_processable_ids),
            doc_id,
        )

    except SoftTimeLimitExceeded as e:
        logger.error("[MULTI-DOC] Soft time limit exceeded for doc_id=%d: %s", doc_id, e)
        _reject_split_parent_doc(
            doc_id,
            "Dokumentų atskyrimas užtruko per ilgai. Bandykite įkelti mažesnį PDF."
        )
        return

    except Exception as e:
        logger.exception("[MULTI-DOC] Unhandled split error for doc_id=%d", doc_id)
        _reject_split_parent_doc(
            doc_id,
            f"Dokumentų atskyrimo klaida: {str(e)[:200]}"
        )
        return
 
 
def _create_children_from_groups_with_dup_check(
    groups: list[dict],
    parent_doc: ScannedDocument,
    pdf_path: str,
    user,
    scan_type: str,
) -> list[tuple[int, bool, bool, bool]]:
    """
    Создаёт дочерние ScannedDocument для каждой группы.
    Проверяет дубликаты по номеру/серии из pre-classify.

    Возвращает список [(child_doc_id, skip_ocr, is_duplicate, is_rejected), ...]
    """
    created = []
    base_name = os.path.splitext(parent_doc.original_filename or "document")[0]
 
    for group_idx, group in enumerate(groups, start=1):
        pages = group.get("pages") or []

        try:
            pages = sorted(set(int(p) for p in pages))
        except Exception:
            logger.warning("[MULTI-DOC] Bad pages in group %s: %r", group_idx, group)
            continue

        if not pages:
            logger.warning("[MULTI-DOC] Empty pages in group %s: %r", group_idx, group)
            continue

        unassigned_kind = group.get("unassigned_kind")

        if unassigned_kind:
            label = UNASSIGNED_LABELS.get(unassigned_kind, "nezinomas")
            pages_str = f"p{pages[0]+1}" if len(pages) == 1 else f"p{pages[0]+1}-{pages[-1]+1}"
            child_name = f"{base_name}_{pages_str}_{label}"
            mini_pdf = extract_pages_as_pdf_bytes(pdf_path, pages)

            try:
                child = ScannedDocument.objects.create(
                    user=user,
                    original_filename=f"{child_name}.pdf",
                    status="rejected",
                    error_message=UNASSIGNED_ERRORS.get(unassigned_kind, "Apdorojimo klaida"),
                    scan_type=scan_type,
                    upload_session=parent_doc.upload_session,
                    parent_document=parent_doc,
                    is_archive_container=False,
                    is_multi_doc_container=False,
                    source_pages=pages,
                    pre_extracted_ocr_text=None,
                )
                child.file.save(f"{child_name}.pdf", ContentFile(mini_pdf), save=True)

                try:
                    _src = fitz.open(stream=mini_pdf, filetype="pdf")
                    _pix = _src[0].get_pixmap(dpi=150)
                    child.file.save(f"{child_name}_preview.png", ContentFile(_pix.tobytes("png")), save=True)
                    _src.close()
                except Exception as e:
                    logger.warning("[MULTI-DOC] Failed to render unassigned preview: %s", e)

                child.preview_url = f"{settings.SITE_URL_BACKEND}/media/{child.file.name}"
                child.save(update_fields=["preview_url"])

                created.append((child.id, False, False, True))
                logger.info(
                    "[MULTI-DOC] Created unassigned child doc_id=%d: %s kind=%s pages=%s",
                    child.id, child_name, unassigned_kind, [p + 1 for p in pages],
                )
            except Exception as e:
                logger.error("[MULTI-DOC] Failed to create unassigned child %s: %s", child_name, e)

            continue

        is_multi = bool(group.get("multiple_on_page", False))

        try:
            docs_on_page = int(group.get("documents_on_page") or 1)
        except Exception:
            docs_on_page = 1

        docs_on_page = max(docs_on_page, 1)
        doc_number = normalize_code_field(group.get("number") or "") or None
        doc_series = normalize_code_field(group.get("series") or "") or None
        doc_invoice_date = group.get("invoice_date") or None
 
        if is_multi and len(pages) == 1:
            page_pdf = extract_pages_as_pdf_bytes(pdf_path, pages)

            # Рендерим страницу в PNG для preview дубликатов
            page_preview_bytes = None
            try:
                _src = fitz.open(stream=page_pdf, filetype="pdf")
                _pix = _src[0].get_pixmap(dpi=150)
                page_preview_bytes = _pix.tobytes("png")
                _src.close()
            except Exception as e:
                logger.warning("[MULTI-DOC] Failed to render page preview: %s", e)

            # Номера из pre-classify для раннего duplicate check
            doc_numbers = group.get("numbers") or []

            try:
                separated_texts = separate_docs_on_single_page(
                    page_pdf, "application/pdf", docs_on_page,
                )
            except Exception as e:
                logger.error("[MULTI-DOC] OCR separate failed for page %d: %s", pages[0] + 1, e)
                separated_texts = []

            if not separated_texts:
                separated_texts = [""]

            for doc_idx, text in enumerate(separated_texts, start=1):
                child_name = f"{base_name}_p{pages[0]+1}_dok{doc_idx}"

                # Достаём number/series из pre-classify (если есть)
                child_number = None
                child_series = None
                child_invoice_date = None
                if doc_idx - 1 < len(doc_numbers):
                    entry = doc_numbers[doc_idx - 1]
                    child_number = normalize_code_field(entry.get("number") or "") or None
                    child_series = normalize_code_field(entry.get("series") or "") or None
                    child_invoice_date = entry.get("invoice_date") or None

                try:
                    child = ScannedDocument.objects.create(
                        user=user,
                        original_filename=f"{child_name}.pdf",
                        status="processing",
                        scan_type=scan_type,
                        upload_session=parent_doc.upload_session,
                        parent_document=parent_doc,
                        is_archive_container=False,
                        is_multi_doc_container=False,
                        source_pages=pages,
                        pre_extracted_ocr_text=text if text else None,
                    )
                    child.file.save(f"{child_name}.pdf", ContentFile(page_pdf), save=True)
                    skip_ocr = bool(text)

                    # Ранний duplicate check по номеру из pre-classify
                    is_dup = False
                    if child_number:
                        is_dup = is_duplicate_by_series_number(
                            user, child_number, child_series,
                            exclude_doc_id=child.pk,
                            check_parties=False,
                            invoice_date=child_invoice_date,
                        )
                        if is_dup:
                            child.status = "rejected"
                            child.error_message = (
                                "Dublikatas: dokumentas su tokia serija ir numeriu jau buvo įkeltas"
                                if child_series else
                                "Dublikatas: dokumentas su tokiu numeriu jau buvo įkeltas"
                            )
                            if page_preview_bytes:
                                child.file.save(f"{child_name}_preview.png", ContentFile(page_preview_bytes), save=True)
                            child.preview_url = f"{settings.SITE_URL_BACKEND}/media/{child.file.name}"
                            child.save(update_fields=["status", "error_message", "preview_url"])
                            logger.info(
                                "[MULTI-DOC] Multi-page child %d is duplicate: number=%s series=%s invoice_date=%s",
                                child.id,
                                child_number,
                                child_series,
                                child_invoice_date,
                            )

                    created.append((child.id, skip_ocr, is_dup, False))
                except Exception as e:
                    logger.error("[MULTI-DOC] Failed to create child %s: %s", child_name, e)
 
        else:
            # ── Обычная группа страниц → мини-PDF ──
            mini_pdf = extract_pages_as_pdf_bytes(pdf_path, pages)
            pages_str = f"p{pages[0]+1}" if len(pages) == 1 else f"p{pages[0]+1}-{pages[-1]+1}"
            child_name = f"{base_name}_{pages_str}"
 
            try:
                child = ScannedDocument.objects.create(
                    user=user,
                    original_filename=f"{child_name}.pdf",
                    status="processing",
                    scan_type=scan_type,
                    upload_session=parent_doc.upload_session,
                    parent_document=parent_doc,
                    is_archive_container=False,
                    is_multi_doc_container=False,
                    source_pages=pages,
                    pre_extracted_ocr_text=None,
                )
                child.file.save(f"{child_name}.pdf", ContentFile(mini_pdf), save=True)
 
                # ── Проверка дубликата по номеру/серии ──
                is_dup = False
                if doc_number:
                    is_dup = is_duplicate_by_series_number(
                        user, doc_number, doc_series,
                        exclude_doc_id=child.pk,
                        check_parties=False,
                        invoice_date=doc_invoice_date,
                    )
                    if is_dup:
                        child.status = "rejected"
                        child.error_message = (
                            "Dublikatas: dokumentas su tokia serija ir numeriu jau buvo įkeltas"
                            if doc_series else
                            "Dublikatas: dokumentas su tokiu numeriu jau buvo įkeltas"
                        )
                        try:
                            _src = fitz.open(stream=mini_pdf, filetype="pdf")
                            _pix = _src[0].get_pixmap(dpi=150)
                            _preview_png = _pix.tobytes("png")
                            _src.close()
                            child.file.save(f"{child_name}_preview.png", ContentFile(_preview_png), save=True)
                        except Exception as e:
                            logger.warning("[MULTI-DOC] Failed to render dup preview: %s", e)
                        child.preview_url = f"{settings.SITE_URL_BACKEND}/media/{child.file.name}"
                        child.save(update_fields=["status", "error_message", "preview_url"])
                        logger.info(
                            "[MULTI-DOC] Child %d is duplicate: number=%s series=%s invoice_date=%s",
                            child.id,
                            doc_number,
                            doc_series,
                            doc_invoice_date,
                        )
 
                created.append((child.id, False, is_dup, False))
                logger.info(
                    "[MULTI-DOC] Created child doc_id=%d: %s (%d pages, number=%s series=%s invoice_date=%s dup=%s)",
                    child.id,
                    child_name,
                    len(pages),
                    doc_number,
                    doc_series,
                    doc_invoice_date,
                    is_dup,
                )
            except Exception as e:
                logger.error("[MULTI-DOC] Failed to create child %s: %s", child_name, e)
 
    return created
 
# ═══════════════════════════════════════════════════════════════════════════════
# SPLIT TASK: Одна страница / не-PDF с несколькими документами
# ═══════════════════════════════════════════════════════════════════════════════
 
@shared_task(bind=True, soft_time_limit=180, time_limit=210, reject_on_worker_lost=True)
def split_single_page_multi_doc_task(self, doc_id: int, scan_type: str,
                                      docs_count: int = 0, split_depth: int = 1):
    """
    Для не-PDF или PDF с 1 страницей, где LLM обнаружил несколько документов.
 
    Поток:
    1. Отправляем файл в Gemini OCR с промптом на разделение
    2. Парсим ---DOC_N--- блоки
    3. Создаём дочерние ScannedDocument с pre_extracted_ocr_text
    4. Запускаем process_uploaded_file_task(skip_ocr=True)
    """
    t0 = _t()
    logger.info("[SINGLE-PAGE-SPLIT] Starting for doc_id=%d, docs_count=%d", doc_id, docs_count)
 
    try:
        doc = ScannedDocument.objects.get(pk=doc_id)
        user = CustomUser.objects.get(pk=doc.user_id)
    except (ScannedDocument.DoesNotExist, CustomUser.DoesNotExist) as e:
        logger.error("[SINGLE-PAGE-SPLIT] Doc or user not found: %s", e)
        return
 
    session = doc.upload_session
 
    # Проверка кредитов
    if user.credits < MIN_CREDITS_FOR_SPLIT:
        doc.status = "rejected"
        doc.error_message = (
            "Kelių dokumentų atpažinimui reikia bent 10 kreditų. "
            "Šiuo metu turite: {:.1f}".format(user.credits)
        )
        doc.save(update_fields=["status", "error_message"])
        _settle_and_finish_if_session(doc)
        return
 
    file_path = doc.file.path
    if not os.path.exists(file_path):
        doc.status = "rejected"
        doc.error_message = "Failas nerastas"
        doc.save(update_fields=["status", "error_message"])
        _settle_and_finish_if_session(doc)
        return
 
    # Читаем файл
    with open(file_path, "rb") as f:
        file_bytes = f.read()
 
    mime_type = _get_mime_type(doc.file.name or file_path or doc.original_filename or "")
 
    # Gemini OCR с разделением
    expected = docs_count if docs_count > 1 else 2
    try:
        separated_texts = separate_docs_on_single_page(file_bytes, mime_type, expected)
    except Exception as e:
        logger.exception("[SINGLE-PAGE-SPLIT] OCR separate failed")
        doc.status = "rejected"
        doc.error_message = f"Dokumentų atskyrimo klaida: {str(e)[:200]}"
        doc.save(update_fields=["status", "error_message"])
        _settle_and_finish_if_session(doc)
        return
 
    if not separated_texts:
        logger.warning("[SINGLE-PAGE-SPLIT] Split returned no documents, rejecting parent")
        doc.status = "rejected"
        doc.error_message = "Nepavyko atskirti kelių dokumentų faile"
        doc.save(update_fields=["status", "error_message"])
        _settle_and_finish_if_session(doc)
        return

    if len(separated_texts) == 1:
        logger.info("[SINGLE-PAGE-SPLIT] Only 1 doc found, processing normally")
        doc.status = "processing"
        doc.save(update_fields=["status"])
        process_uploaded_file_task.delay(doc.user_id, doc_id, scan_type, split_depth, False)
        return
 
    total_doc_count = len(separated_texts)
    cost = _doc_cost(scan_type)
    needed = cost * Decimal(total_doc_count)

    original_reserved = cost if session else Decimal("0")

    available = (
        (user.credits or Decimal("0"))
        - (user.credits_reserved or Decimal("0"))
        + original_reserved
    )
 
    # Freeze если не хватает
    if available < needed and session:
        with transaction.atomic():
            s = UploadSession.objects.select_for_update().get(id=session.id)
            s.stage = "blocked"
            s.error_message = (
                f"Rasta {total_doc_count} dokumentų. "
                f"Nepakanka kreditų. Turite: {available:.0f} | Reikia: {needed:.0f}"
            )
            s.save(update_fields=["stage", "error_message", "updated_at"])

            doc.status = "rejected"
            doc.error_message = s.error_message
            doc.save(update_fields=["status", "error_message"])

        _settle_and_finish_if_session(doc)
        return
 
    # Помечаем оригинал как контейнер
    doc.is_multi_doc_container = True
    doc.status = "completed"
    doc.error_message = None
    doc.save(update_fields=["is_multi_doc_container", "status", "error_message"])
 
    # Создаём дочерние документы
    base_name = os.path.splitext(doc.original_filename or "document")[0]
    ext = os.path.splitext(doc.file.name or file_path or doc.original_filename or ".pdf")[1] or ".pdf"
    created_ids = []
 
    for idx, text in enumerate(separated_texts, start=1):
        child_name = f"{base_name}_dok{idx}{ext}"
        try:
            child = ScannedDocument.objects.create(
                user=user,
                original_filename=child_name,
                status="processing",
                scan_type=scan_type,
                upload_session=session,
                parent_document=doc,
                is_archive_container=False,
                is_multi_doc_container=False,
                source_pages=[0],  # одна страница
                pre_extracted_ocr_text=text,
            )
            child.file.save(child_name, ContentFile(file_bytes), save=True)
            created_ids.append(child.id)
            logger.info(
                "[SINGLE-PAGE-SPLIT] Created child doc_id=%d: %s (ocr_len=%d)",
                child.id, child_name, len(text),
            )
        except Exception as e:
            logger.error("[SINGLE-PAGE-SPLIT] Failed to create child %d: %s", idx, e)
 
    if not created_ids:
        doc.status = "rejected"
        doc.error_message = "Nepavyko sukurti dokumentų"
        doc.is_multi_doc_container = False
        doc.save(update_fields=["status", "error_message", "is_multi_doc_container"])
        _settle_and_finish_if_session(doc)
        return
 
    # Резервируем кредиты и обновляем сессию
    if session:
        with transaction.atomic():
            u = CustomUser.objects.select_for_update().get(pk=user.id)
            s = UploadSession.objects.select_for_update().get(id=session.id)

            original_reserve = cost
            child_reserve = cost * Decimal(len(created_ids))

            # Снимаем резерв за parent
            u.credits_reserved = max(
                (u.credits_reserved or Decimal("0")) - original_reserve,
                Decimal("0"),
            )
            s.reserved_credits = max(
                (s.reserved_credits or Decimal("0")) - original_reserve,
                Decimal("0"),
            )

            # Добавляем резерв за children
            u.credits_reserved = (u.credits_reserved or Decimal("0")) + child_reserve
            s.reserved_credits = (s.reserved_credits or Decimal("0")) + child_reserve

            # Parent потом через _settle_and_finish_if_session уменьшит actual_items на 1
            s.actual_items = (s.actual_items or 0) + len(created_ids)

            s.save(update_fields=["actual_items", "reserved_credits", "updated_at"])
            u.save(update_fields=["credits_reserved"])
 
    _settle_and_finish_if_session(doc)
 
    # Запускаем обработку
    for i, child_id in enumerate(created_ids, start=1):
        process_uploaded_file_task.apply_async(
            args=[user.id, child_id, scan_type, split_depth + 1, True],
        )
 
    _log_t("[SINGLE-PAGE-SPLIT] TOTAL", t0)
    logger.info(
        "[SINGLE-PAGE-SPLIT] Done: %d child documents from doc_id=%d",
        len(created_ids), doc_id,
    )


#ETO MOZNO UDALIT KOGDA PROTESTISH PDF SPLIT - ETO SOXRANIAJET FAIL GDE >1 DOC V DEBUG MULTI DOC PAPKU
import shutil

MULTI_DOC_DEBUG_DIR = os.path.join(settings.MEDIA_ROOT, "debug_multi_doc")


def _save_multi_doc_debug_copy(doc, file_bytes=None):
    """
    Сохраняет ОРИГИНАЛЬНЫЙ файл в debug-папку когда обнаружено >1 документ.
    file_bytes: оригинальные байты до нормализации (если ещё в памяти).
    """
    try:
        os.makedirs(MULTI_DOC_DEBUG_DIR, exist_ok=True)

        filename = doc.original_filename or f"doc_{doc.id}"
        name, ext = os.path.splitext(filename)
        debug_filename = f"{name}_id{doc.id}{ext}"
        debug_path = os.path.join(MULTI_DOC_DEBUG_DIR, debug_filename)

        if file_bytes:
            with open(debug_path, "wb") as f:
                f.write(file_bytes)
        elif doc.file and os.path.exists(doc.file.path):
            shutil.copy2(doc.file.path, debug_path)
        else:
            logger.warning("[DEBUG-MULTI] No file to save for doc_id=%s", doc.id)
            return

        logger.info("[DEBUG-MULTI] Saved debug copy: %s (%d bytes)", debug_path, os.path.getsize(debug_path))
    except Exception as e:
        logger.warning("[DEBUG-MULTI] Failed to save debug copy for doc_id=%s: %s", doc.id, e)

# ═══════════════════════════════════════════════════════════════════════════════
# END - PDF splitter
# ═══════════════════════════════════════════════════════════════════════════════


# ────────────────────────────────────────────────────────────
# ─── Dlia frontend newsletter ───
# ────────────────────────────────────────────────────────────
def _next_batch_countdown():
    """
    Возвращает количество секунд до следующего допустимого окна отправки.
    Правила: Пн-Пт 08:00–17:00 Vilnius, минимум 25ч от текущего момента.
    """
    import zoneinfo

    tz = zoneinfo.ZoneInfo("Europe/Vilnius")
    now = timezone.now().astimezone(tz)
    earliest = now + timedelta(hours=25)

    def _next_window_start(dt):
        d = dt
        while d.weekday() >= 5:
            d = d.replace(hour=8, minute=0, second=0, microsecond=0) + timedelta(days=1)
        if d.hour < 8:
            d = d.replace(hour=8, minute=0, second=0, microsecond=0)
        elif d.hour >= 17:
            d = (d + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
            while d.weekday() >= 5:
                d += timedelta(days=1)
        return d

    send_at = _next_window_start(earliest)
    return int((send_at - now).total_seconds())


def _seconds_until_send_window():
    """
    Если сейчас внутри окна (Пн-Пт 08:00–17:00 Vilnius) — возвращает 0.
    Иначе — количество секунд до открытия окна.
    """
    import zoneinfo

    tz = zoneinfo.ZoneInfo("Europe/Vilnius")
    now = timezone.now().astimezone(tz)

    # Выходной
    if now.weekday() >= 5:
        days_ahead = 7 - now.weekday()
        window_open = (now + timedelta(days=days_ahead)).replace(
            hour=8, minute=0, second=0, microsecond=0,
        )
        return int((window_open - now).total_seconds())

    # Рабочий день, до 08:00
    if now.hour < 8:
        window_open = now.replace(hour=8, minute=0, second=0, microsecond=0)
        return int((window_open - now).total_seconds())

    # Рабочий день, после 17:00
    if now.hour >= 17:
        next_day = now + timedelta(days=1)
        while next_day.weekday() >= 5:
            next_day += timedelta(days=1)
        window_open = next_day.replace(hour=8, minute=0, second=0, microsecond=0)
        return int((window_open - now).total_seconds())

    # Внутри окна
    return 0


@shared_task(
    bind=True,
    max_retries=0,
    acks_late=False,
    reject_on_worker_lost=False,
    time_limit=1800,
    soft_time_limit=1740,
    ignore_result=True,
)
def send_newsletter_task(self, *, campaign_id: int):
    """
    Идемпотентная рассылка newsletter по campaign_id.
    Отправляет batch_size писем со статусом pending, помечает каждого sent/failed.
    Если остались pending — планирует следующий батч через 25ч.
    При крэше и перезапуске — дубликатов не будет.
    """
    import redis as _redis
    from django.core.mail import EmailMultiAlternatives
    from email.utils import formataddr
    from .models import NewsletterCampaign, NewsletterRecipient
    from .celery_signals import _send_telegram

    # ── Redis lock: не позволять параллельный запуск одной кампании ──
    rconn = _redis.from_url(settings.CELERY_BROKER_URL)
    lock_key = f"newsletter_lock:{campaign_id}"
    lock = rconn.lock(lock_key, timeout=1800, blocking=False)
    if not lock.acquire(blocking=False):
        logger.warning(f"[NEWSLETTER] Campaign {campaign_id}: another instance running, skipping.")
        return

    try:
        # ── Проверка окна отправки ──
        wait = _seconds_until_send_window()
        if wait > 0:
            import zoneinfo
            send_at = (timezone.now() + timedelta(seconds=wait)).astimezone(
                zoneinfo.ZoneInfo("Europe/Vilnius")
            )
            logger.info(
                f"[NEWSLETTER] Campaign {campaign_id}: outside send window, "
                f"rescheduling to {send_at:%Y-%m-%d %H:%M} Vilnius ({wait}s)"
            )
            send_newsletter_task.apply_async(
                kwargs={"campaign_id": campaign_id},
                countdown=wait,
            )
            return  # finally освободит lock

        try:
            campaign = NewsletterCampaign.objects.get(id=campaign_id)
        except NewsletterCampaign.DoesNotExist:
            logger.error(f"[NEWSLETTER] Campaign {campaign_id} not found.")
            return

        if campaign.status in ("done", "failed"):
            logger.info(f"[NEWSLETTER] Campaign {campaign_id} already {campaign.status}, skipping.")
            return

        if not campaign.started_at:
            campaign.started_at = timezone.now()
        campaign.status = NewsletterCampaign.Status.SENDING
        campaign.celery_task_id = self.request.id or ""
        campaign.save(update_fields=["status", "started_at", "celery_task_id"])

        # Выбрать pending получателей для текущего батча
        pending = list(
            NewsletterRecipient.objects.filter(
                campaign=campaign, status=NewsletterRecipient.Status.PENDING,
            )
            .select_related("user")
            .order_by("id")[:campaign.batch_size]
        )

        if not pending:
            campaign.status = NewsletterCampaign.Status.DONE
            campaign.finished_at = timezone.now()
            campaign.save(update_fields=["status", "finished_at"])
            logger.info(f"[NEWSLETTER] Campaign {campaign_id}: no pending recipients, done.")
            _send_telegram(
                f"✅ <b>Newsletter #{campaign_id}</b> baigtas.\n"
                f"Išsiųsta: {campaign.sent_count}, klaidų: {campaign.failed_count}"
            )
            return

        logger.info(
            f"[NEWSLETTER] Campaign {campaign_id}: sending batch of {len(pending)}, "
            f"total_pending={NewsletterRecipient.objects.filter(campaign=campaign, status='pending').count()}"
        )

        sent = 0
        errors = 0

        for recipient in pending:
            try:
                msg = EmailMultiAlternatives(
                    subject=campaign.subject.strip(),
                    body=campaign.body,
                    from_email=formataddr(("Denis iš DokSkeno", settings.DEFAULT_FROM_EMAIL)),
                    to=[recipient.email],
                )
                try:
                    msg.tags = ["newsletter"]
                    msg.metadata = {
                        "event": "newsletter",
                        "campaign_id": campaign.id,
                        "user_id": recipient.user_id,
                    }
                except Exception:
                    pass

                msg.send()

                recipient.status = NewsletterRecipient.Status.SENT
                recipient.sent_at = timezone.now()
                recipient.save(update_fields=["status", "sent_at"])
                sent += 1

            except Exception as e:
                recipient.status = NewsletterRecipient.Status.FAILED
                recipient.error_message = str(e)[:500]
                recipient.save(update_fields=["status", "error_message"])
                errors += 1
                logger.exception(
                    f"[NEWSLETTER] Campaign {campaign_id}: "
                    f"failed for {recipient.email}: {e}"
                )

        # Обновить счётчики кампании
        campaign.sent_count = NewsletterRecipient.objects.filter(
            campaign=campaign, status=NewsletterRecipient.Status.SENT,
        ).count()
        campaign.failed_count = NewsletterRecipient.objects.filter(
            campaign=campaign, status=NewsletterRecipient.Status.FAILED,
        ).count()

        remaining = NewsletterRecipient.objects.filter(
            campaign=campaign, status=NewsletterRecipient.Status.PENDING,
        ).count()

        if remaining > 0:
            # Запланировать следующий батч
            countdown = _next_batch_countdown()
            result = send_newsletter_task.apply_async(
                kwargs={"campaign_id": campaign_id},
                countdown=countdown,
            )
            campaign.status = NewsletterCampaign.Status.PAUSED
            campaign.celery_task_id = result.id

            import zoneinfo
            send_at = (timezone.now() + timedelta(seconds=countdown)).astimezone(
                zoneinfo.ZoneInfo("Europe/Vilnius")
            )
            logger.info(
                f"[NEWSLETTER] Campaign {campaign_id}: batch done (sent={sent}, errors={errors}), "
                f"remaining={remaining}, next_batch_at={send_at:%Y-%m-%d %H:%M} Vilnius, "
                f"task_id={result.id}"
            )
            _send_telegram(
                f"📨 <b>Newsletter #{campaign_id}</b> partija baigta.\n"
                f"Šį kartą: {sent} išsiųsta, {errors} klaidų.\n"
                f"Liko: {remaining} gavėjų.\n"
                f"Kita partija: {send_at:%Y-%m-%d %H:%M} Vilnius"
            )
        else:
            campaign.status = NewsletterCampaign.Status.DONE
            campaign.finished_at = timezone.now()
            logger.info(
                f"[NEWSLETTER] Campaign {campaign_id}: ALL DONE. "
                f"sent={campaign.sent_count}, failed={campaign.failed_count}"
            )
            _send_telegram(
                f"✅ <b>Newsletter #{campaign_id}</b> baigtas!\n"
                f"Išsiųsta: {campaign.sent_count}, klaidų: {campaign.failed_count}, "
                f"iš viso: {campaign.total_recipients}"
            )

        campaign.save(update_fields=[
            "sent_count", "failed_count", "status", "celery_task_id", "finished_at",
        ])

    except SoftTimeLimitExceeded:
        logger.warning(f"[NEWSLETTER] Campaign {campaign_id}: soft time limit, will resume next run.")
        try:
            c = NewsletterCampaign.objects.get(id=campaign_id)
            c.sent_count = NewsletterRecipient.objects.filter(campaign=c, status="sent").count()
            c.failed_count = NewsletterRecipient.objects.filter(campaign=c, status="failed").count()
            remaining = NewsletterRecipient.objects.filter(campaign=c, status="pending").count()
            c.status = NewsletterCampaign.Status.PAUSED
            c.save(update_fields=["sent_count", "failed_count", "status"])

            send_newsletter_task.apply_async(
                kwargs={"campaign_id": campaign_id},
                countdown=300,
            )
            _send_telegram(
                f"⚠️ <b>Newsletter #{campaign_id}</b> — soft time limit (29 min)!\n"
                f"Išsiųsta: {c.sent_count}, klaidų: {c.failed_count}, liko: {remaining}.\n"
                f"Tęsiama po 5 min.",
                dedup_key=f"newsletter_timeout_{campaign_id}",
                dedup_ttl=600,
            )
        except Exception:
            pass

    except Exception as exc:
        logger.exception(f"[NEWSLETTER] Campaign {campaign_id}: unexpected error: {exc}")
        try:
            c = NewsletterCampaign.objects.get(id=campaign_id)
            c.status = NewsletterCampaign.Status.FAILED
            c.error_message = str(exc)[:1000]
            c.finished_at = timezone.now()
            c.save(update_fields=["status", "error_message", "finished_at"])
            _send_telegram(
                f"🔴 <b>Newsletter #{campaign_id}</b> — KLAIDA!\n"
                f"<code>{str(exc)[:300]}</code>\n"
                f"Išsiųsta: {c.sent_count}, klaidų: {c.failed_count}",
                dedup_key=f"newsletter_error_{campaign_id}",
                dedup_ttl=600,
            )
        except Exception:
            pass

    finally:
        try:
            lock.release()
        except Exception:
            pass

# @shared_task(bind=True, max_retries=0)
# def send_newsletter_task(
#     self,
#     *,
#     subject: str,
#     body: str,
#     exclude_user_ids: list[int] | None = None,
#     registration_sources: list[str] | None = None,
#     sender_user_id: int | None = None,
# ):
#     """
#     Рассылка plain-text newsletter всем подходящим юзерам.
#     Запускается из NewsletterSendView.
#     """
#     from django.contrib.auth import get_user_model
#     from django.core.mail import EmailMultiAlternatives
#     from email.utils import formataddr
#     from django.db.models import Q

#     User = get_user_model()

#     qs = User.objects.filter(is_active=True)

#     if exclude_user_ids:
#         qs = qs.exclude(id__in=exclude_user_ids)

#     # registration_sources фильтр
#     if registration_sources:
#         source_q = Q()
#         for src in registration_sources:
#             if src == "null":
#                 source_q |= Q(registration_source__isnull=True) | Q(registration_source="")
#             else:
#                 source_q |= Q(registration_source=src)
#         qs = qs.filter(source_q)

#     users = list(qs.values_list("id", "email", named=True))
#     total = len(users)

#     if total == 0:
#         logger.info("[NEWSLETTER] No recipients matched filters.")
#         return {"sent": 0, "total": 0, "errors": 0}

#     logger.info(
#         f"[NEWSLETTER START] total={total}, sources={registration_sources}, "
#         f"exclude={exclude_user_ids}, sender_user_id={sender_user_id}"
#     )

#     sent = 0
#     errors = 0

#     for u in users:
#         try:
#             msg = EmailMultiAlternatives(
#                 subject=subject.strip(),
#                 body=body,
#                 from_email=formataddr(("Denis iš DokSkeno", settings.DEFAULT_FROM_EMAIL)),
#                 to=[u.email],
#             )
#             try:
#                 msg.tags = ["newsletter"]
#                 msg.metadata = {"event": "newsletter", "user_id": u.id}
#             except Exception:
#                 pass

#             msg.send()
#             sent += 1
#         except Exception as e:
#             errors += 1
#             logger.exception(f"[NEWSLETTER ERROR] user_id={u.id}, email={u.email}: {e}")

#     logger.info(f"[NEWSLETTER DONE] sent={sent}, errors={errors}, total={total}")
#     return {"sent": sent, "total": total, "errors": errors}

# ────────────────────────────────────────────────────────────
# END ─── Dlia frontend newsletter ───
# ────────────────────────────────────────────────────────────




# ═══════════════════════════════════════════════════════════════════════════════
# WAybill scan
# ═══════════════════════════════════════════════════════════════════════════════

"""
waybill_tasks.py — Celery-задачи для обработки важтарашчей.

Упрощённый pipeline по сравнению с SF:
  normalize → enhanced OCR (Gemini 3.1 Lite) → extraction (KIE 2.5 Flash) → save → settle credits

Без: similarity check, duplicate check, pre-classify PDF, multi-doc split,
     truncated JSON repair, math validation, seller/buyer autocomplete.
"""
import json
import os
import time
import uuid
import logging
from decimal import Decimal

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import (
    ScannedWaybill,
    WaybillUploadSession,
    WaybillChunkedUpload,
    WAYBILL_CREDIT_COST,
)
from .models import CustomUser, CreditUsageLog

logger = logging.getLogger("docscanner_app")


# ============================================================
# Timing helpers
# ============================================================

def _t():
    return time.perf_counter()

def _log_t(label: str, t0: float):
    logger.info("[WAYBILL-TIME] %s: %.2fs", label, time.perf_counter() - t0)


# ============================================================
# Credit settlement
# ============================================================

@transaction.atomic
def settle_waybill_session_for_doc(doc_id: int):
    """Списание/освобождение кредитов для одного важтарашчиса."""
    doc = ScannedWaybill.objects.select_for_update().get(id=doc_id)

    if not doc.upload_session_id:
        return
    if doc.counted_in_session:
        return

    s = WaybillUploadSession.objects.select_for_update().get(id=doc.upload_session_id)
    u = CustomUser.objects.select_for_update().get(id=doc.user_id)

    cost = WAYBILL_CREDIT_COST

    # Архив-контейнер
    if doc.is_archive_container:
        s.pending_archives = max((s.pending_archives or 0) - 1, 0)

        if doc.status in ("rejected", "failed"):
            actual_children = ScannedWaybill.objects.filter(parent_document=doc).count()
            unrealized = max((doc.archive_file_count or 0) - actual_children, 0)
            release = cost * Decimal(unrealized)

            if release > 0:
                u.credits_reserved = max(
                    (u.credits_reserved or Decimal("0")) - release, Decimal("0"),
                )
                s.reserved_credits = max(
                    (s.reserved_credits or Decimal("0")) - release, Decimal("0"),
                )
                u.save(update_fields=["credits_reserved"])

        doc.counted_in_session = True
        s.save(update_fields=["pending_archives", "reserved_credits", "updated_at"])
        doc.save(update_fields=["counted_in_session"])
        return

    # Обычный документ
    s.processed_items = (s.processed_items or 0) + 1

    success = doc.status in ("completed", "exported")

    if success:
        s.done_items = (s.done_items or 0) + 1
        u.credits = (u.credits or Decimal("0")) - cost

        CreditUsageLog.objects.create(
            user=u,
            # scanned_document оставляем None — это waybill, не SF
            credits_used=cost,
            document_filename=doc.original_filename or '',
        )
    else:
        s.failed_items = (s.failed_items or 0) + 1

    u.credits_reserved = max((u.credits_reserved or Decimal("0")) - cost, Decimal("0"))
    s.reserved_credits = max((s.reserved_credits or Decimal("0")) - cost, Decimal("0"))
    doc.counted_in_session = True

    u.save(update_fields=["credits", "credits_reserved"])
    s.save(update_fields=["processed_items", "done_items", "failed_items", "reserved_credits", "updated_at"])
    doc.save(update_fields=["counted_in_session"])


# ============================================================
# Session lifecycle
# ============================================================

def maybe_finish_waybill_session_async(session_id):
    if not session_id:
        return
    finish_waybill_session_task.delay(str(session_id))


@shared_task
def finish_waybill_session_task(session_id: str):
    _maybe_finish_waybill_session(session_id)


@transaction.atomic
def _maybe_finish_waybill_session(session_id: str):
    s = WaybillUploadSession.objects.select_for_update().get(id=session_id)

    if s.stage != "processing":
        return

    pending = s.pending_archives or 0
    actual = s.actual_items or 0
    processed = s.processed_items or 0

    normal_done = (pending == 0 and actual > 0 and processed >= actual)
    empty_done = (pending == 0 and actual == 0)

    if normal_done or empty_done:
        s.stage = "done" if normal_done else "failed"
        s.finished_at = timezone.now()

        if s.reserved_credits > 0:
            u = CustomUser.objects.select_for_update().get(id=s.user_id)
            u.credits_reserved = max(
                (u.credits_reserved or Decimal("0")) - s.reserved_credits,
                Decimal("0"),
            )
            u.save(update_fields=["credits_reserved"])
            s.reserved_credits = Decimal("0")

        s.save(update_fields=["stage", "finished_at", "reserved_credits", "updated_at"])
        kick_next_waybill_session_task.delay(s.user_id)


@shared_task
def kick_next_waybill_session_task(user_id: int):
    maybe_start_next_waybill_session(user_id)


@transaction.atomic
def maybe_start_next_waybill_session(user_id: int):
    if WaybillUploadSession.objects.filter(user_id=user_id, stage="processing").exists():
        return

    nxt = (
        WaybillUploadSession.objects
        .select_for_update()
        .filter(user_id=user_id, stage="queued")
        .order_by("created_at")
        .first()
    )
    if not nxt:
        return

    nxt.stage = "processing"
    if not nxt.started_at:
        nxt.started_at = timezone.now()
    nxt.save(update_fields=["stage", "started_at", "updated_at"])

    start_waybill_session_processing.delay(str(nxt.id))


def _settle_and_finish_waybill(doc: ScannedWaybill):
    """Settle credits + check if session is done."""
    if not doc or not getattr(doc, "upload_session_id", None):
        return

    # Kontejnery — ne snimajem kredit, no obnovliajem session counter
    if doc.is_archive_container or doc.is_multi_doc_container:
        WaybillUploadSession.objects.filter(id=doc.upload_session_id).update(
            done_items=F("done_items") + 1,
            processed_items=F("processed_items") + 1,
        )
        maybe_finish_waybill_session_async(doc.upload_session_id)
        return

    try:
        settle_waybill_session_for_doc(doc.id)
    finally:
        maybe_finish_waybill_session_async(doc.upload_session_id)


# ============================================================
# Session start — запуск обработки всех pending документов
# ============================================================

@shared_task
def start_waybill_session_processing(session_id: str):
    to_process = []

    with transaction.atomic():
        s = WaybillUploadSession.objects.select_for_update().get(id=session_id)

        qs = (
            ScannedWaybill.objects
            .select_for_update()
            .filter(upload_session=s, status="pending")
            .only("id", "user_id")
        )
        docs = list(qs)

        if not docs:
            return

        doc_ids = [d.id for d in docs]
        total_cnt = len(doc_ids)
        arch_cnt = ScannedWaybill.objects.filter(id__in=doc_ids, is_archive_container=True).count()
        normal_cnt = total_cnt - arch_cnt

        ScannedWaybill.objects.filter(id__in=doc_ids).update(status="processing")

        if arch_cnt:
            WaybillUploadSession.objects.filter(id=s.id).update(
                pending_archives=F("pending_archives") + arch_cnt,
            )
        if normal_cnt:
            WaybillUploadSession.objects.filter(id=s.id).update(
                actual_items=F("actual_items") + normal_cnt,
            )

        to_process = [(d.user_id, d.id) for d in docs]

    for user_id, doc_id in to_process:
        process_waybill_task.delay(user_id, doc_id)


# ============================================================
# Главная задача — обработка одного важтарашчиса
# ============================================================

@shared_task(bind=True, soft_time_limit=300, time_limit=330, acks_late=True, reject_on_worker_lost=True)
def process_waybill_task(self, user_id, doc_id):
    """
    Pipeline:
      1. Read file
      2. Normalize (normalize_any)
      3. Handle archives
      4. Enhanced OCR (Gemini 3.1 Flash Lite)
      5. Field extraction (KIE Gemini 2.5 Flash)
      6. Save structured data
      7. Settle credits
    """
    from django.core.cache import cache

    # ── Guard: requeue protection ──
    attempt_key = f"wb_proc_attempt:{doc_id}"
    attempt = cache.get(attempt_key, 0)
    if attempt >= 1:
        cache.delete(attempt_key)
        logger.error("[WAYBILL-TASK] Requeued after hard kill, rejecting doc_id=%s", doc_id)
        try:
            doc = ScannedWaybill.objects.filter(pk=doc_id).first()
            if doc and doc.status == "processing":
                doc.status = "rejected"
                doc.error_message = "Operacija nutraukta: viršytas laiko limitas"
                try:
                    doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                except Exception:
                    pass
                doc.save(update_fields=["status", "error_message", "preview_url"])
                _settle_and_finish_waybill(doc)
        except Exception as e:
            logger.exception("[WAYBILL-TASK] Failed to reject requeued doc_id=%s: %s", doc_id, e)
        return
    cache.set(attempt_key, attempt + 1, timeout=600)

    total_start = _t()

    try:
        # ── 1. Load user & doc ──
        t0 = _t()
        user = CustomUser.objects.get(pk=user_id)
        doc = ScannedWaybill.objects.get(pk=doc_id)
        _log_t("Fetch user & doc", t0)

        file_path = doc.file.path
        original_filename = doc.original_filename
        logger.info("[WAYBILL-TASK] Starting doc_id=%s, file=%s", doc_id, original_filename)

        # ── 2. Read file ──
        t0 = _t()
        with open(file_path, 'rb') as f:
            file_bytes = f.read()
        _log_t("Read file", t0)

        # ── 3. Content type ──
        content_type = None
        low = file_path.lower()
        if low.endswith('.pdf'):
            content_type = 'application/pdf'
        elif low.endswith(('.jpg', '.jpeg')):
            content_type = 'image/jpeg'
        elif low.endswith('.png'):
            content_type = 'image/png'
        elif low.endswith('.webp'):
            content_type = 'image/webp'
        elif low.endswith(('.tif', '.tiff')):
            content_type = 'image/tiff'

        # ── 3.5. Multi-page PDF split ──
        if original_filename.lower().endswith('.pdf') or content_type == 'application/pdf':
            from .utils.waybill_extraction import split_pdf_to_pages

            t0 = _t()
            pages = split_pdf_to_pages(file_bytes, original_filename)
            _log_t("PDF page check", t0)

            if pages:
                logger.info("[WAYBILL-TASK] Multi-page PDF: %d pages, splitting", len(pages))

                # Pomeciajem parent kak multi-doc container
                doc.is_multi_doc_container = True
                doc.status = "completed"
                doc.error_message = ""
                doc.save(update_fields=["is_multi_doc_container", "status", "error_message"])

                # Sozdajem child dokumenty
                created_docs = []
                for i, page in enumerate(pages, start=1):
                    try:
                        new_doc = ScannedWaybill.objects.create(
                            user=user,
                            original_filename=page["original_filename"],
                            status="processing",
                            upload_session=doc.upload_session,
                            parent_document=doc,
                            source_pages=[i],
                        )
                        new_doc.file.save(page["filename"], ContentFile(page["data"]), save=True)
                        new_doc.refresh_from_db()
                        created_docs.append(new_doc.id)
                    except Exception as e:
                        logger.error("[WAYBILL-TASK] Failed to create page %d: %s", i, e)

                if not created_docs:
                    doc.status = "rejected"
                    doc.error_message = "Nepavyko sukurti dokumentų iš PDF puslapių"
                    doc.save(update_fields=["status", "error_message"])
                    _settle_and_finish_waybill(doc)
                    return

                # Obnovliajem session counter
                if doc.upload_session_id:
                    WaybillUploadSession.objects.filter(id=doc.upload_session_id).update(
                        actual_items=F("actual_items") + len(created_docs),
                    )

                # Parent ne snimam credit
                _settle_and_finish_waybill(doc)

                # Zapuskajem obrabotku kazhdoj stranicy
                for i, new_doc_id in enumerate(created_docs, start=1):
                    process_waybill_task.apply_async(
                        args=[user_id, new_doc_id],
                        countdown=i * 2,
                    )

                _log_t("TOTAL (multi-page PDF split)", total_start)
                return

        # ── 4. Normalize ──
        class FakeUpload:
            def __init__(self, name, content, ct):
                self.name = name
                self._content = content
                self.content_type = ct
                self._read = False
            def read(self):
                if not self._read:
                    self._read = True
                    return self._content
                return b''

        fake_file = FakeUpload(original_filename, file_bytes, content_type or "")

        t0 = _t()
        try:
            from .utils.file_converter import normalize_any, ArchiveLimitError
            normalized_result = normalize_any(fake_file)
            _log_t("Normalize", t0)
        except ArchiveLimitError as e:
            _log_t("Normalize failed (archive limit)", t0)
            doc.status = 'rejected'
            doc.error_message = str(e)
            doc.save(update_fields=['status', 'error_message'])
            _settle_and_finish_waybill(doc)
            return
        except ValueError as e:
            _log_t("Normalize failed (unsupported)", t0)
            doc.status = 'rejected'
            doc.error_message = f"Nepalaikomas failo formatas: {e}"
            doc.save(update_fields=['status', 'error_message'])
            _settle_and_finish_waybill(doc)
            return
        except Exception as e:
            _log_t("Normalize failed", t0)
            doc.status = 'rejected'
            doc.error_message = f"Klaida apdorojant failą: {e}"
            doc.save(update_fields=['status', 'error_message'])
            _settle_and_finish_waybill(doc)
            return

        # ── 5. Archive handling ──
        if isinstance(normalized_result, list):
            file_count = len(normalized_result)
            logger.info("[WAYBILL-TASK] Archive: %d files", file_count)

            archive_skipped_data = {}
            if normalized_result and '_archive_skipped' in normalized_result[0]:
                archive_skipped_data = normalized_result[0].pop('_archive_skipped', {})

            skipped_too_large = archive_skipped_data.get('too_large', [])
            skipped_unsupported = archive_skipped_data.get('unsupported', [])
            has_skipped = len(skipped_too_large) > 0 or len(skipped_unsupported) > 0

            if file_count == 0:
                doc.status = 'rejected'
                doc.error_message = "Archyve nerasta palaikomų failų"
                doc.save(update_fields=['status', 'error_message'])
                _settle_and_finish_waybill(doc)
                return

            # Удаляем архив
            if doc.file and os.path.exists(file_path):
                try:
                    doc.file.delete(save=False)
                except Exception:
                    pass
                if os.path.exists(file_path):
                    try:
                        os.remove(file_path)
                    except Exception:
                        pass

            doc.is_archive_container = True
            if has_skipped:
                doc.status = "rejected"
                error_parts = []
                if skipped_too_large:
                    error_parts.append(f"{len(skipped_too_large)} per didelių failų")
                if skipped_unsupported:
                    error_parts.append(f"{len(skipped_unsupported)} nepalaikomų failų")
                doc.error_message = "Praleista: " + "; ".join(error_parts)
            else:
                doc.status = "completed"
            doc.archive_file_count = file_count
            doc.save(update_fields=["is_archive_container", "archive_file_count", "status", "error_message"])

            # Создаём дочерние документы
            created_docs = []
            for i, nf in enumerate(normalized_result, start=1):
                try:
                    orig_name = nf.get('original_filename', f'file_{i}.bin')
                    new_ext = os.path.splitext(nf['filename'])[1]
                    base_name = os.path.splitext(orig_name)[0]
                    corrected_filename = f"{base_name}{new_ext}"

                    new_doc = ScannedWaybill.objects.create(
                        user=user,
                        original_filename=corrected_filename,
                        status='processing',
                        upload_session=doc.upload_session,
                        parent_document=doc,
                    )
                    new_doc.file.save(nf['filename'], ContentFile(nf['data']), save=True)
                    new_doc.refresh_from_db()
                    created_docs.append(new_doc.id)
                except Exception as e:
                    logger.error("[WAYBILL-TASK] Failed to create child %d: %s", i, e)

            if not created_docs:
                doc.status = "rejected"
                doc.error_message = "Nepavyko sukurti dokumentų iš archyvo"
                doc.save(update_fields=["status", "error_message"])
                _settle_and_finish_waybill(doc)
                return

            if doc.upload_session_id:
                WaybillUploadSession.objects.filter(id=doc.upload_session_id).update(
                    actual_items=F("actual_items") + len(created_docs),
                )

            _settle_and_finish_waybill(doc)

            for i, new_doc_id in enumerate(created_docs, start=1):
                process_waybill_task.apply_async(
                    args=[user_id, new_doc_id],
                    countdown=i * 2,
                )

            _log_t("TOTAL (archive)", total_start)
            return

        # ── 6. Single file ──
        normalized = normalized_result

        # Удаляем оригинал, сохраняем нормализованный
        t0 = _t()
        if doc.file and os.path.exists(file_path):
            try:
                doc.file.delete(save=False)
            except Exception:
                pass
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except Exception:
                    pass

        doc.file.save(normalized['filename'], ContentFile(normalized['data']), save=True)
        doc.refresh_from_db()
        _log_t("Save normalized", t0)

        file_path = doc.file.path
        data = normalized['data']
        preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"

        # # ── 7. Enhanced OCR ──
        # t0 = _t()
        # from .utils.waybill_extraction import get_waybill_ocr_text

        # ocr_text, ocr_err = get_waybill_ocr_text(data, doc.file.name)
        # _log_t("OCR (enhanced)", t0)

        # if ocr_err or not ocr_text:
        #     doc.status = 'rejected'
        #     doc.error_message = f"OCR klaida: {ocr_err or 'tuščias rezultatas'}"
        #     doc.preview_url = preview_url
        #     doc.save(update_fields=['status', 'error_message', 'preview_url'])
        #     _settle_and_finish_waybill(doc)
        #     _log_t("TOTAL (OCR failed)", total_start)
        #     return

        # # Сохраняем OCR-текст
        # doc.raw_text = ocr_text
        # doc.glued_raw_text = ocr_text
        # doc.preview_url = preview_url
        # doc.save(update_fields=['raw_text', 'glued_raw_text', 'preview_url'])

        # # ── 8. Field extraction (KIE Gemini) ──
        # t0 = _t()
        # from .utils.waybill_extraction import extract_waybill_fields

        # structured, raw_response, extract_err = extract_waybill_fields(ocr_text)
        # _log_t("Field extraction (KIE)", t0)

        # if extract_err or not structured:
        #     doc.status = 'rejected'
        #     doc.error_message = f"Duomenų išgavimo klaida: {extract_err or 'tuščias rezultatas'}"
        #     doc.gpt_raw_json = raw_response
        #     doc.preview_url = preview_url
        #     doc.save(update_fields=['status', 'error_message', 'gpt_raw_json', 'preview_url'])
        #     _settle_and_finish_waybill(doc)
        #     _log_t("TOTAL (extraction failed)", total_start)
        #     return

        # # netinkamas dokumentas
        # if structured.get("netinkamas_dokumentas"):
        #     doc.status = "rejected"
        #     doc.error_message = "Netinkamas dokumentas"
        #     doc.gpt_raw_json = raw_response
        #     doc.preview_url = preview_url
        #     doc.save(update_fields=["status", "error_message", "gpt_raw_json", "preview_url"])
        #     _settle_and_finish_waybill(doc)
        #     _log_t("TOTAL (netinkamas)", total_start)
        #     return

        # ── 7. Step 1: Main extraction ──
        from .utils.waybill_extraction import extract_waybill_main, verify_checkboxes, _apply_checkbox_results, update_scanned_waybill

        structured, raw_main, data_url, extract_err = extract_waybill_main(data, doc.file.name)

        if extract_err or not structured:
            doc.status = 'rejected'
            doc.error_message = f"Duomenų išgavimo klaida: {extract_err or 'tuščias rezultatas'}"
            doc.gpt_raw_json = raw_main
            doc.preview_url = preview_url
            doc.save(update_fields=['status', 'error_message', 'gpt_raw_json', 'preview_url'])
            _settle_and_finish_waybill(doc)
            return

        doc.raw_text = raw_main
        doc.preview_url = preview_url
        doc.save(update_fields=['raw_text', 'preview_url'])

        # ── 8. Netinkamas check ──
        if structured.get("netinkamas_dokumentas"):
            doc.status = "rejected"
            doc.error_message = "Netinkamas dokumentas"
            doc.gpt_raw_json = raw_main
            doc.save(update_fields=["status", "error_message", "gpt_raw_json"])
            _settle_and_finish_waybill(doc)
            return
        
        # ── 8b. Keli dokumentai check ──
        if structured.get("keli_dokumentai"):
            doc.status = "rejected"
            doc.error_message = "Keli dokumentai viename faile"
            doc.gpt_raw_json = raw_main
            doc.save(update_fields=["status", "error_message", "gpt_raw_json"])
            _settle_and_finish_waybill(doc)
            return

        # ── 9. Duplicate check (ПЕРЕД checkbox verification!) ──
        doc_number = structured.get("document_number")
        if doc_number and str(doc_number).strip():
            from .utils.waybill_extraction import is_waybill_duplicate
            if is_waybill_duplicate(user, doc_number, exclude_doc_id=doc.id):
                doc.status = "rejected"
                doc.error_message = "Dublikatas: dokumentas su tokiu numeriu jau buvo įkeltas"
                doc.gpt_raw_json = raw_main
                doc.save(update_fields=["status", "error_message", "gpt_raw_json"])
                _settle_and_finish_waybill(doc)
                return

        # ── 10. Step 2: Checkbox verification (только если не дубликат) ──
        checked, raw_checkboxes = verify_checkboxes(
            data_url=data_url, filename=doc.file.name, image_size=len(data),
        )
        if checked:
            structured = _apply_checkbox_results(structured, checked)
        doc.glued_raw_text = raw_checkboxes or ""
        doc.save(update_fields=['glued_raw_text'])

        # ── 11. Save structured data ──
        update_scanned_waybill(doc, structured, raw_main, raw_checkboxes, preview_url)
        _log_t("Save structured", t0)

        # ── 10. Preview optimization ──
        t0 = _t()
        try:
            from .utils.preview_optimizer import optimize_preview_for_document

            if doc.file and os.path.exists(doc.file.path):
                file_size = os.path.getsize(doc.file.path)
                if file_size > 150_000:
                    optimize_preview_for_document(doc)
                    doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                    doc.save(update_fields=['preview_url'])
        except Exception as e:
            logger.warning("[WAYBILL-TASK] Preview optimization failed: %s", e)
        _log_t("Optimize preview", t0)

        # ── 11. Settle credits ──
        t0 = _t()
        doc.refresh_from_db(fields=["id", "status", "upload_session_id"])
        if doc.upload_session_id:
            _settle_and_finish_waybill(doc)
        else:
            # legacy без session
            u = CustomUser.objects.get(pk=user_id)
            u.credits -= WAYBILL_CREDIT_COST
            u.save(update_fields=["credits"])
            CreditUsageLog.objects.create(
                user=u,
                credits_used=WAYBILL_CREDIT_COST,
                document_filename=doc.original_filename or '',
            )
        _log_t("Settle credits", t0)

        _log_t("TOTAL", total_start)

    except SoftTimeLimitExceeded:
        logger.error("[WAYBILL-TASK] Soft time limit exceeded for doc_id=%s", doc_id)
        try:
            doc = ScannedWaybill.objects.filter(pk=doc_id).first()
            if doc:
                doc.status = 'rejected'
                doc.error_message = "Operacija nutraukta: viršytas laiko limitas"
                try:
                    doc.preview_url = f"{settings.SITE_URL_BACKEND}/media/{doc.file.name}"
                except Exception:
                    pass
                doc.save(update_fields=['status', 'error_message', 'preview_url'])
                _settle_and_finish_waybill(doc)
        except Exception:
            pass
        _log_t("TOTAL (soft time limit)", total_start)

    except Exception as e:
        logger.exception("[WAYBILL-TASK] Error processing doc_id=%s", doc_id)
        try:
            doc = ScannedWaybill.objects.filter(pk=doc_id).first()
            if doc:
                doc.status = 'rejected'
                doc.error_message = "Dokumento apdorojimo klaida. Bandykite ištrinti ir įkelti pakartotinai"
                doc.save(update_fields=["status", "error_message"])
                _settle_and_finish_waybill(doc)
        except Exception:
            pass
        _log_t("TOTAL (exception)", total_start)

# ═══════════════════════════════════════════════════════════════════════════════
# END - Waybill scan
# ═══════════════════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════════════════
# Prerender novoj statji Wagtail
# ═══════════════════════════════════════════════════════════════════════════════
import subprocess
import shutil
from pathlib import Path
from celery import shared_task

FRONTEND_DIR = Path("/home/season/DocScanner/frontend")
DIST_DIR = FRONTEND_DIR / "dist"


NODE_BIN = "/home/season/.nvm/versions/node/v22.11.0/bin/node"

@shared_task(queue="prerender")
def prerender_route_task(route: str):
    subprocess.run([NODE_BIN, "prerender-one.mjs", route], cwd=str(FRONTEND_DIR), timeout=120, check=False)
    subprocess.run([NODE_BIN, "gen-sitemap.mjs"], cwd=str(FRONTEND_DIR), timeout=60, check=False)


@shared_task(queue="prerender")
def remove_prerender_task(route: str):
    target = DIST_DIR / route.strip("/")
    if DIST_DIR in target.parents:
        shutil.rmtree(target, ignore_errors=True)
    subprocess.run([NODE_BIN, "gen-sitemap.mjs"], cwd=str(FRONTEND_DIR), timeout=60, check=False)

# ═══════════════════════════════════════════════════════════════════════════════
# END - Prerender novoj statji Wagtail
# ═══════════════════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════════════════
# IT nusidevejimo Celery Beat
# ═══════════════════════════════════════════════════════════════════════════════

@shared_task(name="fixed_assets.notify_depreciation_errors")
def notify_depreciation_errors_task(period, stats, errors):
    """Telegram pranešimas darbo metu, ne naktį."""
    import requests
    from django.conf import settings

    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")
    chat_id = getattr(settings, "TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return "no telegram config"

    text = (
        f"IT nusidėvėjimas {period}\n"
        f"Užregistruota: {stats['registered']}\n"
        f"Praleista: {stats['skipped']}\n"
        f"Klaidų: {stats['errors']}\n\n"
        + "\n".join(errors[:15])
    )

    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000]},
            timeout=15,
        )
    except Exception as e:
        logger.warning("[AutoDepreciation] Telegram failed: %s", e)

    return "sent"


@shared_task(name="fixed_assets.register_monthly_depreciation")
def register_monthly_depreciation_task():
    import datetime

    from django.utils import timezone
    from .models import CompanyProfile
    from .ilgalaikis_turtas.constants import FixedAssetStatus
    from .ilgalaikis_turtas.depreciation import (
        add_months,
        calculate_period,
        month_start,
        register_period,
    )

    today = timezone.localdate()
    period = add_months(month_start(today), -1)
    stats = {"registered": 0, "skipped": 0, "errors": 0}
    errors = []

    companies = (
        CompanyProfile.objects
        .filter(
            fixed_assets__status=FixedAssetStatus.ACTIVE,
            fixed_assets__operation_start_date__isnull=False,
        )
        .select_related("user")
        .distinct()
    )

    for cp in companies:
        try:
            result = calculate_period(cp, period)

            if result["registered"] or not result["rows"]:
                stats["skipped"] += 1
                continue

            if result["errors"]:
                stats["errors"] += 1
                errors.append(f"{cp.name}: {result['errors'][0]}")
                continue

            entry = register_period(cp, period, cp.user)
            stats["registered"] += 1
            logger.info(
                "[AutoDepreciation] company_profile=%s period=%s je=%s total=%s",
                cp.pk, period, entry.pk, entry.total_debit,
            )
        except Exception as e:
            stats["errors"] += 1
            errors.append(f"{cp.name}: {e}")
            logger.exception("[AutoDepreciation] company_profile=%s failed", cp.pk)

    logger.info("[AutoDepreciation] period=%s done %s", period, stats)

    if errors:
        eta = timezone.make_aware(
            datetime.datetime.combine(today, datetime.time(9, 0)),
            timezone.get_current_timezone(),
        )
        if eta < timezone.now():
            eta = timezone.now()

        notify_depreciation_errors_task.apply_async(
            args=[period.strftime("%Y-%m"), stats, errors],
            eta=eta,
        )

    return stats

# ═══════════════════════════════════════════════════════════════════════════════
# END - IT nusidevejimo Celery Beat
# ═══════════════════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════════════════
# VAT cache cleanup
# ═══════════════════════════════════════════════════════════════════════════════

@shared_task(name="docscanner_app.tasks.cleanup_vat_check_cache")
def cleanup_vat_check_cache():
    """Удаляет записи VIES-кэша старше 7 дней (TTL всё равно 24ч/6ч)."""
    from .models import VatCheckCache
    cutoff = timezone.now() - timedelta(days=7)
    deleted, _ = VatCheckCache.objects.filter(checked_at__lt=cutoff).delete()
    logger.info("[VAT-CACHE] Cleanup: deleted %d rows older than %s", deleted, cutoff)
    return {"deleted": deleted}


# ═══════════════════════════════════════════════════════════════════════════════
# END - VAT cache cleanup
# ═══════════════════════════════════════════════════════════════════════════════

# DU modulio užduotys (įdėtuose moduliuose - Celery jų automatiškai neranda)
from .payroll.roster.tasks import auto_draft_rosters, generate_roster_task  # noqa: E402,F401
from .payroll.declarations.tasks import poll_submitted_declarations, remind_due_declarations  # noqa: E402,F401
from .payroll.form_versions import check_sodra_form_versions  # noqa: E402,F401


# ═══════════════════════════════════════════════════════════════════════════════
# DU perejimas tasks - obrabotka failov
# ═══════════════════════════════════════════════════════════════════════════════
@shared_task(soft_time_limit=900)
def analyze_migration_task(migration_id):
    from docscanner_app.payroll.migration.services import run_analyze_job
    run_analyze_job(migration_id)

# ═══════════════════════════════════════════════════════════════════════════════
# END - DU perejimas tasks - obrabotka failov
# ═══════════════════════════════════════════════════════════════════════════════

# ============================================================
# Shopify integration
# ============================================================

from .shopify_integration.tasks import shopify_sync_task  # noqa

# ============================================================
# END - Shopify integration
# ============================================================