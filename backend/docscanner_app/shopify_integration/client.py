"""Shopify prisijungimas: sesijos raktas, prieigos raktai, GraphQL ir webhook parašas."""
import base64
import hashlib
import hmac
import logging
import re
import time
from datetime import timedelta

import jwt
import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..services.encryption import decrypt_value, encrypt_value
from .models import ShopifyStore

logger = logging.getLogger("docscanner_app")

SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")
TIMEOUT = 30


class ShopifyError(Exception):
    """Klaida, kurios tekstą galima rodyti vartotojui."""


class ShopifyAuthError(ShopifyError):
    pass


def _api_version():
    return getattr(settings, "SHOPIFY_API_VERSION", "2026-10")


def verify_session_token(token):
    """Patikrina App Bridge sesijos raktą (HS256) ir grąžina parduotuvės domeną."""
    try:
        data = jwt.decode(
            token,
            settings.SHOPIFY_API_SECRET,
            algorithms=["HS256"],
            audience=settings.SHOPIFY_API_KEY,
            leeway=5,
            options={"require": ["exp", "nbf", "aud", "iss", "dest"]},
        )
    except jwt.PyJWTError as e:
        raise ShopifyAuthError("Neteisingas Shopify sesijos raktas") from e

    dest = data["dest"]
    shop = dest.removeprefix("https://")
    if not SHOP_RE.match(shop) or data["iss"] != f"{dest}/admin":
        raise ShopifyAuthError("Neteisingas Shopify sesijos raktas")
    return shop


def verify_webhook(body, signature):
    digest = hmac.new(settings.SHOPIFY_API_SECRET.encode(), body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature or "")


def _token_request(shop, payload):
    try:
        resp = requests.post(
            f"https://{shop}/admin/oauth/access_token",
            data={
                "client_id": settings.SHOPIFY_API_KEY,
                "client_secret": settings.SHOPIFY_API_SECRET,
                **payload,
            },
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as e:
        raise ShopifyError("Shopify šiuo metu nepasiekiama, bandykite vėliau") from e

    if resp.status_code >= 500 or resp.status_code == 429:
        raise ShopifyError("Shopify šiuo metu nepasiekiama, bandykite vėliau")
    if resp.status_code != 200:
        logger.warning("[Shopify] token request failed shop=%s status=%s", shop, resp.status_code)
        raise ShopifyAuthError("Atidarykite DokSkeno programėlę Shopify paskyroje, kad atnaujintumėte prieigą")
    return resp.json()


def _save_tokens(store, data):
    store.access_token_encrypted = encrypt_value(data["access_token"])
    if data.get("refresh_token"):
        store.refresh_token_encrypted = encrypt_value(data["refresh_token"])
    expires_in = data.get("expires_in")
    store.token_expires_at = timezone.now() + timedelta(seconds=expires_in) if expires_in else None
    if data.get("scope"):
        had_all = store.can_read_all_orders
        store.scopes = data["scope"].replace(" ", "")[:500]
        if store.can_read_all_orders and not had_all:
            store.scan_from = None      # atsirado senesnių užsakymų - peržiūrim viską iš naujo
    store.is_installed = True
    store.uninstalled_at = None
    store.save(update_fields=[
        "access_token_encrypted", "refresh_token_encrypted", "token_expires_at", "scopes", "scan_from",
        "is_installed", "uninstalled_at", "updated_at",
    ])


@transaction.atomic
def install_store(shop, session_token):
    """Sesijos raktą iškeičia į nuolatinę prieigą. Kviečiama atidarius programėlę Shopify."""
    ShopifyStore.objects.get_or_create(shop_domain=shop)
    store = ShopifyStore.objects.select_for_update().get(shop_domain=shop)
    # Raktas galioja valandą. Senesnį nei 5 min. keičiame, kad atsinaujintų suteiktos teisės
    still_valid = store.token_expires_at and store.token_expires_at > timezone.now() + timedelta(minutes=55)
    if store.is_installed and store.access_token_encrypted and still_valid:
        return store
    _save_tokens(store, _token_request(shop, {
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "subject_token": session_token,
        "subject_token_type": "urn:ietf:params:oauth:token-type:id_token",
        "requested_token_type": "urn:shopify:params:oauth:token-type:offline-access-token",
        "expiring": "1",
    }))
    return store


@transaction.atomic
def get_access_token(store_id, force=False):
    """Galiojantis raktas. Eilutė užrakinama, kad du procesai neatnaujintų rakto vienu metu."""
    store = ShopifyStore.objects.select_for_update().get(pk=store_id)
    if not store.is_installed or not store.access_token_encrypted:
        raise ShopifyAuthError("DokSkeno programėlė šioje Shopify parduotuvėje neįdiegta")

    fresh = not store.token_expires_at or store.token_expires_at > timezone.now() + timedelta(minutes=2)
    if fresh and not force:
        return decrypt_value(store.access_token_encrypted)
    if not store.refresh_token_encrypted:
        raise ShopifyAuthError("Atidarykite DokSkeno programėlę Shopify paskyroje, kad atnaujintumėte prieigą")

    data = _token_request(store.shop_domain, {
        "grant_type": "refresh_token",
        "refresh_token": decrypt_value(store.refresh_token_encrypted),
    })
    _save_tokens(store, data)
    return data["access_token"]


def graphql(store, query, variables=None):
    """GraphQL užklausa su pakartojimu, kai Shopify riboja greitį arba nustojo galioti raktas."""
    url = f"https://{store.shop_domain}/admin/api/{_api_version()}/graphql.json"
    token = get_access_token(store.pk)
    refreshed = False

    for attempt in range(6):
        try:
            resp = requests.post(
                url,
                json={"query": query, "variables": variables or {}},
                headers={"X-Shopify-Access-Token": token},
                timeout=TIMEOUT,
            )
        except requests.RequestException as e:
            if attempt == 5:
                raise ShopifyError("Shopify šiuo metu nepasiekiama, bandykite vėliau") from e
            time.sleep(2 ** attempt)
            continue

        if resp.status_code == 401 and not refreshed:
            token = get_access_token(store.pk, force=True)
            refreshed = True
            continue
        if resp.status_code in (401, 402, 403, 404):
            raise ShopifyAuthError(f"Shopify neleidžia pasiekti parduotuvės ({resp.status_code})")
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(2 ** attempt)
            continue

        data = resp.json()
        errors = data.get("errors")
        if not errors:
            return data["data"]

        codes = {(e.get("extensions") or {}).get("code") for e in errors if isinstance(e, dict)}
        if "THROTTLED" in codes:
            time.sleep(2 ** attempt)
            continue
        logger.error("[Shopify] GraphQL errors shop=%s: %s", store.shop_domain, errors)
        if "ACCESS_DENIED" in codes:
            raise ShopifyAuthError("Programėlei trūksta teisės skaityti užsakymus arba pirkėjų duomenis")
        raise ShopifyError("Shopify grąžino klaidą, bandykite vėliau")

    raise ShopifyError("Shopify šiuo metu perkrauta, bandykite vėliau")
