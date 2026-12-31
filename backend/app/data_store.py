"""Small data access boundary. The app uses JSON locally; Firestore can fit here later."""

import json
import threading
from pathlib import Path
from typing import Any, Protocol

from app.config import settings
from app.tenancy import current_scope


class DataStore(Protocol):
    def read_collection(self, name: str) -> list[dict[str, Any]]: ...
    def write_collection(self, name: str, rows: list[dict[str, Any]]) -> None: ...


class JsonDataStore:
    """Stores each collection as a JSON array in the configured local data folder."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.RLock()

    def read_collection(self, name: str) -> list[dict[str, Any]]:
        with self._write_lock:
            path = self._path(name)
            if not path.exists():
                return []
            with path.open("r", encoding="utf-8") as file:
                rows = json.load(file)
            scope = current_scope()
            if scope is None:
                return rows
            return [row for row in rows if row.get("tenant_id") == scope.tenant_id and (scope.shop_id is None or row.get("shop_id") == scope.shop_id)]

    def write_collection(self, name: str, rows: list[dict[str, Any]]) -> None:
        with self._write_lock:
            self._write_collection_locked(name, rows)

    def _write_collection_locked(self, name: str, rows: list[dict[str, Any]]) -> None:
        scope = current_scope()
        if scope is not None:
            path = self._path(name)
            existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            other_rows = [row for row in existing if not (row.get("tenant_id") == scope.tenant_id and (scope.shop_id is None or row.get("shop_id") == scope.shop_id))]
            scoped_rows = [{**row, "tenant_id": scope.tenant_id, **({"shop_id": scope.shop_id} if scope.shop_id else {})} for row in rows]
            rows = [*other_rows, *scoped_rows]
        with self._path(name).open("w", encoding="utf-8") as file:
            json.dump(rows, file, indent=2)

    def insert_shop_integration_event(
        self, event: dict[str, Any], purchase_line: dict[str, Any] | None = None,
        product_update: dict[str, Any] | None = None,
    ) -> bool:
        """Atomically deduplicate an event and its related local collection updates."""
        with self._write_lock:
            events = self.read_collection("events")
            if any(row.get("id") == event.get("id") for row in events):
                return False
            if purchase_line:
                orders = self.read_collection("orders")
                order = next((row for row in orders if row.get("id") == purchase_line["order_id"]), None)
                if order is None:
                    order = {
                        "id": purchase_line["order_id"], "customer_id": purchase_line["customer_id"],
                        "status": "demo_complete", "currency": purchase_line["currency"],
                        "created_at": purchase_line["created_at"], "total": 0, "items": [],
                    }
                    orders.append(order)
                if str(order.get("customer_id")) != str(purchase_line["customer_id"]):
                    raise ValueError("The order ID is already assigned to another customer.")
                items = order.setdefault("items", [])
                if not any(item.get("purchase_event_id") == purchase_line["purchase_event_id"] for item in items):
                    items.append({key: value for key, value in purchase_line.items() if key not in {"order_id", "customer_id", "currency", "created_at"}})
                    order["total"] = round(sum(float(item.get("unit_price") or 0) * int(item.get("quantity") or 1) for item in items), 2)
                    order["currency"] = purchase_line["currency"]
                    self._write_collection_locked("orders", orders)
            if product_update:
                products = self.read_collection("products")
                if any(str(row.get("id")) == str(product_update["id"]) for row in products):
                    products = [product_update if str(row.get("id")) == str(product_update["id"]) else row for row in products]
                else:
                    products.append(product_update)
                self._write_collection_locked("products", products)
            events.append(event)
            self._write_collection_locked("events", events)
            return True

    def upsert_shop_document(self, collection: str, row: dict[str, Any]) -> bool:
        """Atomically upsert a stable customer/product document in local JSON mode."""
        if collection not in {"customers", "users", "products"}:
            raise ValueError("Unsupported shop document collection.")
        with self._write_lock:
            rows = self.read_collection(collection)
            document_id = str(row.get("id") or "")
            if not document_id:
                raise ValueError("A stable shop document ID is required.")
            email = str(row.get("email") or "").strip().casefold()
            if email and any(str(item.get("email") or "").casefold() == email and str(item.get("id")) != document_id for item in rows):
                raise ValueError("Email is already assigned to another customer.")
            existing_index = next((index for index, item in enumerate(rows) if str(item.get("id")) == document_id), None)
            created = existing_index is None
            if created:
                rows.append(row)
            else:
                rows[existing_index] = row
            self._write_collection_locked(collection, rows)
            return created

    def _path(self, name: str) -> Path:
        # Collection names are internal identifiers, not user supplied file paths.
        if not name.replace("_", "").isalnum():
            raise ValueError("Invalid collection name")
        return self.data_dir / f"{name}.json"


def create_data_store() -> DataStore:
    """Select JSON for local development or PostgreSQL for relational deployments."""
    backend = settings.data_backend.lower()
    if backend == "json":
        return JsonDataStore(settings.data_dir)
    if backend == "postgres":
        from app.database import make_session_factory
        from app.postgres_store import SQLAlchemyDataStore

        return SQLAlchemyDataStore(make_session_factory())
    raise ValueError("DATA_BACKEND must be either 'json' or 'postgres'.")


data_store = create_data_store()
