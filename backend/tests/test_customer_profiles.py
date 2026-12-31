import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from app.csv_imports import import_csv


class MemoryStore:
    def __init__(self, collections=None):
        self.collections = collections or {}

    def read_collection(self, name):
        return list(self.collections.get(name, []))

    def write_collection(self, name, rows):
        self.collections[name] = list(rows)


def loaded_sample_store():
    store = MemoryStore()
    csv_dir = Path(__file__).resolve().parents[2] / "frontend" / "public" / "csv"
    for entity in ("customers", "products", "orders"):
        import_csv(entity, (csv_dir / f"sample-{entity}.csv").read_text(encoding="utf-8"), store)
    return store


class CustomerProfileTests(unittest.TestCase):
    def test_profile_contains_customer_rfm_orders_activity_and_five_recommendations(self):
        from app import main

        store = loaded_sample_store()
        with patch.object(main, "data_store", store), patch.object(main.settings, "demo_mode", True):
            profile = main.admin_customer_profile("sample-csv-c001", {"role": "admin"})

        self.assertEqual(profile["customer"]["name"], "Asha Rao")
        self.assertEqual(profile["rfm"]["frequency"], 2)
        self.assertTrue(profile["rfm"]["segment"])
        self.assertEqual(len(profile["orders"]), 2)
        self.assertEqual(profile["activity_total"], 2)
        self.assertEqual(profile["recommendations_available"], 5)
        self.assertTrue(all(item["price"] > 0 and item["reason"] for item in profile["recommendations"]))

    def test_customer_without_activity_gets_five_popular_recommendations(self):
        from app import main

        store = loaded_sample_store()
        store.collections["customers"].append({"id": "new-customer", "name": "New Shopper", "email": "new@example.com"})
        with patch.object(main, "data_store", store), patch.object(main.settings, "demo_mode", True):
            profile = main.admin_customer_profile("new-customer", {"role": "admin"})

        self.assertEqual(profile["activity_total"], 0)
        self.assertEqual(profile["rfm"]["segment"], "No purchases yet")
        self.assertEqual(len(profile["recommendations"]), 5)
        self.assertTrue(all(item["reason"] == "Popular with shoppers" for item in profile["recommendations"]))
        self.assertEqual(profile["orders"], [])

    def test_missing_customer_returns_not_found(self):
        from app import main

        with patch.object(main, "data_store", MemoryStore()), patch.object(main.settings, "demo_mode", True):
            with self.assertRaises(HTTPException) as raised:
                main.admin_customer_profile("missing", {"role": "admin"})
        self.assertEqual(raised.exception.status_code, 404)

    def test_no_products_and_no_history_return_clear_empty_profile_data(self):
        from app import main

        store = MemoryStore({"customers": [{"id": "c1", "name": "Asha"}]})
        with patch.object(main, "data_store", store), patch.object(main.settings, "demo_mode", True):
            profile = main.admin_customer_profile("c1", {"role": "admin"})
        self.assertEqual(profile["recommendations"], [])
        self.assertEqual(profile["activity"], [])
        self.assertEqual(profile["orders"], [])
        self.assertEqual(profile["rfm"]["segment"], "No purchases yet")


if __name__ == "__main__":
    unittest.main()
