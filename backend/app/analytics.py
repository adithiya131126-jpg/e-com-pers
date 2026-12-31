"""RFM calculations and dashboard totals for the admin page."""

from datetime import datetime, timedelta, timezone
import math

SEGMENT_NAMES = ["Loyal regulars", "Steady shoppers", "Occasional shoppers", "At risk or inactive"]


def build_rfm(customers: list[dict], events: list[dict], products: list[dict]) -> list[dict]:
    """Calculate recency, purchase frequency, and total spend per customer."""
    now = datetime.now(timezone.utc)
    product_prices = {product["id"]: product["price"] for product in products}
    purchases_by_customer: dict[str, list[dict]] = {}
    for event in events:
        if event.get("event_type") != "purchase":
            continue
        when = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        amount = event.get("amount")
        if amount is None:
            amount = product_prices.get(event["product_id"], 0) * event.get("quantity", 1)
        purchases_by_customer.setdefault(event["customer_id"], []).append({
            "order_id": event.get("order_id") or event.get("id") or event["timestamp"],
            "purchased_at": when,
            "amount": float(amount),
        })

    rows = []
    for customer in customers:
        customer_purchases = purchases_by_customer.get(customer["id"], [])
        if not customer_purchases:
            recency_days, frequency, monetary = 365, 0, 0.0
        else:
            last_purchase = max(p["purchased_at"] for p in customer_purchases)
            recency_days = max(0, (now - last_purchase).days)
            order_ids = {p["order_id"] for p in customer_purchases}
            frequency = len(order_ids)
            monetary = sum(p["amount"] for p in customer_purchases)
        rows.append({
            "customer_id": customer["id"],
            "name": customer["name"],
            "recency_days": recency_days,
            "has_purchase": frequency > 0,
            "frequency": frequency,
            "monetary": round(monetary, 2),
        })

    segmented = add_segments(rows)
    purchased_values = sorted(row["monetary"] for row in segmented if row["frequency"] > 0)
    vip_threshold = purchased_values[min(len(purchased_values) - 1, math.ceil(len(purchased_values) * 0.9) - 1)] if len(purchased_values) >= 5 else None
    customers_by_id = {str(customer.get("id")): customer for customer in customers}
    for row in segmented:
        customer = customers_by_id.get(str(row["customer_id"]), {})
        frequency = row["frequency"]
        recency = row["recency_days"]
        if frequency == 0:
            created = customer.get("created_at")
            try:
                created_at = datetime.fromisoformat(str(created).replace("Z", "+00:00")) if created else None
                if created_at and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except ValueError:
                created_at = None
            age_days = max(0, (now - created_at).days) if created_at else 0
            lifecycle = "New customers" if age_days <= 30 else "Inactive customers"
        elif recency > 180:
            lifecycle = "Inactive customers"
        elif recency > 60:
            lifecycle = "At-risk customers"
        elif vip_threshold is not None and frequency >= 5 and row["monetary"] >= vip_threshold:
            lifecycle = "VIP customers"
        elif frequency >= 3:
            lifecycle = "Loyal customers"
        elif frequency >= 2:
            lifecycle = "Returning customers"
        else:
            lifecycle = "New customers"
        row["lifecycle_segment"] = lifecycle
        row["estimated_clv_12m"] = None
        row["clv_estimate_method"] = None
        purchases = purchases_by_customer.get(str(row["customer_id"]), [])
        if frequency >= 3 and len(purchases) >= 3:
            span_days = max(1, (max(p["purchased_at"] for p in purchases) - min(p["purchased_at"] for p in purchases)).days)
            if span_days >= 90:
                row["estimated_clv_12m"] = round(row["monetary"] * 365 / span_days, 2)
                row["clv_estimate_method"] = "Annualized observed purchase value over a 12-month horizon"
    return segmented


