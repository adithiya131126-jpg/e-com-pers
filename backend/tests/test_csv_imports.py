import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch

from app.analytics import build_rfm
from app.csv_imports import CsvImportError, import_csv
from app.recommendations import recommend_products


class MemoryStore:
    def __init__(self):
        self.collections = {}

    def read_collection(self, name):
        return list(self.collections.get(name, []))

    def write_collection(self, name, rows):
        self.collections[name] = list(rows)


class CsvRequest:
    def __init__(self, content):
        self.headers = {"content-length": str(len(content))}
        self.content = content

    async def body(self):
        return self.content


CUSTOMERS = """id,name,email,city,interests,is_inactive
c1,Asha,asha@example.com,Bengaluru,beauty|skin,false
c2,Dev,dev@example.com,Mumbai,audio|electronics,false
"""

PRODUCTS = """id,name,category,subcategory,price,description,tags,stock,image_url
p1,Hydration serum,Beauty,Skincare,499,Daily serum,hydration|skin,10,
p2,Night cream,Beauty,Skincare,649,Night care,hydration|skin,8,
p3,Wireless buds,Electronics,Audio,2499,Portable audio,wireless|audio,20,
"""

ORDERS = """order_id,customer_id,product_id,quantity,unit_price,ordered_at,status,currency
o1,c1,p1,2,499,2026-11-20T10:15:00Z,completed,INR
o2,c2,p3,1,2499,2026-12-17T12:20:00Z,completed,INR
"""


class CsvImportTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()

    def test_sample_entities_join_and_reupload_updates_without_duplicates(self):
        self.assertEqual(import_csv("customers", CUSTOMERS, self.store)["created"], 2)
        self.assertEqual(import_csv("products", PRODUCTS, self.store)["created"], 3)
        first = import_csv("orders", ORDERS, self.store)
        self.assertEqual(first["created"], 2)
        self.assertEqual(len(self.store.read_collection("orders")), 2)
        self.assertEqual(len(self.store.read_collection("events")), 2)
        repeated = import_csv("orders", ORDERS, self.store)
        self.assertEqual((repeated["created"], repeated["updated"]), (0, 2))
        self.assertEqual(len(self.store.read_collection("orders")), 2)
        self.assertEqual(len(self.store.read_collection("events")), 2)

    def test_downloadable_sample_files_import_in_dependency_order(self):
        csv_dir = Path(__file__).resolve().parents[2] / "frontend" / "public" / "csv"
        for entity in ("customers", "products", "orders"):
            result = import_csv(entity, (csv_dir / f"sample-{entity}.csv").read_text(encoding="utf-8"), self.store)
            self.assertGreater(result["created"], 0)
        self.assertEqual(len(self.store.read_collection("customers")), 4)
        self.assertEqual(len(self.store.read_collection("products")), 8)
        self.assertEqual(len(self.store.read_collection("orders")), 8)
        self.assertEqual(len(self.store.read_collection("events")), 8)

    def test_updated_order_values_flow_into_rfm_and_recommendations(self):
        import_csv("customers", CUSTOMERS, self.store)
        import_csv("products", PRODUCTS, self.store)
        import_csv("orders", ORDERS, self.store)
        changed_orders = ORDERS.replace(",2,499,", ",3,550,")
        result = import_csv("orders", changed_orders, self.store)
        self.assertEqual(result["updated"], 2)

        rfm = build_rfm(self.store.read_collection("customers"), self.store.read_collection("events"), self.store.read_collection("products"))
        customer_one = next(row for row in rfm if row["customer_id"] == "c1")
        self.assertEqual(customer_one["monetary"], 1650)
        picks = recommend_products("c1", self.store.read_collection("products"), self.store.read_collection("events"), limit=5)
        self.assertTrue(picks)
        self.assertNotIn("p1", [product["id"] for product in picks])

    def test_bad_order_reference_rejects_whole_import_without_writes(self):
        import_csv("customers", CUSTOMERS, self.store)
        original = "order_id,customer_id,product_id,quantity,unit_price,ordered_at\no1,c1,missing,1,10,2026-12-10T00:00:00Z\n"
        with self.assertRaises(CsvImportError) as raised:
            import_csv("orders", original, self.store)
        self.assertIn("import products first", str(raised.exception.errors))
        self.assertEqual(self.store.read_collection("orders"), [])
        self.assertEqual(self.store.read_collection("events"), [])

    def test_duplicate_customer_email_in_file_is_rejected_without_writes(self):
        content = "id,name,email,city,interests\na,A,shared@example.com,,\nb,B,shared@example.com,,\n"
        with self.assertRaises(CsvImportError):
            import_csv("customers", content, self.store)
        self.assertEqual(self.store.read_collection("customers"), [])

    def test_customer_and_product_reuploads_update_by_id(self):
        import_csv("customers", CUSTOMERS, self.store)
        import_csv("products", PRODUCTS, self.store)
        changed_customers = CUSTOMERS.replace("Asha,asha", "Asha Rao,asha")
        changed_products = PRODUCTS.replace("Hydration serum", "Hydration serum plus")
        self.assertEqual(import_csv("customers", changed_customers, self.store)["updated"], 2)
        self.assertEqual(import_csv("products", changed_products, self.store)["updated"], 3)
        self.assertEqual(len(self.store.read_collection("customers")), 2)
        self.assertEqual(len(self.store.read_collection("products")), 3)

    def test_admin_import_route_syncs_csv_customers_to_production_accounts(self):
        from app import main

        content = b"id,name,email,city,interests\nc1,Asha,asha@example.com,Bengaluru,beauty\n"
        with patch.object(main, "data_store", self.store), patch.object(main.settings, "demo_mode", False):
            result = asyncio.run(main.import_admin_csv("customers", CsvRequest(content), {"role": "admin"}))
        self.assertEqual(result["created"], 1)
        self.assertEqual(self.store.read_collection("users")[0]["role"], "customer")
        self.assertEqual(self.store.read_collection("users")[0]["email"], "asha@example.com")


if __name__ == "__main__":
    unittest.main()
