import json
import re
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers, status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from ..models import CompanyProfile, InvoiceSeries
from . import importer, recalc
from .client import SHOP_RE, ShopifyAuthError, ShopifyError, install_store, verify_session_token, verify_webhook
from .models import ShopifyDocument, ShopifyPrivacyRequest, ShopifyStore, ShopifySync
from .tasks import shopify_sync_task

logger = logging.getLogger("docscanner_app")

LINK_SALT = "shopify-link"
LINK_MAX_AGE = 30 * 60
HISTORY_PAGE = 20


class ShopifyStoreSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company_profile.name", read_only=True, default="")
    company_vat_code = serializers.CharField(source="company_profile.vat_code", read_only=True, default="")
    review_count = serializers.SerializerMethodField()
    created_count = serializers.SerializerMethodField()

    class Meta:
        model = ShopifyStore
        fields = [
            "id", "shop_domain", "is_installed", "company_profile", "company_name", "linked_at",
            "import_from", "sf_series", "credit_series", "vat_payer_mode", "vat_payer_until",
            "former_vat_code", "vat_country_source", "oss_enabled", "buyer_vat_attribute",
            "last_sync_at", "review_count", "company_vat_code", "created_count",
        ]
        read_only_fields = ["id", "shop_domain", "is_installed", "company_profile", "linked_at", "last_sync_at"]

    def get_review_count(self, obj):
        return obj.documents.filter(company_profile_id=obj.company_profile_id, status="review").count()

    def get_created_count(self, obj):
        return obj.documents.filter(company_profile_id=obj.company_profile_id, status="created").count()

    def validate_former_vat_code(self, value):
        code = re.sub(r"[\s.-]", "", value).upper()
        if not code:
            return ""
        if re.fullmatch(r"\d{9}|\d{12}", code):
            code = f"LT{code}"
        if not re.fullmatch(r"LT(\d{9}|\d{12})|(?!LT)[A-Z]{2}[0-9A-Z]{2,13}", code):
            raise serializers.ValidationError("Neteisingas PVM kodas. Turi būti LT ir 9 arba 12 skaitmenų")
        return code

    def _check_series(self, value, types):
        if value and not InvoiceSeries.objects.filter(
            user=self.instance.user, company_profile_id=self.instance.company_profile_id,
            prefix=value, invoice_type__in=types, is_active=True,
        ).exists():
            raise serializers.ValidationError("Tokios serijos nėra")
        return value

    def validate_sf_series(self, value):
        return self._check_series(value, ["pvm_saskaita", "saskaita"])

    def validate_credit_series(self, value):
        return self._check_series(value, ["kreditine"])

    def validate(self, attrs):
        for name, value in attrs.items():
            setattr(self.instance, name, value)
        problem = importer.settings_error(self.instance)
        self.instance.refresh_from_db()
        if problem and problem[0]:
            raise serializers.ValidationError({problem[0]: [problem[1]]})
        return attrs

    def update(self, instance, validated_data):
        # Paankstinus datą reikia iš naujo peržiūrėti ir senesnius užsakymus
        if "import_from" in validated_data and validated_data["import_from"] != instance.import_from:
            instance.scan_from = None
        return super().update(instance, validated_data)


SYNC_ALIVE = timedelta(minutes=15)


class ShopifySyncSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    def get_status(self, obj):
        # Procesas nutrūko (pvz. perkrautas serveris) ir nebeatsinaujina
        if obj.status in ("queued", "processing") and obj.updated_at < timezone.now() - SYNC_ALIVE:
            return "failed"
        return obj.status

    class Meta:
        model = ShopifySync
        fields = [
            "id", "mode", "status", "details", "date_from", "date_to", "since", "total", "processed",
            "created_count", "credit_count", "existing_count", "review_count",
            "credits_used", "error", "created_at", "finished_at",
        ]


class ShopifyDocumentSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.full_number", read_only=True, default="")

    class Meta:
        model = ShopifyDocument
        fields = [
            "id", "kind", "order_name", "status", "reason", "warnings",
            "invoice", "invoice_number", "updated_at",
        ]


def _user_store(request, pk):
    return get_object_or_404(
        ShopifyStore.objects.select_related("company_profile", "user"),
        pk=pk, user=request.user, company_profile__isnull=False,
    )


def _period(data):
    """(date_from, date_to, klaida). Abi datos neprivalomos."""
    out = []
    for name in ("date_from", "date_to"):
        raw = data.get(name) or ""
        try:
            value = parse_date(raw)
        except ValueError:
            value = None
        if raw and value is None:
            return None, None, "Neteisinga data"
        out.append(value)
    if out[0] and out[1] and out[0] > out[1]:
        return None, None, "Laikotarpio pradžia vėlesnė už pabaigą"
    return out[0], out[1], ""


def _settings_problem(store):
    problem = importer.settings_error(store)
    if problem:
        return Response(
            {"detail": f"Pataisykite Shopify nustatymus. {problem[1]}"}, status=status.HTTP_400_BAD_REQUEST,
        )
    return None


