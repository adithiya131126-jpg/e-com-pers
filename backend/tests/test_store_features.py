import unittest
from unittest.mock import patch

from app import main


class MemoryStore:
    def __init__(self, **collections):
        self.collections = {name: list(rows) for name, rows in collections.items()}

    def read_collection(self, name):
        return [dict(row) for row in self.collections.get(name, [])]

    def write_collection(self, name, rows):
        self.collections[name] = [dict(row) for row in rows]


def sample_store():
    return MemoryStore(
        customers=[{"id": "customer-a", "name": "Demo Customer", "email": "demo@example.test"}],
        products=[
            {"id": "p1", "name": "Everyday Sneaker", "category": "Sneakers", "price": 1000, "stock": 3},
            {"id": "p2", "name": "Canvas Bag", "category": "Bags", "price": 500, "stock": 0},
        ],
        orders=[{"id": "order-a", "customer_id": "customer-a", "status": "pending", "total": 10, "items": []}],
        events=[], carts=[], campaign_logs=[],
    )


class StoreFeatureTests(unittest.TestCase):
    def test_admin_low_stock_report_returns_products_at_threshold(self):
        with patch.object(main, "data_store", sample_store()):
            rows = main.admin_low_stock(3, {"role": "admin"})
        self.assertEqual([row["id"] for row in rows], ["p1", "p2"])

    def test_admin_can_update_catalog_inventory_and_order_status(self):
        store = sample_store()
        with patch.object(main, "data_store", store):
            stock = main.update_product_stock("p1", main.StockUpdateRequest(stock=12), {"role": "admin"})
            status = main.update_order_status("order-a", main.OrderStatusRequest(status="shipped"), {"role": "admin"})

        self.assertEqual(stock["stock"], 12)
        self.assertEqual(status["status"], "shipped")
        self.assertEqual(store.read_collection("products")[0]["stock"], 12)
        self.assertEqual(store.read_collection("orders")[0]["status"], "shipped")


if __name__ == "__main__":
    unittest.main()
