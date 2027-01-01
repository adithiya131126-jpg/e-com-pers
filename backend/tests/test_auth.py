import unittest
import jwt
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from app.auth import AuthError, AuthService
from app.main import require_admin


class MemoryUsers:
    def __init__(self):
        self.rows = {"users": [], "customers": []}

    def read_collection(self, name):
        return [dict(row) for row in self.rows.get(name, [])]

    def write_collection(self, name, rows):
        self.rows[name] = [dict(row) for row in rows]


def make_request(client_host, host_header):
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/admin/summary",
        "raw_path": b"/api/admin/summary",
        "query_string": b"",
        "headers": [(b"host", host_header.encode("ascii"))],
        "client": (client_host, 12345),
        "server": ("localhost", 8000),
    })


class AuthServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryUsers()
        self.auth = AuthService(self.store, "test-only-secret-value-32-chars-minimum", 15)

    def test_registration_hashes_password_and_issues_customer_token(self):
        result = self.auth.register("New.Customer@example.test", "a-long-test-password", "New Customer", True)
        stored = self.store.read_collection("users")[0]

        self.assertEqual(result["user"]["role"], "customer")
        self.assertNotEqual(stored["password_hash"], "a-long-test-password")
        self.assertTrue(stored["password_hash"].startswith("$argon2"))
        self.assertNotIn("password_hash", result["user"])
        self.assertEqual(self.auth.authenticate_token(result["access_token"])["email"], "new.customer@example.test")
        consent = self.store.read_collection("marketing_consents")[0]
        self.assertTrue(consent["consented"])
        self.assertEqual(consent["user_id"], stored["id"])

    def test_login_rejects_wrong_password_and_returns_valid_token_on_success(self):
        self.auth.register("customer@example.test", "a-long-test-password", "Customer")

        with self.assertRaisesRegex(AuthError, "incorrect"):
            self.auth.login("customer@example.test", "wrong-password")
        result = self.auth.login("CUSTOMER@example.test", "a-long-test-password")
        self.assertEqual(self.auth.authenticate_token(result["access_token"])["role"], "customer")

    def test_refresh_tokens_are_opaque_rotated_and_only_digests_are_persisted(self):
        result = self.auth.register("customer@example.test", "a-long-test-password", "Customer")
        user = self.store.read_collection("users")[0]
        raw, expires = self.auth.create_refresh_session(user)
        sessions = self.store.read_collection("refresh_sessions")
        self.assertNotIn(raw, repr(sessions))
        self.assertEqual(len(sessions[0]["current_token_hash"]), 64)
        self.assertGreater(expires.timestamp(), 0)

        refreshed, next_raw, _ = self.auth.rotate_refresh_session(raw, "customer")
        self.assertNotEqual(raw, next_raw)
        self.assertEqual(self.auth.authenticate_token(refreshed["access_token"])["role"], "customer")
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.rotate_refresh_session(raw, "customer")
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.rotate_refresh_session(next_raw, "customer")

    def test_refresh_sessions_enforce_role_expiry_and_revocation(self):
        self.auth.initialize_admin("admin@example.test", "a-long-admin-password")
        admin = self.store.read_collection("users")[0]
        raw, _ = self.auth.create_refresh_session(admin)
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.rotate_refresh_session(raw, "customer")
        refreshed, next_raw, _ = self.auth.rotate_refresh_session(raw, "admin")
        self.assertEqual(refreshed["user"]["role"], "admin")
        self.auth.revoke_refresh_sessions_for_user(admin["id"])
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.rotate_refresh_session(next_raw, "admin")

        customer = self.auth.register("customer@example.test", "a-long-test-password", "Customer")["user"]
        expired_raw, _ = self.auth.create_refresh_session(customer)
        sessions = self.store.read_collection("refresh_sessions")
        for session in sessions:
            if session["user_id"] == customer["id"]:
                session["expires_at"] = "2000-01-01T00:00:00+00:00"
        self.store.write_collection("refresh_sessions", sessions)
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.rotate_refresh_session(expired_raw, "customer")

    def test_password_version_change_invalidates_refresh_session(self):
        self.auth.register("customer@example.test", "a-long-test-password", "Customer")
        user = self.store.read_collection("users")[0]
        raw, _ = self.auth.create_refresh_session(user)
        users = self.store.read_collection("users")
        users[0]["token_version"] = 1
        self.store.write_collection("users", users)
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.rotate_refresh_session(raw, "customer")

    def test_new_refresh_session_uses_current_account_version(self):
        self.auth.register("customer@example.test", "a-long-test-password", "Customer")
        users = self.store.read_collection("users")
        users[0]["token_version"] = 4
        self.store.write_collection("users", users)
        # Login response intentionally contains no internal token-version field.
        login = self.auth.login("customer@example.test", "a-long-test-password")
        raw, _ = self.auth.create_refresh_session(login["user"])
        refreshed, _, _ = self.auth.rotate_refresh_session(raw, "customer")
        self.assertEqual(refreshed["user"]["role"], "customer")

    def test_customer_and_admin_tokens_survive_auth_service_restart_with_same_secret(self):
        customer = self.auth.register("customer@example.test", "a-long-test-password", "Customer")
        self.auth.initialize_admin("admin@example.test", "a-long-admin-password")
        admin = self.auth.login_admin("admin@example.test", "a-long-admin-password")

        restarted_auth = AuthService(self.store, self.auth.secret, self.auth.token_minutes)

        self.assertEqual(restarted_auth.authenticate_token(customer["access_token"])["role"], "customer")
        self.assertEqual(restarted_auth.authenticate_token(admin["access_token"])["role"], "admin")

    def test_expired_token_is_rejected_with_expected_auth_error(self):
        expired = jwt.encode(
            {"sub": "customer-id", "role": "customer", "token_version": 0,
             "iat": 0, "exp": 1, "iss": "streetlane"},
            self.auth.secret, algorithm="HS256",
        )
        with self.assertRaisesRegex(AuthError, "invalid or expired"):
            self.auth.authenticate_token(expired)

    def test_customer_registration_cannot_create_admin_role(self):
        result = self.auth.register("customer@example.test", "a-long-test-password", "Customer")
        self.assertEqual(result["user"]["role"], "customer")
        self.assertFalse(self.store.read_collection("marketing_consents")[0]["consented"])

    def test_bootstrap_admin_is_created_from_configuration_and_not_replaced(self):
        self.auth.initialize_admin("admin@example.test", "a-long-admin-password")
        first = self.store.read_collection("users")[0]
        self.auth.initialize_admin("admin@example.test", "different-password")
        admin = self.store.read_collection("users")[0]

        self.assertEqual(admin["role"], "admin")
        self.assertEqual(admin["password_hash"], first["password_hash"])
        self.assertEqual(self.auth.login("admin@example.test", "a-long-admin-password")["user"]["role"], "admin")

    def test_admin_login_reports_missing_account_and_wrong_password(self):
        with self.assertRaisesRegex(AuthError, "Workspace owner account not found"):
            self.auth.login_admin("missing@example.test", "a-long-admin-password")
        self.auth.initialize_admin("admin@example.test", "a-long-admin-password")
        with self.assertRaisesRegex(AuthError, "Password is incorrect"):
            self.auth.login_admin("admin@example.test", "wrong-password")
        self.assertEqual(self.auth.login_admin("admin@example.test", "a-long-admin-password")["user"]["role"], "admin")

    def test_authentication_requires_a_configured_signing_secret(self):
        unconfigured = AuthService(self.store, "")
        with self.assertRaisesRegex(RuntimeError, "JWT_SECRET_KEY"):
            unconfigured.register("customer@example.test", "a-long-test-password", "Customer")

    def test_token_role_is_rechecked_against_current_account_role(self):
        result = self.auth.register("customer@example.test", "a-long-test-password", "Customer")
        users = self.store.read_collection("users")
        users[0]["role"] = "admin"
        self.store.write_collection("users", users)

        with self.assertRaisesRegex(AuthError, "not authorized"):
            self.auth.authenticate_token(result["access_token"])

    def test_workspace_owner_can_manage_workspace_but_customer_cannot(self):
        from unittest.mock import patch

        request = make_request("127.0.0.1", "localhost:8000")
        with patch("app.main.settings.local_admin_mode", False), patch("app.main.get_current_user", return_value={"role": "customer"}):
            with self.assertRaises(HTTPException) as customer_to_admin:
                require_admin(request, None)
            self.assertEqual(customer_to_admin.exception.status_code, 403)

        with patch("app.main.get_current_user", return_value={"role": "admin"}):
            self.assertEqual(require_admin(request, None)["role"], "admin")
        with patch("app.main.settings.local_admin_mode", False), patch("app.main.get_current_user", return_value={"role": "owner", "tenant_id": "tenant-a"}):
            self.assertEqual(require_admin(request, None)["role"], "owner")

    def test_local_admin_mode_skips_login_only_for_loopback_localhost_requests(self):
        from unittest.mock import patch
        from app import main

        local_request = make_request("127.0.0.1", "localhost:8000")
        with patch.object(main.settings, "local_admin_mode", True):
            result = require_admin(local_request, None)
            self.assertEqual(result["role"], "admin")
            self.assertEqual(result["id"], "local-admin")

    def test_local_admin_mode_does_not_bypass_remote_or_nonlocal_host_requests(self):
        from unittest.mock import patch
        from app import main

        remote_request = make_request("192.0.2.44", "localhost:8000")
        nonlocal_host_request = make_request("127.0.0.1", "shop.example.test")
        with patch.object(main.settings, "local_admin_mode", True):
            for request in (remote_request, nonlocal_host_request):
                with self.subTest(client=request.client.host, host=request.url.hostname):
                    with self.assertRaises(HTTPException) as denied:
                        require_admin(request, None)
                    self.assertEqual(denied.exception.status_code, 401)

    def test_localhost_without_explicit_local_admin_mode_still_requires_jwt(self):
        from unittest.mock import patch
        from app import main

        with patch.object(main.settings, "local_admin_mode", False):
            with self.assertRaises(HTTPException) as denied:
                require_admin(make_request("127.0.0.1", "localhost:8000"), None)
        self.assertEqual(denied.exception.status_code, 401)

    def test_local_admin_mode_is_never_enabled_in_production_even_if_misconfigured(self):
        from unittest.mock import patch
        from app import main

        with patch.object(main.settings, "local_admin_mode", True), patch.object(main.settings, "app_env", "production"):
            with self.assertRaises(HTTPException) as denied:
                require_admin(make_request("127.0.0.1", "localhost:8000"), None)
        self.assertEqual(denied.exception.status_code, 401)

    def test_production_workspace_owner_sign_in_uses_password_and_signed_token(self):
        from unittest.mock import patch
        from fastapi.security import HTTPAuthorizationCredentials
        from app import main
        from app.main import LoginRequest

        self.auth.register_tenant("owner@example.test", "a-long-owner-password", "Workspace owner", "Owner shop")
        local_request = make_request("127.0.0.1", "localhost:8000")
        with patch.object(main, "auth_service", self.auth), patch.object(main.settings, "app_env", "production"), patch.object(main.settings, "local_admin_mode", True):
            result = main.tenant_login(LoginRequest(email="owner@example.test", password="a-long-owner-password"), make_request("127.0.0.1", "localhost:8000"), Response())
            credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=result["access_token"])
            authorized = require_admin(local_request, credentials)

        self.assertEqual(authorized["role"], "owner")
        self.assertEqual(authorized["email"], "owner@example.test")

    def test_admin_routes_require_the_admin_role_dependency(self):
        from app.main import app, require_admin

        admin_paths = {
            "/api/admin/summary",
            "/api/admin/campaigns",
            "/api/admin/campaigns/test-email",
            "/api/admin/campaigns/manual-test-email",
            "/api/admin/recommendations/evaluation",
            "/api/admin/inventory/low-stock",
            "/api/admin/products",
            "/api/admin/products/{product_id}/stock",
            "/api/admin/orders",
            "/api/admin/orders/{order_id}/status",
            "/api/admin/reports/sales.csv",
            "/api/admin/campaigns/{campaign_id}/run",
            "/api/admin/campaigns/target-preview",
            "/api/admin/campaigns/target-run",
            "/api/admin/campaigns/send-log",
        }
        routes = {route.path: route for route in app.routes if getattr(route, "path", None) in admin_paths}
        self.assertEqual(set(routes), admin_paths)
        for path, route in routes.items():
            with self.subTest(path=path):
                self.assertIn(require_admin, {dependency.call for dependency in route.dependant.dependencies})

        demo_routes = [route for route in app.routes if getattr(route, "path", "").startswith("/api/admin/demo/")]
        self.assertEqual(len(demo_routes), 10)
        for route in demo_routes:
            with self.subTest(path=route.path, methods=route.methods):
                self.assertIn(require_admin, {dependency.call for dependency in route.dependant.dependencies})

    def test_configured_admin_login_logout_and_session_invalidation(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        from fastapi.security import HTTPAuthorizationCredentials
        from app import main
        from app.main import LoginRequest

        self.auth.initialize_admin("configured@example.test", "a-long-admin-password")
        with patch.object(main, "auth_service", self.auth), \
                patch.object(main, "data_store", self.store), \
                patch.object(main.settings, "admin_email", "configured@example.test"), \
                patch.object(main.settings, "local_admin_mode", False):
            with self.assertRaises(HTTPException) as wrong_email:
                main.admin_login(LoginRequest(email="other@example.test", password="a-long-admin-password"), make_request("127.0.0.1", "localhost:8000"), Response())
            self.assertEqual(wrong_email.exception.status_code, 401)
            with self.assertRaises(HTTPException) as wrong_password:
                main.admin_login(LoginRequest(email="configured@example.test", password="wrong-password"), make_request("127.0.0.1", "localhost:8000"), Response())
            self.assertEqual(wrong_password.exception.status_code, 401)
            admin_response = Response()
            session = main.admin_login(LoginRequest(email="configured@example.test", password="a-long-admin-password"), make_request("127.0.0.1", "localhost:8000"), admin_response)
            self.assertEqual(session["user"]["role"], "admin")
            self.assertIn("streetlane_admin_refresh=", admin_response.headers["set-cookie"])
            self.assertIn("HttpOnly", admin_response.headers["set-cookie"])
            user = self.auth.authenticate_token(session["access_token"])
            refresh, _ = self.auth.create_refresh_session(user)
            main.logout_admin(user)
            with self.assertRaises(AuthError):
                self.auth.authenticate_token(session["access_token"])
            with self.assertRaises(AuthError):
                self.auth.rotate_refresh_session(refresh, "admin")

    def test_public_customer_auth_routes_use_existing_argon2_account_service(self):
        from unittest.mock import patch
        from app import main
        from app.main import LoginRequest, RegisterRequest
        with patch.object(main, "auth_service", self.auth), patch.object(main, "data_store", self.store):
            registered = main.register_account(RegisterRequest(email="shopper@example.test", password="a-long-test-password", name="Shopper", marketing_consent=False), make_request("127.0.0.1", "localhost:8000"), Response())
            logged_in = main.login_account(LoginRequest(email="SHOPPER@example.test", password="a-long-test-password"), make_request("127.0.0.1", "localhost:8000"), Response())
        self.assertEqual(registered["user"]["role"], "customer")
        self.assertEqual(logged_in["user"]["id"], registered["user"]["id"])

    def test_auth_login_sets_httponly_refresh_cookie_and_refresh_rotates_it(self):
        from unittest.mock import patch
        from app import main
        from app.main import LoginRequest

        self.auth.register("shopper@example.test", "a-long-test-password", "Shopper")
        with patch.object(main, "auth_service", self.auth), patch.object(main, "data_store", self.store):
            login_response = Response()
            login = main.login_account(LoginRequest(email="shopper@example.test", password="a-long-test-password"), make_request("127.0.0.1", "localhost:8000"), login_response)
            cookie_header = login_response.headers["set-cookie"]
            self.assertIn("HttpOnly", cookie_header)
            self.assertIn("SameSite=strict", cookie_header)
            self.assertIn("Path=/api/auth", cookie_header)
            self.assertNotIn("refresh_token", login)
            raw_cookie = cookie_header.split(";", 1)[0]
            cookie_request = make_request("127.0.0.1", "localhost:8000")
            cookie_request.scope["headers"] = [(b"host", b"localhost:8000"), (b"cookie", raw_cookie.encode("ascii"))]
            refresh_response = Response()
            refreshed = main.refresh_auth_session("customer", cookie_request, refresh_response)
            self.assertTrue(refreshed["access_token"])
            self.assertNotEqual(raw_cookie.split("=", 1)[1], refresh_response.headers["set-cookie"].split("=", 1)[1].split(";", 1)[0])
            self.assertIn("HttpOnly", refresh_response.headers["set-cookie"])

    def test_admin_ai_generation_route_requires_admin_dependency(self):
        from app.main import app, require_admin
        route = next(route for route in app.routes if getattr(route, "path", "") == "/api/admin/ai/generate")
        self.assertIn(require_admin, {dependency.call for dependency in route.dependant.dependencies})

if __name__ == "__main__":
    unittest.main()