def _shopify_error(e):
    return Response({"detail": str(e)}, status=status.HTTP_502_BAD_GATEWAY)


# ── Programėlė Shopify lange ────────────────────────────────

@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def app_session(request):
    """Kviečia programėlė Shopify lange. Grąžina būseną ir nuorodą susieti su DokSkenu."""
    header = request.headers.get("Authorization", "")
    token = header.removeprefix("Bearer ").strip()
    try:
        shop = verify_session_token(token)
        store = install_store(shop, token)
    except ShopifyAuthError as e:
        return Response({"detail": str(e)}, status=status.HTTP_401_UNAUTHORIZED)
    except ShopifyError as e:
        return _shopify_error(e)

    linked = store.user_id is not None and store.company_profile_id is not None
    return Response({
        "shop": shop,
        "linked": linked,
        "company_name": store.company_profile.name if linked else "",
        "last_sync_at": store.last_sync_at,
        "link_url": "" if linked else (
            f"{settings.SHOPIFY_FRONTEND_URL}/integracijos/shopify?token={signing.dumps(shop, salt=LINK_SALT)}"
        ),
        "app_url": f"{settings.SHOPIFY_FRONTEND_URL}/integracijos/shopify",
    })


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def link_store(request):
    """GET ?token= - kokia parduotuvė siejama. POST {token, company_profile_id, import_from} - susieti."""
    data = request.query_params if request.method == "GET" else request.data
    try:
        shop = signing.loads(data.get("token") or "", salt=LINK_SALT, max_age=LINK_MAX_AGE)
    except signing.BadSignature:
        return Response(
            {"detail": "Nuoroda nebegalioja. Atidarykite DokSkeno programėlę Shopify ir bandykite dar kartą"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if request.method == "GET":
        return Response({"shop": shop})

    profile = get_object_or_404(
        CompanyProfile, pk=data.get("company_profile_id"), user=request.user, archived_at__isnull=True,
    )
    import_from = parse_date(data.get("import_from") or "") or timezone.localdate()

    with transaction.atomic():
        store = get_object_or_404(
            ShopifyStore.objects.select_for_update(), shop_domain=shop, is_installed=True,
        )
        if store.user_id and store.user_id != request.user.id:
            return Response(
                {"detail": "Ši parduotuvė jau susieta su kita DokSkeno paskyra"},
                status=status.HTTP_409_CONFLICT,
            )
        store.user = request.user
        store.company_profile = profile
        store.linked_at = timezone.now()
        store.import_from = import_from
        store.scan_from = None
        store.save()
    return Response(ShopifyStoreSerializer(store).data, status=status.HTTP_201_CREATED)


# ── DokSkeno pusė ───────────────────────────────────────────

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def store_list(request):
    qs = ShopifyStore.objects.filter(user=request.user, company_profile__isnull=False)
    active_id = getattr(request.user, "active_company_profile_id", None)
    if active_id:
        qs = qs.filter(company_profile_id=active_id)
    return Response(ShopifyStoreSerializer(qs.select_related("company_profile"), many=True).data)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def store_detail(request, pk):
    store = _user_store(request, pk)
    if request.method == "DELETE":
        # Dokumentų istorija lieka, kad vėl susiejus neatsirastų dublių
        store.user = None
        store.company_profile = None
        store.linked_at = None
        store.save(update_fields=["user", "company_profile", "linked_at", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)

    ser = ShopifyStoreSerializer(store, data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    ser.save()
    return Response(ser.data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def sync_preview(request, pk):
    """?date_from=&date_to= - kiek naujų dokumentų, kiek kainuos ir ar užteks kreditų."""
    store = _user_store(request, pk)
    date_from, date_to, error = _period(request.query_params)
    if error:
        return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
    if problem := _settings_problem(store):
        return problem
    try:
        events = importer.discover(store, date_from, date_to)
    except ShopifyError as e:
        return _shopify_error(e)

    request.user.refresh_from_db(fields=["credits", "credits_reserved"])
    available = max(importer.available_credits(request.user), Decimal("0"))
    cost = importer.CREDIT_COST * len(events)
    limit = timezone.localdate() - timedelta(days=importer.SHOPIFY_HISTORY_DAYS)
    since = date_from or (store.last_sync_at.date() if store.last_sync_at else store.import_from)
    return Response({
        "date_from": date_from,
        "date_to": date_to,
        "orders": sum(e["kind"] == "order" for e in events),
        "refunds": sum(e["kind"] == "refund" for e in events),
        "review": sum(e["review"] for e in events),
        "credit_cost": importer.CREDIT_COST,
        "credits_needed": cost,
        "credits_available": available,
        "enough": available >= cost,
        "affordable": min(int(available // importer.CREDIT_COST), len(events)),
        # Dalies senų užsakymų Shopify galėjo nebeparodyti
        "history_warning": bool(since and since < limit and not store.can_read_all_orders),
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def recalc_preview(request, pk):
    """?date_from=&date_to= - kiek sukurtų sąskaitų bus perskaičiuota pagal naujus nustatymus."""
    store = _user_store(request, pk)
    date_from, date_to, error = _period(request.query_params)
    if error:
        return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
    if problem := _settings_problem(store):
        return problem
    return Response(recalc.preview(store, date_from, date_to))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def sync_start(request, pk):
    """POST {date_from?, date_to?, max_documents?} - paleidžia importą."""
    if problem := _settings_problem(_user_store(request, pk)):
        return problem
    date_from, date_to, error = _period(request.data)
    if error:
        return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
    mode = "recalc" if request.data.get("mode") == "recalc" else "import"
    raw = request.data.get("max_documents")
    try:
        max_documents = int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        max_documents = 0
    if max_documents is not None and max_documents < 1:
        return Response({"detail": "Neteisingas dokumentų skaičius"}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        store = get_object_or_404(
            ShopifyStore.objects.select_for_update(),
            pk=pk, user=request.user, company_profile__isnull=False,
        )
        request.user.refresh_from_db(fields=["credits", "credits_reserved"])
        if mode == "import" and importer.available_credits(request.user) < importer.CREDIT_COST:
            return Response(
                {"error": "no_credits", "detail": "Nepakanka kreditų"},
                status=status.HTTP_402_PAYMENT_REQUIRED,
            )
        alive = timezone.now() - SYNC_ALIVE
        if store.syncs.filter(status__in=["queued", "processing"], updated_at__gte=alive).exists():
            return Response(
                {"detail": "Sinchronizavimas jau vyksta"}, status=status.HTTP_409_CONFLICT,
            )
        sync = ShopifySync.objects.create(
            store=store, user=request.user, date_from=date_from, date_to=date_to,
            max_documents=max_documents, mode=mode,
            include_exported=request.data.get("include_exported") is True,
        )
        transaction.on_commit(lambda: shopify_sync_task.delay(sync.id))
    return Response(ShopifySyncSerializer(sync).data, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def sync_status(request, pk, sync_id):
    sync = get_object_or_404(ShopifySync, pk=sync_id, store_id=pk, user=request.user)
    return Response(ShopifySyncSerializer(sync).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def sync_list(request, pk):
    """?offset= - sinchronizavimo istorija, naujausi viršuje."""
    store = _user_store(request, pk)
    try:
        offset = max(int(request.query_params.get("offset") or 0), 0)
    except ValueError:
        offset = 0
    rows = list(store.syncs.filter(user=request.user)[offset:offset + HISTORY_PAGE + 1])
    return Response({
        "results": ShopifySyncSerializer(rows[:HISTORY_PAGE], many=True).data,
        "has_more": len(rows) > HISTORY_PAGE,
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def document_list(request, pk):
    """?status=review - ką reikia patikrinti."""
    store = _user_store(request, pk)
    qs = store.documents.filter(company_profile_id=store.company_profile_id).select_related("invoice")
    if request.query_params.get("status"):
        qs = qs.filter(status=request.query_params["status"])
    return Response(ShopifyDocumentSerializer(qs.order_by("-updated_at")[:200], many=True).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def document_skip(request, pk, doc_id):
    """Vartotojas dokumentą sutvarkė pats - daugiau jo nesiūlome."""
    store = _user_store(request, pk)
    doc = get_object_or_404(
        store.documents, pk=doc_id, company_profile_id=store.company_profile_id,
        status__in=["review", "waiting"],
    )
    doc.status = "skipped"
    doc.save(update_fields=["status", "updated_at"])
    return Response(ShopifyDocumentSerializer(doc).data)


# ── Shopify webhook: pašalinimas ir GDPR ────────────────────

@csrf_exempt
@require_POST
def webhook(request):
    if not verify_webhook(request.body, request.headers.get("X-Shopify-Hmac-Sha256")):
        return HttpResponse(status=401)

    topic = request.headers.get("X-Shopify-Topic", "")
    shop = request.headers.get("X-Shopify-Shop-Domain", "")
    if not SHOP_RE.match(shop):
        return HttpResponse(status=200)

    if topic == "app/uninstalled":
        ShopifyStore.objects.filter(shop_domain=shop).update(
            is_installed=False, uninstalled_at=timezone.now(), access_token_encrypted="",
            refresh_token_encrypted="", token_expires_at=None,
        )
    elif topic in ("customers/data_request", "customers/redact", "shop/redact"):
        ShopifyPrivacyRequest.objects.create(
            topic=topic, shop_domain=shop, payload=json.loads(request.body or b"{}"),
            handled_at=timezone.now() if topic == "shop/redact" else None,
        )
        if topic == "shop/redact":
            # Prieigos ištrinamos, išrašytos sąskaitos lieka įmonės apskaitoje
            ShopifyStore.objects.filter(shop_domain=shop, is_installed=False).update(
                access_token_encrypted="", refresh_token_encrypted="",
            )
        logger.warning("[Shopify] privacy request %s from %s", topic, shop)
    return HttpResponse(status=200)
