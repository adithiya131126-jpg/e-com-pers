import unittest
from unittest.mock import patch
from types import SimpleNamespace
from fastapi.testclient import TestClient

from app.marketplaces import (
    AmazonCreatorsAdapter,
    EbayBrowseAdapter,
    FlipkartAffiliateAdapter,
    MarketplaceSearchService,
    ProviderError,
    ShopifyStorefrontAdapter,
    configured_marketplace_service,
    normalize_product,
)
from app import main


class MarketplaceAdapterTests(unittest.TestCase):
    def test_public_endpoint_calls_configured_adapters_only_for_explicit_search(self):
        product = normalize_product(provider="eBay", provider_id="item-7", name="Trail Shoe", brand="Stride", price=70, currency="USD", url="https://www.ebay.com/itm/7")

        class Service:
            calls = []

            def statuses(self):
                return [{"provider": "eBay", "configured": True, "status": "configured_not_verified", "detail": "Credentials detected; provider access is not verified."}]

            def search(self, query, provider_filter=None):
                self.calls.append((query, provider_filter))
                return [product], [{"provider": "eBay", "configured": True, "status": "ok", "detail": "1 provider listings returned."}]

        service = Service()
        with patch.object(main, "marketplace_service", service), patch.object(main, "public_demo_catalog", return_value=([], [], [])):
            no_query = main.public_product_discovery()
            searched = main.public_product_discovery(query="trail shoe", marketplace="eBay")
        self.assertEqual(service.calls, [("trail shoe", "eBay")])
        self.assertFalse(no_query["external_catalogues_available"])
        self.assertTrue(searched["external_catalogues_available"])
        self.assertEqual(searched["products"][0]["source_type"], "external_marketplace")
        self.assertEqual(searched["products"][0]["currency"], "USD")

    def test_marketplace_filter_is_applied_and_provider_failure_keeps_demo_fallback(self):
        demo = {"id": "demo-1", "name": "Trail shoe", "category": "Shoes", "price": 10, "rating": 4.5, "rating_count": 4, "seller_name": "STREETLANE", "seller_url": None}
        rows = [
            normalize_product(provider="eBay", provider_id="x1", name="Trail shoe", price=55, currency="USD", url="https://www.ebay.com/itm/1"),
            normalize_product(provider="Amazon", provider_id="x2", name="Trail shoe", price=50, currency="USD", url="https://www.amazon.com/item/2"),
        ]

        class Service:
            def statuses(self):
                return [{"provider": "eBay", "configured": True, "status": "provider_error", "detail": "Provider search failed; response details were withheld."}]

            def search(self, query, provider_filter=None):
                if provider_filter is None:
                    return [], self.statuses()
                return rows, [{"provider": "eBay", "configured": True, "status": "ok", "detail": "Provider listing returned."}]

        with patch.object(main, "marketplace_service", Service()), patch.object(main, "public_demo_catalog", return_value=([demo], [], [])):
            failed = main.public_product_discovery(query="trail shoe")
            filtered = main.public_product_discovery(query="trail shoe", marketplace="eBay")
        self.assertEqual([item["id"] for item in failed["products"]], ["demo-1"])
        self.assertFalse(failed["external_catalogues_available"])
        self.assertEqual([item["marketplace"] for item in filtered["products"]], ["eBay"])
        self.assertTrue(filtered["external_catalogues_available"])

    def test_public_provider_status_never_includes_configured_secrets(self):
        class Service:
            def statuses(self):
                return [{"provider": "eBay", "configured": True, "status": "configured_not_verified", "detail": "Credentials detected; provider access is not verified."}]

        with patch.object(main, "marketplace_service", Service()):
            response = main.public_marketplace_provider_status()
        self.assertEqual(response["providers"][0]["provider"], "eBay")
        self.assertNotIn("secret", str(response).casefold())

    def test_public_provider_connection_check_reports_missing_credentials_without_calling_provider(self):
        class Service:
            calls = []

            def statuses(self):
                return [{"provider": "Shopify", "configured": False, "status": "credentials_missing", "detail": "Set documented backend variables."}]

            def search(self, query, provider_filter=None):
                self.calls.append((query, provider_filter))
                return [], self.statuses()

        service = Service()
        with patch.object(main, "marketplace_service", service):
            response = TestClient(main.app).post("/api/public/providers/Shopify/test")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "credentials_missing")
        self.assertEqual(service.calls, [])

    def test_amazon_oauth_and_product_normalization(self):
        calls = []

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            calls.append((url, method, headers or {}, payload))
            if url.endswith("/auth/o2/token"):
                return {"access_token": "secret-token", "expires_in": 3600}
            return {"searchResult": {"items": [{
                "asin": "B001", "detailPageURL": "https://www.amazon.in/item",
                "itemInfo": {"title": {"displayValue": "Running Shoe"}, "byLineInfo": {"brand": {"displayValue": "Stride"}}},
                "images": {"primary": {"large": {"url": "https://images.amazon.in/shoe.jpg"}}},
                "offersV2": {"listings": [{"price": {"money": {"amount": "1999", "currency": "INR"}}}]},
            }]}}

        adapter = AmazonCreatorsAdapter("client", "secret", "3.1", "tag-20", "www.amazon.in", request)
        rows = adapter.search("running shoe")
        self.assertEqual(rows[0]["price"], 1999)
        self.assertEqual(rows[0]["currency"], "INR")
        self.assertEqual(rows[0]["image_url"], "https://images.amazon.in/shoe.jpg")
        self.assertEqual(rows[0]["seller_url"], "https://www.amazon.in/item")
        self.assertEqual(rows[0]["source_type"], "external_marketplace")
        self.assertEqual(calls[1][2]["x-marketplace"], "www.amazon.in")
        self.assertNotIn("secret-token", str(adapter.status().public()))

    def test_flipkart_affiliate_headers_and_response_mapping(self):
        seen = {}

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            seen.update(headers or {})
            return {"productInfoList": [{"productBaseInfoV1": {
                "productIdentifier": {"productId": "fk1"}, "title": "Blue Jacket", "productBrand": "Mode",
                "productUrl": "https://www.flipkart.com/blue-jacket", "inStock": True,
                "flipkartSellingPrice": {"amount": 1499, "currency": "INR"},
            }}]}

        rows = FlipkartAffiliateAdapter("affiliate", "token", request).search("jacket")
        self.assertEqual(rows[0]["brand"], "Mode")
        self.assertEqual(rows[0]["price"], 1499)
        self.assertEqual(rows[0]["currency"], "INR")
        self.assertEqual(rows[0]["seller_url"], "https://www.flipkart.com/blue-jacket")
        self.assertEqual(rows[0]["availability"], "True")
        self.assertEqual(seen["Fk-Affiliate-Id"], "affiliate")

    def test_ebay_oauth_and_browse_search(self):
        calls = []

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            calls.append((url, method, headers or {}, payload))
            if "/oauth2/token" in url:
                return {"access_token": "ebay-token", "expires_in": 7200}
            return {"itemSummaries": [{"itemId": "v1|123|0", "title": "Trail Pack", "itemWebUrl": "https://www.ebay.com/itm/123", "price": {"value": "55.50", "currency": "USD"}}]}

        rows = EbayBrowseAdapter("id", "secret", requester=request).search("trail pack")
        self.assertEqual(rows[0]["currency"], "USD")
        self.assertEqual(rows[0]["price"], 55.5)
        self.assertEqual(rows[0]["seller_url"], "https://www.ebay.com/itm/123")
        self.assertIn("X-EBAY-C-MARKETPLACE-ID", calls[1][2])
        self.assertEqual(calls[0][3]["grant_type"], "client_credentials")

    def test_amazon_refreshes_an_expired_access_token_once(self):
        calls = []

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            calls.append((url, headers or {}))
            if url.endswith("/auth/o2/token"):
                return {"access_token": f"token-{sum(1 for item in calls if item[0].endswith('/auth/o2/token'))}", "expires_in": 3600}
            if headers["Authorization"] == "Bearer token-1":
                raise ProviderError("provider_http_error", 401)
            return {"searchResult": {"items": [{"asin": "A1", "detailPageURL": "https://www.amazon.in/p", "itemInfo": {"title": {"displayValue": "Item"}}}]}}

        rows = AmazonCreatorsAdapter("id", "secret", "3.1", "tag", "www.amazon.in", request).search("item")
        self.assertEqual(len(rows), 1)
        self.assertEqual(sum(1 for url, _ in calls if url.endswith("/auth/o2/token")), 2)

    def test_amazon_search_reads_two_bounded_pages(self):
        pages = []

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            if url.endswith("/auth/o2/token"):
                return {"access_token": "page-token", "expires_in": 3600}
            pages.append(payload["itemPage"])
            count = 10 if payload["itemPage"] == 1 else 1
            return {"searchResult": {"items": [
                {"asin": f"A{payload['itemPage']}-{index}", "itemInfo": {"title": {"displayValue": "Paged product"}}}
                for index in range(count)
            ]}}

        rows = AmazonCreatorsAdapter("id", "secret", "3.1", "tag", "www.amazon.in", request).search("paged query")
        self.assertEqual(pages, [1, 2])
        self.assertEqual(len(rows), 11)

    def test_ebay_search_uses_offset_pagination(self):
        offsets = []

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            if "/oauth2/token" in url:
                return {"access_token": "page-token", "expires_in": 7200}
            from urllib.parse import parse_qs, urlparse
            offset = int(parse_qs(urlparse(url).query)["offset"][0])
            offsets.append(offset)
            count = 10 if offset == 0 else 1
            return {"itemSummaries": [
                {"itemId": f"page-{offset}-{index}", "title": "Paged eBay product"}
                for index in range(count)
            ]}

        rows = EbayBrowseAdapter("id", "secret", requester=request).search("paged query")
        self.assertEqual(offsets, [0, 10])
        self.assertEqual(len(rows), 11)

    def test_shopify_storefront_uses_cursor_pagination(self):
        cursors = []

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            cursor = payload["variables"]["after"]
            cursors.append(cursor)
            product_id = "shopify-1" if cursor is None else "shopify-2"
            return {"data": {"products": {
                "edges": [{"node": {"id": product_id, "title": "Paged coat", "onlineStoreUrl": "https://sample.myshopify.com/products/coat"}}],
                "pageInfo": {"hasNextPage": cursor is None, "endCursor": "cursor-1" if cursor is None else None},
            }}}

        rows = ShopifyStorefrontAdapter("sample.myshopify.com", "store-token", requester=request).search("coat")
        self.assertEqual(cursors, [None, "cursor-1"])
        self.assertEqual(len(rows), 2)

    def test_transient_server_error_retries_once_but_rate_limit_does_not(self):
        calls = []

        def temporary_failure(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise ProviderError("provider_http_error", 503)
            return {"ok": True}

        adapter = FlipkartAffiliateAdapter("id", "token", temporary_failure)
        self.assertEqual(adapter.request("https://provider.example"), {"ok": True})
        self.assertEqual(len(calls), 2)

        calls.clear()

        def rate_limited(*args, **kwargs):
            calls.append(1)
            raise ProviderError("provider_http_error", 429)

        with self.assertRaises(ProviderError):
            FlipkartAffiliateAdapter("id", "token", rate_limited).request("https://provider.example")
        self.assertEqual(len(calls), 1)

    def test_unauthorized_provider_response_is_reported_without_secrets(self):
        def unauthorized(*args, **kwargs):
            raise ProviderError("provider_http_error", 403)

        _, statuses = MarketplaceSearchService([FlipkartAffiliateAdapter("id", "token", unauthorized)]).search("shoe")
        self.assertEqual(statuses[0]["status"], "invalid_credentials")
        self.assertNotIn("token", str(statuses))

    def test_shopify_storefront_is_scoped_to_configured_shop(self):
        seen = {}

        def request(url, method="GET", headers=None, payload=None, timeout=6):
            seen["url"] = url
            seen["headers"] = headers
            return {"data": {"products": {"edges": [{"node": {"id": "gid://shopify/Product/1", "title": "Wool Coat", "vendor": "Lane", "onlineStoreUrl": "https://sample.myshopify.com/products/coat", "availableForSale": True, "priceRange": {"minVariantPrice": {"amount": "129", "currencyCode": "USD"}}}}]}}}

        rows = ShopifyStorefrontAdapter("sample.myshopify.com", "store-token", requester=request).search("coat")
        self.assertEqual(rows[0]["price"], 129)
        self.assertEqual(rows[0]["seller_url"], "https://sample.myshopify.com/products/coat")
        self.assertEqual(rows[0]["marketplace"], "Shopify · sample.myshopify.com")
        self.assertIn("sample.myshopify.com/api/2026-04", seen["url"])
        self.assertEqual(seen["headers"]["X-Shopify-Storefront-Access-Token"], "store-token")

    def test_normalizer_rejects_unsafe_seller_urls_and_invalid_rating(self):
        row = normalize_product(provider="eBay", provider_id="1", name="Thing", rating=8, url="https://attacker.example/x")
        self.assertIsNone(row["seller_url"])
        self.assertIsNone(row["rating"])

    def test_service_keeps_cross_provider_offers_and_marks_duplicates(self):
        class Stub:
            def __init__(self, name):
                self.provider, self.configured = name, True

            def status(self):
                from app.marketplaces import ProviderStatus
                return ProviderStatus(self.provider, True, "configured_not_verified", "Configured.")

            def search(self, query):
                return [normalize_product(provider=self.provider, provider_id="x", name="Same Shoe", brand="Brand", url=f"https://www.{self.provider.lower()}.com/x")]

        rows, statuses = MarketplaceSearchService([Stub("eBay"), Stub("Amazon")]).search("shoe")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["duplicate_count"] == 2 for row in rows))
        self.assertEqual(len(statuses), 2)

    def test_service_deduplicates_repeated_provider_ids_and_remembers_live_status(self):
        class Stub:
            provider, configured = "eBay", True

            def status(self):
                from app.marketplaces import ProviderStatus
                return ProviderStatus(self.provider, True, "configured_not_verified", "Configured.")

            def search(self, query):
                return [
                    normalize_product(provider=self.provider, provider_id="same", name="Item", url="https://www.ebay.com/itm/1"),
                    normalize_product(provider=self.provider, provider_id="same", name="Item duplicate", url="https://www.ebay.com/itm/1"),
                ]

        service = MarketplaceSearchService([Stub()])
        rows, statuses = service.search("dedupe-unique-query")
        self.assertEqual(len(rows), 1)
        self.assertEqual(statuses[0]["status"], "ok")
        self.assertEqual(service.statuses()[0]["status"], "ok")

    def test_service_converts_aggregate_timeout_to_provider_status(self):
        import time

        class SlowProvider:
            provider, configured = "SlowProvider", True

            def status(self):
                from app.marketplaces import ProviderStatus
                return ProviderStatus(self.provider, True, "configured_not_verified", "Configured.")

            def search(self, query):
                time.sleep(0.03)
                return []

        rows, statuses = MarketplaceSearchService([SlowProvider()], timeout_seconds=0.001).search("timeout-unique-query")
        self.assertEqual(rows, [])
        self.assertEqual(statuses[0]["status"], "provider_error")
        self.assertIn("timed out", statuses[0]["detail"])

    def test_external_products_include_original_fetch_time_when_cached(self):
        class Stub:
            provider, configured = "FreshnessProvider", True

            def status(self):
                from app.marketplaces import ProviderStatus
                return ProviderStatus(self.provider, True, "configured_not_verified", "Configured.")

            def search(self, query):
                return [normalize_product(provider=self.provider, provider_id="fresh-1", name="Fresh item")]

        service = MarketplaceSearchService([Stub()])
        first, _ = service.search("freshness-test-2026-12-30")
        second, statuses = service.search("freshness-test-2026-12-30")
        self.assertTrue(first[0]["source_fetched_at"])
        self.assertEqual(first[0]["source_fetched_at"], second[0]["source_fetched_at"])
        self.assertEqual(statuses[0]["status"], "cached")

    def test_provider_errors_do_not_expose_response_bodies(self):
        def fail(*args, **kwargs):
            raise ProviderError("provider_http_error", 429)

        adapter = FlipkartAffiliateAdapter("id", "token", fail)
        rows, statuses = MarketplaceSearchService([adapter]).search("shoe")
        self.assertEqual(rows, [])
        self.assertEqual(statuses[0]["status"], "rate_limited")
        self.assertNotIn("token", str(statuses))

    def test_provider_timeout_is_reported_as_unavailable_without_leaking_exception(self):
        def fail(*args, **kwargs):
            from app.marketplaces import ProviderTransportError
            raise ProviderTransportError("provider_unavailable")

        rows, statuses = MarketplaceSearchService([FlipkartAffiliateAdapter("id", "token", fail)]).search("shoe")
        self.assertEqual(rows, [])
        self.assertEqual(statuses[0]["status"], "provider_error")
        self.assertNotIn("unavailable", statuses[0]["detail"])

    def test_status_reports_unconfigured_without_secret_values(self):
        service = configured_marketplace_service(SimpleNamespace(
            amazon_creators_client_id="", amazon_creators_client_secret="", amazon_creators_version="", amazon_partner_tag="", amazon_marketplace="www.amazon.in",
            flipkart_affiliate_id="", flipkart_affiliate_token="", ebay_client_id="", ebay_client_secret="", ebay_marketplace_id="EBAY_US", ebay_sandbox=True,
            shopify_store_domain="", shopify_storefront_token="", shopify_api_version="2026-04",
        ))
        statuses = service.statuses()
        self.assertEqual({row["provider"] for row in statuses}, {"Amazon", "Flipkart", "eBay", "Shopify"})
        self.assertTrue(all(row["configured"] is False for row in statuses))

    def test_each_provider_rejects_incomplete_or_unsafe_configuration(self):
        self.assertFalse(AmazonCreatorsAdapter("id", "secret", "9.9", "tag", "attacker.example").configured)
        self.assertFalse(AmazonCreatorsAdapter("id", "", "3.1", "tag", "www.amazon.in").configured)
        self.assertFalse(FlipkartAffiliateAdapter("affiliate-id", "").configured)
        self.assertFalse(EbayBrowseAdapter("id", "secret", "EBAY_OTHER").configured)
        self.assertFalse(ShopifyStorefrontAdapter("attacker.example", "token").configured)

    def test_each_provider_accepts_complete_documented_configuration_without_claiming_connection(self):
        adapters = [
            AmazonCreatorsAdapter("id", "secret", "3.1", "tag", "www.amazon.in"),
            FlipkartAffiliateAdapter("affiliate-id", "token"),
            EbayBrowseAdapter("id", "secret", "EBAY_US"),
            ShopifyStorefrontAdapter("sample.myshopify.com", "token"),
        ]
        self.assertTrue(all(adapter.configured for adapter in adapters))
        self.assertTrue(all(adapter.status().status == "configured_not_verified" for adapter in adapters))


if __name__ == "__main__":
    unittest.main()
