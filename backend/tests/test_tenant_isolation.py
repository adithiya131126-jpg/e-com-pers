import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.auth import AuthService
from app.data_store import JsonDataStore
from app.tenancy import reset_scope, set_scope
from app.security import SlidingWindowRateLimiter


class TenantIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = JsonDataStore(Path(self.temp_dir.name))
        for collection in ("users", "tenants", "shops", "shop_api_keys", "customers", "products", "events", "orders", "audit_log"):
            self.store.write_collection(collection, [])
        self.old_store = main.data_store
        self.old_auth = main.auth_service
        self.old_secret = main.settings.jwt_secret_key
        self.old_demo = main.settings.demo_mode
        self.old_key = main.settings.shop_api_key
        self.old_env = main.settings.app_env
        self.old_rate_limiter = main.rate_limiter
        main.rate_limiter = SlidingWindowRateLimiter()
        main.campaign_scheduler.remove_all_jobs()
        main.data_store = self.store
        main.settings.jwt_secret_key = "tenant-test-secret-that-is-at-least-32-bytes"
        main.settings.shop_api_key = ""
        main.settings.demo_mode = False
        main.settings.app_env = "development"
        main.auth_service = AuthService(self.store, main.settings.jwt_secret_key)
        self.client = TestClient(main.app)

    def tearDown(self):
        main.data_store = self.old_store
        main.auth_service = self.old_auth
        main.settings.jwt_secret_key = self.old_secret
        main.settings.demo_mode = self.old_demo
        main.settings.shop_api_key = self.old_key
        main.settings.app_env = self.old_env
        main.rate_limiter = self.old_rate_limiter
        main.campaign_scheduler.remove_all_jobs()
        self.temp_dir.cleanup()

    def register_owner(self, email, business):
        response = self.client.post("/api/tenants/register", json={
            "email": email, "password": "a-strong-test-password", "name": "Owner", "business_name": business,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_tenant_data_and_shop_keys_are_isolated_and_revocable(self):
        first = self.register_owner("first@example.test", "First Business")
        second = self.register_owner("second@example.test", "Second Business")
        first_headers = {"Authorization": f"Bearer {first['access_token']}"}
        second_headers = {"Authorization": f"Bearer {second['access_token']}"}

        first_shop = self.client.post("/api/shops", headers=first_headers, json={"name": "First Store", "platform": "custom"}).json()
        second_shop = self.client.post("/api/shops", headers=second_headers, json={"name": "Second Store", "platform": "custom"}).json()
        self.assertEqual(first_shop["status"], "pending_verification")
        self.assertIsNone(first_shop["verified_at"])
        first_key = self.client.post(f"/api/shops/{first_shop['id']}/api-keys", headers=first_headers).json()
        second_key = self.client.post(f"/api/shops/{second_shop['id']}/api-keys", headers=second_headers).json()

        self.assertNotIn("api_key", self.store.read_collection("shop_api_keys")[0])
        self.assertNotIn(first_key["api_key"], str(self.store.read_collection("shop_api_keys")))
        first_api_headers = {"X-API-Key": first_key["api_key"]}
        second_api_headers = {"X-API-Key": second_key["api_key"]}
        self.assertEqual(self.client.post("/api/integrations/products", headers=first_api_headers, json={
            "product_id": "p1", "name": "First Product", "category": "Shoes", "price": 20, "stock": 5,
        }).status_code, 200)
        verified_shop = next(row for row in self.store.read_collection("shops") if row["id"] == first_shop["id"])
        self.assertEqual(verified_shop["status"], "connected")
        self.assertTrue(verified_shop["verified_at"])
        self.assertEqual(self.client.post("/api/integrations/customers", headers=first_api_headers, json={
            "customer_id": "c1", "email": "c1@example.test", "name": "Customer One",
        }).status_code, 200)
        purchase = self.client.post("/api/integrations/events", headers=first_api_headers, json={
            "event_id": "first-order-line-1", "customer_id": "c1", "event_type": "purchase",
            "product_id": "p1", "order_id": "first-order-1", "quantity": 2,
        })
        self.assertEqual(purchase.status_code, 200, purchase.text)
        overview = self.client.get("/api/admin/overview", headers=first_headers)
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["customers"], 1)
        self.assertEqual(overview.json()["products"], 1)
        self.assertEqual(overview.json()["tracked_events"], 1)
        self.assertEqual(overview.json()["orders"], 1)
        self.assertEqual(overview.json()["revenue"], 40)

        response = self.client.get("/api/shops", headers=first_headers)
        self.assertEqual([shop["id"] for shop in response.json()], [first_shop["id"]])
        self.assertEqual(self.client.get("/api/shops", headers=second_headers).json()[0]["id"], second_shop["id"])
        self.assertEqual(self.client.post("/api/integrations/events", headers=second_api_headers, json={
            "event_id": "evt1", "customer_id": "c1", "event_type": "view", "product_id": "p1",
        }).status_code, 404)

        class RejectIntegrationLimiter:
            def check(self, _key, _limit, _window):
                return False, 19

        original_limiter = main.rate_limiter
        main.rate_limiter = RejectIntegrationLimiter()
        try:
            limited = self.client.post("/api/integrations/customers", headers=first_api_headers, json={
                "customer_id": "c2", "email": "c2@example.test", "name": "Customer Two",
            })
        finally:
            main.rate_limiter = original_limiter
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers.get("retry-after"), "19")

        shops = self.store.read_collection("shops")
        shops[0]["tenant_id"] = "tampered-tenant"
        self.store.write_collection("shops", shops)
        mismatch = self.client.post("/api/integrations/customers", headers=first_api_headers, json={
            "customer_id": "c2", "email": "c2@example.test", "name": "Customer Two",
        })
        self.assertEqual(mismatch.status_code, 401)
        shops[0]["tenant_id"] = first["user"]["tenant_id"]
        self.store.write_collection("shops", shops)

        paused = self.client.patch(f"/api/shops/{first_shop['id']}", headers=first_headers, json={"status": "paused"})
        self.assertEqual(paused.status_code, 200, paused.text)
        self.assertEqual(self.client.post("/api/integrations/customers", headers=first_api_headers, json={
            "customer_id": "c2", "email": "c2@example.test", "name": "Customer Two",
        }).status_code, 401)
        self.assertEqual(self.client.patch(f"/api/shops/{first_shop['id']}", headers=first_headers, json={"status": "connected"}).status_code, 422)
        self.assertEqual(self.client.patch(f"/api/shops/{first_shop['id']}", headers=first_headers, json={"status": "pending_verification"}).status_code, 200)
        self.assertEqual(self.client.post("/api/integrations/products", headers=first_api_headers, json={
            "product_id": "p1", "name": "First Product", "category": "Shoes", "price": 20, "stock": 5,
        }).status_code, 200)

        revoke = self.client.delete(f"/api/shops/{first_shop['id']}/api-keys/{first_key['id']}", headers=first_headers)
        self.assertEqual(revoke.status_code, 200)
        rejected = self.client.post("/api/integrations/customers", headers=first_api_headers, json={
            "customer_id": "c2", "email": "c2@example.test", "name": "Customer Two",
        })
        self.assertEqual(rejected.status_code, 401)

    def test_json_store_owner_and_shop_scopes_merge_without_cross_reads(self):
        self.store.write_collection("events", [{"id": "a", "tenant_id": "t1", "shop_id": "s1"}, {"id": "b", "tenant_id": "t2", "shop_id": "s2"}])
        token = set_scope("t1", "s1")
        try:
            self.assertEqual([row["id"] for row in self.store.read_collection("events")], ["a"])
            self.store.write_collection("events", [{"id": "a2"}])
        finally:
            reset_scope(token)
        self.assertEqual({row["id"] for row in self.store.read_collection("events")}, {"a2", "b"})

    def test_shop_removal_revokes_its_keys_and_rejects_other_tenants(self):
        first = self.register_owner("remove-first@example.test", "First Business")
        second = self.register_owner("remove-second@example.test", "Second Business")
        first_headers = {"Authorization": f"Bearer {first['access_token']}"}
        second_headers = {"Authorization": f"Bearer {second['access_token']}"}
        shop = self.client.post("/api/shops", headers=first_headers, json={"name": "Removable", "platform": "custom"}).json()
        key = self.client.post(f"/api/shops/{shop['id']}/api-keys", headers=first_headers).json()

        denied = self.client.delete(f"/api/shops/{shop['id']}", headers=second_headers)
        self.assertEqual(denied.status_code, 404)
        removed = self.client.delete(f"/api/shops/{shop['id']}", headers=first_headers)
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertTrue(removed.json()["keys_revoked"])
        self.assertEqual(self.client.get("/api/shops", headers=first_headers).json(), [])
        self.assertEqual(self.client.post("/api/integrations/products", headers={"X-API-Key": key["api_key"]}, json={
            "product_id": "after-removal", "name": "Rejected", "price": 10,
        }).status_code, 401)

    def test_campaign_drafts_can_be_updated_and_deleted_within_tenant(self):
        first = self.register_owner("draft-first@example.test", "First Business")
        second = self.register_owner("draft-second@example.test", "Second Business")
        first_headers = {"Authorization": f"Bearer {first['access_token']}"}
        second_headers = {"Authorization": f"Bearer {second['access_token']}"}
        payload = {"name": "Welcome", "subject": "Hello", "content": "Draft body", "audience_segment": "all", "audience_source": "synthetic_demo"}
        created = self.client.post("/api/admin/campaign-drafts", headers=first_headers, json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        draft_id = created.json()["id"]

        changed = self.client.patch(f"/api/admin/campaign-drafts/{draft_id}", headers=first_headers, json={**payload, "name": "Updated welcome", "subject": "Updated"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["name"], "Updated welcome")
        self.assertEqual(self.client.get("/api/admin/campaign-drafts", headers=second_headers).json()["campaigns"], [])
        self.assertEqual(self.client.delete(f"/api/admin/campaign-drafts/{draft_id}", headers=second_headers).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/admin/campaign-drafts/{draft_id}", headers=first_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/campaign-drafts", headers=first_headers).json()["campaigns"], [])


if __name__ == "__main__":
    unittest.main()
