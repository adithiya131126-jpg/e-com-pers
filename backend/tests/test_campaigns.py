import unittest
import asyncio
import logging
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi import HTTPException
from starlette.requests import Request

from app.campaigns import EmailCampaignManager
from app.config import gmail_app_password_configuration_error, normalize_gmail_app_password
from app.smtp_delivery import SMTPDeliveryUnknown
from app.smtp_diagnostics import run_diagnostics


class MemoryStore:
    def __init__(self, rows):
        self.rows = {name: list(items) for name, items in rows.items()}

    def read_collection(self, name):
        return list(self.rows.get(name, []))

    def write_collection(self, name, rows):
        self.rows[name] = list(rows)


def settings(**overrides):
    values = {
        "gmail_address": "",
        "gmail_app_password": "",
        "test_email": "test-inbox@example.test",
        "campaign_test_mode": True,
        "campaign_schedule_hours": 24,
        "campaign_abandoned_hours": 24,
        "campaign_inactive_days": 30,
        "smtp_host": "", "smtp_port": 587, "smtp_username": "", "smtp_password": "",
        "smtp_from_email": "", "smtp_from_name": "STREETLANE AI",
        "smtp_use_tls": True, "smtp_use_ssl": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def sample_store():
    old = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    inactive = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    return MemoryStore({
        "customers": [
            {"id": "customer-cart", "name": "Cart Person", "email": "cart-person@example.test"},
            {"id": "customer-inactive", "name": "Inactive Person", "email": "inactive@example.test", "last_active_at": inactive},
        ],
        "products": [
            {"id": "p001", "name": "Everyday Tee", "category": "T-shirts", "price": 800, "tags": ["tee"]},
            {"id": "p002", "name": "Court Sneaker", "category": "Sneakers", "price": 2400, "tags": ["shoe"]},
            {"id": "p003", "name": "Canvas Cap", "category": "Accessories", "price": 600, "tags": ["cap"]},
            {"id": "p004", "name": "Runner Short", "category": "Shorts", "price": 1200, "tags": ["shorts"]},
            {"id": "p005", "name": "Street Hoodie", "category": "Hoodies", "price": 2200, "tags": ["hoodie"]},
            {"id": "p006", "name": "Everyday Socks", "category": "Accessories", "price": 300, "tags": ["socks"]},
        ],
        "events": [],
        "carts": [{"customer_id": "customer-cart", "product_id": "p001", "quantity": 2, "added_at": old}],
        "campaign_logs": [],
    })


class CampaignTests(unittest.TestCase):
    def test_missing_gmail_credentials_returns_personalized_preview_to_test_address(self):
        store = sample_store()
        manager = EmailCampaignManager(settings(), store)
        result = manager.run_campaign("abandoned_cart")

        self.assertEqual(result["summary"]["preview"], 1)
        self.assertEqual(result["summary"]["sent"], 0)
        preview = result["previews"][0]
        self.assertEqual(preview["recipient"], "test-inbox@example.test")
        self.assertIn("Cart Person", preview["text"])
        self.assertIn("Everyday Tee × 2", preview["text"])
        self.assertIn("Court Sneaker", preview["text"])
        self.assertEqual(preview["text"].count("Popular with shoppers"), 5)
        self.assertIn("₹2,400", preview["text"])
        self.assertIn("Five picks for you", preview["html"])

    def test_missing_app_password_shows_preview(self):
        manager = EmailCampaignManager(settings(gmail_address="sender@example.test"), sample_store())
        result = manager.run_campaign("abandoned_cart")

        self.assertEqual(result["summary"]["preview"], 1)
        self.assertIn("Simulation only", result["send_log"][0]["detail"])

    def test_missing_app_password_has_friendly_configuration_error(self):
        error = gmail_app_password_configuration_error(" \t ")

        self.assertIsNotNone(error)
        self.assertIn("GMAIL_APP_PASSWORD is empty", error)
        self.assertIn("create an App Password", error)

    def test_malformed_app_password_is_previewed_without_exposing_value(self):
        malformed = "local-malformed-secret"
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password=malformed,
        ), sample_store())
        result = manager.run_campaign("abandoned_cart")

        self.assertEqual(result["summary"]["preview"], 1)
        detail = result["send_log"][0]["detail"]
        self.assertIn("Simulation only", detail)
        self.assertNotIn(malformed, detail)
        self.assertFalse(result["email_configured"])

    def test_correctly_formatted_app_password_accepts_grouping_spaces(self):
        grouped = "abcd efgh ijkl mnop"

        self.assertIsNone(gmail_app_password_configuration_error(grouped))
        self.assertEqual(normalize_gmail_app_password(grouped), "abcdefghijklmnop")

    def test_test_mode_never_uses_customer_address_and_deduplicates(self):
        store = sample_store()
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password="abcd efgh ijkl mnop",
        ), store)
        recipients = []
        manager._send_email = lambda recipient, _message: recipients.append(recipient)

        first = manager.run_campaign("abandoned_cart")
        second = manager.run_campaign("abandoned_cart")

        self.assertEqual(first["summary"]["sent"], 1)
        self.assertEqual(second["summary"]["skipped"], 1)
        self.assertEqual(second["summary"]["already_sent"], 1)
        self.assertIn("Already sent", second["send_log"][0]["detail"])
        self.assertEqual(recipients, ["test-inbox@example.test"])
        self.assertNotIn("cart-person@example.test", recipients)
        self.assertEqual(store.read_collection("campaign_logs")[0]["status"], "sent")

    def test_earlier_preview_does_not_suppress_delivery(self):
        store = sample_store()
        store.write_collection("campaign_logs", [{
            "campaign_id": "abandoned_cart",
            "customer_id": "customer-cart",
            "status": "preview",
        }])
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password="abcd efgh ijkl mnop",
        ), store)
        recipients = []
        manager._send_email = lambda recipient, _message: recipients.append(recipient)

        result = manager.run_campaign("abandoned_cart")

        self.assertEqual(result["summary"]["sent"], 1)
        self.assertEqual(recipients, ["test-inbox@example.test"])

    def test_inactive_campaign_uses_customer_activity_and_recommendations(self):
        store = sample_store()
        manager = EmailCampaignManager(settings(), store)
        result = manager.run_campaign("inactive_customer")

        self.assertEqual(result["candidate_count"], 1)
        preview = result["previews"][0]
        self.assertEqual(preview["customer_name"], "Inactive Person")
        self.assertIn("Inactive Person", preview["text"])
        self.assertIn("Court Sneaker", preview["text"])
        self.assertEqual(preview["text"].count("Popular with shoppers"), 5)

    def test_campaign_preview_returns_exact_html_and_text_without_writing_log(self):
        store = sample_store()
        manager = EmailCampaignManager(settings(), store)

        result = manager.preview_campaign("abandoned_cart")

        self.assertEqual(result["recipient"], "test-inbox@example.test")
        self.assertEqual(len(result["previews"]), 1)
        preview = result["previews"][0]
        self.assertEqual(preview["customer_name"], "Cart Person")
        self.assertIn("Everyday Tee × 2", preview["text"])
        self.assertEqual(preview["text"].count("Popular with shoppers"), 5)
        self.assertIn("<ol", preview["html"])
        self.assertEqual(store.read_collection("campaign_logs"), [])

    def test_reset_test_log_removes_only_test_entries_and_is_test_mode_only(self):
        store = sample_store()
        store.write_collection("campaign_logs", [
            {"id": "test", "test_mode": True},
            {"id": "live", "test_mode": False},
            {"id": "old", "test_mode": None},
        ])
        result = EmailCampaignManager(settings(), store).reset_test_log()

        self.assertEqual(result["removed"], 1)
        self.assertEqual([row["id"] for row in store.read_collection("campaign_logs")], ["live", "old"])
        with self.assertRaisesRegex(RuntimeError, "only when CAMPAIGN_TEST_MODE=true"):
            EmailCampaignManager(settings(campaign_test_mode=False), store).reset_test_log()

    def test_manual_test_email_rejects_any_recipient_except_test_email(self):
        manager = EmailCampaignManager(settings(), sample_store())

        with self.assertRaisesRegex(ValueError, "only to the configured TEST_EMAIL"):
            manager.send_manual_test_email("other@gmail.com")

    def test_live_mode_uses_customer_address_only_when_explicitly_enabled(self):
        store = sample_store()
        store.rows["customers"][0]["marketing_consent"] = True
        store.write_collection("marketing_consents", [{
            "user_id": "customer-cart", "channel": "email", "consented": True,
        }])
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=False, allow_live_campaigns=True,
        ), store)
        recipients = []
        manager._send_email = lambda recipient, _message: recipients.append(recipient)

        manager.run_campaign("abandoned_cart")
        self.assertEqual(recipients, ["cart-person@example.test"])

    def test_live_campaign_requires_both_account_and_consent_record_to_be_true(self):
        store = sample_store()
        store.rows["customers"][0]["marketing_consent"] = False
        store.write_collection("marketing_consents", [{
            "user_id": "customer-cart", "channel": "email", "consented": True,
        }])
        manager = EmailCampaignManager(settings(
            campaign_test_mode=False, allow_live_campaigns=True,
        ), store)
        manager._send_email = Mock()

        result = manager.run_campaign("abandoned_cart")

        manager._send_email.assert_not_called()
        self.assertEqual(result["summary"]["skipped"], 1)

    def test_ambiguous_smtp_outcome_is_logged_unknown_and_never_retried(self):
        store = sample_store()
        store.rows["customers"][0]["marketing_consent"] = True
        store.write_collection("marketing_consents", [{
            "user_id": "customer-cart", "channel": "email", "consented": True,
        }])
        manager = EmailCampaignManager(settings(
            campaign_test_mode=False, allow_live_campaigns=True,
            smtp_host="smtp.example.test", smtp_from_email="sender@example.test",
        ), store)

        with patch("app.campaigns.send_smtp_message", side_effect=SMTPDeliveryUnknown("safe unknown status")) as send:
            first = manager.run_campaign("abandoned_cart")
            second = manager.run_campaign("abandoned_cart")

        self.assertEqual(first["summary"]["delivery_unknown"], 1)
        self.assertEqual(first["send_log"][0]["status"], "delivery_unknown")
        self.assertEqual(second["summary"]["already_sent"], 1)
        self.assertEqual(send.call_count, 1)

    def test_live_campaign_skips_customer_without_explicit_email_consent(self):
        store = sample_store()
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=False,
        ), store)
        manager._send_email = Mock()

        result = manager.run_campaign("abandoned_cart")

        manager._send_email.assert_not_called()
        self.assertEqual(result["summary"]["skipped"], 1)
        self.assertIn("consent is not recorded", result["send_log"][0]["detail"])

    def test_test_email_delivery_uses_mocked_smtp_only_for_configured_test_recipient(self):
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password="abcd efgh ijkl mnop",
        ), sample_store())
        smtp = Mock()
        smtp.__enter__ = Mock(return_value=smtp)
        smtp.__exit__ = Mock(return_value=False)
        message = {"subject": "Subject", "text": "Body", "html": "<p>Body</p>"}

        with patch("app.campaigns.smtplib.SMTP", return_value=smtp) as connect:
            manager._send_email("test-inbox@example.test", message)
        connect.assert_called_once_with("smtp.gmail.com", 587, timeout=10)
        smtp.send_message.assert_called_once()

    def test_delivery_failure_reason_discloses_no_smtp_or_secret(self):
        manager = EmailCampaignManager(settings(), sample_store())
        detail = manager._delivery_error(RuntimeError("Outbound email is disabled by system policy."))
        self.assertIn("disabled", detail.lower())
        self.assertNotIn("smtp.gmail.com", detail)

    def test_safe_smtp_diagnostic_checks_both_tls_modes_without_auth_or_send(self):
        tls_socket = Mock()
        tls_socket.__enter__ = Mock(return_value=tls_socket)
        tls_socket.__exit__ = Mock(return_value=False)
        context = Mock()
        context.wrap_socket.return_value = tls_socket
        smtp465 = Mock()
        smtp465.ehlo.return_value = (250, b"ok")
        smtp587 = Mock()
        smtp587.ehlo.return_value = (250, b"ok")
        smtp587.starttls.return_value = (220, b"ready")
        raw_socket = Mock()
        raw_socket.__enter__ = Mock(return_value=raw_socket)
        raw_socket.__exit__ = Mock(return_value=False)

        with (
            patch("app.smtp_diagnostics.socket.getaddrinfo", return_value=[("resolved",)]),
            patch("app.smtp_diagnostics.socket.create_connection", return_value=raw_socket),
            patch("app.smtp_diagnostics.ssl.create_default_context", return_value=context),
            patch("app.smtp_diagnostics.smtplib.SMTP_SSL", return_value=smtp465) as ssl_smtp,
            patch("app.smtp_diagnostics.smtplib.SMTP", return_value=smtp587) as plain_smtp,
        ):
            output = run_diagnostics()

        for stage in (
            "DNS resolution", "TCP smtp.gmail.com:465", "TLS handshake smtp.gmail.com:465",
            "SMTP greeting smtp.gmail.com:465", "EHLO smtp.gmail.com:465",
            "TCP smtp.gmail.com:587", "SMTP greeting smtp.gmail.com:587",
            "initial EHLO smtp.gmail.com:587", "STARTTLS handshake smtp.gmail.com:587",
            "second EHLO smtp.gmail.com:587",
        ):
            self.assertIn(f"PASS {stage}", output)
        ssl_smtp.assert_called_once_with(
            "smtp.gmail.com", 465, timeout=12, context=context,
        )
        plain_smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=12)
        smtp465.login.assert_not_called()
        smtp465.send_message.assert_not_called()
        smtp587.login.assert_not_called()
        smtp587.send_message.assert_not_called()

    def test_safe_smtp_diagnostic_reports_starttls_close(self):
        tls_socket = Mock()
        tls_socket.__enter__ = Mock(return_value=tls_socket)
        tls_socket.__exit__ = Mock(return_value=False)
        context = Mock()
        context.wrap_socket.return_value = tls_socket
        smtp465 = Mock()
        smtp465.ehlo.return_value = (250, b"ok")
        smtp587 = Mock()
        smtp587.ehlo.return_value = (250, b"ok")
        smtp587.starttls.side_effect = OSError("Connection unexpectedly closed")
        raw_socket = Mock()
        raw_socket.__enter__ = Mock(return_value=raw_socket)
        raw_socket.__exit__ = Mock(return_value=False)

        with (
            patch("app.smtp_diagnostics.socket.getaddrinfo", return_value=[("resolved",)]),
            patch("app.smtp_diagnostics.socket.create_connection", return_value=raw_socket),
            patch("app.smtp_diagnostics.ssl.create_default_context", return_value=context),
            patch("app.smtp_diagnostics.smtplib.SMTP_SSL", return_value=smtp465),
            patch("app.smtp_diagnostics.smtplib.SMTP", return_value=smtp587),
        ):
            output = run_diagnostics()

        self.assertIn(
            "FAIL STARTTLS handshake smtp.gmail.com:587: OSError: Connection unexpectedly closed",
            output,
        )
        self.assertFalse(any(line.startswith("PASS second EHLO smtp.gmail.com:587") for line in output))
        smtp587.login.assert_not_called()
        smtp587.send_message.assert_not_called()

    def test_test_email_button_targets_test_email_only(self):
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test", gmail_app_password="abcd efgh ijkl mnop",
        ), sample_store())
        recipients = []
        manager._send_email = lambda recipient, _message: recipients.append(recipient)

        result = manager.send_test_email()

        self.assertEqual(result["status"], "sent")
        self.assertEqual(recipients, ["test-inbox@example.test"])

    def test_manual_test_email_sends_only_to_configured_test_email(self):
        store = sample_store()
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test",
            gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=True,
            test_email="client+order@gmail.com",
        ), store)
        recipients = []
        manager._send_email = lambda recipient, _message: recipients.append(recipient)

        result = manager.send_manual_test_email(" client+order@gmail.com ")

        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["recipient"], "client+order@gmail.com")
        self.assertEqual(result["test_mode"], True)
        self.assertEqual(recipients, ["client+order@gmail.com"])
        self.assertEqual(len(store.read_collection("campaign_logs")), 1)
        self.assertEqual(len(store.read_collection("carts")), 1)

    def test_manual_test_email_rejects_invalid_recipient_without_sending(self):
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test",
            gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=True,
        ), sample_store())
        manager._send_email = Mock()

        with self.assertRaisesRegex(ValueError, "valid Gmail address"):
            manager.send_manual_test_email("client@example.com")

        manager._send_email.assert_not_called()

    def test_manual_test_email_requires_test_mode(self):
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test",
            gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=False,
        ), sample_store())
        manager._send_email = Mock()

        with self.assertRaisesRegex(RuntimeError, "CAMPAIGN_TEST_MODE=true"):
            manager.send_manual_test_email("client@gmail.com")

        manager._send_email.assert_not_called()

    def test_manual_test_email_reports_delivery_failure_without_exposing_credentials(self):
        sender = "sender@example.test"
        password = "abcdefghijklmnop"
        manager = EmailCampaignManager(settings(
            gmail_address=sender,
            gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=True,
            test_email="client@gmail.com",
        ), sample_store())
        manager._send_email = Mock(side_effect=smtplib.SMTPAuthenticationError(
            535, f"rejected {sender} {password}".encode(),
        ))

        result = manager.send_manual_test_email("client@gmail.com")

        self.assertEqual(result["status"], "failed")
        self.assertIn("Gmail SMTP authentication error 535", result["detail"])
        self.assertNotIn(sender, result["detail"])
        self.assertNotIn(password, result["detail"])
        self.assertEqual(result["recipient"], "client@gmail.com")
        self.assertEqual(len(manager.store.read_collection("campaign_logs")), 1)

    def test_manual_email_endpoint_rejects_missing_or_nonlocal_origin(self):
        from app import main

        for origin in (None, "https://untrusted.example"):
            with self.subTest(origin=origin):
                with self.assertRaises(HTTPException) as unauthorized:
                    main.require_local_admin_origin(origin)
                self.assertEqual(unauthorized.exception.status_code, 403)
        main.require_local_admin_origin("http://localhost:5173")

    def test_production_manual_email_requires_matching_https_origin(self):
        from app import main

        request = Request({
            "type": "http", "http_version": "1.1", "method": "POST", "scheme": "https",
            "path": "/api/admin/campaigns/manual-test-email", "raw_path": b"/api/admin/campaigns/manual-test-email",
            "query_string": b"", "headers": [(b"host", b"shop.example.test")],
            "client": ("172.20.0.2", 50000), "server": ("backend", 8000),
        })
        with patch.object(main.settings, "app_env", "production"):
            main.require_local_admin_origin("https://shop.example.test", request)
            with self.assertRaises(HTTPException) as rejected:
                main.require_local_admin_origin("https://attacker.example", request)
            self.assertEqual(rejected.exception.status_code, 403)

    def test_manual_email_endpoint_rejects_delivery_without_sending(self):
        from app import main

        previous = main.campaign_manager
        manager = EmailCampaignManager(settings(
            gmail_address="sender@example.test",
            gmail_app_password="abcd efgh ijkl mnop",
            campaign_test_mode=True,
            test_email="client@gmail.com",
        ), sample_store())
        recipients = []
        manager._send_email = lambda recipient, _message: recipients.append(recipient)
        main.campaign_manager = manager
        try:
            with self.assertRaises(HTTPException) as rejected:
                main.send_manual_admin_test_email(
                    body=main.ManualTestEmailRequest(recipient="client@gmail.com"),
                    origin="http://localhost:5173",
                    http_request=Request({
                    "type": "http", "http_version": "1.1", "method": "POST", "scheme": "http",
                    "path": "/api/admin/campaigns/manual-test-email", "raw_path": b"/api/admin/campaigns/manual-test-email",
                    "query_string": b"", "headers": [(b"host", b"localhost:8000")],
                    "client": ("127.0.0.1", 50000), "server": ("localhost", 8000),
                    }),
                )
        finally:
            main.campaign_manager = previous

        self.assertEqual(rejected.exception.status_code, 409)
        self.assertEqual(recipients, [])

    def test_smtp_error_message_is_preserved_for_dashboard(self):
        manager = EmailCampaignManager(settings(), sample_store())
        error = smtplib.SMTPAuthenticationError(535, b"5.7.8 invalid app password")

        detail = manager._delivery_error(error)

        self.assertIn("535", detail)
        self.assertIn("5.7.8 invalid app password", detail)

    def test_dashboard_smtp_error_redacts_configured_credentials(self):
        password = "abcdefghijklmnop"
        sender = "sender@example.test"
        manager = EmailCampaignManager(settings(
            gmail_address=sender,
            gmail_app_password="abcd efgh ijkl mnop",
            test_email="test-inbox@example.test",
        ), sample_store())
        error = smtplib.SMTPAuthenticationError(
            535, f"rejected {password} {sender} test-inbox@example.test".encode(),
        )

        detail = manager._delivery_error(error)

        self.assertIn("535", detail)
        self.assertNotIn(password, detail)
        self.assertNotIn("abcd efgh ijkl mnop", detail)
        self.assertNotIn(sender, detail)
        self.assertNotIn("test-inbox@example.test", detail)

    def test_unknown_campaign_is_rejected(self):
        manager = EmailCampaignManager(settings(), sample_store())
        with self.assertRaises(ValueError):
            manager.run_campaign("all_customers")

    def test_admin_campaign_handlers_return_preview_and_send_log(self):
        from app import main

        previous = main.campaign_manager
        store = sample_store()
        store.write_collection("campaign_logs", [{"id": "old-test", "test_mode": True}])
        main.campaign_manager = EmailCampaignManager(settings(), store)
        try:
            overview = main.admin_campaigns()
            exact_preview = main.preview_admin_campaign("abandoned_cart")
            result = main.run_admin_campaign("abandoned_cart")
            with self.assertRaises(HTTPException) as email_blocked:
                main.send_admin_test_email()
            reset_result = main.reset_admin_campaign_test_log()
        finally:
            main.campaign_manager = previous

        self.assertTrue(overview["test_mode"])
        self.assertEqual(len(overview["campaigns"]), 2)
        self.assertEqual(exact_preview["previews"][0]["recipient"], "test-inbox@example.test")
        self.assertIn("Five picks for you", exact_preview["previews"][0]["html"])
        self.assertTrue(result["simulation"])
        self.assertFalse(result["delivery_enabled"])
        self.assertEqual(result["sent"], 0)
        self.assertEqual(email_blocked.exception.status_code, 409)
        self.assertEqual(reset_result["removed"], 1)

    def test_real_campaign_send_routes_require_explicit_send_confirmation(self):
        from app import main

        with self.assertRaises(HTTPException) as target_error:
            main.send_admin_campaign_target(
                main.CampaignTargetSendRequest(
                    target_type="rule", target_id="abandoned_cart",
                    confirm_send=False, confirmation_text="NOPE",
                ), operator={},
            )
        self.assertEqual(target_error.exception.status_code, 400)

        with self.assertRaises(HTTPException) as draft_error:
            main.send_campaign_draft(
                "draft-test",
                main.CampaignDraftSendRequest(confirm_send=False, confirmation_text="NOPE"),
                operator={},
            )
        self.assertEqual(draft_error.exception.status_code, 400)

    def test_admin_campaign_reset_endpoint_refuses_live_mode(self):
        from app import main

        previous = main.campaign_manager
        main.campaign_manager = EmailCampaignManager(settings(campaign_test_mode=False), sample_store())
        try:
            with self.assertRaises(HTTPException) as rejected:
                main.reset_admin_campaign_test_log()
        finally:
            main.campaign_manager = previous
        self.assertEqual(rejected.exception.status_code, 409)

    def test_scheduler_registers_both_daily_campaigns(self):
        from app.main import app, campaign_scheduler, lifespan

        async def check_lifespan():
            async with lifespan(app):
                self.assertTrue(campaign_scheduler.running)
                self.assertEqual(
                    {job.id for job in campaign_scheduler.get_jobs()},
                    {"email-campaign-abandoned_cart", "email-campaign-inactive_customer"},
                )
                self.assertTrue(all(
                    job.next_run_time > datetime.now(timezone.utc) + timedelta(hours=23)
                    for job in campaign_scheduler.get_jobs()
                ))

        asyncio.run(check_lifespan())
        self.assertFalse(campaign_scheduler.running)


if __name__ == "__main__":
    unittest.main()
