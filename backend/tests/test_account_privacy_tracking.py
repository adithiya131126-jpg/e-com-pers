import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app import main
from app.auth import AuthService
from app.data_store import JsonDataStore
from app.secure_links import sign_link
from app.tenancy import reset_scope, set_scope
from app.security import SlidingWindowRateLimiter


class AccountPrivacyTrackingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = JsonDataStore(Path(self.directory.name))
        for collection in ("users", "tenants", "shops", "shop_api_keys", "customers", "products", "events", "orders", "carts", "marketing_consents", "consent_events", "campaign_logs", "recommendation_requests", "account_tokens", "audit_log", "campaigns"):
            self.store.write_collection(collection, [])
        self.old = {
            "data_store": main.data_store, "auth_service": main.auth_service,
            "jwt_secret_key": main.settings.jwt_secret_key, "demo_mode": main.settings.demo_mode,
            "app_env": main.settings.app_env, "auth_email_enabled": main.settings.auth_email_enabled,
            "email_verification_required": main.settings.email_verification_required,
            "public_api_url": main.settings.public_api_url,
            "rate_limiter": main.rate_limiter,
        }
        main.data_store = self.store
        main.settings.jwt_secret_key = "unit-test-auth-secret-that-is-long-enough-123456"
        main.settings.demo_mode = False
        main.settings.app_env = "development"
        main.settings.auth_email_enabled = False
        main.settings.email_verification_required = False
        main.settings.public_api_url = "https://api.example.test"
        main.rate_limiter = SlidingWindowRateLimiter()
        main.campaign_scheduler.remove_all_jobs()
        main.auth_service = AuthService(self.store, main.settings.jwt_secret_key)
        self.client = TestClient(main.app)
        self.owner = self.client.post("/api/tenants/register", json={
            "email": "owner@example.test", "password": "a-strong-owner-password",
            "name": "Owner", "business_name": "Example business",
        }).json()
        self.headers = {"Authorization": f"Bearer {self.owner['access_token']}"}
        self.shop = self.client.post("/api/shops", headers=self.headers, json={
            "name": "Example shop", "platform": "custom", "base_url": "https://shop.example.test",
        }).json()
        self.api_key = self.client.post(f"/api/shops/{self.shop['id']}/api-keys", headers=self.headers).json()["api_key"]
        self.api_headers = {"X-API-Key": self.api_key}
        self.assertEqual(self.client.post("/api/integrations/customers", headers=self.api_headers, json={
            "customer_id": "customer-1", "email": "customer@example.test", "name": "Customer",
            "marketing_consent": True,
        }).status_code, 200)

    def tearDown(self):
        main.data_store = self.old["data_store"]
        main.auth_service = self.old["auth_service"]
        for key in ("jwt_secret_key", "demo_mode", "app_env", "auth_email_enabled", "email_verification_required", "public_api_url"):
            setattr(main.settings, key, self.old[key])
        main.rate_limiter = self.old["rate_limiter"]
        main.campaign_scheduler.remove_all_jobs()
        self.directory.cleanup()

    def test_password_reset_is_blocked_without_email_and_creates_no_undeliverable_token(self):
        with patch.object(main, "send_account_email") as outbound:
            response = self.client.post("/api/auth/password-reset/request", json={"email": "owner@example.test"})
        self.assertEqual(response.status_code, 202)
        self.assertIn("disabled", response.json()["detail"].casefold())
        self.assertEqual(self.store.read_collection("account_tokens"), [])
        outbound.assert_not_called()
        signed_in = self.client.post("/api/tenants/login", json={"email": "owner@example.test", "password": "a-strong-owner-password"})
        self.assertEqual(signed_in.status_code, 200)

    def test_email_verification_request_is_blocked_without_outbound_email(self):
        main.settings.email_verification_required = True
        with patch.object(main, "send_account_email") as outbound:
            response = self.client.post("/api/auth/verify-email/request", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        outbound.assert_not_called()
        self.assertEqual(self.store.read_collection("account_tokens"), [])

    def test_signed_tracking_deduplicates_and_unsubscribe_disables_future_marketing(self):
        claims = {
            "tenant_id": self.owner["user"]["tenant_id"], "shop_id": self.shop["id"],
            "campaign_id": "abandoned_cart", "customer_id": "customer-1", "jti": "open-once",
        }
        token = sign_link(main.settings.jwt_secret_key, "campaign-open", claims, timedelta(days=1))
        first = self.client.get(f"/api/campaign-tracking/open/{token}")
        second = self.client.get(f"/api/campaign-tracking/open/{token}")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        events = self.store.read_collection("events")
        self.assertEqual(sum(row.get("event_type") == "campaign_open" for row in events), 1)
        self.assertTrue(next(row for row in events if row.get("event_type") == "campaign_open")["tracking_verified"])

        click = sign_link(main.settings.jwt_secret_key, "campaign-click", {
            **claims, "jti": "click-once", "destination": "https://shop.example.test/",
        }, timedelta(days=1))
        redirected = self.client.get(f"/api/campaign-tracking/click/{click}", follow_redirects=False)
        self.assertEqual(redirected.status_code, 302)
        self.assertEqual(redirected.headers["location"], "https://shop.example.test/")
        unsubscribe_token = sign_link(main.settings.jwt_secret_key, "unsubscribe", {
            **claims, "jti": "unsubscribe-once",
        }, timedelta(days=1))
        self.assertEqual(self.client.get(f"/api/unsubscribe/{unsubscribe_token}").status_code, 200)
        self.assertFalse(next(row for row in self.store.read_collection("marketing_consents") if row.get("user_id") == "customer-1")["consented"])
        self.assertEqual(self.client.get(f"/api/unsubscribe/{unsubscribe_token}").status_code, 200)
        self.assertEqual(len(self.store.read_collection("consent_events")), 2)

        tampered = token[:-1] + ("a" if token[-1] != "a" else "b")
        self.assertEqual(self.client.get(f"/api/campaign-tracking/open/{tampered}").status_code, 404)

    def test_customer_export_and_deletion_are_tenant_scoped_and_audited(self):
        owner_export = self.client.get("/api/admin/customers/customer-1/export", headers=self.headers)
        self.assertEqual(owner_export.status_code, 200, owner_export.text)
        self.assertEqual(owner_export.json()["data"]["customer"]["id"], "customer-1")
        deleted = self.client.delete("/api/admin/customers/customer-1/privacy", headers=self.headers)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertFalse(self.store.read_collection("customers"))
        self.assertIn("customer.data_exported", [row["action"] for row in self.store.read_collection("audit_log")])
        self.assertIn("customer.data_deleted", [row["action"] for row in self.store.read_collection("audit_log")])

    def test_scheduler_recovery_marks_ambiguous_smtp_attempt_without_resending_it(self):
        tenant_id = self.owner["user"]["tenant_id"]
        token = set_scope(tenant_id)
        try:
            self.store.write_collection("campaign_logs", [{
                "id": "old-send", "campaign_id": "abandoned_cart", "customer_id": "customer-1",
                "scheduled_run_id": "run-123", "status": "sending", "test_mode": True,
            }])
        finally:
            reset_scope(token)
        previous_manager = main.campaign_manager
        manager = Mock()
        manager.run_campaign.return_value = {"summary": {"failed": 0}}
        main.campaign_manager = manager
        try:
            main.scheduled_campaign_runner(tenant_id, "abandoned_cart", "run-123")
        finally:
            main.campaign_manager = previous_manager
        token = set_scope(tenant_id)
        try:
            log = self.store.read_collection("campaign_logs")
        finally:
            reset_scope(token)
        self.assertEqual(log[0]["status"], "delivery_unknown")
        self.assertIn("not resent", log[0]["detail"])
        manager.run_campaign.assert_not_called()

    def test_delivery_unknown_resolution_is_owner_audited_and_never_clears_resend_barrier(self):
        tenant_id = self.owner["user"]["tenant_id"]
        scope_token = set_scope(tenant_id)
        try:
            self.store.write_collection("campaign_logs", [{
                "id": "unknown-attempt-a", "campaign_id": "abandoned_cart",
                "campaign_name": "Abandoned cart", "customer_id": "customer-1",
                "customer_name": "Customer", "status": "delivery_unknown",
                "timestamp": "2026-12-30T10:00:00+00:00", "scheduled_run_id": "run-a",
                "test_mode": True,
            }])
        finally:
            reset_scope(scope_token)

        unauthorized = TestClient(main.app).get("/api/admin/campaigns/delivery-unknown")
        self.assertEqual(unauthorized.status_code, 401)
        listed = self.client.get("/api/admin/campaigns/delivery-unknown", headers=self.headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["attempts"][0]["id"], "unknown-attempt-a")
        self.assertNotIn("recipient", listed.json()["attempts"][0])

        missing_confirmation = self.client.post(
            "/api/admin/campaigns/delivery-unknown/unknown-attempt-a/resolve",
            headers=self.headers,
            json={"state": "confirmed_not_delivered", "note": "Provider logs checked."},
        )
        self.assertEqual(missing_confirmation.status_code, 400)

        resolved = self.client.post(
            "/api/admin/campaigns/delivery-unknown/unknown-attempt-a/resolve",
            headers=self.headers,
            json={
                "state": "confirmed_not_delivered", "note": "Provider rejection confirmed.",
                "confirm_no_delivery": True,
            },
        )
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual(resolved.json()["resolution"]["actor_id"], self.owner["user"]["id"])
        self.assertTrue(resolved.json()["resolution"]["created_at"])
        self.assertEqual(resolved.json()["status"], "delivery_unknown")
        self.assertEqual(self.store.read_collection("campaign_logs")[0]["status"], "delivery_unknown")
        history = self.store.read_collection("campaign_delivery_resolutions")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["tenant_id"], tenant_id)
        self.assertEqual(history[0]["actor_id"], self.owner["user"]["id"])
        self.assertIn("campaign.delivery_unknown_resolved", [row["action"] for row in self.store.read_collection("audit_log")])

        other = self.client.post("/api/tenants/register", json={
            "email": "other-owner@example.test", "password": "another-strong-owner-password",
            "name": "Other", "business_name": "Other tenant",
        }).json()
        other_headers = {"Authorization": f"Bearer {other['access_token']}"}
        other_list = self.client.get("/api/admin/campaigns/delivery-unknown", headers=other_headers)
        self.assertEqual(other_list.status_code, 200)
        self.assertEqual(other_list.json()["attempts"], [])
        hidden_attempt = self.client.post(
            "/api/admin/campaigns/delivery-unknown/unknown-attempt-a/resolve",
            headers=other_headers,
            json={"state": "unresolved", "note": "Should not access tenant A."},
        )
        self.assertEqual(hidden_attempt.status_code, 404)

    def test_delivery_resolution_rejects_non_owner_account(self):
        customer = main.auth_service.register(
            "non-owner-customer@example.test", "a-strong-customer-password", "Customer",
        )
        response = self.client.get("/api/admin/campaigns/delivery-unknown", headers={
            "Authorization": f"Bearer {customer['access_token']}",
        })
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