def add_segments(rfm_rows: list[dict]) -> list[dict]:
    """Scale the RFM values, cluster them, and give each cluster a plain name."""
    if not rfm_rows:
        return []
    if all(row["frequency"] == 0 for row in rfm_rows):
        return [{**row, "segment": "No purchases yet"} for row in rfm_rows]

    # Build feature matrix
    features = []
    for row in rfm_rows:
        features.append([
            row["recency_days"],
            math.log1p(row["frequency"]),
            math.log1p(row["monetary"]),
        ])

    # StandardScaler (z-score normalization)
    n = len(features)
    means = [sum(f[i] for f in features) / n for i in range(3)]
    stds = []
    for i in range(3):
        variance = sum((f[i] - means[i]) ** 2 for f in features) / n
        stds.append(math.sqrt(variance) if variance > 0 else 1.0)
    scaled = [[(f[i] - means[i]) / stds[i] for i in range(3)] for f in features]

    # KMeans clustering (pure Python, k-means++ init, 4 clusters max)
    unique_rows = len({tuple(round(v, 6) for v in row) for row in scaled})
    cluster_count = min(4, len(rfm_rows), unique_rows)
    if cluster_count < 1:
        cluster_count = 1

    labels = _kmeans(scaled, cluster_count, random_state=42)

    # Rank clusters by value (frequency + monetary - recency)
    center_sums: dict[int, list[float]] = {}
    center_counts: dict[int, int] = {}
    for idx, label in enumerate(labels):
        center_sums.setdefault(label, [0.0, 0.0, 0.0])
        center_counts.setdefault(label, 0)
        for i in range(3):
            center_sums[label][i] += scaled[idx][i]
        center_counts[label] += 1

    center_rows = {}
    for label in center_sums:
        count = center_counts[label]
        center_rows[label] = [center_sums[label][i] / count for i in range(3)]

    value_order = sorted(
        center_rows.keys(),
        key=lambda c: center_rows[c][1] + center_rows[c][2] - center_rows[c][0],
        reverse=True,
    )
    names = {cluster: SEGMENT_NAMES[index] for index, cluster in enumerate(value_order)}

    return [{**row, "segment": names[label]} for row, label in zip(rfm_rows, labels)]


def _kmeans(data: list[list[float]], k: int, random_state: int = 42, max_iter: int = 300) -> list[int]:
    """Simple KMeans with deterministic initialization."""
    n = len(data)
    if k >= n:
        return list(range(n))

    # Deterministic init: pick first k points spaced evenly
    import random
    rng = random.Random(random_state)
    indices = list(range(n))
    rng.shuffle(indices)
    centroids = [list(data[i]) for i in indices[:k]]

    labels = [0] * n
    for _ in range(max_iter):
        # Assign
        new_labels = []
        for point in data:
            distances = [sum((point[j] - centroids[c][j]) ** 2 for j in range(len(point))) for c in range(k)]
            new_labels.append(min(range(k), key=lambda c: distances[c]))
        if new_labels == labels:
            break
        labels = new_labels

        # Update centroids
        for c in range(k):
            members = [data[i] for i in range(n) if labels[i] == c]
            if members:
                centroids[c] = [sum(m[j] for m in members) / len(members) for j in range(len(data[0]))]

    return labels


