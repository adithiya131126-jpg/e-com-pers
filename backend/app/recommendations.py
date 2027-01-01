"""Small content and event based recommendations for the demo shop."""

import math
from datetime import datetime, timezone

EVENT_WEIGHTS = {"view": 1.0, "product_view": 1.0, "click": 1.2, "product_click": 1.2, "product_search": 1.35, "wishlist_add": 1.8, "add_to_cart": 2.0, "cart_abandonment": 1.5, "purchase": 3.0}


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def popularity_scores(products: list[dict], events: list[dict]) -> dict[str, float]:
    """Count product activity, giving purchases more weight than views."""
    scores = {product["id"]: 0.0 for product in products}
    for event in events:
        weight = recency_weighted_event_strength(event)
        product_id = event.get("product_id")
        if product_id in scores:
            scores[product_id] += weight
    return scores


def popular_products(products: list[dict], events: list[dict], limit: int = 5) -> list[dict]:
    scores = popularity_scores(products, events)
    ranked = sorted(products, key=lambda product: (-scores[product["id"]], product["id"]))
    return ranked[:limit]


def _tfidf_vectors(texts: list[str]) -> list[list[float]]:
    """Compute TF-IDF vectors for a list of text strings."""
    # Tokenize
    tokenized = []
    for text in texts:
        tokens = text.lower().split()
        tokenized.append(tokens)

    # Compute IDF
    n_docs = len(tokenized)
    df: dict[str, int] = {}
    for tokens in tokenized:
        seen = set(tokens)
        for token in seen:
            df[token] = df.get(token, 0) + 1

    idf: dict[str, float] = {}
    for token, count in df.items():
        idf[token] = math.log((1 + n_docs) / (1 + count)) + 1

    # Compute TF-IDF vectors
    vocab = sorted(df.keys())
    vocab_index = {token: i for i, token in enumerate(vocab)}
    vectors = []
    for tokens in tokenized:
        tf: dict[str, int] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0) + 1
        vec = [0.0] * len(vocab)
        for token, count in tf.items():
            if token in vocab_index:
                vec[vocab_index[token]] = count * idf.get(token, 0.0)
        vectors.append(vec)
    return vectors


def _optional_product_text(value: object) -> str:
    """Return safe text for optional catalogue fields without changing source rows."""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _product_text(product: dict) -> str:
    tags = product.get("tags")
    if isinstance(tags, str):
        normalized_tags = tags
    elif isinstance(tags, (list, tuple)):
        normalized_tags = " ".join(_optional_product_text(tag) for tag in tags)
    else:
        normalized_tags = ""
    return " ".join(
        _optional_product_text(product.get(key))
        for key in ("name", "category", "subcategory")
    ) + " " + normalized_tags


