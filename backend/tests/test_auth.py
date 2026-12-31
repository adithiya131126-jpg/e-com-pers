import unittest
from fastapi import HTTPException
from starlette.requests import Request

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
            result = main.tenant_login(LoginRequest(email="owner@example.test", password="a-long-owner-password"))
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
                main.admin_login(LoginRequest(email="other@example.test", password="a-long-admin-password"))
            self.assertEqual(wrong_email.exception.status_code, 401)
            with self.assertRaises(HTTPException) as wrong_password:
                main.admin_login(LoginRequest(email="configured@example.test", password="wrong-password"))
            self.assertEqual(wrong_password.exception.status_code, 401)
            session = main.admin_login(LoginRequest(email="configured@example.test", password="a-long-admin-password"))
            self.assertEqual(session["user"]["role"], "admin")
            user = self.auth.authenticate_token(session["access_token"])
            main.logout_admin(user)
            with self.assertRaises(AuthError):
                self.auth.authenticate_token(session["access_token"])

if __name__ == "__main__":
    unittest.main()
