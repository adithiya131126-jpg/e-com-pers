import tempfile
import unittest
import json
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError


class AlembicMigrationTests(unittest.TestCase):
    def test_initial_migration_creates_relational_tables(self):
        backend_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "migration-test.sqlite"
            config = Config(str(backend_dir / "alembic.ini"))
            config.set_main_option("script_location", str(backend_dir / "alembic"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")

            command.upgrade(config, "head")

            engine = create_engine(f"sqlite:///{database_path.as_posix()}")
            tables = set(inspect(engine).get_table_names())
            collection_columns = {column["name"] for column in inspect(engine).get_columns("collection_documents")}
            engine.dispose()

        self.assertTrue({"users", "products", "orders", "order_items", "carts", "cart_items", "wishlists", "product_reviews", "customer_events", "customer_segments", "recommendations", "campaigns", "campaign_logs", "marketing_consents", "payments", "collection_documents", "alembic_version", "campaign_frequency_counters", "campaign_send_reservations", "campaign_delivery_resolutions"}.issubset(tables))
        self.assertTrue({"tenant_id", "shop_id"}.issubset(collection_columns))

    def test_initial_migration_refuses_destructive_automatic_downgrade(self):
        backend_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "migration-test.sqlite"
            config = Config(str(backend_dir / "alembic.ini"))
            config.set_main_option("script_location", str(backend_dir / "alembic"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
            command.upgrade(config, "head")
            with self.assertRaisesRegex(RuntimeError, "cannot be downgraded automatically"):
                command.downgrade(config, "base")
            engine = create_engine(f"sqlite:///{database_path.as_posix()}")
            tables = set(inspect(engine).get_table_names())
            engine.dispose()
        self.assertIn("products", tables)

    def test_tenant_constraints_migrate_existing_rows_without_changing_payloads(self):
        backend_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "existing-tenant-data.sqlite"
            engine = create_engine(f"sqlite:///{database_path.as_posix()}")
            with engine.begin() as connection:
                connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
                connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('20261229_0003')")
                connection.exec_driver_sql(
                    "CREATE TABLE users (id VARCHAR(80) PRIMARY KEY, tenant_id VARCHAR(80))"
                )
                connection.exec_driver_sql(
                    "CREATE TABLE collection_documents (id INTEGER PRIMARY KEY, collection VARCHAR(100) NOT NULL, "
                    "tenant_id VARCHAR(80) NOT NULL, shop_id VARCHAR(80) NOT NULL DEFAULT '', "
                    "document_id VARCHAR(200) NOT NULL, position INTEGER NOT NULL, payload JSON NOT NULL, "
                    "CONSTRAINT uq_collection_document_scope UNIQUE(collection, document_id, tenant_id, shop_id))"
                )
                connection.exec_driver_sql(
                    "INSERT INTO users (id, tenant_id) VALUES ('owner-a', 'tenant-a')"
                )
                connection.exec_driver_sql(
                    "INSERT INTO collection_documents VALUES (1, 'shops', 'tenant-a', 'shop-a', 'shop-a', 0, ?)",
                    (json.dumps({"id": "shop-a", "tenant_id": "tenant-a", "name": "A Store"}),),
                )
                connection.exec_driver_sql(
                    "INSERT INTO collection_documents VALUES (2, 'events', 'tenant-a', 'shop-a', 'event-a', 0, ?)",
                    (json.dumps({"id": "event-a", "customer_id": "customer-a"}),),
                )
            engine.dispose()

            config = Config(str(backend_dir / "alembic.ini"))
            config.set_main_option("script_location", str(backend_dir / "alembic"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
            command.upgrade(config, "head")

            engine = create_engine(f"sqlite:///{database_path.as_posix()}")
            with engine.connect() as connection:
                documents = connection.exec_driver_sql(
                    "SELECT collection, tenant_id, shop_id, document_id, position, payload "
                    "FROM collection_documents ORDER BY id"
                ).all()
                tenants = set(connection.exec_driver_sql("SELECT id FROM tenants").scalars())
                shops = connection.exec_driver_sql("SELECT tenant_id, id FROM shops").all()
                document_fks = inspect(connection).get_foreign_keys("collection_documents")
                user_fks = inspect(connection).get_foreign_keys("users")
            engine.dispose()

            engine = create_engine(f"sqlite:///{database_path.as_posix()}")
            with engine.connect() as connection:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                connection.exec_driver_sql("INSERT INTO tenants (id, name, created_at) VALUES ('tenant-b', 'B', CURRENT_TIMESTAMP)")
                connection.exec_driver_sql("INSERT INTO shops (tenant_id, id, name, status, created_at) VALUES ('tenant-b', 'shop-b', 'B shop', 'connected', CURRENT_TIMESTAMP)")
                with self.assertRaises(IntegrityError):
                    connection.exec_driver_sql(
                        "INSERT INTO collection_documents (collection, tenant_id, shop_id, document_id, position, payload) "
                        "VALUES ('events', 'tenant-a', 'shop-b', 'cross-tenant', 0, '{}')"
                    )
            engine.dispose()

        self.assertEqual(len(documents), 2)
        self.assertEqual(
            [(row.collection, row.tenant_id, row.shop_id, row.document_id, row.position) for row in documents],
            [
                ("shops", "tenant-a", "shop-a", "shop-a", 0),
                ("events", "tenant-a", "shop-a", "event-a", 0),
            ],
        )
        self.assertEqual(json.loads(documents[0].payload), {
            "id": "shop-a", "tenant_id": "tenant-a", "name": "A Store",
        })
        self.assertEqual(json.loads(documents[1].payload), {"id": "event-a", "customer_id": "customer-a"})
        self.assertEqual(documents[1].shop_id, "shop-a")
        self.assertIn("tenant-a", tenants)
        self.assertIn(("tenant-a", "shop-a"), shops)
        self.assertTrue(any(fk["referred_table"] == "tenants" for fk in document_fks))
        self.assertTrue(any(fk["referred_table"] == "shops" for fk in document_fks))
        self.assertTrue(any(fk["referred_table"] == "tenants" for fk in user_fks))

    def test_campaign_safety_migration_is_forward_only_and_tenant_scoped(self):
        backend_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "campaign-safety-migration.sqlite"
            config = Config(str(backend_dir / "alembic.ini"))
            config.set_main_option("script_location", str(backend_dir / "alembic"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
            command.upgrade(config, "20261229_0004")
            command.upgrade(config, "head")

            engine = create_engine(f"sqlite:///{database_path.as_posix()}")
            with engine.connect() as connection:
                revision = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                tables = set(inspect(connection).get_table_names())
                frequency_fks = inspect(connection).get_foreign_keys("campaign_frequency_counters")
                reservation_fks = inspect(connection).get_foreign_keys("campaign_send_reservations")
                resolution_fks = inspect(connection).get_foreign_keys("campaign_delivery_resolutions")
            engine.dispose()

            with self.assertRaisesRegex(RuntimeError, "cannot be downgraded automatically"):
                command.downgrade(config, "20261229_0004")

        self.assertEqual(revision, "20261230_0005")
        self.assertTrue({"campaign_frequency_counters", "campaign_send_reservations", "campaign_delivery_resolutions"}.issubset(tables))
        for constraints in (frequency_fks, reservation_fks, resolution_fks):
            self.assertTrue(any(item["referred_table"] == "tenants" for item in constraints))


if __name__ == "__main__":
    unittest.main()
