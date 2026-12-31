import unittest

from app.security import SlidingWindowRateLimiter


class RateLimitTests(unittest.TestCase):
    def test_allows_requests_up_to_limit_then_returns_retry_time(self):
        limiter = SlidingWindowRateLimiter()
        self.assertEqual(limiter.check("login:ip", 2, 60, now=100), (True, 0))
        self.assertEqual(limiter.check("login:ip", 2, 60, now=101), (True, 0))
        allowed, retry_after = limiter.check("login:ip", 2, 60, now=102)
        self.assertFalse(allowed)
        self.assertEqual(retry_after, 58)

    def test_expires_old_requests_and_isolates_rate_limit_scopes(self):
        limiter = SlidingWindowRateLimiter()
        limiter.check("login:ip", 1, 10, now=100)
        self.assertFalse(limiter.check("login:ip", 1, 10, now=105)[0])
        self.assertTrue(limiter.check("campaign:ip", 1, 10, now=105)[0])
        self.assertTrue(limiter.check("login:ip", 1, 10, now=111)[0])

    def test_sensitive_auth_and_campaign_routes_have_rate_limit_dependencies(self):
        from app.main import app, limit_auth_login, limit_auth_register, limit_campaign_run, limit_campaign_send

        required = {
            "/api/tenants/login": limit_auth_login,
            "/api/tenants/register": limit_auth_register,
            "/api/admin/campaigns/test-email": limit_campaign_send,
            "/api/admin/campaigns/manual-test-email": limit_campaign_send,
            "/api/admin/campaigns/{campaign_id}/run": limit_campaign_run,
            "/api/admin/campaigns/target-run": limit_campaign_run,
        }
        routes = {route.path: route for route in app.routes if getattr(route, "path", None) in required}
        self.assertEqual(set(routes), set(required))
        for path, dependency in required.items():
            with self.subTest(path=path):
                self.assertIn(dependency, {item.call for item in routes[path].dependant.dependencies})


if __name__ == "__main__":
    unittest.main()
