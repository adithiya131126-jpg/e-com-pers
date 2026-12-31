import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.data_store import JsonDataStore


class ShopIntegrationApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = JsonDataStore(Path(self.temp_dir.name))
        self.store.write_collection("products", [
            {"id": "p1", "name": "Daily Sneaker", "category": "Shoes", "price": 1200, "stock": 4},
            {"id": "p2", "name": "Canvas Shoe", "category": "Shoes", "price": 900, "stock": 5},
        ])
        for name in ("customers", "users", "orders", "events"):
            self.store.write_collection(name, [])
        self.original_store = main.data_store
        self.original_key = main.settings.shop_api_key
        self.original_demo_mode = main.settings.demo_mode
        main.data_store = self.store
        main.settings.shop_api_key = "shop-test-key-that-is-long-enough-123456"
        main.settings.demo_mode = True
        self.client = TestClient(main.app)

    def tearDown(self):
        main.data_store = self.original_store
        main.settings.shop_api_key = self.original_key
        main.settings.demo_mode = self.original_demo_mode
        self.temp_dir.cleanup()

    @property
    def headers(self):
        return {"X-API-Key": main.settings.shop_api_key}

    def test_all_integration_routes_reject_missing_or_invalid_key(self):
        response = self.client.post("/api/integrations/customers", json={"customer_id": "c1", "email": "a@example.test", "name": "A"})
        self.assertEqual(response.status_code, 401)
        response = self.client.get("/api/integrations/customers/c1/recommendations", headers={"X-API-Key": "wrong"})
        self.assertEqual(response.status_code, 401)
        self.assertNotIn(main.settings.shop_api_key, response.text)

    def test_customer_event_deduplication_and_purchase_order_update(self):
        customer = {"customer_id": "shop-c1", "email": "shop-c1@example.test", "name": "Shop Customer", "interests": ["Shoes"]}
        response = self.client.post("/api/integrations/customers", json=customer, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        event = {"event_id": "order-42-p1", "customer_id": "shop-c1", "event_type": "purchase", "product_id": "p1", "order_id": "order-42", "quantity": 2}
        first = self.client.post("/api/integrations/events", json=event, headers=self.headers)
        second = self.client.post("/api/integrations/events", json=event, headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertFalse(first.json()["duplicate"])
        self.assertTrue(second.json()["duplicate"])
        self.assertEqual(len(self.store.read_collection("events")), 1)
        self.assertEqual(len(self.store.read_collection("orders")), 1)
        self.assertEqual(self.store.read_collection("orders")[0]["total"], 2400)
        recommendations = self.client.get("/api/integrations/customers/shop-c1/recommendations", headers=self.headers)
        self.assertEqual(recommendations.status_code, 200, recommendations.text)
        self.assertEqual(recommendations.json()["customer_id"], "shop-c1")
        self.assertEqual(len(recommendations.json()["recommendations"]), 1)

    def test_customer_and_product_ids_are_repeatable_upserts(self):
        customer = {"customer_id": "stable-customer", "email": "stable@example.test", "name": "First Name"}
        first_customer = self.client.post("/api/integrations/customers", json=customer, headers=self.headers)
        updated_customer = self.client.post("/api/integrations/customers", json={**customer, "name": "Updated Name"}, headers=self.headers)
        self.assertEqual(first_customer.status_code, 200)
        self.assertEqual(updated_customer.json()["name"], "Updated Name")
        self.assertEqual(len(self.store.read_collection("customers")), 1)
        conflict = self.client.post("/api/integrations/customers", json={
            "customer_id": "different-customer", "email": "stable@example.test", "name": "Conflict",
        }, headers=self.headers)
        self.assertEqual(conflict.status_code, 409)

        product = {"product_id": "stable-product", "name": "First Product", "price": 10, "stock": 2}
        first_product = self.client.post("/api/integrations/products", json=product, headers=self.headers)
        updated_product = self.client.post("/api/integrations/products", json={**product, "price": 15, "stock": 4}, headers=self.headers)
        self.assertTrue(first_product.json()["created"])
        self.assertFalse(updated_product.json()["created"])
        self.assertEqual(len([row for row in self.store.read_collection("products") if row["id"] == "stable-product"]), 1)
        self.assertEqual(next(row for row in self.store.read_collection("products") if row["id"] == "stable-product")["price"], 15)

    def test_missing_customer_and_product_are_reported(self):
        response = self.client.post("/api/integrations/events", json={"event_id": "evt", "customer_id": "missing", "event_type": "view", "product_id": "p1"}, headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_behavior_price_and_stock_event_types_are_synchronized(self):
        self.client.post("/api/integrations/customers", json={
            "customer_id": "c1", "email": "c1@example.test", "name": "C",
        }, headers=self.headers)
        for event_id, event_type in (
            ("view-1", "product_view"), ("click-1", "product_click"),
            ("cart-1", "add_to_cart"), ("abandon-1", "cart_abandonment"),
        ):
            result = self.client.post("/api/integrations/events", json={
                "event_id": event_id, "customer_id": "c1", "event_type": event_type, "product_id": "p1",
            }, headers=self.headers)
            self.assertEqual(result.status_code, 200, result.text)
        restock = self.client.post("/api/integrations/events", json={
            "event_id": "restock-1", "customer_id": "c1", "event_type": "restock", "product_id": "p1", "quantity": 22,
        }, headers=self.headers)
        price = self.client.post("/api/integrations/events", json={
            "event_id": "price-1", "customer_id": "c1", "event_type": "price_change", "product_id": "p1", "amount": 1350,
        }, headers=self.headers)
        self.assertEqual(restock.status_code, 200, restock.text)
        self.assertEqual(price.status_code, 200, price.text)
        product = next(row for row in self.store.read_collection("products") if row["id"] == "p1")
        self.assertEqual(product["stock"], 22)
        self.assertEqual(product["price"], 1350)
        event_types = {row["event_type"] for row in self.store.read_collection("events")}
        self.assertTrue({"view", "click", "add_to_cart", "cart_abandonment", "restock", "price_change"}.issubset(event_types))

    def test_purchase_events_accumulate_order_lines_and_total(self):
        self.client.post("/api/integrations/customers", json={"customer_id": "c1", "email": "c1@example.test", "name": "C"}, headers=self.headers)
        first = self.client.post("/api/integrations/events", json={
            "event_id": "line-1", "customer_id": "c1", "event_type": "purchase", "product_id": "p1", "order_id": "order-multi", "quantity": 2,
        }, headers=self.headers)
        second = self.client.post("/api/integrations/events", json={
            "event_id": "line-2", "customer_id": "c1", "event_type": "purchase", "product_id": "p2", "order_id": "order-multi", "quantity": 3,
        }, headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        order = next(row for row in self.store.read_collection("orders") if row["id"] == "order-multi")
        self.assertEqual(order["total"], 5100)
        self.assertEqual(len(order["items"]), 2)
        self.client.post("/api/integrations/customers", json={"customer_id": "c1", "email": "c1@example.test", "name": "C"}, headers=self.headers)
        response = self.client.post("/api/integrations/events", json={"event_id": "evt", "customer_id": "c1", "event_type": "view", "product_id": "missing"}, headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_concurrent_retries_store_one_event_and_one_purchase_line(self):
        self.client.post("/api/integrations/customers", json={
            "customer_id": "c1", "email": "c1@example.test", "name": "C",
        }, headers=self.headers)
        event = {
            "event_id": "concurrent-order-line", "customer_id": "c1", "event_type": "purchase",
            "product_id": "p1", "order_id": "concurrent-order", "quantity": 2,
        }
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(
                lambda _index: self.client.post("/api/integrations/events", json=event, headers=self.headers),
                range(16),
            ))
        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.assertEqual(sum(not response.json()["duplicate"] for response in responses), 1)
        self.assertEqual(sum(response.json()["duplicate"] for response in responses), 15)
        events = [row for row in self.store.read_collection("events") if row.get("id") == "shop:concurrent-order-line"]
        self.assertEqual(len(events), 1)
        orders = [row for row in self.store.read_collection("orders") if row.get("id") == "concurrent-order"]
        self.assertEqual(len(orders), 1)
        self.assertEqual(len(orders[0]["items"]), 1)
        self.assertEqual(orders[0]["total"], 2400)

    def test_recommendation_limit_is_bounded(self):
        self.client.post("/api/integrations/customers", json={"customer_id": "c1", "email": "c1@example.test", "name": "C"}, headers=self.headers)
        response = self.client.get("/api/integrations/customers/c1/recommendations?limit=11", headers=self.headers)
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
