import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app.analytics import segment_summary
from app.csv_imports import import_csv


class MemoryStore:
    def __init__(self, collections=None):
        self.collections = collections or {}

    def read_collection(self, name):
        return list(self.collections.get(name, []))

    def write_collection(self, name, rows):
        self.collections[name] = list(rows)


def load_sample_data():
    store = MemoryStore()
    csv_dir = Path(__file__).resolve().parents[2] / "frontend" / "public" / "csv"
    for entity in ("customers", "products", "orders"):
        import_csv(entity, (csv_dir / f"sample-{entity}.csv").read_text(encoding="utf-8"), store)
    return store


class SegmentTests(unittest.TestCase):
    def test_lifecycle_cohorts_and_clv_require_sufficient_history(self):
        now = datetime.now(timezone.utc)
        customers = [
            {"id": "new", "name": "New", "created_at": now.isoformat()},
            {"id": "inactive", "name": "Inactive", "created_at": (now - timedelta(days=500)).isoformat()},
            {"id": "returning", "name": "Returning"},
            {"id": "loyal", "name": "Loyal"},
            {"id": "vip", "name": "VIP"},
            {"id": "steady", "name": "Steady"},
            {"id": "at-risk", "name": "At Risk"},
        ]
        events = []
        for customer_id, count, amount, days in (
            ("returning", 2, 20, [40, 10]),
            ("loyal", 3, 30, [220, 100, 20]),
            ("vip", 5, 100, [210, 160, 110, 60, 10]),
            ("steady", 2, 15, [50, 20]),
            ("at-risk", 1, 25, [120]),
        ):
            for index, ago in enumerate(days):
                events.append({
                    "id": f"{customer_id}-{index}", "customer_id": customer_id,
                    "product_id": "p1", "event_type": "purchase",
                    "timestamp": (now - timedelta(days=ago)).isoformat(),
                    "order_id": f"{customer_id}-order-{index}", "amount": amount,
                })
        summary = segment_summary(customers, events, [{"id": "p1", "name": "Item", "price": 10}])
        rows = {row["customer_id"]: row for group in summary["segments"] for row in group["customers"]}
        self.assertEqual(rows["new"]["lifecycle_segment"], "New customers")
        self.assertEqual(rows["inactive"]["lifecycle_segment"], "Inactive customers")
        self.assertEqual(rows["returning"]["lifecycle_segment"], "Returning customers")
        self.assertEqual(rows["loyal"]["lifecycle_segment"], "Loyal customers")
        self.assertEqual(rows["vip"]["lifecycle_segment"], "VIP customers")
        self.assertEqual(rows["at-risk"]["lifecycle_segment"], "At-risk customers")
        self.assertIsNone(rows["returning"]["estimated_clv_12m"])
        self.assertGreater(rows["vip"]["estimated_clv_12m"], 0)
        self.assertIn("12-month horizon", rows["vip"]["clv_estimate_method"])

    def test_empty_customer_data_has_clear_empty_status(self):
        summary = segment_summary([], [], [])
        self.assertEqual(summary["data_status"], "empty")
        self.assertEqual(summary["segments"], [])
        self.assertIn("No customer data", summary["status_message"])

    def test_customers_without_orders_are_listed_as_no_purchase_history(self):
        customers = [{"id": "c1", "name": "Asha", "email": "asha@example.com"}]
        summary = segment_summary(customers, [], [{"id": "p1", "name": "Item", "price": 10}])
        self.assertEqual(summary["data_status"], "no_purchase_history")
        segment = summary["segments"][0]
        self.assertEqual(segment["name"], "No purchases yet")
        self.assertIn("welcome journey", segment["suggested_action"])
        self.assertEqual(segment["customers"][0]["customer_id"], "c1")

    def test_sample_import_has_plain_guidance_and_each_customer_rfm_row(self):
        store = load_sample_data()
        summary = segment_summary(
            store.read_collection("customers"), store.read_collection("events"), store.read_collection("products"),
        )
        self.assertEqual(summary["data_status"], "limited_data")
        self.assertEqual(summary["customers_with_purchase_history"], 4)
        grouped = [customer for segment in summary["segments"] for customer in segment["customers"]]
        self.assertEqual(len(grouped), 4)
        self.assertEqual({row["customer_id"] for row in grouped}, {f"sample-csv-c00{i}" for i in range(1, 5)})
        self.assertTrue(all({"recency_days", "frequency", "monetary", "segment"}.issubset(row) for row in grouped))
        self.assertTrue(all(segment["description"] and segment["suggested_action"] for segment in summary["segments"]))

    def test_protected_segments_route_uses_the_current_customer_store(self):
        from app import main

        with patch.object(main, "data_store", MemoryStore()), patch.object(main.settings, "demo_mode", True):
            result = main.admin_segments({"role": "admin"})
        self.assertEqual(result["data_status"], "empty")


if __name__ == "__main__":
    unittest.main()
