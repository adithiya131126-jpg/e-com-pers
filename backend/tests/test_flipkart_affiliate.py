import unittest
from unittest.mock import patch
from urllib.parse import urlparse

from fastapi.testclient import TestClient

from app import main
from app.marketplaces import FlipkartAffiliateAdapter, ProviderError


def product(product_id, title, price=1299):
    return {
        "productBaseInfoV1": {
            "productId": product_id,
            "title": title,
            "productDescription": f"Description for {title}",
            "productBrand": "Street Brand",
            "imageUrls": {"400x400": f"https://rukminim1.flixcart.com/image/{product_id}.jpg"},
            "flipkartSellingPrice": {"amount": price, "currency": "INR"},
            "productUrl": f"https://www.flipkart.com/item/p/itm?pid={product_id}&affid=affiliate-test",
            "inStock": True,
            "categoryPaths": {"categoryPath": [[{"title": "Fashion"}, {"title": "Shirts"}]]},
        }
    }


class FlipkartAffiliateTests(unittest.TestCase):
    def test_keyword_search_uses_documented_endpoint_and_maps_provider_fields(self):
        calls = []

        def requester(url, headers=None):
            calls.append((url, headers))
            return {"productInfoList": [product("SKU1", "Cotton shirt")]}

        adapter = FlipkartAffiliateAdapter("affiliate-test", "token-test", requester)
        rows = adapter.search("cotton shirt")

        self.assertEqual(urlparse(calls[0][0]).path, "/affiliate/1.0/search.json")
        self.assertIn("query=cotton+shirt", calls[0][0])
        self.assertEqual(calls[0][1]["Fk-Affiliate-Id"], "affiliate-test")
        self.assertEqual(rows[0]["id"], "Flipkart:SKU1")
        self.assertEqual(rows[0]["name"], "Cotton shirt")
        self.assertEqual(rows[0]["description"], "Description for Cotton shirt")
        self.assertEqual(rows[0]["price"], 1299.0)
        self.assertEqual(rows[0]["availability"], "True")
        self.assertNotIn("affiliate-test", rows[0]["seller_url"])
        self.assertNotIn("affid", rows[0]["seller_url"])

    def test_product_details_uses_documented_product_id_lookup(self):
        calls = []

        def requester(url, headers=None):
            calls.append((url, headers))
            return product("SKU DETAIL", "Road sneaker")

        adapter = FlipkartAffiliateAdapter("affiliate-test", "token-test", requester)
        rows = adapter.product_details("SKU DETAIL")
        self.assertEqual(urlparse(calls[0][0]).path, "/affiliate/1.0/product.json")
        self.assertIn("id=SKU+DETAIL", calls[0][0])
        self.assertEqual(rows[0]["provider_id"], "SKU DETAIL")
        self.assertEqual(calls[0][1]["Fk-Affiliate-Token"], "token-test")

    def test_feed_directory_reads_versioned_get_url_and_paginates(self):
        directory = {"apiGroups": {"affiliate": {"apiListings": {
            "shirts": {"availableVariants": {"v1.1.0": {
                "resourceName": "shirts", "get": "https://affiliate-api.flipkart.net/feed/shirts?page=1",
            }}}
        }}}}
        calls = []

        def requester(url, headers=None):
            calls.append(url)
            if url.endswith("affiliate-test.json"):
                return directory
            if "page=1" in url:
                return {"productInfoList": [product("SKU1", "Shirt 1")], "nextUrl": "https://affiliate-api.flipkart.net/feed/shirts?page=2"}
            return {"productInfoList": [product("SKU2", "Shirt 2")]}

        adapter = FlipkartAffiliateAdapter("affiliate-test", "token-test", requester)
        self.assertEqual(adapter.feed_categories(), [{"name": "shirts", "url": "https://affiliate-api.flipkart.net/feed/shirts?page=1"}])
        rows = adapter.feed_products("SHIRTS", 2)
        self.assertEqual([row["provider_id"] for row in rows], ["SKU1", "SKU2"])
        self.assertEqual(len(calls), 3)
        self.assertEqual(adapter.feed_products("shirts", 1)[0]["provider_id"], "SKU1")

    def test_offers_preserve_provider_details_and_choose_best_image(self):
        calls = []

        def requester(url, headers=None):
            calls.append(url)
            return {"allOffersList": [{
                "title": "Provider offer", "description": "Provider terms", "url": "https://dl.flipkart.com/deal",
                "imageUrls": [{"resolutionType": "low", "url": "https://rukminim1.flixcart.com/low.jpg"},
                              {"resolutionType": "default", "url": "https://rukminim1.flixcart.com/best.jpg"}],
                "availability": "LIVE", "startTime": 123, "endTime": 456,
            }]}

        adapter = FlipkartAffiliateAdapter("affiliate-test", "token-test", requester)
        offers = adapter.offers()
        adapter.offers()

        self.assertEqual(len(calls), 1)
        self.assertEqual(offers[0]["title"], "Provider offer")
        self.assertTrue(offers[0]["image_url"].endswith("best.jpg"))
        self.assertEqual(offers[0]["availability"], "LIVE")

    def test_missing_credentials_do_not_call_provider_or_leak_secrets(self):
        calls = []
        adapter = FlipkartAffiliateAdapter(requester=lambda *args, **kwargs: calls.append(args))
        self.assertFalse(adapter.configured)
        self.assertEqual(adapter.search("shirt"), [])
        self.assertEqual(adapter.product_details("SKU1"), [])
        self.assertEqual(adapter.feed_categories(), [])
        self.assertEqual(adapter.feed_products("shirts"), [])
        self.assertEqual(adapter.offers(), [])
        self.assertEqual(calls, [])

        with patch.object(main, "flipkart_adapter", return_value=adapter):
            client = TestClient(main.app)
            feeds = client.get("/api/public/flipkart/feeds")
            offers = client.get("/api/public/flipkart/offers")
            product_response = client.get("/api/public/marketplaces/flipkart/products/SKU1")
        self.assertEqual(feeds.json()["status"], "credentials_missing")
        self.assertEqual(offers.json()["status"], "credentials_missing")
        self.assertEqual(product_response.status_code, 503)
        response_text = feeds.text + offers.text + product_response.text
        self.assertNotIn("token-test", response_text)
        self.assertNotIn("affiliate-test", response_text)

    def test_feed_directory_returns_names_without_provider_urls(self):
        adapter = FlipkartAffiliateAdapter("affiliate-test", "token-test", lambda *args, **kwargs: {})
        with patch.object(adapter, "feed_categories", return_value=[
            {"name": "shirts", "url": "https://affiliate-api.flipkart.net/feed?affid=affiliate-test"}
        ]), patch.object(main, "flipkart_adapter", return_value=adapter):
            response = TestClient(main.app).get("/api/public/flipkart/feeds")
        self.assertEqual(response.json()["categories"], [{"name": "shirts"}])
        self.assertNotIn("affiliate-test", response.text)
        self.assertNotIn("token-test", response.text)

    def test_feed_category_not_found_is_404_and_provider_errors_are_sanitized(self):
        adapter = FlipkartAffiliateAdapter("affiliate-test", "token-test", lambda *args, **kwargs: {"apiListings": {}})
        with patch.object(main, "flipkart_adapter", return_value=adapter):
            missing = TestClient(main.app).get("/api/public/flipkart/feeds/missing")
        self.assertEqual(missing.status_code, 404)
        self.assertNotIn("affiliate-test", missing.text)
        self.assertNotIn("token-test", missing.text)

        broken = FlipkartAffiliateAdapter(
            "affiliate-test", "token-test",
            lambda *args, **kwargs: (_ for _ in ()).throw(ProviderError("provider_http_error", 403)),
        )
        with patch.object(main, "flipkart_adapter", return_value=broken):
            failed = TestClient(main.app).get("/api/public/flipkart/feeds")
        self.assertEqual(failed.status_code, 502)
        self.assertNotIn("affiliate-test", failed.text)
        self.assertNotIn("token-test", failed.text)


if __name__ == "__main__":
    unittest.main()
