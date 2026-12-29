import json
import re
import logging
import secrets
import time
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers, status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from ..models import CompanyProfile, InvoiceSeries
from ..services.encryption import decrypt_value, encrypt_value
from . import etsy, importer, recalc, woo
from .client import (
    SHOP_RE, ShopifyAuthError, ShopifyError, install_store, store_app, verify_session_token, verify_webhook,
)
from .models import ShopifyDocument, ShopifyPrivacyRequest, ShopifyStore, ShopifySync, WooConnect
from .tasks import shopify_sync_task

logger = logging.getLogger("docscanner_app")

LINK_CODE_CHARS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"     # be panašių 0/O ir 1/I
LINK_CODE_AGE = timedelta(minutes=15)
LINK_ATTEMPTS = 10                                       # neteisingų kodų per 15 min.
HISTORY_PAGE = 20


class ShopifyStoreSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company_profile.name", read_only=True, default="")
    company_vat_code = serializers.CharField(source="company_profile.vat_code", read_only=True, default="")
    review_count = serializers.SerializerMethodField()
    created_count = serializers.SerializerMethodField()

    class Meta:
        model = ShopifyStore
        fields = [
            "id", "platform", "title", "shop_domain", "is_installed", "company_profile", "company_name", "linked_at",
            "import_from", "sf_series", "credit_series", "invoice_language", "vat_payer_mode", "vat_payer_until",
            "former_vat_code", "vat_country_source", "use_shop_vat", "oss_enabled",
            "last_sync_at", "review_count", "company_vat_code", "created_count",
        ]
        read_only_fields = ["id", "platform", "title", "shop_domain", "is_installed", "company_profile", "linked_at", "last_sync_at"]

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
            {"detail": store.branded(f"Pataisykite Shopify nustatymus. {problem[1]}")}, status=status.HTTP_400_BAD_REQUEST,
        )
    return None


def _shopify_error(e):
    return Response({"detail": str(e)}, status=status.HTTP_502_BAD_GATEWAY)


# ── Programėlė Shopify lange ────────────────────────────────

@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def app_session(request):
    """Kviečia programėlė Shopify lange. Grąžina būseną ir kodą, kurį vartotojas įveda DokSkene."""
    header = request.headers.get("Authorization", "")
    token = header.removeprefix("Bearer ").strip()
    try:
        shop, api_key = verify_session_token(token)
        store = install_store(shop, token, api_key)
    except ShopifyAuthError as e:
        return Response({"detail": str(e)}, status=status.HTTP_401_UNAUTHORIZED)
    except ShopifyError as e:
        return _shopify_error(e)

    linked = store.user_id is not None and store.company_profile_id is not None
    data = {
        "shop": shop,
        "linked": linked,
        "company_name": store.company_profile.name if linked else "",
        "last_sync_at": store.last_sync_at,
        "app_url": f"{settings.SHOPIFY_FRONTEND_URL}/integracijos/shopify",
    }
    if not linked:
        store = _issue_link_code(store.pk)
        data["code"] = f"{store.link_code[:4]}-{store.link_code[4:]}"
        data["code_expires_at"] = store.link_code_expires_at
    return Response(data)