def dashboard_summary(customers: list[dict], products: list[dict], events: list[dict], carts: list[dict]) -> dict:
    rfm_rows = build_rfm(customers, events, products)
    product_by_id = {product["id"]: product for product in products}
    purchases = [event for event in events if event.get("event_type") == "purchase"]

    order_ids = set()
    orders_without_id = 0
    product_totals = {}
    for event in purchases:
        if event.get("order_id"):
            order_ids.add(event["order_id"])
        else:
            orders_without_id += 1
        product_id = event["product_id"]
        quantity = event.get("quantity", 1)
        product_totals.setdefault(product_id, {"units_sold": 0, "sales": 0.0})
        product_totals[product_id]["units_sold"] += quantity
        product_totals[product_id]["sales"] += event.get("amount", product_by_id.get(product_id, {}).get("price", 0) * quantity)

    total_sales = sum(row["monetary"] for row in rfm_rows)
    top_products = []
    for product_id, totals in product_totals.items():
        product = product_by_id.get(product_id)
        if product:
            top_products.append({**product, **totals})
    top_products.sort(key=lambda product: (-product["units_sold"], -product["sales"], product["id"]))

    today = datetime.now(timezone.utc).date()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    daily_sales = {day.isoformat(): 0.0 for day in days}
    for event in purchases:
        when = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).date()
        key = when.isoformat()
        if key in daily_sales:
            amount = event.get("amount", product_by_id.get(event["product_id"], {}).get("price", 0) * event.get("quantity", 1))
            daily_sales[key] += float(amount)

    now = datetime.now(timezone.utc)
    latest_cart_activity = {}
    for cart in carts:
        added_at = cart.get("added_at")
        if added_at:
            occurred_at = datetime.fromisoformat(added_at.replace("Z", "+00:00"))
            customer_id = cart["customer_id"]
            latest_cart_activity[customer_id] = max(latest_cart_activity.get(customer_id, occurred_at), occurred_at)
    abandoned_customer_ids = {
        customer_id for customer_id, occurred_at in latest_cart_activity.items()
        if (now - occurred_at).total_seconds() >= 24 * 60 * 60
    }

    segment_counts = {}
    for row in rfm_rows:
        segment_counts[row["segment"]] = segment_counts.get(row["segment"], 0) + 1

    viewers = {event.get("customer_id") for event in events if event.get("event_type") == "view" and event.get("customer_id")}
    cart_customers = {event.get("customer_id") for event in events if event.get("event_type") == "add_to_cart" and event.get("customer_id")}
    purchasers = {event.get("customer_id") for event in purchases if event.get("customer_id")}
    behavioral_funnel = {
        "viewers": len(viewers),
        "cart_customers": len(cart_customers),
        "purchasers": len(purchasers),
        "view_to_cart_customer_rate": round(len(viewers & cart_customers) / len(viewers), 4) if viewers else None,
        "cart_to_purchase_customer_rate": round(len(cart_customers & purchasers) / len(cart_customers), 4) if cart_customers else None,
        "measurement": "Distinct customer overlap; not a session-level conversion rate.",
    }

    return {
        "total_sales": round(total_sales, 2),
        "orders": len(order_ids) + orders_without_id,
        "customers": len(customers),
        "abandoned_carts": len(abandoned_customer_ids),
        "weekly_sales": [{"date": day, "sales": round(sales, 2)} for day, sales in daily_sales.items()],
        "top_products": top_products[:5],
        "segments": [{"name": name, "customers": count} for name, count in segment_counts.items()],
        "rfm": rfm_rows,
        "behavioral_funnel": behavioral_funnel,
    }


def overview_summary(customers: list[dict], products: list[dict], orders: list[dict], events: list[dict]) -> dict:
    """Return only current-data counts and order revenue for the platform overview."""
    rfm_rows = build_rfm(customers, events, products)
    segment_counts: dict[str, int] = {}
    for row in rfm_rows:
        segment = row["segment"]
        segment_counts[segment] = segment_counts.get(segment, 0) + 1

    purchase_events = [event for event in events if event.get("event_type") == "purchase"]
    if orders:
        order_count = len(orders)
        revenue = sum(
            float(order.get("total") or 0)
            for order in orders
            if str(order.get("status", "")).casefold() not in {"cancelled", "canceled", "refunded"}
        )
    else:
        order_ids = {str(event["order_id"]) for event in purchase_events if event.get("order_id")}
        order_count = len(order_ids) + sum(1 for event in purchase_events if not event.get("order_id"))
        product_prices = {product.get("id"): float(product.get("price") or 0) for product in products}
        revenue = sum(
            float(event.get("amount") if event.get("amount") is not None
                  else product_prices.get(event.get("product_id"), 0) * int(event.get("quantity") or 1))
            for event in purchase_events
        )

    return {
        "customers": len(customers),
        "orders": order_count,
        "revenue": round(revenue, 2),
        "products": len(products),
        "segments": [
            {"name": name, "customers": count}
            for name, count in sorted(segment_counts.items(), key=lambda item: item[0])
        ],
        "is_empty": not bool(customers or products or orders or events),
    }


