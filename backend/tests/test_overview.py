import asyncio
import unittest
from pathlib import Path
from unittest.mock import patch

from app.analytics import overview_summary
from app.csv_imports import import_csv


class MemoryStore:
    def __init__(self, collections=None):
        self.collections = collections or {}

    def read_collection(self, name):
        return list(self.collections.get(name, []))

    def write_collection(self, name, rows):
        self.collections[name] = list(rows)


class OverviewTests(unittest.TestCase):
    def test_empty_workspace_returns_zero_metrics_and_no_segments(self):
        summary = overview_summary([], [], [], [])
        self.assertEqual(summary, {
            "customers": 0,
            "orders": 0,
            "revenue": 0,
            "products": 0,
            "segments": [],
            "is_empty": True,
        })

    def test_current_sample_csv_data_populates_all_requested_metrics(self):
        store = MemoryStore()
        csv_dir = Path(__file__).resolve().parents[2] / "frontend" / "public" / "csv"
        for entity in ("customers", "products", "orders"):
            import_csv(entity, (csv_dir / f"sample-{entity}.csv").read_text(encoding="utf-8"), store)

        summary = overview_summary(
            store.read_collection("customers"), store.read_collection("products"),
            store.read_collection("orders"), store.read_collection("events"),
        )
        self.assertEqual((summary["customers"], summary["orders"], summary["products"]), (4, 8, 8))
        self.assertEqual(summary["revenue"], 11940)
        self.assertEqual(sum(segment["customers"] for segment in summary["segments"]), 4)
        self.assertFalse(summary["is_empty"])

    def test_updated_order_upload_refreshes_revenue_and_order_count_without_duplicates(self):
        store = MemoryStore()
        csv_dir = Path(__file__).resolve().parents[2] / "frontend" / "public" / "csv"
        for entity in ("customers", "products"):
            import_csv(entity, (csv_dir / f"sample-{entity}.csv").read_text(encoding="utf-8"), store)
        orders = (csv_dir / "sample-orders.csv").read_text(encoding="utf-8")
        import_csv("orders", orders, store)
        changed = orders.replace(",2,499,", ",2,550,")
        import_csv("orders", changed, store)

        summary = overview_summary(
            store.read_collection("customers"), store.read_collection("products"),
            store.read_collection("orders"), store.read_collection("events"),
        )
        self.assertEqual(summary["orders"], 8)
        self.assertEqual(summary["revenue"], 12042)
        self.assertEqual(len(store.read_collection("orders")), 8)

    def test_admin_overview_endpoint_uses_raw_store_and_preserves_empty_state(self):
        from app import main

        store = MemoryStore()
        with patch.object(main, "data_store", store), patch.object(main.settings, "demo_mode", True):
            summary = main.admin_overview({"role": "admin"})
        self.assertTrue(summary["is_empty"])
        self.assertEqual(summary["customers"], 0)
        self.assertEqual(summary["products"], 0)

    def test_admin_overview_reports_tenant_metrics_and_only_explicit_campaign_attribution(self):
        from app import main

        store = MemoryStore({
            "customers": [{"id": "c1", "name": "A"}],
            "products": [{"id": "p1", "name": "Product", "price": 50}],
            "orders": [],
            "shops": [
                {"id": "unverified", "status": "connected"},
                {"id": "verified", "status": "connected", "verified_at": "2026-12-28T12:00:00Z"},
            ],
            "events": [
                {"id": "open-1", "customer_id": "c1", "campaign_id": "abandoned_cart", "event_type": "campaign_open", "tracking_verified": True, "timestamp": "2026-12-28T12:00:00Z"},
                {"id": "purchase-1", "customer_id": "c1", "campaign_id": "abandoned_cart", "event_type": "purchase", "amount": 50, "timestamp": "2026-12-28T12:00:00Z"},
                {"id": "purchase-2", "customer_id": "c2", "event_type": "purchase", "amount": 100, "timestamp": "2026-12-28T12:00:00Z"},
            ],
            "campaign_logs": [{"campaign_id": "abandoned_cart", "customer_id": "c1", "status": "sent", "test_mode": False}],
            "recommendation_requests": [{"id": "r1"}],
        })
        with patch.object(main, "data_store", store), patch.object(main.settings, "demo_mode", True):
            summary = main.admin_overview({"role": "owner", "tenant_id": "t1"})
        self.assertEqual(summary["connected_shops"], 1)
        self.assertEqual(summary["shop_records"], 2)
        self.assertEqual(summary["tracked_events"], 3)
        self.assertEqual(summary["generated_recommendations"], 1)
        self.assertEqual(summary["campaign_open_rate"], 1)
        self.assertEqual(summary["campaign_click_rate"], 0)
        self.assertEqual(summary["campaign_conversion_rate"], 1)
        self.assertEqual(summary["campaign_attributed_revenue"], 50)


if __name__ == "__main__":
    unittest.main()
