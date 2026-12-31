import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import (
    PROJECT_ROOT_ENV_FILE,
    Settings,
    gmail_app_password_configuration_error,
    normalize_gmail_app_password,
)
from app.database import normalize_postgres_url


PRODUCTION_DATABASE_URL = "postgresql://user:pass@db.example.test:5432/streetlane"


class SettingsTests(unittest.TestCase):
    def test_local_admin_mode_defaults_on_for_local_development(self):
        self.assertTrue(Settings(_env_file=None).local_admin_enabled)
        self.assertFalse(Settings(_env_file=None, app_env="production").local_admin_enabled)

    def test_gmail_app_password_normalization_removes_whitespace(self):
        self.assertEqual(normalize_gmail_app_password(" abcd\tefgh ijkl\nmnop "), "abcdefghijklmnop")

    def test_validation_accepts_exactly_16_characters_after_normalization(self):
        self.assertIsNone(gmail_app_password_configuration_error("abcd efgh ijkl mnop"))
        self.assertIsNotNone(gmail_app_password_configuration_error("abcd efgh ijkl mno"))
        self.assertIsNotNone(gmail_app_password_configuration_error("abcd efgh ijkl mnopq"))

    def test_settings_use_project_root_env_file(self):
        expected = Path(__file__).resolve().parents[2] / ".env"
        self.assertEqual(PROJECT_ROOT_ENV_FILE, expected)
        self.assertEqual(Path(Settings.model_config["env_file"]), expected)

    def test_settings_load_and_normalize_password_from_env_file(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("GMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n", encoding="utf-8")

            loaded = Settings(_env_file=env_file)

        self.assertEqual(loaded.gmail_app_password, "abcdefghijklmnop")
        self.assertIsNone(gmail_app_password_configuration_error(loaded.gmail_app_password))

    def test_empty_process_environment_does_not_override_env_file(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("GMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n", encoding="utf-8")
            with patch.dict(os.environ, {"GMAIL_APP_PASSWORD": ""}):
                loaded = Settings(_env_file=env_file)

        self.assertEqual(loaded.gmail_app_password, "abcdefghijklmnop")

    def test_nonempty_process_environment_override_is_normalized(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("GMAIL_APP_PASSWORD=zzzz zzzz zzzz zzzz\n", encoding="utf-8")
            with patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"}):
                loaded = Settings(_env_file=env_file)

        self.assertEqual(loaded.gmail_app_password, "abcdefghijklmnop")

    def test_production_settings_require_postgres_jwt_admin_and_non_demo_mode(self):
        production = Settings(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url=PRODUCTION_DATABASE_URL,
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            frontend_site_url="https://app.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            local_admin_mode=False,
            cors_origins="https://app.example.test",
        )
        production.validate_production()

        with self.assertRaisesRegex(RuntimeError, "LOCAL_ADMIN_MODE"):
            Settings(
                _env_file=None,
                app_env="production",
                data_backend="postgres",
                database_url=PRODUCTION_DATABASE_URL,
                jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
                shop_api_key="s" * 48,
                admin_email="admin@example.test",
                admin_password="test-only-password",
                demo_mode=False,
                synthetic_demo_data=False,
                local_admin_mode=True,
                cors_origins="",
            ).validate_production()

    def test_production_rejects_any_outbound_message_configuration(self):
        safe = dict(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url=PRODUCTION_DATABASE_URL,
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            frontend_site_url="https://app.example.test",
            cors_origins="https://app.example.test",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            local_admin_mode=False,
            campaign_test_mode=True,
            allow_live_campaigns=False,
        )
        Settings(**safe).validate_production()
        for changes in (
            {"auth_email_enabled": True},
            {"email_verification_required": True},
            {"allow_live_campaigns": True},
            {"campaign_test_mode": False},
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(RuntimeError, "disabled"):
                Settings(**{**safe, **changes}).validate_production()

    def test_production_rejects_local_cors_origins(self):
        production = Settings(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url=PRODUCTION_DATABASE_URL,
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            cors_origins="http://localhost:5173",
        )
        with self.assertRaisesRegex(RuntimeError, "CORS_ORIGINS"):
            production.validate_production()

    def test_production_cors_must_exactly_match_the_netlify_site(self):
        production = Settings(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url=PRODUCTION_DATABASE_URL,
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            netlify_site_url="https://streetlane-example.netlify.app/",
            cors_origins="https://streetlane-example.netlify.app",
        )
        production.validate_production()

        with self.assertRaisesRegex(RuntimeError, "exactly match"):
            Settings(
                _env_file=None,
                app_env="production",
                data_backend="postgres",
                database_url=PRODUCTION_DATABASE_URL,
                jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
                shop_api_key="s" * 48,
                admin_email="admin@example.test",
                admin_password="test-only-password",
                demo_mode=False,
                synthetic_demo_data=False,
                netlify_site_url="https://streetlane-example.netlify.app",
                cors_origins="https://other-site.netlify.app",
            ).validate_production()

    def test_production_keeps_live_campaigns_disabled_until_explicitly_allowed(self):
        production = Settings(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url=PRODUCTION_DATABASE_URL,
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            campaign_test_mode=False,
            cors_origins="",
        )
        with self.assertRaisesRegex(RuntimeError, "ALLOW_LIVE_CAMPAIGNS"):
            production.validate_production()

    def test_production_requires_database_url(self):
        production = Settings(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url="",
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            cors_origins="",
        )
        with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
            production.validate_production()

    def test_production_accepts_provider_postgres_schemes(self):
        for url in (
            "postgres://user:pass@db.example.test:5432/streetlane",
            "postgresql://user:pass@db.example.test:5432/streetlane",
            "postgresql+psycopg://user:pass@db.example.test:5432/streetlane",
        ):
            with self.subTest(scheme=url.split("://", 1)[0]):
                production = Settings(
                    _env_file=None,
                    app_env="production",
                    data_backend="postgres",
                    database_url=url,
                    jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
                    shop_api_key="s" * 48,
                    admin_email="admin@example.test",
                    admin_password="test-only-password",
                    demo_mode=False,
                    synthetic_demo_data=False,
                    netlify_site_url="https://streetlane-example.netlify.app",
                    cors_origins="https://streetlane-example.netlify.app",
                )
                production.validate_production()

    def test_production_rejects_non_postgres_database_url(self):
        production = Settings(
            _env_file=None,
            app_env="production",
            data_backend="postgres",
            database_url="mysql://user:pass@db.example.test:3306/streetlane",
            jwt_secret_key="x" * 48,
            public_api_url="https://api.example.test",
            auth_email_enabled=False,
            gmail_address="owner@example.test",
            gmail_app_password="abcdefghijklmnop",
            shop_api_key="s" * 48,
            admin_email="admin@example.test",
            admin_password="test-only-password",
            demo_mode=False,
            synthetic_demo_data=False,
            cors_origins="",
        )
        with self.assertRaisesRegex(RuntimeError, "PostgreSQL"):
            production.validate_production()

    def test_provider_postgres_urls_use_the_configured_psycopg3_driver(self):
        self.assertEqual(
            normalize_postgres_url("postgres://user:pass@db.example.test:5432/streetlane"),
            "postgresql+psycopg://user:pass@db.example.test:5432/streetlane",
        )
        self.assertEqual(
            normalize_postgres_url("postgresql://user:pass@db.example.test/streetlane"),
            "postgresql+psycopg://user:pass@db.example.test/streetlane",
        )
        self.assertEqual(
            normalize_postgres_url("postgresql+psycopg://user:pass@db.example.test/streetlane"),
            "postgresql+psycopg://user:pass@db.example.test/streetlane",
        )


if __name__ == "__main__":
    unittest.main()