SEGMENT_GUIDANCE = {
    "Loyal regulars": {
        "description": "Recent, frequent buyers with strong customer value.",
        "suggested_action": "Reward loyalty with early access or a tailored VIP offer.",
    },
    "Steady shoppers": {
        "description": "Customers who return and purchase at a steady pace.",
        "suggested_action": "Encourage the next purchase with useful reminders or category bundles.",
    },
    "Occasional shoppers": {
        "description": "Customers with purchase history but less frequent activity.",
        "suggested_action": "Share personalized recommendations and a simple second-purchase offer.",
    },
    "At risk or inactive": {
        "description": "Customers whose purchase activity has slowed or lapsed.",
        "suggested_action": "Use a win-back message with refreshed picks and a clear return incentive.",
    },
    "No purchases yet": {
        "description": "Customer records without a completed purchase in the current data.",
        "suggested_action": "Start with a welcome journey and popular product recommendations.",
    },
}


def segment_summary(customers: list[dict], events: list[dict], products: list[dict]) -> dict:
    """Group current customer RFM rows and label when the sample is still small."""
    rfm_rows = build_rfm(customers, events, products)
    grouped: dict[str, list[dict]] = {}
    for row in rfm_rows:
        grouped.setdefault(row["segment"], []).append(row)
    for rows in grouped.values():
        rows.sort(key=lambda row: (str(row.get("name") or "").casefold(), row["customer_id"]))

    active_customers = sum(1 for row in rfm_rows if row["has_purchase"])
    cluster_count = len([name for name in grouped if name != "No purchases yet"])
    lifecycle_grouped: dict[str, list[dict]] = {}
    for row in rfm_rows:
        lifecycle_grouped.setdefault(row.get("lifecycle_segment", "New customers"), []).append(row)
    if not rfm_rows:
        data_status = "empty"
        status_message = "No customer data yet. Upload customer records to build RFM segments."
    elif active_customers == 0:
        data_status = "no_purchase_history"
        status_message = "Customers are loaded, but no purchases are recorded yet. RFM groups will appear after order history is imported."
    elif active_customers < 10 or cluster_count < 2:
        data_status = "limited_data"
        status_message = (
            f"Early data: {active_customers} customer(s) have purchase history across {cluster_count} group(s). "
            "K-Means can form up to four groups; these assignments may shift as more purchase history is added."
        )
    else:
        data_status = "ready"
        status_message = f"RFM values are grouped into {cluster_count} K-Means segments."

    segments = []
    for name in sorted(grouped):
        guidance = SEGMENT_GUIDANCE.get(name, {
            "description": "Customers with similar recency, purchase frequency, and spend.",
            "suggested_action": "Review recent activity and tailor the next campaign to this group.",
        })
        segments.append({
            "name": name,
            "customers": grouped[name],
            "customer_count": len(grouped[name]),
            **guidance,
        })

    return {
        "method": "RFM + K-Means",
        "customer_count": len(rfm_rows),
        "customers_with_purchase_history": active_customers,
        "cluster_count": cluster_count,
        "data_status": data_status,
        "status_message": status_message,
        "segments": segments,
        "lifecycle_segments": [
            {"name": name, "customer_count": len(rows), "customers": rows}
            for name, rows in sorted(lifecycle_grouped.items())
        ],
    }
