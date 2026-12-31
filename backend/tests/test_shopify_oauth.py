import hashlib
import hmac
import jwt
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
from types import SimpleNamespace

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from starlette.datastructures import QueryParams

from app import main
from app.auth import AuthService
from app.data_store import JsonDataStore
from app.security import SlidingWindowRateLimiter
from app.shopify_oauth import ShopifyOAuthError, ShopifyOAuthService
from app.marketplaces import ConnectedShopifyAdapter, ShopifyStorefrontAdapter


class ShopifyOAuthTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = JsonDataStore(Path(self.directory.name))
        self.store.write_collection("shops", [{
            "id": "shop-a", "tenant_id": "tenant-a", "platform": "shopify", "name": "Test Shopify",
            "base_url": "", "status": "pending_verification", "verified_at": None,
        }])
        self.settings = SimpleNamespace(
            shopify_client_id="mock-client-id", shopify_client_secret="mock-client-secret",
            shopify_redirect_uri="https://api.example.test/api/shopify/oauth/callback",
            shopify_oauth_scopes="unauthenticated_read_product_listings",
            shopify_token_encryption_key=Fernet.generate_key().decode(),
            shopify_api_version="2026-04", jwt_secret_key="test-jwt-key-that-is-long-enough-for-shopify-oauth",
            app_env="development",
        )
        self.calls = []

        def requester(url, method="GET", headers=None, payload=None, timeout=6):
            self.calls.append((url, method, headers or {}, payload or {}))
            if url.endswith("/admin/oauth/access_token"):
                if (payload or {}).get("grant_type") == "refresh_token":
                    return {"access_token": "mock-admin-token-refreshed", "refresh_token": "mock-refresh-token-2", "expires_in": 3600, "refresh_token_expires_in": 7776000}
                return {"access_token": "mock-admin-token", "refresh_token": "mock-refresh-token", "expires_in": 3600, "refresh_token_expires_in": 7776000, "scope": "unauthenticated_read_product_listings"}
            if "/admin/api/" in url:
                query = (payload or {}).get("query", "")
                if "shop { name myshopifyDomain }" in query:
                    return {"data": {"shop": {"name": "Test Store", "myshopifyDomain": "sample.myshopify.com"}}}
                if "storefrontAccessTokenCreate" in query:
                    return {"data": {"storefrontAccessTokenCreate": {"storefrontAccessToken": {"id": "gid://shopify/StorefrontAccessToken/1", "accessToken": "mock-storefront-token", "accessScopes": [{"handle": "unauthenticated_read_product_listings"}]}, "userErrors": []}}}
                if "appUninstall" in query:
                    return {"data": {"appUninstall": {"app": {"id": "gid://shopify/App/1"}, "userErrors": []}}}
            if "/api/2026-04/graphql.json" in url:
                return {"data": {"products": {"edges": [{"node": {"id": "gid://shopify/Product/1", "title": "Public test product", "onlineStoreUrl": "https://sample.myshopify.com/products/test"}}], "pageInfo": {"hasNextPage": False, "endCursor": None}}}}
            raise AssertionError("Unexpected mocked provider endpoint")

        self.requester = requester
        self.service = ShopifyOAuthService(self.settings, self.store, requester)

    def tearDown(self):
        self.directory.cleanup()

    def callback_params(self, state, **overrides):
        values = {"code": "mock-authorization-code", "shop": "sample.myshopify.com", "state": state, "timestamp": str(int(time.time()))}
        values.update(overrides)
        message = "&".join(f"{key}={value}" for key, value in sorted(values.items()))
        values["hmac"] = hmac.new(self.settings.shopify_client_secret.encode(), message.encode(), hashlib.sha256).hexdigest()
        return QueryParams(urlencode(values))

    def test_install_callback_verifies_hmac_state_and_encrypts_tokens(self):
        authorization_url = self.service.begin_install("tenant-a", "shop-a", "sample.myshopify.com")
        parsed = urlparse(authorization_url)
        values = parse_qs(parsed.query)
        self.assertEqual(parsed.hostname, "sample.myshopify.com")
        self.assertEqual(values["client_id"], ["mock-client-id"])
        self.assertEqual(values["scope"], ["unauthenticated_read_product_listings"])
        self.assertNotIn("client_secret", values)

        result = self.service.complete_install(self.callback_params(values["state"][0]))
        self.assertEqual(result["status"], "connected")
        self.assertEqual(result["shop_domain"], "sample.myshopify.com")
        self.assertEqual(result["product_count"], 1)
        token_exchange = next(call for call in self.calls if call[0].endswith("/admin/oauth/access_token"))
        self.assertEqual(token_exchange[3]["expiring"], "1")

        record = self.service.get_connection("tenant-a", "shop-a")
        self.assertEqual(record["status"], "connected")
        self.assertNotIn("mock-admin-token", str(record))
        self.assertNotIn("mock-refresh-token", str(record))
        self.assertNotIn("mock-storefront-token", str(record))
        self.assertNotIn("encrypted_tokens", str(self.service.public_connection(record, "shop-a")))
        shop = next(row for row in self.store.read_collection("shops") if row["id"] == "shop-a")
        self.assertEqual(shop["status"], "connected")
        self.assertTrue(shop["verified_at"])

    def test_invalid_hmac_and_state_are_rejected_before_provider_request(self):
        url = self.service.begin_install("tenant-a", "shop-a", "sample.myshopify.com")
        state = parse_qs(urlparse(url).query)["state"][0]
        valid = self.callback_params(state)
        tampered = QueryParams(str(valid).replace("mock-authorization-code", "tampered-code"))
        with self.assertRaisesRegex(ShopifyOAuthError, "signature_invalid"):
            self.service.complete_install(tampered)
        with self.assertRaisesRegex(ShopifyOAuthError, "state_invalid_or_expired"):
            self.service.complete_install(self.callback_params("tampered-state"))
        self.assertEqual(self.calls, [])

    def test_expired_state_and_invalid_shop_domains_are_rejected(self):
        with self.assertRaisesRegex(ShopifyOAuthError, "shop_domain_invalid"):
            self.service.begin_install("tenant-a", "shop-a", "attacker.example")

        authorization_url = self.service.begin_install("tenant-a", "shop-a", "sample.myshopify.com")
        state = parse_qs(urlparse(authorization_url).query)["state"][0]
        payload = jwt.decode(state, self.settings.jwt_secret_key, algorithms=["HS256"])
        payload["iat"] = int(time.time()) - 700
        payload["exp"] = int(time.time()) - 1
        expired = jwt.encode(payload, self.settings.jwt_secret_key, algorithm="HS256")
        with self.assertRaisesRegex(ShopifyOAuthError, "state_invalid_or_expired"):
            self.service.complete_install(self.callback_params(expired))

        with self.assertRaisesRegex(ShopifyOAuthError, "shop_mismatch"):
            self.service.complete_install(self.callback_params(state, shop="attacker.example"))
        self.assertEqual(self.calls, [])

    def test_callback_cannot_bind_another_tenant_shop(self):
        self.store.write_collection("shops", [
            {"id": "shop-b", "tenant_id": "tenant-b", "platform": "shopify", "status": "pending_verification"},
        ])
        url = self.service.begin_install("tenant-a", "shop-b", "sample.myshopify.com")
        state = parse_qs(urlparse(url).query)["state"][0]
        with self.assertRaisesRegex(ShopifyOAuthError, "workspace_shop_not_found"):
            self.service.complete_install(self.callback_params(state))
        self.assertEqual(self.calls, [])

    def test_connection_test_refreshes_expiring_credentials_and_disconnects_shop(self):
        url = self.service.begin_install("tenant-a", "shop-a", "sample.myshopify.com")
        state = parse_qs(urlparse(url).query)["state"][0]
        self.service.complete_install(self.callback_params(state))
        record = self.service.get_connection("tenant-a", "shop-a")
        tokens = self.service._decrypted_tokens(record)
        tokens["access_expires_at"] = "2000-01-01T00:00:00+00:00"
        record["encrypted_tokens"] = self.service._encrypted_tokens(tokens)
        self.service._save_connection("tenant-a", "shop-a", record)

        tested = self.service.test_connection("tenant-a", "shop-a")
        self.assertEqual(tested["status"], "ok")
        refresh_calls = [call for call in self.calls if call[0].endswith("/admin/oauth/access_token") and call[3].get("grant_type") == "refresh_token"]
        self.assertEqual(len(refresh_calls), 1)
        self.assertEqual(refresh_calls[0][3]["refresh_token"], "mock-refresh-token")

        disconnected = self.service.disconnect("tenant-a", "shop-a")
        self.assertTrue(disconnected["uninstalled"])
        self.assertIsNone(self.service.get_connection("tenant-a", "shop-a"))
        shop = next(row for row in self.store.read_collection("shops") if row["id"] == "shop-a")
        self.assertEqual(shop["status"], "pending_verification")

    def test_verified_oauth_store_is_used_by_marketplace_search_without_token_leak(self):
        authorization_url = self.service.begin_install("tenant-a", "shop-a", "sample.myshopify.com")
        state = parse_qs(urlparse(authorization_url).query)["state"][0]
        self.service.complete_install(self.callback_params(state))
        adapter = ConnectedShopifyAdapter(
            ShopifyStorefrontAdapter("", "", "2026-04", requester=self.requester),
            self.service,
            requester=self.requester,
        )

        products = adapter.search("boots")

        self.assertTrue(adapter.configured)
        self.assertEqual(len(products), 1)
        self.assertIn("sample.myshopify.com", products[0]["marketplace"])
        self.assertNotIn("mock-storefront-token", str(products))


class ShopifyOAuthRouteSecurityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = JsonDataStore(Path(self.directory.name))
        self.original = {
            "data_store": main.data_store, "auth_service": main.auth_service,
            "shopify_oauth_service": main.shopify_oauth_service,
            "jwt_secret_key": main.settings.jwt_secret_key, "shopify_client_id": main.settings.shopify_client_id,
            "shopify_client_secret": main.settings.shopify_client_secret, "shopify_redirect_uri": main.settings.shopify_redirect_uri,
            "shopify_oauth_scopes": main.settings.shopify_oauth_scopes,
            "shopify_token_encryption_key": main.settings.shopify_token_encryption_key,
            "app_env": main.settings.app_env, "demo_mode": main.settings.demo_mode,
            "email_verification_required": main.settings.email_verification_required,
            "rate_limiter": main.rate_limiter,
        }
        main.data_store = self.store
        main.settings.jwt_secret_key = "route-test-jwt-secret-that-is-long-enough"
        main.settings.shopify_client_id = "mock-client-id"
        main.settings.shopify_client_secret = "mock-client-secret"
        main.settings.shopify_redirect_uri = "https://api.example.test/api/shopify/oauth/callback"
        main.settings.shopify_oauth_scopes = "unauthenticated_read_product_listings"
        main.settings.shopify_token_encryption_key = Fernet.generate_key().decode()
        main.settings.app_env = "development"
        main.settings.demo_mode = False
        main.settings.email_verification_required = False
        main.rate_limiter = SlidingWindowRateLimiter()
        main.auth_service = AuthService(self.store, main.settings.jwt_secret_key)
        main.shopify_oauth_service = ShopifyOAuthService(main.settings, self.store, lambda *args, **kwargs: {})
        self.client = TestClient(main.app)

    def tearDown(self):
        for name, value in self.original.items():
            if name in {"data_store", "auth_service", "shopify_oauth_service", "rate_limiter"}:
                setattr(main, name, value)
            else:
                setattr(main.settings, name, value)
        self.directory.cleanup()

    def register(self, email):
        return self.client.post("/api/tenants/register", json={
            "email": email, "password": "a-strong-test-password", "name": "Owner", "business_name": "Test business",
        }).json()

    def test_shopify_management_routes_require_owner_and_enforce_shop_tenant(self):
        first = self.register("shopify-owner-a@example.test")
        second = self.register("shopify-owner-b@example.test")
        first_headers = {"Authorization": f"Bearer {first['access_token']}"}
        second_headers = {"Authorization": f"Bearer {second['access_token']}"}
        shop = self.client.post("/api/shops", headers=first_headers, json={"name": "Shopify Store", "platform": "shopify"}).json()

        self.assertEqual(self.client.get(f"/api/shops/{shop['id']}/shopify").status_code, 401)
        own_status = self.client.get(f"/api/shops/{shop['id']}/shopify", headers=first_headers)
        self.assertEqual(own_status.status_code, 200)
        self.assertFalse(own_status.json()["connected"])
        self.assertEqual(self.client.get(f"/api/shops/{shop['id']}/shopify", headers=second_headers).status_code, 404)

        started = self.client.post(f"/api/shops/{shop['id']}/shopify/install", headers=first_headers, json={"shop_domain": "sample.myshopify.com"})
        self.assertEqual(started.status_code, 200, started.text)
        self.assertIn("authorization_url", started.json())
        self.assertEqual(self.client.post(f"/api/shops/{shop['id']}/shopify/install", headers=second_headers, json={"shop_domain": "sample.myshopify.com"}).status_code, 404)
        self.assertNotIn("mock-client-secret", started.text)


if __name__ == "__main__":
    unittest.main()
