import unittest

from app.shop_sync import (
    ExternalProviderAuthenticationError,
    ExternalProviderRateLimited,
    ProviderSnapshot,
    ShopSyncAuthenticationError,
    ShopSyncClient,
    ShopSyncProviderError,
)


class FakeProvider:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.calls = 0

    def fetch_snapshot(self):
        self.calls += 1
        if isinstance(self.snapshot, Exception):
            raise self.snapshot
        if isinstance(self.snapshot, list):
            result, self.snapshot = self.snapshot[0], self.snapshot[1:]
            if isinstance(result, Exception):
                raise result
            return result
        return self.snapshot


class ShopSyncClientTests(unittest.TestCase):
    def test_normalized_provider_snapshot_pushes_customers_products_then_events(self):
        calls = []

        def transport(method, url, headers, payload, timeout):
            calls.append((method, url, headers, payload, timeout))
            body = {"duplicate": payload.get("event_id") == "event-1"} if url.endswith("/events") else {}
            return 200, {}, body

        provider = FakeProvider(ProviderSnapshot(
            customers=[{"customer_id": "c-1", "email": "c@example.test", "name": "Customer"}],
            products=[{"product_id": "p-1", "name": "Sneaker", "price": 50, "stock": 4}],
            events=[{"event_id": "event-1", "customer_id": "c-1", "event_type": "view", "product_id": "p-1"}],
        ))
        client = ShopSyncClient("https://api.example.test", "secret-is-never-logged", transport=transport)
        result = client.sync(provider)

        self.assertEqual([call[1].rsplit("/", 1)[-1] for call in calls], ["customers", "products", "events"])
        self.assertTrue(all(call[2]["X-API-Key"] == "secret-is-never-logged" for call in calls))
        self.assertEqual(result, {"accepted_by_streetlane": True, "customers": 1, "products": 1, "events": 1, "duplicates": 1})
        self.assertNotIn("secret-is-never-logged", repr(result))

    def test_streetlane_429_honors_retry_after_then_succeeds(self):
        statuses = iter([(429, {"Retry-After": "3"}, {}), (200, {}, {})])
        delays = []
        client = ShopSyncClient(
            "https://api.example.test", "credential", transport=lambda *_: next(statuses),
            sleeper=delays.append,
        )
        self.assertEqual(client._request("POST", "/api/integrations/events", {"event_id": "stable"}), {})
        self.assertEqual(delays, [3.0])

    def test_invalid_shop_credential_fails_immediately_without_retry(self):
        calls = []
        client = ShopSyncClient(
            "https://api.example.test", "credential",
            transport=lambda *_: (calls.append(True) or (401, {}, {"detail": "not copied"})),
            sleeper=lambda _delay: self.fail("Authentication failures must not be retried."),
        )
        with self.assertRaises(ShopSyncAuthenticationError):
            client._request("POST", "/api/integrations/products", {})
        self.assertEqual(len(calls), 1)

    def test_provider_rate_limit_is_bounded_and_auth_failure_is_not_retried(self):
        delays = []
        provider = FakeProvider([ExternalProviderRateLimited(2), ProviderSnapshot()])
        client = ShopSyncClient("https://api.example.test", "credential", transport=lambda *_: (200, {}, {}), sleeper=delays.append)
        self.assertEqual(client.sync(provider)["accepted_by_streetlane"], True)
        self.assertEqual(provider.calls, 2)
        self.assertEqual(delays, [2.0])

        unauthorized = FakeProvider(ExternalProviderAuthenticationError("upstream token invalid"))
        with self.assertRaises(ExternalProviderAuthenticationError):
            client.sync(unauthorized)
        self.assertEqual(unauthorized.calls, 1)

    def test_streetlane_server_failures_retry_only_to_the_configured_bound(self):
        calls = []
        delays = []
        client = ShopSyncClient(
            "https://api.example.test", "credential",
            transport=lambda *_: (calls.append(True) or (503, {}, {})),
            sleeper=delays.append, max_attempts=3,
        )
        with self.assertRaises(ShopSyncProviderError):
            client._request("POST", "/api/integrations/events", {"event_id": "stable"})
        self.assertEqual(len(calls), 3)
        self.assertEqual(delays, [0.25, 0.5])

    def test_remote_http_and_missing_credentials_are_rejected(self):
        with self.assertRaises(ValueError):
            ShopSyncClient("http://api.example.test", "credential")
        with self.assertRaises(ValueError):
            ShopSyncClient("http://127.0.0.1.evil.test", "credential")
        with self.assertRaises(ValueError):
            ShopSyncClient("https://credential@api.example.test", "credential")
        with self.assertRaises(ValueError):
            ShopSyncClient("https://api.example.test", "")


if __name__ == "__main__":
    unittest.main()
