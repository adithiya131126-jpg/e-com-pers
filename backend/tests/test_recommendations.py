import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.recommendations import (
    evaluate_recommendations,
    frequently_bought_together,
    recommend_products,
    recency_weighted_event_strength,
)


class RecommendationTests(unittest.TestCase):
    def test_recommendations_tolerate_null_category_and_optional_text(self):
        products = [
            {"id": "normal", "name": "Road shoe", "category": "Footwear", "subcategory": "Running", "tags": ["light"]},
            {"id": "market-null-category", "name": "Trail shoe", "category": None, "subcategory": None, "tags": None},
            {"id": "market-null-text", "name": None, "category": "Footwear", "subcategory": None, "tags": [None, "trail"]},
        ]
        events = [{"customer_id": "shopper", "product_id": "normal", "event_type": "view"}]

        result = recommend_products("shopper", products, events, limit=3)

        self.assertEqual({row["id"] for row in result}, {"normal", "market-null-category", "market-null-text"})
        self.assertEqual(products[1]["category"], None)
        self.assertTrue(all(isinstance(row.get("reason"), str) for row in result))

    def test_recommendations_ignore_unexpected_optional_text_types(self):
        products = [
            {"id": "p1", "name": "Canvas bag", "category": {"label": "Bags"}, "subcategory": ["Travel"], "tags": {"tag": "canvas"}},
            {"id": "p2", "name": 42, "category": "Bags", "subcategory": False, "tags": ["travel", 7, None]},
        ]
        events = [{"customer_id": "shopper", "product_id": "p1", "event_type": "view"}]

        result = recommend_products("shopper", products, events, limit=2)

        self.assertEqual(len(result), 2)
        self.assertEqual({row["id"] for row in result}, {"p1", "p2"})

    def test_recommendations_tolerate_empty_optional_text(self):
        products = [
            {"id": "p1", "name": "", "category": "", "subcategory": "", "tags": []},
            {"id": "p2", "name": "Basic tee", "category": "Clothing", "subcategory": "", "tags": "cotton"},
        ]

        result = recommend_products("shopper", products, [], limit=2)

        self.assertEqual({row["id"] for row in result}, {"p1", "p2"})

    def test_normal_product_recommendation_order_is_preserved(self):
        products = [
            {"id": "shoe", "name": "Road shoe", "category": "Footwear", "subcategory": "Running", "tags": ["light"]},
            {"id": "trail", "name": "Trail shoe", "category": "Footwear", "subcategory": "Trail", "tags": ["grip"]},
            {"id": "mug", "name": "Coffee mug", "category": "Home", "subcategory": "Kitchen", "tags": ["ceramic"]},
        ]
        events = [{"customer_id": "shopper", "product_id": "shoe", "event_type": "view"}]

        result = recommend_products("shopper", products, events, limit=3)

        self.assertEqual([row["id"] for row in result], ["shoe", "trail", "mug"])

    def test_mixed_marketplace_and_local_products_can_be_ranked_together(self):
        products = [
            {"id": "local-1", "name": "Canvas backpack", "category": "Bags", "subcategory": "Travel", "tags": ["canvas"]},
            {"id": "Amazon:x2", "name": "Everyday backpack", "category": None, "subcategory": "Travel", "tags": ["canvas", None]},
            {"id": "eBay:item-7", "name": "Running socks", "category": 17, "subcategory": "Accessories", "tags": "sport"},
        ]
        events = [{"customer_id": "shopper", "product_id": "local-1", "event_type": "view"}]

        result = recommend_products("shopper", products, events, limit=3)

        self.assertEqual(len(result), 3)
        self.assertEqual({row["id"] for row in result}, {"local-1", "Amazon:x2", "eBay:item-7"})

    def test_recency_weighting_gives_recent_events_more_influence(self):
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        recent = {"event_type": "view", "timestamp": now.isoformat()}
        old = {"event_type": "view", "timestamp": (now - timedelta(days=180)).isoformat()}

        self.assertEqual(recency_weighted_event_strength(recent, now), 1.0)
        self.assertAlmostEqual(recency_weighted_event_strength(old, now), 0.25)

    def test_frequently_bought_together_uses_order_ids_and_excludes_unknown_products(self):
        products = [{"id": "p1", "name": "A"}, {"id": "p2", "name": "B"}, {"id": "p3", "name": "C"}]
        events = [
            {"event_type": "purchase", "order_id": "o1", "product_id": "p1"},
            {"event_type": "purchase", "order_id": "o1", "product_id": "p2"},
            {"event_type": "purchase", "order_id": "o1", "product_id": "missing"},
            {"event_type": "purchase", "order_id": "o2", "product_id": "p1"},
            {"event_type": "purchase", "order_id": "o2", "product_id": "p3"},
        ]

        result = frequently_bought_together("p1", products, events)

        self.assertEqual([item["id"] for item in result], ["p2", "p3"])
        self.assertEqual(result[0]["reason"], "Purchased together in 1 orders")

    def test_temporal_evaluation_excludes_events_after_the_held_out_purchase(self):
        products = [{"id": f"p{i}", "name": f"Product {i}", "category": "Demo", "tags": []} for i in range(1, 5)]
        events = [
            {"id": "a-first", "customer_id": "a", "product_id": "p1", "event_type": "purchase", "timestamp": "2026-01-01T00:00:00Z"},
            {"id": "a-heldout", "customer_id": "a", "product_id": "p2", "event_type": "purchase", "timestamp": "2026-01-02T00:00:00Z"},
            {"id": "b-future", "customer_id": "b", "product_id": "p3", "event_type": "purchase", "timestamp": "2026-01-03T00:00:00Z"},
            {"id": "a-future-view", "customer_id": "a", "product_id": "p4", "event_type": "view", "timestamp": "2026-01-04T00:00:00Z"},
        ]
        seen_training_ids = []

        def recommend(_customer_id, _products, training, limit):
            seen_training_ids.extend(event["id"] for event in training)
            return []

        with patch("app.recommendations.recommend_products", side_effect=recommend), patch(
            "app.recommendations._popular_recommendations", return_value=[],
        ):
            result = evaluate_recommendations(products, events, cutoff=5)

        self.assertEqual(seen_training_ids, ["a-first"])
        self.assertEqual(result["customers_evaluated"], 1)
        self.assertEqual(result["method"], "temporal last-purchase holdout")
        self.assertEqual(result["hybrid"]["recall@5"], 0.0)

    def test_evaluation_returns_none_metrics_when_purchase_history_is_insufficient(self):
        result = evaluate_recommendations([{"id": "p1"}], [], cutoff=5)
        self.assertEqual(result["customers_evaluated"], 0)
        self.assertIsNone(result["hybrid"]["precision@5"])
        self.assertIsNone(result["popularity"]["ndcg@5"])


if __name__ == "__main__":
    unittest.main()
