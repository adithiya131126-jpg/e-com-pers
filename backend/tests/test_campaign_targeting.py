import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.campaigns import EmailCampaignManager


def settings(**overrides):
    values = {
        "gmail_address": "sender@example.test",
        "gmail_app_password": "abcd efgh ijkl mnop",
        "test_email": "qa-inbox@example.test",
        "campaign_test_mode": True,
        "campaign_schedule_hours": 24,
        "campaign_abandoned_hours": 24,
        "campaign_inactive_days": 30,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class MemoryStore:
    def __init__(self, rows):
        self.rows = {name: list(value) for name, value in rows.items()}

    def read_collection(self, name):
        return list(self.rows.get(name, []))

    def write_collection(self, name, rows):
        self.rows[name] = list(rows)


def segment_store(customer_count=3):
    products = [
        {"id": f"p{i}", "name": f"Product {i}", "category": "Everyday", "price": i * 100, "tags": ["daily", "goods"]}
        for i in range(1, 7)
    ]
    customers = [
        {"id": f"c{i}", "name": f"Customer {i}", "email": f"customer{i}@uploaded.example", "interests": ["Everyday"]}
        for i in range(1, customer_count + 1)
    ]
    return MemoryStore({
        "customers": customers, "products": products, "events": [], "carts": [],
        "campaign_logs": [], "users": [], "marketing_consents": [],
    })


class CampaignTargetingTests(unittest.TestCase):
    def test_segment_preview_is_personalized_and_does_not_log_or_send(self):
        store = segment_store()
        manager = EmailCampaignManager(settings(), store)
        sender = Mock()
        manager._send_email = sender

        preview = manager.preview_target("segment", "No purchases yet")

        self.assertEqual(preview["candidate_count"], 3)
        self.assertEqual(preview["previews"][0]["recipient"], "qa-inbox@example.test")
        self.assertEqual(preview["previews"][0]["customer_name"], "Customer 1")
        self.assertIn("Product 1", preview["previews"][0]["text"])
        self.assertIn("Popular with shoppers", preview["previews"][0]["text"])
        self.assertIn("<ol", preview["previews"][0]["html"])
        log = store.read_collection("campaign_logs")
        self.assertEqual(len(log), 3)
        self.assertTrue(all(entry["status"] == "preview" for entry in log))
        self.assertTrue(all(entry["segment"] == "No purchases yet" for entry in log))
        sender.assert_not_called()

    def test_test_run_sends_at_most_three_messages_only_to_test_email(self):
        store = segment_store(customer_count=7)
        manager = EmailCampaignManager(settings(), store)
        sender = Mock()
        manager._send_email = sender

        result = manager.run_target("segment", "No purchases yet")

        self.assertEqual(result["candidate_count"], 7)
        self.assertEqual(result["summary"]["sent"], 3)
        self.assertEqual(result["summary"]["capped"], 4)
        self.assertEqual(sender.call_count, 3)
        recipients = [call.args[0] for call in sender.call_args_list]
        self.assertEqual(recipients, ["qa-inbox@example.test"] * 3)
        self.assertFalse(any("uploaded.example" in recipient for recipient in recipients))

    def test_repeating_same_target_skips_already_sent_customers(self):
        store = segment_store()
        manager = EmailCampaignManager(settings(), store)
        sender = Mock()
        manager._send_email = sender

        first = manager.run_target("segment", "No purchases yet")
        second = manager.run_target("segment", "No purchases yet")

        self.assertEqual(first["summary"]["sent"], 3)
        self.assertEqual(second["summary"]["sent"], 0)
        self.assertEqual(second["summary"]["already_sent"], 3)
        self.assertEqual(sender.call_count, 3)
        self.assertTrue(all(call.args[0] == "qa-inbox@example.test" for call in sender.call_args_list))

    def test_abandoned_cart_rule_explains_that_csv_has_no_cart_rows(self):
        manager = EmailCampaignManager(settings(), segment_store())

        result = manager.preview_target("rule", "abandoned_cart")

        self.assertEqual(result["candidate_count"], 0)
        self.assertIn("CSV uploads do not include carts", result["data_note"])
        self.assertEqual(result["previews"], [])

    def test_target_run_refuses_to_send_if_test_mode_is_off(self):
        manager = EmailCampaignManager(settings(campaign_test_mode=False), segment_store())
        manager._send_email = Mock()

        with self.assertRaisesRegex(RuntimeError, "only when campaign test mode is enabled"):
            manager.run_target("segment", "No purchases yet")
        manager._send_email.assert_not_called()

    def test_unknown_target_is_rejected(self):
        manager = EmailCampaignManager(settings(), segment_store())
        with self.assertRaisesRegex(ValueError, "Unknown customer segment"):
            manager.preview_target("segment", "not a segment")

    def test_send_log_whitelists_fields_and_redacts_configured_credentials(self):
        store = segment_store()
        store.write_collection("campaign_logs", [{
            "id": "log-1", "campaign_id": "segment:No purchases yet",
            "campaign_name": "No purchases yet segment", "status": "failed",
            "customer_name": "Customer 1", "timestamp": "2026-12-29T12:00:00Z",
            "detail": "Failure for sender@example.test qa-inbox@example.test abcdefghijklmnop",
            "password": "abcdefghijklmnop", "api_key": "never expose",
        }])
        manager = EmailCampaignManager(settings(), store)

        row = manager.send_log()[0]

        self.assertEqual(row["segment"], "No purchases yet")
        self.assertEqual(row["target_type"], "segment")
        self.assertNotIn("password", row)
        self.assertNotIn("api_key", row)
        self.assertNotIn("sender@example.test", row["detail"])
        self.assertNotIn("qa-inbox@example.test", row["detail"])
        self.assertNotIn("abcdefghijklmnop", row["detail"])

    def test_admin_send_log_route_returns_sanitized_entries(self):
        from app import main

        store = segment_store(1)
        manager = EmailCampaignManager(settings(), store)
        manager.preview_target("segment", "No purchases yet")
        with patch.object(main, "campaign_manager", manager):
            result = main.admin_campaign_send_log({"role": "admin"})

        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["entries"][0]["status"], "preview")
        self.assertEqual(result["entries"][0]["segment"], "No purchases yet")
        self.assertNotIn("recipient", result["entries"][0])
        self.assertNotIn("password", result["entries"][0])


if __name__ == "__main__":
    unittest.main()
