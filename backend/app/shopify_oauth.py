"""Tenant-owned Shopify authorization-code flow and encrypted token storage."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.marketplaces import ProviderError, ShopifyStorefrontAdapter, _http_json
from app.tenancy import reset_scope, set_scope


SHOP_DOMAIN_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9-]*\.myshopify\.com$")
STATE_TTL_SECONDS = 600
TOKEN_EARLY_REFRESH_SECONDS = 120
SHOP_QUERY = "query StreetlaneVerifyShop { shop { name myshopifyDomain } }"
CREATE_STOREFRONT_TOKEN = """mutation StreetlaneCreateStorefrontToken($input: StorefrontAccessTokenInput!) {
  storefrontAccessTokenCreate(input: $input) {
    storefrontAccessToken { id accessToken accessScopes { handle } }
    userErrors { field message }
  }
}"""
UNINSTALL_APP = """mutation StreetlaneDisconnect { appUninstall { app { id } userErrors { field message code } } }"""


class ShopifyOAuthError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def valid_shop_domain(value: str) -> bool:
    return bool(SHOP_DOMAIN_RE.fullmatch(str(value or "")))


class ShopifyOAuthService:
    def __init__(self, settings, store, requester=_http_json):
        self.settings = settings
        self.store = store
        self.requester = requester

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.shopify_client_id.strip()
            and self.settings.shopify_client_secret.strip()
            and self.settings.shopify_redirect_uri.strip()
            and self.settings.shopify_oauth_scopes.strip()
            and self.settings.shopify_token_encryption_key.strip()
            and self.settings.jwt_secret_key
        )

    def _require_configured(self) -> None:
        if not self.configured:
            raise ShopifyOAuthError("shopify_oauth_not_configured")

    def _cipher(self) -> Fernet:
        try:
            return Fernet(self.settings.shopify_token_encryption_key.encode("ascii"))
        except (ValueError, TypeError, UnicodeEncodeError):
            raise ShopifyOAuthError("shopify_encryption_key_invalid") from None

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def begin_install(self, tenant_id: str, shop_id: str, shop_domain: str) -> str:
        self._require_configured()
        self._cipher()
        domain = str(shop_domain or "").strip().lower()
        if not valid_shop_domain(domain):
            raise ShopifyOAuthError("shopify_shop_domain_invalid")
        redirect = urlsplit(self.settings.shopify_redirect_uri.strip())
        if not redirect.netloc or not redirect.path or (redirect.scheme != "https" and not (self.settings.app_env.lower() != "production" and redirect.scheme == "http" and redirect.hostname in {"localhost", "127.0.0.1"})):
            raise ShopifyOAuthError("shopify_redirect_uri_invalid")
        now = int(time.time())
        state = jwt.encode({
            "purpose": "shopify-install",
            "tenant_id": str(tenant_id),
            "shop_id": str(shop_id),
            "shop_domain": domain,
            "nonce": secrets.token_urlsafe(24),
            "iat": now,
            "exp": now + STATE_TTL_SECONDS,
        }, self.settings.jwt_secret_key, algorithm="HS256")
        query = urlencode({
            "client_id": self.settings.shopify_client_id,
            "scope": ",".join(scope.strip() for scope in self.settings.shopify_oauth_scopes.split(",") if scope.strip()),
            "redirect_uri": self.settings.shopify_redirect_uri,
            "state": state,
        })
        return f"https://{domain}/admin/oauth/authorize?{query}"

    @staticmethod
    def _query_items(query_params) -> list[tuple[str, str]]:
        items = list(query_params.multi_items()) if hasattr(query_params, "multi_items") else list(query_params.items())
        if len({key for key, _ in items}) != len(items):
            raise ShopifyOAuthError("shopify_callback_invalid")
        return [(str(key), str(value)) for key, value in items]

    def _verify_callback_hmac(self, items: list[tuple[str, str]]) -> None:
        values = dict(items)
        supplied = values.get("hmac", "")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", supplied):
            raise ShopifyOAuthError("shopify_callback_signature_invalid")
        message = "&".join(
            f"{key}={value}" for key, value in sorted(items)
            if key not in {"hmac", "signature"}
        )
        calculated = hmac.new(
            self.settings.shopify_client_secret.encode(), message.encode(), hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(calculated, supplied.lower()):
            raise ShopifyOAuthError("shopify_callback_signature_invalid")

    def _decode_state(self, raw_state: str) -> dict:
        try:
            payload = jwt.decode(
                raw_state, self.settings.jwt_secret_key, algorithms=["HS256"],
                options={"require": ["purpose", "tenant_id", "shop_id", "shop_domain", "nonce", "iat", "exp"]},
            )
        except jwt.PyJWTError:
            raise ShopifyOAuthError("shopify_state_invalid_or_expired") from None
        if payload.get("purpose") != "shopify-install" or not valid_shop_domain(payload.get("shop_domain")):
            raise ShopifyOAuthError("shopify_state_invalid_or_expired")
        return payload

    def _request(self, url: str, method: str = "POST", headers: dict | None = None, payload: dict | None = None) -> dict:
        try:
            return self.requester(url, method, headers or {}, payload, timeout=10)
        except ProviderError as error:
            if error.status_code in {401, 403}:
                raise ShopifyOAuthError("shopify_provider_auth_rejected") from None
            if error.status_code == 429:
                raise ShopifyOAuthError("shopify_provider_rate_limited") from None
            raise ShopifyOAuthError("shopify_provider_request_failed") from None
        except Exception:
            raise ShopifyOAuthError("shopify_provider_unavailable") from None

    def _admin_graphql(self, domain: str, token: str, query: str, variables: dict | None = None) -> dict:
        body = self._request(
            f"https://{domain}/admin/api/{self.settings.shopify_api_version}/graphql.json",
            headers={"Content-Type": "application/json", "Accept": "application/json", "X-Shopify-Access-Token": token},
            payload={"query": query, "variables": variables or {}},
        )
        if body.get("errors"):
            raise ShopifyOAuthError("shopify_provider_rejected_request")
        return body.get("data") or {}

    def _encrypted_tokens(self, tokens: dict) -> str:
        encoded = json.dumps(tokens, separators=(",", ":")).encode()
        return self._cipher().encrypt(encoded).decode("ascii")

    def _decrypted_tokens(self, record: dict) -> dict:
        try:
            raw = self._cipher().decrypt(str(record.get("encrypted_tokens") or "").encode("ascii"))
            payload = json.loads(raw.decode())
            if not isinstance(payload, dict):
                raise ValueError("invalid token bundle")
            return payload
        except (InvalidToken, ValueError, TypeError, UnicodeDecodeError):
            raise ShopifyOAuthError("shopify_credentials_unavailable") from None

    def complete_install(self, query_params) -> dict:
        self._require_configured()
        self._cipher()
        items = self._query_items(query_params)
        values = dict(items)
        self._verify_callback_hmac(items)
        state = self._decode_state(values.get("state", ""))
        domain = str(values.get("shop", "")).strip().lower()
        if not valid_shop_domain(domain) or not hmac.compare_digest(domain, str(state["shop_domain"])):
            raise ShopifyOAuthError("shopify_callback_shop_mismatch")
        try:
            timestamp = int(values.get("timestamp", ""))
        except (TypeError, ValueError):
            raise ShopifyOAuthError("shopify_callback_invalid") from None
        if abs(int(time.time()) - timestamp) > STATE_TTL_SECONDS:
            raise ShopifyOAuthError("shopify_callback_invalid_or_expired")
        code = values.get("code", "")
        if values.get("error") or not code:
            raise ShopifyOAuthError("shopify_authorization_denied")

        tenant_id, shop_id = str(state["tenant_id"]), str(state["shop_id"])
        self._assert_owned_shop(tenant_id, shop_id)
        token_response = self._request(
            f"https://{domain}/admin/oauth/access_token",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            payload={
                "client_id": self.settings.shopify_client_id,
                "client_secret": self.settings.shopify_client_secret,
                "code": code,
                "expiring": "1",
            },
        )
        admin_token = token_response.get("access_token")
        refresh_token = token_response.get("refresh_token")
        expires_in = token_response.get("expires_in")
        if not isinstance(admin_token, str) or not admin_token or not isinstance(refresh_token, str) or not refresh_token:
            raise ShopifyOAuthError("shopify_token_response_invalid")
        if not isinstance(expires_in, (int, float)) or expires_in <= 0:
            raise ShopifyOAuthError("shopify_token_response_invalid")
        granted_scopes = {scope.strip() for scope in str(token_response.get("scope") or "").split(",") if scope.strip()}
        required_scopes = {scope.strip() for scope in self.settings.shopify_oauth_scopes.split(",") if scope.strip()}
        if not required_scopes.issubset(granted_scopes):
            raise ShopifyOAuthError("shopify_required_scope_missing")

        data = self._admin_graphql(domain, admin_token, SHOP_QUERY)
        shop_data = data.get("shop") or {}
        if str(shop_data.get("myshopifyDomain") or "").lower() != domain:
            raise ShopifyOAuthError("shopify_provider_verification_failed")
        storefront_data = self._admin_graphql(domain, admin_token, CREATE_STOREFRONT_TOKEN, {
            "input": {"title": "STREETLANE Product Discovery"},
        })
        storefront_result = storefront_data.get("storefrontAccessTokenCreate") or {}
        if storefront_result.get("userErrors"):
            raise ShopifyOAuthError("shopify_storefront_token_creation_failed")
        storefront = storefront_result.get("storefrontAccessToken") or {}
        storefront_token = storefront.get("accessToken")
        storefront_id = storefront.get("id")
        if not isinstance(storefront_token, str) or not storefront_token or not storefront_id:
            raise ShopifyOAuthError("shopify_storefront_token_creation_failed")

        # Verify the storefront token with a real, read-only product search before
        # persisting the integration as connected.
        products = ShopifyStorefrontAdapter(
            domain, storefront_token, self.settings.shopify_api_version, requester=self.requester,
        ).search("STREETLANE connection verification")
        now = self._now()
        token_bundle = {
            "admin_access_token": admin_token,
            "refresh_token": refresh_token,
            "storefront_access_token": storefront_token,
            "storefront_access_token_id": storefront_id,
            "access_expires_at": (now + timedelta(seconds=int(expires_in))).isoformat(),
            "refresh_expires_at": (now + timedelta(seconds=int(token_response.get("refresh_token_expires_in") or 0))).isoformat()
            if token_response.get("refresh_token_expires_in") else None,
        }
        record = {
            "id": f"shopify-connection-{shop_id}", "tenant_id": tenant_id, "shop_id": shop_id,
            "shop_domain": domain, "status": "connected", "scopes": sorted(granted_scopes),
            "verified_at": now.isoformat(), "connected_at": now.isoformat(),
            "encrypted_tokens": self._encrypted_tokens(token_bundle),
        }
        self._save_connection(tenant_id, shop_id, record)
        self._mark_shop(tenant_id, shop_id, domain, connected=True, verified_at=now.isoformat())
        return {"shop_id": shop_id, "shop_domain": domain, "status": "connected", "verified_at": now.isoformat(), "product_count": len(products)}

    def _save_connection(self, tenant_id: str, shop_id: str, record: dict | None) -> None:
        scope_token = set_scope(tenant_id)
        try:
            rows = self.store.read_collection("shopify_connections")
            key = f"shopify-connection-{shop_id}"
            rows = [row for row in rows if row.get("id") != key]
            if record is not None:
                rows.append(record)
            self.store.write_collection("shopify_connections", rows)
        finally:
            reset_scope(scope_token)

    def _assert_owned_shop(self, tenant_id: str, shop_id: str) -> dict:
        scope_token = set_scope(tenant_id)
        try:
            shop = next((row for row in self.store.read_collection("shops") if str(row.get("id")) == shop_id), None)
            if shop is None or str(shop.get("tenant_id") or "") != tenant_id:
                raise ShopifyOAuthError("shopify_workspace_shop_not_found")
            if str(shop.get("platform") or "").lower() != "shopify":
                raise ShopifyOAuthError("shopify_workspace_shop_not_shopify")
            return shop
        finally:
            reset_scope(scope_token)

    def _mark_shop(self, tenant_id: str, shop_id: str, domain: str, *, connected: bool, verified_at: str | None) -> None:
        scope_token = set_scope(tenant_id)
        try:
            shops = self.store.read_collection("shops")
            shop = next((row for row in shops if str(row.get("id")) == shop_id), None)
            if shop is None or str(shop.get("tenant_id") or "") != tenant_id:
                raise ShopifyOAuthError("shopify_workspace_shop_not_found")
            if shop.get("platform") != "shopify":
                raise ShopifyOAuthError("shopify_workspace_shop_not_shopify")
            shop["base_url"] = f"https://{domain}"
            shop["status"] = "connected" if connected else "pending_verification"
            shop["verified_at"] = verified_at if connected else None
            self.store.write_collection("shops", shops)
        finally:
            reset_scope(scope_token)

    def get_connection(self, tenant_id: str, shop_id: str) -> dict | None:
        scope_token = set_scope(tenant_id)
        try:
            return next((row for row in self.store.read_collection("shopify_connections") if row.get("id") == f"shopify-connection-{shop_id}" and row.get("tenant_id") == tenant_id), None)
        finally:
            reset_scope(scope_token)

    def has_connected_stores(self) -> bool:
        return any(row.get("status") == "connected" for row in self.store.read_collection("shopify_connections"))

    def storefront_credentials(self) -> list[tuple[str, str]]:
        credentials = []
        for record in self.store.read_collection("shopify_connections"):
            if record.get("status") != "connected" or not valid_shop_domain(record.get("shop_domain")):
                continue
            tokens = self._decrypted_tokens(record)
            token = tokens.get("storefront_access_token")
            if not isinstance(token, str) or not token:
                raise ShopifyOAuthError("shopify_credentials_unavailable")
            credentials.append((record["shop_domain"], token))
        return credentials

    @staticmethod
    def public_connection(record: dict | None, shop_id: str) -> dict:
        if not record:
            return {"shop_id": shop_id, "connected": False, "status": "not_connected"}
        return {
            "shop_id": shop_id, "connected": record.get("status") == "connected",
            "shop_domain": record.get("shop_domain"), "status": record.get("status"),
            "scopes": record.get("scopes") or [], "connected_at": record.get("connected_at"),
            "verified_at": record.get("verified_at"),
        }

    def _persist_refreshed_tokens(self, tenant_id: str, shop_id: str, record: dict, tokens: dict) -> None:
        expires_in = tokens.get("expires_in")
        refresh_token = tokens.get("refresh_token")
        admin_token = tokens.get("access_token")
        if not isinstance(expires_in, (int, float)) or expires_in <= 0 or not admin_token or not refresh_token:
            raise ShopifyOAuthError("shopify_token_refresh_invalid")
        bundle = self._decrypted_tokens(record)
        bundle["admin_access_token"] = admin_token
        bundle["refresh_token"] = refresh_token
        bundle["access_expires_at"] = (self._now() + timedelta(seconds=int(expires_in))).isoformat()
        bundle["refresh_expires_at"] = (self._now() + timedelta(seconds=int(tokens.get("refresh_token_expires_in") or 0))).isoformat() if tokens.get("refresh_token_expires_in") else None
        record["encrypted_tokens"] = self._encrypted_tokens(bundle)
        record["last_checked_at"] = self._now().isoformat()
        self._save_connection(tenant_id, shop_id, record)

    def _fresh_bundle(self, tenant_id: str, shop_id: str, record: dict) -> dict:
        bundle = self._decrypted_tokens(record)
        expires_at = bundle.get("access_expires_at")
        try:
            expiry = datetime.fromisoformat(expires_at).astimezone(timezone.utc) if expires_at else self._now()
        except (TypeError, ValueError):
            expiry = self._now()
        if expiry > self._now() + timedelta(seconds=TOKEN_EARLY_REFRESH_SECONDS):
            return bundle
        try:
            refreshed = self._request(
                f"https://{record['shop_domain']}/admin/oauth/access_token",
                headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
                payload={
                    "client_id": self.settings.shopify_client_id,
                    "client_secret": self.settings.shopify_client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": bundle["refresh_token"],
                },
            )
        except ShopifyOAuthError as error:
            if error.code == "shopify_provider_auth_rejected":
                record["status"] = "reauthorization_required"
                self._save_connection(tenant_id, shop_id, record)
                raise ShopifyOAuthError("shopify_reauthorization_required") from None
            raise
        self._persist_refreshed_tokens(tenant_id, shop_id, record, refreshed)
        return self._decrypted_tokens(record)

    def test_connection(self, tenant_id: str, shop_id: str) -> dict:
        record = self.get_connection(tenant_id, shop_id)
        if not record or record.get("status") != "connected":
            raise ShopifyOAuthError("shopify_not_connected")
        try:
            tokens = self._fresh_bundle(tenant_id, shop_id, record)
            data = self._admin_graphql(record["shop_domain"], tokens["admin_access_token"], SHOP_QUERY)
            shop = data.get("shop") or {}
            if str(shop.get("myshopifyDomain") or "").lower() != record["shop_domain"]:
                raise ShopifyOAuthError("shopify_provider_verification_failed")
            products = ShopifyStorefrontAdapter(
                record["shop_domain"], tokens["storefront_access_token"], self.settings.shopify_api_version,
                requester=self.requester,
            ).search("STREETLANE connection verification")
        except ShopifyOAuthError as error:
            if error.code != "shopify_reauthorization_required":
                record["status"] = "verification_failed"
                self._save_connection(tenant_id, shop_id, record)
            self._mark_shop(tenant_id, shop_id, record["shop_domain"], connected=False, verified_at=None)
            raise
        record.update({"status": "connected", "verified_at": self._now().isoformat(), "last_checked_at": self._now().isoformat()})
        self._save_connection(tenant_id, shop_id, record)
        self._mark_shop(tenant_id, shop_id, record["shop_domain"], connected=True, verified_at=record["verified_at"])
        return {"shop_id": shop_id, "shop_domain": record["shop_domain"], "status": "ok", "verified_at": record["verified_at"], "product_count": len(products)}

    def disconnect(self, tenant_id: str, shop_id: str) -> dict:
        record = self.get_connection(tenant_id, shop_id)
        if not record:
            raise ShopifyOAuthError("shopify_not_connected")
        tokens = self._fresh_bundle(tenant_id, shop_id, record)
        data = self._admin_graphql(record["shop_domain"], tokens["admin_access_token"], UNINSTALL_APP)
        result = data.get("appUninstall") or {}
        if result.get("userErrors") or not result.get("app"):
            raise ShopifyOAuthError("shopify_remote_disconnect_failed")
        self._save_connection(tenant_id, shop_id, None)
        self._mark_shop(tenant_id, shop_id, record["shop_domain"], connected=False, verified_at=None)
        return {"shop_id": shop_id, "shop_domain": record["shop_domain"], "connected": False, "uninstalled": True}

