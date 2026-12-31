"""Validated, repeatable CSV imports for customer, product, and order data."""

import csv
import math
from datetime import datetime, timezone
from io import StringIO
from typing import Any


MAX_CSV_ROWS = 10_000

HEADERS = {
    "customers": {"id", "name", "email", "city", "interests"},
    "products": {"id", "name", "category", "price"},
    "orders": {"order_id", "customer_id", "product_id", "quantity", "unit_price", "ordered_at"},
}


class CsvImportError(ValueError):
    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors or []


def _parse_rows(entity: str, content: str) -> list[dict[str, str]]:
    if entity not in HEADERS:
        raise CsvImportError("Choose customers, products, or orders.")
    try:
        reader = csv.DictReader(StringIO(content.lstrip("\ufeff")))
        if not reader.fieldnames:
            raise CsvImportError("The CSV file must include a header row.")
        headers = [str(header or "").strip().lower() for header in reader.fieldnames]
        if len(headers) != len(set(headers)):
            raise CsvImportError("The CSV file contains duplicate column names.")
        missing = sorted(HEADERS[entity] - set(headers))
        if missing:
            raise CsvImportError(f"Missing required columns: {', '.join(missing)}.")

        rows = []
        for row_number, raw in enumerate(reader, start=2):
            if row_number > MAX_CSV_ROWS + 1:
                raise CsvImportError(f"CSV files may contain at most {MAX_CSV_ROWS:,} rows.")
            if None in raw:
                raise CsvImportError("A row has more values than the header has columns.", [f"Row {row_number}: extra values."])
            row = {headers[index]: (value or "").strip() for index, value in enumerate(raw.values())}
            if not any(row.values()):
                continue
            rows.append((row_number, row))
        if not rows:
            raise CsvImportError("The CSV file does not contain any data rows.")
        return rows
    except csv.Error as error:
        raise CsvImportError("The file could not be read as a valid CSV.") from error


def _number(value: str, row_number: int, field: str, *, integer: bool = False, minimum: float = 0) -> int | float:
    try:
        parsed = int(value) if integer else float(value)
        if not math.isfinite(parsed) or parsed < minimum:
            raise ValueError
        return parsed
    except (ValueError, TypeError):
        kind = "whole number" if integer else "number"
        raise ValueError(f"Row {row_number}: {field} must be a {kind} of at least {minimum:g}.") from None


def _timestamp(value: str, row_number: int) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise ValueError(f"Row {row_number}: ordered_at must be an ISO date or timestamp.") from None


