import unittest
from types import SimpleNamespace
from app.smtp_delivery import SMTPDeliveryRejected, SMTPDeliveryUnknown, send_test_message, smtp_status, test_connection as smtp_test_connection


def config(**overrides):
    values = dict(smtp_host="smtp.example.test", smtp_port=587, smtp_username="user", smtp_password="secret", smtp_from_email="sender@example.test", smtp_from_name="STREETLANE", smtp_use_tls=True, smtp_use_ssl=False, test_email="test@example.test")
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeSmtp:
    def __init__(self, *_args, **_kwargs): self.sent = None; self.logged_in = False; self.tls = False; self.closed = False
    def starttls(self, **_kwargs): self.tls = True
    def login(self, *_args): self.logged_in = True
    def send_message(self, message): self.sent = message; return {}
    def quit(self): self.closed = True


class SmtpDeliveryTests(unittest.TestCase):
    def test_status_is_truthful_and_never_exposes_password(self):
        result = smtp_status(config())
        self.assertTrue(result["configured"])
        self.assertNotIn("secret", str(result))
        self.assertFalse(smtp_status(config(smtp_host=""))["configured"])

    def test_explicit_test_sends_only_to_configured_test_email(self):
        clients = []
        def factory(*args, **kwargs):
            client = FakeSmtp(*args, **kwargs); clients.append(client); return client
        result = send_test_message(config(), "test@example.test", smtp_factory=factory)
        self.assertEqual(result["status"], "accepted")
        self.assertIn("not confirmed", result["detail"])
        self.assertEqual(clients[0].sent["To"], "test@example.test")
        self.assertTrue(clients[0].tls and clients[0].logged_in and clients[0].closed)

    def test_secure_connection_check_authenticates_without_sending(self):
        clients = []
        def factory(*args, **kwargs):
            client = FakeSmtp(*args, **kwargs); clients.append(client); return client
        result = smtp_test_connection(config(), smtp_factory=factory)
        self.assertEqual(result["status"], "connected")
        self.assertIn("No email was sent", result["detail"])
        self.assertTrue(clients[0].tls and clients[0].logged_in and clients[0].closed)
        self.assertIsNone(clients[0].sent)

    def test_other_recipient_and_conflicting_tls_modes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "configured TEST_EMAIL"):
            send_test_message(config(), "elsewhere@example.test")
        invalid = config(smtp_use_ssl=True, smtp_use_tls=True)
        self.assertEqual(smtp_status(invalid)["status"], "invalid_tls_configuration")
        self.assertEqual(smtp_status(config(smtp_use_tls=False))['status'], "secure_tls_required")

    def test_implicit_ssl_sends_only_to_the_test_address(self):
        clients = []
        def factory(*args, **kwargs):
            client = FakeSmtp(*args, **kwargs); clients.append(client); return client
        result = send_test_message(
            config(smtp_port=465, smtp_use_tls=False, smtp_use_ssl=True),
            "test@example.test", ssl_factory=factory,
        )
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(clients[0].sent["To"], "test@example.test")
        self.assertFalse(clients[0].tls)
        self.assertTrue(clients[0].logged_in and clients[0].closed)

    def test_recipient_refusal_is_a_definite_failure(self):
        client = FakeSmtp()
        client.send_message = lambda _message: {"test@example.test": (550, b"refused")}
        with self.assertRaises(SMTPDeliveryRejected):
            send_test_message(config(), "test@example.test", smtp_factory=lambda *_args, **_kwargs: client)

    def test_post_send_transport_error_is_unknown_and_redacted(self):
        client = FakeSmtp()
        client.send_message = lambda _message: (_ for _ in ()).throw(RuntimeError("private SMTP response"))
        with self.assertRaises(SMTPDeliveryUnknown) as raised:
            send_test_message(config(), "test@example.test", smtp_factory=lambda *_args, **_kwargs: client)
        self.assertIn("review provider logs before retrying", str(raised.exception))
        self.assertNotIn("private SMTP response", str(raised.exception))


if __name__ == "__main__": unittest.main()