def recommend_products(
    customer_id: str,
    products: list[dict],
    events: list[dict],
    limit: int = 5,
) -> list[dict]:
    """Blend product-text similarity and item similarity from shared activity."""
    if not products:
        return []

    product_ids = [product["id"] for product in products]
    product_by_id = {product["id"]: product for product in products}

    # Build history
    history = events
    if not history:
        return _popular_recommendations(products, events, set(), limit)

    # Check if customer has events
    customer_events = [e for e in events if e.get("customer_id") == customer_id]
    if not customer_events:
        return _popular_recommendations(products, events, set(), limit)

    # Compute event strengths
    strengths = [recency_weighted_event_strength(e) for e in events]
    filtered_events = [(e, s) for e, s in zip(events, strengths) if s > 0]
    if not filtered_events:
        return _popular_recommendations(products, events, set(), limit)

    customer_history = [(e, s) for e, s in filtered_events if e.get("customer_id") == customer_id]
    if not customer_history:
        return _popular_recommendations(products, events, set(), limit)

    bought_ids = {e.get("product_id") for e, s in customer_history if e.get("event_type") == "purchase"}
    other_activity = [(e, s) for e, s in customer_history if e.get("event_type") != "purchase"]
    if not other_activity:
        return _popular_recommendations(products, events, bought_ids, limit)

    # Build user-item matrix
    # matrix[customer_id][product_id] = sum of strengths
    matrix: dict[str, dict[str, float]] = {}
    for e, s in filtered_events:
        cid = e.get("customer_id")
        pid = e.get("product_id")
        if cid is None or pid is None:
            continue
        matrix.setdefault(cid, {})
        matrix[cid][pid] = matrix[cid].get(pid, 0.0) + s

    # Ensure all product_ids are columns
    for cid in matrix:
        for pid in product_ids:
            matrix[cid].setdefault(pid, 0.0)

    if customer_id not in matrix:
        return _popular_recommendations(products, events, bought_ids, limit)

    user_vector = [matrix[customer_id].get(pid, 0.0) for pid in product_ids]

    # Item similarity: cosine similarity between product columns
    # item_similarity[i][j] = cosine similarity between product i and product j
    # Build column vectors
    item_vectors = []
    for pid in product_ids:
        col = [matrix.get(cid, {}).get(pid, 0.0) for cid in matrix]
        item_vectors.append(col)

    item_similarity_matrix = []
    for i in range(len(product_ids)):
        row = []
        for j in range(len(product_ids)):
            row.append(_cosine_similarity(item_vectors[i], item_vectors[j]))
        item_similarity_matrix.append(row)

    # Content similarity: TF-IDF on product text
    text_rows = [_product_text(product) for product in products]
    text_vectors = _tfidf_vectors(text_rows)
    content_similarity_matrix = []
    for i in range(len(products)):
        row = []
        for j in range(len(products)):
            row.append(_cosine_similarity(text_vectors[i], text_vectors[j]))
        content_similarity_matrix.append(row)

    # Customer profile: weighted sum of content vectors for products they interacted with
    own_history: dict[str, float] = {}
    for e, s in customer_history:
        pid = e.get("product_id")
        if pid is not None:
            own_history[pid] = own_history.get(pid, 0.0) + s

    profile = [own_history.get(pid, 0.0) for pid in product_ids]

    # content_scores = content_similarity @ profile
    content_scores = []
    for i in range(len(products)):
        score = sum(content_similarity_matrix[i][j] * profile[j] for j in range(len(products)))
        content_scores.append(score)

    max_content = max(content_scores) if content_scores and max(content_scores) > 0 else 1.0
    if max_content > 0:
        content_scores = [s / max_content for s in content_scores]

    # collaborative_scores = item_similarity @ user_vector
    collaborative_scores = []
    for i in range(len(products)):
        score = sum(item_similarity_matrix[i][j] * user_vector[j] for j in range(len(products)))
        collaborative_scores.append(score)

    max_collab = max(collaborative_scores) if collaborative_scores and max(collaborative_scores) > 0 else 1.0
    if max_collab > 0:
        collaborative_scores = [s / max_collab for s in collaborative_scores]

    popular_scores = popularity_scores(products, events)
    max_popular = max(popular_scores.values(), default=0.0) or 1.0

    scored = []
    for index, product_id in enumerate(product_ids):
        if product_id in bought_ids:
            continue
        content_score = float(content_scores[index])
        collaborative_score = float(collaborative_scores[index])
        popular_score = popular_scores[product_id] / max_popular
        score = 0.48 * content_score + 0.47 * collaborative_score + 0.05 * popular_score
        scored.append((score, content_score, collaborative_score, index, product_by_id[product_id]))

    scored.sort(key=lambda row: (-row[0], row[4]["id"]))
    picks = []
    for _, content_score, collaborative_score, index, product in scored[:limit]:
        reason = _reason(index, content_score, collaborative_score, products, content_similarity_matrix, item_similarity_matrix, user_vector)
        picks.append({**product, "reason": reason})

    if len(picks) < limit:
        used = {product["id"] for product in picks} | bought_ids
        picks.extend(_popular_recommendations(products, events, used, limit - len(picks)))
    return picks


def _reason(index, content_score, collaborative_score, products, content_similarity, item_similarity, user_vector):
    if content_score >= collaborative_score and content_score > 0.05:
        related = [content_similarity[index][j] * user_vector[j] for j in range(len(products))]
        related[index] = 0
        source_index = max(range(len(related)), key=lambda i: related[i])
        if related[source_index] > 0:
            return f"Similar to {_optional_product_text(products[source_index].get('name'))}"
        category = _optional_product_text(products[index].get("category")) or "product"
        return f"Matches your {category} interest"

    related = [item_similarity[index][j] * user_vector[j] for j in range(len(products))]
    related[index] = 0
    source_index = max(range(len(related)), key=lambda i: related[i])
    if related[source_index] > 0:
        return f"Often explored with {products[source_index]['name']}"
    return "Popular with shoppers"


