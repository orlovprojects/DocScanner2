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


def _apps():
    """[(client_id, secret)]. Bandomoji programėlė veikia lygiagrečiai su vieša."""
    apps = [(settings.SHOPIFY_API_KEY, settings.SHOPIFY_API_SECRET)]
    if getattr(settings, "SHOPIFY_TEST_API_KEY", ""):
        apps.append((settings.SHOPIFY_TEST_API_KEY, settings.SHOPIFY_TEST_API_SECRET))
    return apps


def store_app(store):
    """(client_id, secret). Parduotuvės be įrašyto client_id įdiegtos per bandomąją programėlę."""
    apps = _apps()
    return next((a for a in apps if a[0] == store.api_key), apps[-1])


def verify_session_token(token):
    """Patikrina App Bridge sesijos raktą (HS256). Grąžina (parduotuvės domenas, client_id)."""
    try:
        audience = jwt.decode(token, options={"verify_signature": False}).get("aud")
        app = next((a for a in _apps() if a[0] == audience), None)
        if app is None:
            raise ShopifyAuthError("Neteisingas Shopify sesijos raktas")
        data = jwt.decode(
            token,
            app[1],
            algorithms=["HS256"],
            audience=app[0],
            leeway=5,
            options={"require": ["exp", "nbf", "aud", "iss", "dest"]},
        )
    except jwt.PyJWTError as e:
        raise ShopifyAuthError("Neteisingas Shopify sesijos raktas") from e

    dest = data["dest"]
    shop = dest.removeprefix("https://")
    if not SHOP_RE.match(shop) or data["iss"] != f"{dest}/admin":
        raise ShopifyAuthError("Neteisingas Shopify sesijos raktas")
    return shop, app[0]


def verify_webhook(body, signature):
    """Programėlės, kurios raktu pasirašyta, client_id. None - parašas neteisingas."""
    for api_key, secret in _apps():
        digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
        if hmac.compare_digest(base64.b64encode(digest).decode(), signature or ""):
            return api_key
    return None


def _token_request(shop, app, payload):
    try:
        resp = requests.post(
            f"https://{shop}/admin/oauth/access_token",
            data={
                "client_id": app[0],
                "client_secret": app[1],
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
def install_store(shop, session_token, api_key):
    """Sesijos raktą iškeičia į nuolatinę prieigą. Kviečiama atidarius programėlę Shopify."""
    ShopifyStore.objects.get_or_create(shop_domain=shop)
    store = ShopifyStore.objects.select_for_update().get(shop_domain=shop)
    # Raktas galioja valandą. Senesnį nei 5 min. keičiame, kad atsinaujintų suteiktos teisės
    still_valid = store.token_expires_at and store.token_expires_at > timezone.now() + timedelta(minutes=55)
    if store.is_installed and store.access_token_encrypted and still_valid and store.api_key == api_key:
        return store
    if store.api_key != api_key:
        store.api_key = api_key
        store.save(update_fields=["api_key", "updated_at"])
    _save_tokens(store, _token_request(shop, store_app(store), {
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

    data = _token_request(store.shop_domain, store_app(store), {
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
