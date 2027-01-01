import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main
from app.auth import AuthService
from app.data_store import JsonDataStore
from app.security import SlidingWindowRateLimiter


PRODUCTS = [
    {"id": "shoe-1", "name": "Road running sneaker", "category": "Footwear", "brand": "Stride", "description": "Light running shoes", "price": 2100},
    {"id": "shoe-2", "name": "Trail sneaker", "category": "Footwear", "brand": "Stride", "description": "Outdoor footwear", "price": 2600},
    {"id": "bag-1", "name": "Canvas shoulder bag", "category": "Bags", "brand": "Carry", "description": "Everyday canvas bag", "price": 900},
    {"id": "bag-2", "name": "Travel backpack", "category": "Bags", "brand": "Carry", "description": "Large travel backpack", "price": 1800},
]


class AccountPersonalizationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = JsonDataStore(Path(self.directory.name))
        for collection in ("users", "tenants", "shops", "shop_api_keys", "customers", "products", "events", "orders", "carts", "marketing_consents", "recommendation_requests", "account_searches", "wishlists", "account_tokens", "audit_log", "campaigns"):
            self.store.write_collection(collection, [])
        self.old = {"data_store": main.data_store, "auth_service": main.auth_service,
                    "jwt_secret_key": main.settings.jwt_secret_key, "admin_email": main.settings.admin_email,
                    "admin_password": main.settings.admin_password, "auth_email_enabled": main.settings.auth_email_enabled,
                    "rate_limiter": main.rate_limiter}
        main.data_store = self.store
        main.settings.jwt_secret_key = "account-personalization-test-secret-123456789"
        main.settings.admin_email = "admin@example.test"
        main.settings.admin_password = "AdminPasswordForTests123!"
        main.rate_limiter = SlidingWindowRateLimiter()
        main.auth_service = AuthService(self.store, main.settings.jwt_secret_key)
        main.auth_service.initialize_admin(main.settings.admin_email, main.settings.admin_password)
        self.client = TestClient(main.app)

    def tearDown(self):
        main.data_store = self.old["data_store"]
        main.auth_service = self.old["auth_service"]
        main.settings.jwt_secret_key = self.old["jwt_secret_key"]
        main.settings.admin_email = self.old["admin_email"]
        main.settings.admin_password = self.old["admin_password"]
        main.settings.auth_email_enabled = self.old["auth_email_enabled"]
        main.rate_limiter = self.old["rate_limiter"]
        self.directory.cleanup()

    def register(self, name, email):
        result = self.client.post("/api/auth/register", json={
            "name": name, "email": email, "password": "CustomerPassword123!",
        })
        self.assertEqual(result.status_code, 201, result.text)
        return {"Authorization": f"Bearer {result.json()['access_token']}"}

    def test_interest_search_view_and_wishlist_signals_change_each_users_recommendations(self):
        first = self.register("Sneaker Fan", "sneaker@example.test")
        second = self.register("Bag Fan", "bag@example.test")
        with patch.object(main, "account_catalog_products", return_value=PRODUCTS), patch.object(main.ollama_client, "status", return_value={"available": False}):
            self.assertEqual(self.client.patch("/api/account", headers=first, json={"name": "Sneaker Fan", "interests": ["sneaker"], "marketing_consent": False}).status_code, 200)
            self.assertEqual(self.client.patch("/api/account", headers=second, json={"name": "Bag Fan", "interests": ["bag"], "marketing_consent": False}).status_code, 200)
            self.client.post("/api/account/activity", headers=first, json={"event_type": "search", "query": "running sneaker"})
            self.client.post("/api/account/activity", headers=second, json={"event_type": "search", "query": "travel bag"})
            self.client.post("/api/account/activity", headers=first, json={"event_type": "view", "product_id": "shoe-1"})
            self.client.post("/api/account/activity", headers=second, json={"event_type": "view", "product_id": "bag-1"})
            self.client.post("/api/account/activity", headers=first, json={"event_type": "wishlist_add", "product_id": "shoe-2"})
            rec_first = self.client.get("/api/account/recommendations", headers=first).json()
            rec_second = self.client.get("/api/account/recommendations", headers=second).json()
            account_first = self.client.get("/api/account", headers=first).json()
            account_second = self.client.get("/api/account", headers=second).json()
        self.assertEqual(rec_first["recommendations"][0]["category"], "Footwear")
        self.assertEqual(rec_second["recommendations"][0]["category"], "Bags")
        self.assertNotEqual([row["id"] for row in rec_first["recommendations"]], [row["id"] for row in rec_second["recommendations"]])
        self.assertEqual(rec_first["profile"]["activity_count"], 3)
        self.assertEqual(rec_first["profile"]["search_count"], 1)
        self.assertEqual(rec_second["profile"]["search_count"], 1)
        self.assertEqual(account_first["user"]["name"], "Sneaker Fan")
        self.assertEqual(account_second["user"]["name"], "Bag Fan")
        self.assertEqual([row["id"] for row in account_first["wishlist"]], ["shoe-2"])
        self.assertEqual(account_second["wishlist"], [])
        self.assertEqual([row["id"] for row in account_first["recently_viewed"]], ["shoe-1"])
        self.assertEqual([row["id"] for row in account_second["recently_viewed"]], ["bag-1"])
        request_history = self.store.read_collection("recommendation_requests")
        user_ids = {account_first["user"]["id"], account_second["user"]["id"]}
        self.assertEqual([row["customer_id"] for row in request_history], [account_first["user"]["id"], account_second["user"]["id"]])
        self.assertEqual(len(request_history), 2)
        self.assertTrue(all(row["customer_id"] in user_ids and row["product_ids"] for row in request_history))

    def test_account_recommendations_accept_mixed_products_with_null_marketplace_category(self):
        customer = self.register("Marketplace Shopper", "marketplace-shopper@example.test")
        products = [
            {"id": "local-1", "name": "Canvas backpack", "category": "Bags", "subcategory": "Travel", "tags": ["canvas"]},
            {"id": "Amazon:x2", "name": "Everyday backpack", "category": None, "subcategory": "Travel", "tags": ["canvas", None]},
            {"id": "eBay:item-7", "name": "Running socks", "category": 17, "subcategory": "Accessories", "tags": "sport"},
        ]
        with patch.object(main, "account_catalog_products", return_value=products), patch.object(main.ollama_client, "status", return_value={"available": False}):
            response = self.client.get("/api/account/recommendations", headers=customer)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual({row["id"] for row in response.json()["recommendations"]}, {"local-1", "Amazon:x2", "eBay:item-7"})

    def test_customer_token_cannot_access_admin_user_directory_and_admin_can(self):
        customer = self.register("Customer", "customer@example.test")
        self.assertEqual(self.client.get("/api/admin/users", headers=customer).status_code, 403)
        signed_in = self.client.post("/api/admin/login", json={"email": "admin@example.test", "password": "AdminPasswordForTests123!"})
        self.assertEqual(signed_in.status_code, 200, signed_in.text)
        admin = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
        response = self.client.get("/api/admin/users", headers=admin)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["users"][0]["email"], "customer@example.test")
        self.assertNotIn("password_hash", response.text)
        draft_payload = {"name": "Admin draft", "subject": "Local preview", "content": "No delivery", "audience_segment": "all", "audience_source": "synthetic_demo", "scheduled_at": None}
        draft = self.client.post("/api/admin/campaign-drafts", headers=admin, json=draft_payload)
        self.assertEqual(draft.status_code, 201, draft.text)
        simulation = self.client.post(f"/api/admin/campaign-drafts/{draft.json()['id']}/simulate", headers=admin)
        self.assertEqual(simulation.status_code, 200, simulation.text)
        self.assertEqual(simulation.json()["sent"], 0)

    def test_admin_can_edit_inspect_and_deactivate_customer_with_audit_and_session_revocation(self):
        customer = self.register("Customer One", "one@example.test")
        user = self.store.read_collection("users")[1]
        signed_in = self.client.post("/api/admin/login", json={"email": "admin@example.test", "password": "AdminPasswordForTests123!"})
        admin = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
        self.client.post("/api/account/activity", headers=customer, json={"event_type": "search", "query": "boots"})
        self.assertEqual(self.client.get(f"/api/admin/users/{user['id']}", headers=customer).status_code, 403)
        profile = self.client.get(f"/api/admin/users/{user['id']}", headers=admin)
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(profile.json()["search_history"][0]["query"], "boots")
        updated = self.client.patch(f"/api/admin/users/{user['id']}", headers=admin, json={"name": "Edited Customer", "interests": ["Boots"]})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["name"], "Edited Customer")
        self.assertTrue(any(row["action"] == "admin.user.updated" for row in self.store.read_collection("audit_log")))
        refresh_row = next(row for row in self.store.read_collection("refresh_sessions") if row["user_id"] == user["id"])
        self.assertIsNone(refresh_row["revoked_at"])
        disabled = self.client.patch(f"/api/admin/users/{user['id']}/status", headers=admin, json={"active": False})
        self.assertEqual(disabled.status_code, 200, disabled.text)
        refresh_row = next(row for row in self.store.read_collection("refresh_sessions") if row["user_id"] == user["id"])
        self.assertIsNotNone(refresh_row["revoked_at"])
        self.assertEqual(self.client.get("/api/account", headers=customer).status_code, 401)
        login = self.client.post("/api/auth/login", json={"email": "one@example.test", "password": "CustomerPassword123!"})
        self.assertEqual(login.status_code, 401)
        self.assertTrue(any(row["action"] == "admin.user.deactivated" for row in self.store.read_collection("audit_log")))
        self.assertEqual(self.client.patch(f"/api/admin/users/{user['id']}/status", headers=admin, json={"active": True}).status_code, 200)

    def test_ollama_inventory_and_model_selection_are_admin_only_and_persist_env(self):
        old_model = main.ollama_client.model
        old_setting = main.settings.ollama_model
        signed_in = self.client.post("/api/admin/login", json={"email": "admin@example.test", "password": "AdminPasswordForTests123!"})
        admin = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
        inventory = {"configured": False, "service_available": True, "available": False, "model": "", "installed_model_count": 1, "installed_models": ["qwen2.5:7b"], "status": "model_required"}
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("FLIPKART_AFFILIATE_ID=preserved\nOLLAMA_MODEL=\n", encoding="utf-8")
            with patch.object(main, "PROJECT_ROOT_ENV_FILE", env_path), patch.object(main.ollama_client, "status", return_value=inventory), patch.object(main, "write_audit"):
                customer = self.register("Customer", "ollama-user@example.test")
                self.assertEqual(self.client.get("/api/admin/integrations/ollama/status", headers=customer).status_code, 403)
                self.assertEqual(self.client.get("/api/admin/integrations/ollama/status", headers=admin).json()["installed_models"], ["qwen2.5:7b"])
                response = self.client.put("/api/admin/integrations/ollama/model", headers=admin, json={"model": "qwen2.5:7b"})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("FLIPKART_AFFILIATE_ID=preserved", env_path.read_text(encoding="utf-8"))
                self.assertIn("OLLAMA_MODEL=qwen2.5:7b", env_path.read_text(encoding="utf-8"))
        main.ollama_client.model = old_model
        main.settings.ollama_model = old_setting

    def test_password_reset_uses_configured_smtp_workflow_without_test_email_side_effects(self):
        self.register("Reset User", "reset@example.test")
        main.settings.auth_email_enabled = True
        with patch.object(main, "account_link_base", return_value="http://localhost:5173"), patch.object(main, "send_account_email", return_value=True) as send:
            response = self.client.post("/api/auth/password-reset/request", json={"email": "reset@example.test"})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertIn("If the account exists", response.json()["detail"])
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0], "reset@example.test")
        self.assertEqual(len(self.store.read_collection("account_tokens")), 1)


if __name__ == "__main__":
    unittest.main()