@transaction.atomic
def _issue_link_code(store_id):
    """Galiojantis kodas nekeičiamas, kad vartotojas spėtų jį įvesti."""
    store = ShopifyStore.objects.select_for_update().get(pk=store_id)
    now = timezone.now()
    if not store.link_code or store.link_code_expires_at < now + timedelta(minutes=1):
        store.link_code = "".join(secrets.choice(LINK_CODE_CHARS) for _ in range(8))
        store.link_code_expires_at = now + LINK_CODE_AGE
        store.save(update_fields=["link_code", "link_code_expires_at", "updated_at"])
    return store


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def link_store(request):
    """{code, company_profile_id, import_from} - susieja parduotuvę pagal programėlėje rodomą kodą."""
    attempts_key = f"shopify-link-attempts:{request.user.id}"
    attempts = cache.get(attempts_key, 0)
    if attempts >= LINK_ATTEMPTS:
        return Response(
            {"detail": "Per daug bandymų. Pabandykite po 15 minučių"}, status=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    data = request.data
    profile = get_object_or_404(
        CompanyProfile, pk=data.get("company_profile_id"), user=request.user, archived_at__isnull=True,
    )
    import_from = parse_date(data.get("import_from") or "") or timezone.localdate()
    code = re.sub(r"[\s-]", "", str(data.get("code") or "")).upper()

    with transaction.atomic():
        store = ShopifyStore.objects.select_for_update().filter(
            link_code=code, link_code_expires_at__gt=timezone.now(), is_installed=True,
        ).first() if code else None
        if store is None:
            cache.set(attempts_key, attempts + 1, int(LINK_CODE_AGE.total_seconds()))
            return Response(
                {"code": ["Kodas neteisingas arba nebegalioja. Naują kodą rasite programėlėje Shopify"]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        store.user = request.user
        store.company_profile = profile
        store.linked_at = timezone.now()
        store.import_from = import_from
        store.scan_from = None
        store.link_code = store.link_code_expires_at = None
        store.save()
    return Response(ShopifyStoreSerializer(store).data, status=status.HTTP_201_CREATED)


# ── DokSkeno pusė ───────────────────────────────────────────

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def store_list(request):
    """?platform=etsy arba woo, kitaip Shopify."""
    platform = request.query_params.get("platform")
    platform = platform if platform in ("etsy", "woo") else "shopify"
    qs = ShopifyStore.objects.filter(user=request.user, company_profile__isnull=False, platform=platform)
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
        store.etsy_orders.all().delete()
        store.user = None
        store.company_profile = None
        store.linked_at = None
        if store.is_woo:
            store.access_token_encrypted = store.refresh_token_encrypted = ""
        store.save(update_fields=[
            "user", "company_profile", "linked_at", "access_token_encrypted", "refresh_token_encrypted", "updated_at",
        ])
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
    store.deadline = time.monotonic() + woo.PREVIEW_LIMIT       # vartotojas laukia atsakymo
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
        "additions": sum(e["kind"] == "edit" for e in events),
        "review": sum(e["review"] for e in events),
        # Šiems užsakymams sąskaitą jau išrašė parduotuvės įskiepis
        "shop_invoices": sum(e["kind"] == "order" and bool(e["shop_invoice"]) for e in events),
        **importer.vat_mismatch(store, events),
        "credit_cost": importer.CREDIT_COST,
        "credits_needed": cost,
        "credits_available": available,
        "enough": available >= cost,
        "affordable": min(int(available // importer.CREDIT_COST), len(events)),
        # Dalies senų užsakymų Shopify galėjo nebeparodyti
        "history_warning": bool(
            store.platform == "shopify" and since and since < limit and not store.can_read_all_orders
        ),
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


# ── Etsy: parduotuvė ir jos failai ──────────────────────────

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def etsy_create(request):
    """{title, company_profile_id} - nauja Etsy parduotuvė arba anksčiau pašalintos grąžinimas."""
    title = " ".join(str(request.data.get("title") or "").split())
    if not title or len(title) > 100:
        return Response({"title": ["Įrašykite parduotuvės pavadinimą"]}, status=status.HTTP_400_BAD_REQUEST)
    profile = get_object_or_404(
        CompanyProfile, pk=request.data.get("company_profile_id"), user=request.user, archived_at__isnull=True,
    )
    with transaction.atomic():
        # Etsy pavadinimai didžiųjų ir mažųjų raidžių neskiria
        store, _created = ShopifyStore.objects.select_for_update().get_or_create(
            shop_domain=f"etsy:{profile.id}:{title.lower()}",
            defaults={"platform": "etsy", "title": title},
        )
        if store.user_id is not None:
            return Response({"title": ["Tokia parduotuvė jau pridėta"]}, status=status.HTTP_400_BAD_REQUEST)
        store.user, store.company_profile, store.title = request.user, profile, title
        store.linked_at = timezone.now()
        store.save()
    return Response(ShopifyStoreSerializer(store).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@parser_classes([MultiPartParser])
@permission_classes([IsAuthenticated])
def etsy_upload(request, pk):
    """files - Orders, Order Items ir mėnesio ataskaitos. Sąskaitos čia dar nekuriamos."""
    store = _user_store(request, pk)
    if not store.is_etsy:
        return Response(status=status.HTTP_404_NOT_FOUND)
    files = request.FILES.getlist("files")
    if sum(f.size for f in files) > etsy.MAX_SIZE:
        return Response({"detail": "Failai per dideli, iš viso galima iki 15 MB"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        return Response(etsy.load_files(store, [(f.name, f.read()) for f in files[:etsy.MAX_FILES + 1]]))
    except etsy.EtsyFileError as e:
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ── WooCommerce: prijungimas ────────────────────────────────

WOO_CONNECT_AGE = timedelta(minutes=30)


def _woo_error(e):
    return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)


def _woo_link(request, profile, base, import_from, key, secret):
    """Patikrina raktus ir susieja parduotuvę. Ta pati parduotuvė atgauna savo istoriją, todėl dublių nebus."""
    mode = woo.check_keys(base, key, secret)
    with transaction.atomic():
        store, created = ShopifyStore.objects.select_for_update().get_or_create(
            shop_domain=f"woo:{base}", defaults={"platform": "woo", "title": base[:100]},
        )
        if store.user_id is not None and (store.user_id != request.user.id or store.company_profile_id != profile.id):
            raise woo.WooError(
                f"Ši parduotuvė jau prijungta prie įmonės {store.company_profile.name}. Pirmiausia ją ten pašalinkite"
                if store.user_id == request.user.id and store.company_profile
                else "Ši parduotuvė jau prijungta prie kitos DokSkeno paskyros"
            )
        if store.user_id is None:
            store.import_from, store.linked_at, store.scan_from = import_from, timezone.now(), None
        store.user, store.company_profile = request.user, profile
        store.access_token_encrypted, store.refresh_token_encrypted = encrypt_value(key), encrypt_value(secret)
        store.scopes, store.is_installed = mode, True
        store.save()
    return Response(ShopifyStoreSerializer(store).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def woo_connect(request):
    """
    {url, company_profile_id, import_from, consumer_key?, consumer_secret?}
    Su raktais prijungia iš karto, be jų grąžina adresą, kuriame parduotuvės savininkas suteikia prieigą.
    """
    attempts_key = f"woo-connect-attempts:{request.user.id}"
    attempts = cache.get(attempts_key, 0)
    if attempts >= LINK_ATTEMPTS * 2:
        return Response(
            {"detail": "Per daug bandymų. Pabandykite po 15 minučių"}, status=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    cache.set(attempts_key, attempts + 1, int(LINK_CODE_AGE.total_seconds()))

    data = request.data
    profile = get_object_or_404(
        CompanyProfile, pk=data.get("company_profile_id"), user=request.user, archived_at__isnull=True,
    )
    try:
        import_from = parse_date(str(data.get("import_from") or "")) or timezone.localdate()
    except ValueError:
        return Response({"detail": "Neteisinga data"}, status=status.HTTP_400_BAD_REQUEST)
    key, secret = (str(data.get(n) or "").strip() for n in ("consumer_key", "consumer_secret"))
    try:
        base = woo.find_store(data.get("url"))
        if len(base) > 240:
            raise woo.WooError("Per ilgas parduotuvės adresas")
        if key or secret:
            return _woo_link(request, profile, base, import_from, key, secret)
    except ShopifyError as e:
        return _woo_error(e)

    WooConnect.objects.filter(created_at__lt=timezone.now() - WOO_CONNECT_AGE).delete()
    WooConnect.objects.filter(user=request.user).delete()
    pending = WooConnect.objects.create(
        token=secrets.token_hex(24), user=request.user, company_profile=profile, base=base, import_from=import_from,
    )
    site = settings.SHOPIFY_FRONTEND_URL.rstrip("/")
    query = urlencode({
        "app_name": "DokSkenas", "scope": "read", "user_id": pending.token,
        "return_url": f"{site}/integracijos/woocommerce",
        "callback_url": f"{site}{request.path.replace('/woo/connect/', '/woo/callback/')}",
    })
    return Response({"authorize_url": f"https://{base}/wc-auth/v1/authorize?{query}"})


@csrf_exempt
@require_POST
def woo_callback(request):
    """
    Raktus atsiunčia pati parduotuvė. Jei atsakymas ne 200, WooCommerce juos iš karto ištrina.
    Kam jie priklauso, žinome tik iš vienkartinio kodo, todėl siuntėju nepasitikime: raktus dar tikrina woo_finish.
    """
    try:
        data = json.loads(request.body[:10_000])
        token, key, secret = (str(data[n]) for n in ("user_id", "consumer_key", "consumer_secret"))
    except (ValueError, KeyError, TypeError):
        return HttpResponse(status=400)
    with transaction.atomic():
        pending = WooConnect.objects.select_for_update().filter(
            token=token, created_at__gte=timezone.now() - WOO_CONNECT_AGE,
        ).first()
        if pending is None or len(key) > 100 or len(secret) > 100:
            return HttpResponse(status=404)
        if pending.key_encrypted and decrypt_value(pending.key_encrypted) != key:
            return HttpResponse(status=409)
        pending.key_encrypted, pending.secret_encrypted = encrypt_value(key), encrypt_value(secret)
        pending.save(update_fields=["key_encrypted", "secret_encrypted"])
    return HttpResponse(status=200)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def woo_finish(request):
    """{token} - vartotojas grįžo iš parduotuvės."""
    pending = WooConnect.objects.select_related("company_profile").filter(
        token=str(request.data.get("token") or ""), user=request.user,
        created_at__gte=timezone.now() - WOO_CONNECT_AGE,
    ).first()
    if pending is None:
        return Response({"detail": "Prijungimo laikas baigėsi. Bandykite dar kartą"}, status=status.HTTP_400_BAD_REQUEST)
    if not pending.key_encrypted:
        return Response({"detail": "Parduotuvė prieigos nesuteikė. Bandykite dar kartą"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        response = _woo_link(
            request, pending.company_profile, pending.base, pending.import_from,
            decrypt_value(pending.key_encrypted), decrypt_value(pending.secret_encrypted),
        )
    except ShopifyError as e:
        return _woo_error(e)
    pending.delete()
    return response


# ── Shopify webhook: pašalinimas ir GDPR ────────────────────

def _privacy_request(topic, shop, store, payload):
    """
    Pirkėjo duomenys DokSkene yra tik išrašytose sąskaitose, o jas saugoti įpareigoja apskaitos teisės aktai,
    todėl redact užklausos įvykdomos iš karto. Į žurnalą rašome tik numerius, be el. pašto ir telefono.
    """
    orders = payload.get("orders_requested") or payload.get("orders_to_redact") or []
    is_export = topic == "customers/data_request"
    ShopifyPrivacyRequest.objects.create(
        topic=topic, shop_domain=shop,
        payload={"customer_id": (payload.get("customer") or {}).get("id"), "orders": orders},
        handled_at=None if is_export else timezone.now(),
    )
    logger.warning("[Shopify] privacy request %s from %s", topic, shop)

    support = getattr(settings, "SHOPIFY_SUPPORT_EMAIL", "")
    if is_export and support:
        docs = ShopifyDocument.objects.filter(
            store=store, order_id__in=[str(o) for o in orders], invoice__isnull=False,
        ).select_related("invoice") if store else []
        numbers = ", ".join(d.invoice.full_number for d in docs) or "nėra"
        send_mail(
            f"Shopify: pirkėjo duomenų užklausa iš {shop}",
            f"Parduotuvė: {shop}\nUžsakymai: {orders}\nSąskaitos su pirkėjo duomenimis: {numbers}\n\n"
            "Per 30 dienų persiųskite jas parduotuvės savininkui",
            None, [support], fail_silently=True,
        )


@csrf_exempt
@require_POST
def webhook(request):
    api_key = verify_webhook(request.body, request.headers.get("X-Shopify-Hmac-Sha256"))
    if api_key is None:
        return HttpResponse(status=401)

    topic = request.headers.get("X-Shopify-Topic", "")
    shop = request.headers.get("X-Shopify-Shop-Domain", "")
    if not SHOP_RE.match(shop):
        return HttpResponse(status=200)

    store = ShopifyStore.objects.filter(shop_domain=shop).first()
    if topic == "app/uninstalled":
        # Pašalinus vieną programėlę, kita toje pačioje parduotuvėje turi veikti toliau
        if store and store_app(store)[0] == api_key:
            store.is_installed = False
            store.uninstalled_at = timezone.now()
            store.access_token_encrypted = store.refresh_token_encrypted = ""
            store.token_expires_at = store.link_code = store.link_code_expires_at = None
            store.save()
    elif topic in ("customers/data_request", "customers/redact", "shop/redact"):
        _privacy_request(topic, shop, store, json.loads(request.body or b"{}"))
    return HttpResponse(status=200)