def _merge_by_id(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    result = list(existing)
    positions = {str(row.get("id")): index for index, row in enumerate(result) if row.get("id")}
    created = updated = 0
    for row in incoming:
        key = str(row["id"])
        if key in positions:
            result[positions[key]] = {**result[positions[key]], **row}
            updated += 1
        else:
            positions[key] = len(result)
            result.append(row)
            created += 1
    return result, created, updated


def import_csv(entity: str, content: str, store) -> dict:
    """Validate the full file, then merge rows by stable IDs without duplicates."""
    parsed_rows = _parse_rows(entity, content)
    errors: list[str] = []
    incoming: list[dict[str, Any]] = []
    seen: set[str] = set()

    if entity == "customers":
        seen_emails: set[str] = set()
        existing_email_ids = {
            str(row.get("email", "")).strip().casefold(): str(row.get("id"))
            for row in store.read_collection("customers") if row.get("email") and row.get("id")
        }
        for row_number, row in parsed_rows:
            customer_id, name, email = row.get("id", ""), row.get("name", ""), row.get("email", "")
            if not customer_id or not name or not email:
                errors.append(f"Row {row_number}: id, name, and email are required.")
                continue
            normalized_email = email.casefold()
            if customer_id in seen or normalized_email in seen_emails:
                errors.append(f"Row {row_number}: duplicate customer id or email in this file.")
                continue
            if normalized_email in existing_email_ids and existing_email_ids[normalized_email] != customer_id:
                errors.append(f"Row {row_number}: email is already assigned to customer id '{existing_email_ids[normalized_email]}'.")
                continue
            seen.add(customer_id)
            seen_emails.add(normalized_email)
            interests = [item.strip() for item in row.get("interests", "").split("|") if item.strip()]
            incoming.append({
                "id": customer_id, "name": name, "email": email,
                "city": row.get("city", ""), "interests": interests,
                "is_inactive": row.get("is_inactive", "").casefold() in {"true", "1", "yes"},
            })

    elif entity == "products":
        for row_number, row in parsed_rows:
            product_id, name, category = row.get("id", ""), row.get("name", ""), row.get("category", "")
            if not product_id or not name or not category:
                errors.append(f"Row {row_number}: id, name, and category are required.")
                continue
            if product_id in seen:
                errors.append(f"Row {row_number}: duplicate product id in this file.")
                continue
            seen.add(product_id)
            try:
                price = _number(row.get("price", ""), row_number, "price")
                stock = _number(row.get("stock", "0") or "0", row_number, "stock", integer=True)
            except ValueError as error:
                errors.append(str(error))
                continue
            incoming.append({
                "id": product_id, "name": name, "category": category,
                "subcategory": row.get("subcategory", ""), "price": price,
                "description": row.get("description", ""),
                "tags": [item.strip() for item in row.get("tags", "").split("|") if item.strip()],
                "stock": stock, "image_url": row.get("image_url", ""),
            })

    else:
        current_customers = {str(row.get("id")) for row in store.read_collection("customers")}
        current_products = {str(row.get("id")) for row in store.read_collection("products")}
        order_lines: dict[str, dict[str, Any]] = {}
        seen_lines: set[tuple[str, str]] = set()
        for row_number, row in parsed_rows:
            order_id, customer_id, product_id = row.get("order_id", ""), row.get("customer_id", ""), row.get("product_id", "")
            if not order_id or not customer_id or not product_id:
                errors.append(f"Row {row_number}: order_id, customer_id, and product_id are required.")
                continue
            if customer_id not in current_customers:
                errors.append(f"Row {row_number}: customer_id '{customer_id}' was not found; import customers first.")
                continue
            if product_id not in current_products:
                errors.append(f"Row {row_number}: product_id '{product_id}' was not found; import products first.")
                continue
            line_key = (order_id, product_id)
            if line_key in seen_lines:
                errors.append(f"Row {row_number}: duplicate product line for order_id '{order_id}'.")
                continue
            seen_lines.add(line_key)
            try:
                quantity = _number(row.get("quantity", ""), row_number, "quantity", integer=True, minimum=1)
                unit_price = _number(row.get("unit_price", ""), row_number, "unit_price")
                ordered_at = _timestamp(row.get("ordered_at", ""), row_number)
            except ValueError as error:
                errors.append(str(error))
                continue
            line = {
                "product_id": product_id,
                "product_name": next((p.get("name", "") for p in store.read_collection("products") if p.get("id") == product_id), ""),
                "unit_price": unit_price, "quantity": quantity,
            }
            group = order_lines.setdefault(order_id, {
                "id": order_id, "customer_id": customer_id, "status": row.get("status", "completed") or "completed",
                "currency": (row.get("currency", "INR") or "INR").upper(),
                "created_at": ordered_at, "items": [], "total": 0.0,
            })
            if group["customer_id"] != customer_id or group["created_at"] != ordered_at:
                errors.append(f"Row {row_number}: rows in order '{order_id}' must share customer_id and ordered_at.")
                continue
            group["items"].append(line)
            group["total"] += unit_price * quantity

        incoming = list(order_lines.values())

    if errors:
        raise CsvImportError("The CSV has invalid rows. Nothing was imported.", errors[:25])

    existing = store.read_collection(entity)
    merged, created, updated = _merge_by_id(existing, incoming)
    store.write_collection(entity, merged)

    if entity == "orders":
        events = store.read_collection("events")
        customer_by_id = {str(row.get("id")): row for row in store.read_collection("customers")}
        product_by_id = {str(row.get("id")): row for row in store.read_collection("products")}
        current_imported_ids = set()
        for order in incoming:
            customer = customer_by_id[order["customer_id"]]
            if order["status"].strip().casefold() in {"cancelled", "canceled", "refunded"}:
                continue
            for item in order["items"]:
                event_id = f"csv-order:{order['id']}:{item['product_id']}"
                current_imported_ids.add(event_id)
                purchase_event = {
                    "id": event_id, "customer_id": order["customer_id"],
                    "customer_name": customer.get("name", ""), "product_id": item["product_id"],
                    "product_name": product_by_id[item["product_id"]].get("name", ""),
                    "event_type": "purchase", "timestamp": order["created_at"],
                    "quantity": item["quantity"], "amount": item["unit_price"] * item["quantity"],
                    "order_id": order["id"], "source": "csv_import",
                }
                old_index = next((index for index, event in enumerate(events) if event.get("id") == event_id), None)
                if old_index is None:
                    events.append(purchase_event)
                else:
                    events[old_index] = purchase_event
        uploaded_order_ids = {order["id"] for order in incoming}
        events = [
            event for event in events
            if not (str(event.get("id", "")).startswith("csv-order:")
                    and str(event.get("order_id", "")) in uploaded_order_ids
                    and event.get("id") not in current_imported_ids)
        ]
        store.write_collection("events", events)

    return {"entity": entity, "rows_received": len(incoming), "created": created, "updated": updated}
