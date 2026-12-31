import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import json
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.models import Base, Order, OrderItem, Product, Shop, Tenant, User, Wishlist
from app.postgres_store import SQLAlchemyDataStore
from app.tenancy import reset_scope, set_scope
from migrate_json_to_postgres import backup_json_data


class PostgresStoreTests(unittest.TestCase):
    def test_store_ping_checks_database_connection(self):
        engine = create_engine("sqlite://")
        store = SQLAlchemyDataStore(sessionmaker(bind=engine))
        store.ping()
        engine.dispose()

    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.store = SQLAlchemyDataStore(self.sessions)

    def tearDown(self):
        self.engine.dispose()

    def test_relational_schema_contains_required_domain_tables(self):
        expected = {
            "users", "products", "orders", "order_items", "carts", "cart_items",
            "wishlists", "product_reviews", "customer_events", "customer_segments",
            "recommendations", "campaigns", "campaign_logs", "marketing_consents", "payments",
        }
        self.assertTrue(expected.issubset(set(Base.metadata.tables)))

    def test_collection_documents_are_scoped_by_tenant_and_shop(self):
        token_a = set_scope("tenant-a", "shop-a")
        try:
            self.store.write_collection("events", [{"id": "same-event", "event_type": "view"}])
        finally:
            reset_scope(token_a)
        token_b = set_scope("tenant-b", "shop-b")
        try:
            self.store.write_collection("events", [{"id": "same-event", "event_type": "purchase"}])
            self.assertEqual(self.store.read_collection("events")[0]["event_type"], "purchase")
        finally:
            reset_scope(token_b)
        token_a = set_scope("tenant-a")
        try:
            self.assertEqual(self.store.read_collection("events")[0]["event_type"], "view")
        finally:
            reset_scope(token_a)
        self.assertEqual(len(self.store.read_collection("events")), 2)

    def test_shop_event_insert_is_idempotent_and_purchase_update_is_atomic_and_scoped(self):
        with self.sessions.begin() as session:
            session.add_all([
                Tenant(id="tenant-a", name="A"), Tenant(id="tenant-b", name="B"),
                Shop(tenant_id="tenant-a", id="shop-a", name="A shop"),
                Shop(tenant_id="tenant-b", id="shop-b", name="B shop"),
            ])
        event = {"id": "shop:event-1", "customer_id": "customer-a", "product_id": "p1", "event_type": "purchase"}
        line = {
            "order_id": "order-a", "customer_id": "customer-a", "currency": "INR",
            "created_at": "2026-12-30T00:00:00+00:00", "purchase_event_id": "event-1",
            "product_id": "p1", "product_name": "Sneaker", "unit_price": 25, "quantity": 2,
        }
        product_update = {"id": "p1", "name": "Sneaker", "price": 25, "stock": 8}
        token = set_scope("tenant-a", "shop-a")
        try:
            self.assertTrue(self.store.insert_shop_integration_event(event, line, product_update))
            self.assertFalse(self.store.insert_shop_integration_event(event, line, product_update))
            self.assertEqual(self.store.read_collection("events"), [{**event, "tenant_id": "tenant-a", "shop_id": "shop-a"}])
            self.assertEqual(self.store.read_collection("orders")[0]["total"], 50)
            self.assertEqual(len(self.store.read_collection("orders")[0]["items"]), 1)
            self.assertEqual(self.store.read_collection("products")[0]["stock"], 8)
        finally:
            reset_scope(token)
        token = set_scope("tenant-b", "shop-b")
        try:
            self.assertTrue(self.store.insert_shop_integration_event(event))
            self.assertEqual(len(self.store.read_collection("events")), 1)
        finally:
            reset_scope(token)

    def test_shop_customer_and_product_upserts_are_scoped_and_repeatable(self):
        with self.sessions.begin() as session:
            session.add_all([
                Tenant(id="tenant-a", name="A"), Tenant(id="tenant-b", name="B"),
                Shop(tenant_id="tenant-a", id="shop-a", name="A shop"),
                Shop(tenant_id="tenant-b", id="shop-b", name="B shop"),
            ])
        token = set_scope("tenant-a", "shop-a")
        try:
            self.assertTrue(self.store.upsert_shop_document("users", {"id": "customer-a", "email": "shared@example.test", "name": "One", "role": "customer"}))
            self.assertFalse(self.store.upsert_shop_document("users", {"id": "customer-a", "email": "shared@example.test", "name": "Updated", "role": "customer"}))
            with self.assertRaisesRegex(ValueError, "already assigned"):
                self.store.upsert_shop_document("users", {"id": "customer-other", "email": "shared@example.test", "name": "Other", "role": "customer"})
            self.assertTrue(self.store.upsert_shop_document("products", {"id": "p1", "name": "First", "price": 10}))
            self.assertFalse(self.store.upsert_shop_document("products", {"id": "p1", "name": "Updated", "price": 15}))
            self.assertEqual(self.store.read_collection("users")[0]["name"], "Updated")
            self.assertEqual(self.store.read_collection("products")[0]["price"], 15)
        finally:
            reset_scope(token)
        token = set_scope("tenant-b", "shop-b")
        try:
            self.assertTrue(self.store.upsert_shop_document("users", {"id": "customer-b", "email": "shared@example.test", "name": "Other tenant", "role": "customer"}))
            self.assertEqual([row["id"] for row in self.store.read_collection("users")], ["customer-b"])
        finally:
            reset_scope(token)

    def test_json_backup_copies_data_without_modifying_the_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "data"
            backups = Path(directory) / "backups"
            source.mkdir()
            original = [{"id": "synthetic-1", "value": "preserved"}]
            file = source / "products.json"
            file.write_text(json.dumps(original), encoding="utf-8")

            backup = backup_json_data(source, backups)

            self.assertEqual(json.loads(file.read_text(encoding="utf-8")), original)
            self.assertEqual(json.loads((backup / "products.json").read_text(encoding="utf-8")), original)

    def test_collection_store_round_trips_ordered_rows_and_mirrors_domain_tables(self):
        customers = [
            {"id": "customer-a", "email": "a@example.test", "name": "A", "interests": ["Shoes"]},
            {"id": "customer-b", "email": "b@example.test", "name": "B", "interests": ["Bags"]},
        ]
        products = [
            {"id": "p1", "name": "Sneaker", "category": "Shoes", "price": 10, "stock": 4},
            {"id": "p2", "name": "Bag", "category": "Bags", "price": 20, "stock": 3},
        ]
        carts = [
            {"customer_id": "customer-a", "product_id": "p1", "quantity": 1},
            {"customer_id": "customer-a", "product_id": "p2", "quantity": 2},
        ]

        self.store.write_collection("customers", customers)
        self.store.write_collection("products", products)
        self.store.write_collection("carts", carts)

        self.assertEqual(self.store.read_collection("customers"), customers)
        self.assertEqual(self.store.read_collection("products"), products)
        self.assertEqual(self.store.read_collection("carts"), carts)
        with self.sessions() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(User)), 2)
            self.assertEqual(session.scalar(select(func.count()).select_from(Product)), 2)

    def test_orders_and_wishlists_are_mirrored_and_wishlist_removal_is_persisted(self):
        self.store.write_collection("customers", [{"id": "customer-a", "email": "a@example.test", "name": "A"}])
        self.store.write_collection("products", [{"id": "p1", "name": "Sneaker", "category": "Shoes", "price": 10}])
        self.store.write_collection("orders", [{
            "id": "order-a", "customer_id": "customer-a", "status": "demo_complete", "total": 10,
            "items": [{"product_id": "p1", "product_name": "Sneaker", "unit_price": 10, "quantity": 1}],
        }])
        wishlist = [{"customer_id": "customer-a", "product_id": "p1"}]
        self.store.write_collection("wishlists", wishlist)
        self.store.write_collection("wishlists", [])

        with self.sessions() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Order)), 1)
            self.assertEqual(session.scalar(select(func.count()).select_from(OrderItem)), 1)
            self.assertEqual(session.scalar(select(func.count()).select_from(Wishlist)), 0)


if __name__ == "__main__":
    unittest.main()