def _popular_recommendations(products, events, excluded_ids, limit):
    picks = []
    for product in popular_products(products, events, len(products)):
        if product["id"] in excluded_ids:
            continue
        picks.append({**product, "reason": "Popular with shoppers"})
        if len(picks) == limit:
            break
    return picks


def recency_weighted_event_strength(event: dict, now: datetime | None = None) -> float:
    """Apply a 90-day half-life so recent actions influence ranking more strongly."""
    base = EVENT_WEIGHTS.get(event.get("event_type"), 0.0)
    if not base:
        return 0.0
    timestamp = event.get("timestamp")
    if not timestamp:
        return base
    try:
        occurred_at = timestamp if isinstance(timestamp, datetime) else datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        age_days = max(0.0, (current - occurred_at).total_seconds() / 86400)
        return base * math.pow(0.5, age_days / 90)
    except (TypeError, ValueError):
        return base


def frequently_bought_together(product_id: str, products: list[dict], events: list[dict], limit: int = 4) -> list[dict]:
    """Rank products purchased in the same recorded order as the requested product."""
    product_by_id = {product["id"]: product for product in products}
    if product_id not in product_by_id:
        return []
    baskets = {}
    for event in events:
        if event.get("event_type") != "purchase" or not event.get("order_id"):
            continue
        baskets.setdefault(event["order_id"], set()).add(event.get("product_id"))
    counts = {}
    for basket in baskets.values():
        if product_id not in basket:
            continue
        for candidate_id in basket:
            if candidate_id and candidate_id != product_id and candidate_id in product_by_id:
                counts[candidate_id] = counts.get(candidate_id, 0) + 1
    return [
        {**product_by_id[candidate_id], "reason": f"Purchased together in {count} orders"}
        for candidate_id, count in sorted(counts.items(), key=lambda row: (-row[1], row[0]))[:limit]
    ]


def _ranking_metrics(ranked_ids: list[str], relevant_id: str, cutoff: int) -> tuple[float, float, float]:
    top = ranked_ids[:cutoff]
    hit = 1.0 if relevant_id in top else 0.0
    precision = hit / cutoff
    recall = hit
    ndcg = 1 / math.log2(top.index(relevant_id) + 2) if hit else 0.0
    return precision, recall, ndcg


def evaluate_recommendations(products: list[dict], events: list[dict], cutoff: int = 5) -> dict:
    """Temporal held-out next-purchase evaluation against a popularity baseline."""
    if cutoff < 1:
        raise ValueError("cutoff must be at least one")
    purchases_by_customer = {}
    for event in events:
        if event.get("event_type") != "purchase" or not event.get("customer_id") or not event.get("product_id") or not event.get("timestamp"):
            continue
        try:
            occurred_at = datetime.fromisoformat(str(event["timestamp"]).replace("Z", "+00:00"))
            if occurred_at.tzinfo is None:
                occurred_at = occurred_at.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        purchases_by_customer.setdefault(event["customer_id"], []).append((occurred_at, event))

    scores = {"hybrid": [], "popularity": []}
    for customer_id, history in purchases_by_customer.items():
        history.sort(key=lambda row: row[0])
        if len(history) < 2:
            continue
        held_out_at, held_out = history[-1]
        relevant_id = held_out["product_id"]
        training = []
        for event in events:
            timestamp = event.get("timestamp")
            if not timestamp:
                continue
            try:
                occurred_at = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
                if occurred_at.tzinfo is None:
                    occurred_at = occurred_at.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if occurred_at < held_out_at:
                training.append(event)
        hybrid = recommend_products(customer_id, products, training, limit=cutoff)
        baseline = _popular_recommendations(products, training, set(), cutoff)
        scores["hybrid"].append(_ranking_metrics([row["id"] for row in hybrid], relevant_id, cutoff))
        scores["popularity"].append(_ranking_metrics([row["id"] for row in baseline], relevant_id, cutoff))

    def average(rows, index):
        return round(sum(row[index] for row in rows) / len(rows), 4) if rows else None

    result = {"cutoff": cutoff, "customers_evaluated": len(scores["hybrid"]), "method": "temporal last-purchase holdout"}
    for name, values in scores.items():
        result[name] = {
            f"precision@{cutoff}": average(values, 0),
            f"recall@{cutoff}": average(values, 1),
            f"ndcg@{cutoff}": average(values, 2),
        }
    return result
