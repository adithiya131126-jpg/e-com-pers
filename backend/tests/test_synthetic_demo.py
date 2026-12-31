import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from app.data_store import JsonDataStore
from fastapi.testclient import TestClient


class MemoryStore:
    def __init__(self):
        self.collections = {}

    def read_collection(self, name):
        return list(self.collections.get(name, []))

    def write_collection(self, name, rows):
        self.collections[name] = list(rows)


class SyntheticDemoTests(unittest.TestCase):
    def setUp(self):
        from app import main
        self.main = main
        self.store = MemoryStore()
        self.store.write_collection("customers", [{"id": "real-customer", "email": "real@example.org"}])
        self.store.write_collection("orders", [{"id": "real-order", "customer_id": "real-customer", "total": 99}])
        self.settings = patch.multiple(main.settings, data_backend="json", demo_mode=True, synthetic_demo_data=True)
        self.settings.start()
        self.store_patch = patch.object(main, "data_store", self.store)
        self.store_patch.start()
        self.guard_patch = patch.object(main, "local_admin_access_enabled", return_value=True)
        self.guard_patch.start()

    def tearDown(self):
        self.guard_patch.stop()
        self.store_patch.stop()
        self.settings.stop()

    def test_load_creates_more_than_one_hundred_synthetic_customers_and_never_touches_real_data(self):
        result = self.main.demo_load(object())
        customers = self.store.read_collection("demo_customers")
        self.assertGreaterEqual(result["customers"], 100)
        self.assertTrue(all(row["email"].endswith("@example.com") for row in customers))
        self.assertEqual(self.store.read_collection("customers")[0]["id"], "real-customer")
        self.assertEqual(self.store.read_collection("orders")[0]["id"], "real-order")
        self.assertGreater(result["events"], result["customers"])

    def test_profile_recommendations_are_personalized_and_include_product_details(self):
        self.main.demo_load(object())
        high_value = self.main.demo_customer_profile("demo-customer-005", object())
        new_customer = self.main.demo_customer_profile("demo-customer-010", object())
        self.assertNotEqual(high_value["customer"]["id"], new_customer["customer"]["id"])
        self.assertEqual(high_value["customer"]["email"], "streetlane.demo.005@example.com")
        self.assertTrue(high_value["recommendations"])
        self.assertTrue(all("reason" in product and "price" in product for product in high_value["recommendations"]))
        self.assertNotEqual([p["id"] for p in high_value["recommendations"]], [p["id"] for p in new_customer["recommendations"]])
        self.assertEqual(high_value["personalized_offer"]["label"], "Demo offer")

    def test_reset_clears_demo_collections_only(self):
        self.main.demo_load(object())
        result = self.main.demo_reset(object())
        self.assertTrue(result["synthetic_only"])
        self.assertEqual(self.store.read_collection("demo_customers"), [])
        self.assertEqual(self.store.read_collection("demo_orders"), [])
        self.assertEqual(self.store.read_collection("customers")[0]["id"], "real-customer")
        self.assertEqual(self.store.read_collection("orders")[0]["id"], "real-order")

    def test_demo_overview_has_synthetic_totals_and_monthly_trends(self):
        self.main.demo_load(object())
        overview = self.main.demo_overview(object())
        self.assertTrue(overview["synthetic"])
        self.assertEqual(overview["customers"], 120)
        self.assertEqual(overview["orders"], len(self.store.read_collection("demo_orders")))
        self.assertEqual(len(overview["monthly_trends"]), 6)
        self.assertTrue(all({"customers", "orders", "revenue"}.issubset(row) for row in overview["monthly_trends"]))
        self.assertTrue(overview["top_products"])
        self.assertTrue(all({"views", "units_sold", "revenue"}.issubset(row) for row in overview["top_products"]))
        self.assertIsNone(overview["campaign_performance"])

    def test_unauthenticated_loopback_admin_reads_only_isolated_synthetic_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonDataStore(Path(directory))
            store.write_collection("customers", [{"id": "private-customer", "email": "private@real.invalid", "name": "Private"}])
            store.write_collection("products", [{"id": "private-product", "name": "Private product"}])
            store.write_collection("demo_customers", [{"id": "demo-customer-1", "name": "Demo customer", "email": "demo@example.com"}])
            store.write_collection("demo_products", [{"id": "demo-product-1", "name": "Demo sneaker", "category": "Sneakers", "price": 100}])
            with patch.object(self.main, "data_store", store), patch.object(self.main.settings, "local_admin_mode", True):
                client = TestClient(self.main.app, base_url="http://127.0.0.1:8000")
                response = client.get("/api/admin/customers")
                overview = client.get("/api/admin/overview")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual([row["id"] for row in response.json()], ["demo-customer-1"])
            self.assertNotIn("private@real.invalid", response.text)
            self.assertEqual(overview.status_code, 200, overview.text)
            self.assertTrue(overview.json()["synthetic"])
            self.assertIn("Synthetic local demo", overview.json()["data_label"])
            self.assertEqual(store.read_collection("products")[0]["id"], "private-product")
            self.assertEqual(store.read_collection("customers")[0]["id"], "private-customer")

    def test_demo_shop_crud_is_local_only_and_never_issues_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonDataStore(Path(directory))
            with patch.object(self.main, "data_store", store):
                client = TestClient(self.main.app, base_url="http://127.0.0.1:8000")
                create = client.post("/api/admin/demo/shops", json={"name": "Fictional Store", "platform": "custom"})
                self.assertEqual(create.status_code, 201, create.text)
                self.assertEqual(create.json()["status"], "registered")
                self.assertNotIn("api_key", create.json())
                shop_id = create.json()["id"]
                changed = client.patch(f"/api/admin/demo/shops/{shop_id}", json={"name": "Updated Fictional Store"})
                self.assertEqual(changed.status_code, 200, changed.text)
                self.assertEqual(changed.json()["name"], "Updated Fictional Store")
                self.assertEqual(client.patch(f"/api/admin/demo/shops/{shop_id}", json={"status": "connected"}).status_code, 422)
                removed = client.delete(f"/api/admin/demo/shops/{shop_id}")
                self.assertEqual(removed.status_code, 200, removed.text)
                self.assertEqual(client.get("/api/admin/demo/shops").json(), [])

    def test_public_discovery_filters_rankings_and_never_exposes_workspace_products(self):
        self.main.demo_load(object())
        stored_demo_products = self.store.read_collection("demo_products")
        stored_demo_products[0]["rating"] = 4.9
        stored_demo_products[0]["rating_count"] = 500
        self.store.write_collection("demo_products", stored_demo_products)
        self.store.write_collection("products", [{"id": "private-product", "name": "Private tenant product", "price": 10}])
        result = self.main.public_product_discovery(query="sneaker", category="Sneakers", sort="price_asc")
        self.assertGreaterEqual(result["total"], 1)
        self.assertTrue(all(row["category"] == "Sneakers" for row in result["products"]))
        self.assertNotIn("private-product", {row["id"] for row in result["products"]})
        self.assertFalse(result["external_catalogues_available"])
        self.assertEqual(len(result["best_selling"]), 8)
        self.assertTrue(all(row["image_url"].startswith("https://images.unsplash.com/photo-") for row in result["products"]))
        self.assertTrue(all(row.get("rating") is None for row in result["products"]))
        self.assertEqual(result["highest_rated"], [])
        prices = [row["price"] for row in result["products"]]
        self.assertEqual(prices, sorted(prices))
        brand = result["products"][0]["brand"]
        filtered_brand = self.main.public_product_discovery(category="Sneakers", brand=brand, min_price=1000, max_price=5000)
        self.assertTrue(all(row["brand"] == brand and 1000 <= row["price"] <= 5000 for row in filtered_brand["products"]))
        rating_filtered = self.main.public_product_discovery(query="sneaker", category="Sneakers", min_rating=4)
        self.assertEqual(rating_filtered["total"], 0)
        similar = self.main.public_similar_products("p001")
        self.assertTrue(similar["products"])
        self.assertTrue(all(row.get("rating") is None for row in similar["products"]))

    def test_customer_search_and_profile_endpoints_return_only_synthetic_history(self):
        self.main.demo_load(object())
        client = TestClient(self.main.app, base_url="http://127.0.0.1:8000")
        searched = client.get("/api/admin/demo/customers?search=demo-customer-005")
        profile_response = client.get("/api/admin/demo/customers/demo-customer-005/profile")
        self.assertEqual(searched.status_code, 200, searched.text)
        self.assertEqual([row["id"] for row in searched.json()], ["demo-customer-005"])
        self.assertEqual(profile_response.status_code, 200, profile_response.text)
        profile = profile_response.json()
        self.assertEqual(profile["customer"]["email"], "streetlane.demo.005@example.com")
        self.assertTrue(profile["orders"])
        self.assertTrue(profile["activity"])
        self.assertTrue(profile["recommendations"])
        self.assertIn("segment", profile["rfm"])
        self.assertIn("value_analytics", profile)
        self.assertTrue(all(row["email"].endswith("@example.com") for row in searched.json()))

    def test_public_personalization_returns_only_demo_persona_and_search_history(self):
        self.main.demo_load(object())
        self.main.record_public_demo_search(self.main.DemoSearchRequest(shopper_id="demo-customer-005", query="sneaker", product_ids=["p001"]))
        result = self.main.public_demo_recommendations("demo-customer-005")
        self.assertEqual(result["shopper"]["segment"], "high_value")
        self.assertIn("sneaker", result["search_history"])
        self.assertTrue(result["recommended_for_you"])
        self.assertNotIn("email", result["shopper"])

    def test_campaign_delivery_entry_points_are_simulation_only(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as error:
            self.main.send_admin_test_email({"id": "local-admin"})
        self.assertEqual(error.exception.status_code, 409)
        with patch.object(self.main.campaign_manager, "preview_target", return_value={"recipients": [{"id": "demo-1"}]}):
            simulated = self.main.run_admin_campaign_target(self.main.CampaignTargetRequest(target_type="segment", target_id="regular"), {"id": "local-admin"})
        self.assertTrue(simulated["simulation"])
        self.assertFalse(simulated["delivery_enabled"])
        self.assertEqual(simulated["sent"], 0)

    def test_campaign_drafts_are_tenant_scoped_and_simulate_without_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonDataStore(Path(directory))
            with patch.object(self.main, "data_store", store):
                self.main.demo_load(object())
                created = self.main.create_campaign_draft(
                    self.main.CampaignDraftRequest(name="June demo", subject="New picks", content="{{first_name}}, see these picks", audience_segment="all", audience_source="synthetic_demo", scheduled_at="2026-12-31T10:00:00Z"),
                    {"id": "owner-a", "role": "owner", "tenant_id": "tenant-a"},
                )
                owner_a = self.main.list_campaign_drafts({"id": "owner-a", "role": "owner", "tenant_id": "tenant-a"})
                owner_b = self.main.list_campaign_drafts({"id": "owner-b", "role": "owner", "tenant_id": "tenant-b"})
                self.assertEqual(len(owner_a["campaigns"]), 1)
                self.assertEqual(owner_b["campaigns"], [])
                self.assertFalse(created["delivery_enabled"])
                result = self.main.simulate_campaign_draft(created["id"], {"id": "owner-a", "role": "owner", "tenant_id": "tenant-a"})
                self.assertEqual(result["matched_customers"], 120)
                self.assertEqual(result["sent"], 0)
                saved = self.main.list_campaign_drafts({"id": "owner-a", "role": "owner", "tenant_id": "tenant-a"})["campaigns"][0]
                self.assertEqual(saved["last_simulation"]["matched_customers"], 120)
                self.assertEqual(saved["last_simulation"]["sent"], 0)
                updated = self.main.update_campaign_draft(
                    created["id"],
                    self.main.CampaignDraftRequest(name="June demo", subject="Changed picks", content="Updated content", audience_segment="all", audience_source="synthetic_demo"),
                    {"id": "owner-a", "role": "owner", "tenant_id": "tenant-a"},
                )
                self.assertNotIn("last_simulation", updated)
                from fastapi import HTTPException
                with self.assertRaises(HTTPException):
                    self.main.simulate_campaign_draft(created["id"], {"id": "owner-b", "role": "owner", "tenant_id": "tenant-b"})

    def test_account_email_dispatch_is_suppressed(self):
        self.assertFalse(self.main.send_account_email("private@example.com", "subject", "body"))

    def test_demo_routes_are_hidden_outside_local_json_demo_mode(self):
        from fastapi import HTTPException
        with patch.object(self.main.settings, "data_backend", "postgres"):
            with self.assertRaises(HTTPException) as error:
                self.main.require_local_demo(object())
        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
