"""Explicit, single-recipient SMTP diagnostics for local administrator use."""

from email.message import EmailMessage
import smtplib
import ssl


class SMTPDeliveryUnknown(RuntimeError):
    """SMTP may have accepted the message; a retry could send a duplicate."""


class SMTPDeliveryRejected(RuntimeError):
    """SMTP explicitly refused the recipient or message."""


def smtp_status(settings) -> dict:
    host = str(getattr(settings, "smtp_host", "") or "").strip()
    sender = str(getattr(settings, "smtp_from_email", "") or "").strip()
    port = int(getattr(settings, "smtp_port", 0) or 0)
    use_ssl = bool(getattr(settings, "smtp_use_ssl", False))
    use_tls = bool(getattr(settings, "smtp_use_tls", False))
    username = str(getattr(settings, "smtp_username", "") or "")
    password = str(getattr(settings, "smtp_password", "") or "")
    configured = bool(host and sender and port > 0 and (use_ssl or use_tls) and ((username and password) or (not username and not password)))
    if use_ssl and use_tls:
        configured = False
        state = "invalid_tls_configuration"
    elif not (use_ssl or use_tls):
        configured = False
        state = "secure_tls_required"
    else:
        state = "configured" if configured else "configuration_required"
    return {"configured": configured, "status": state, "host_set": bool(host),
            "authentication_configured": bool(username and password),
            "test_recipient_configured": bool(str(getattr(settings, "test_email", "") or "").strip())}


def send_test_message(settings, recipient: str, smtp_factory=smtplib.SMTP, ssl_factory=smtplib.SMTP_SSL) -> dict:
    if not recipient or recipient.casefold() != str(settings.test_email).strip().casefold():
        raise ValueError("SMTP diagnostics can send only to the configured TEST_EMAIL address.")
    return send_message(settings, recipient, "STREETLANE SMTP connection test", "STREETLANE SMTP accepted this administrator requested test message.", smtp_factory=smtp_factory, ssl_factory=ssl_factory)


def test_connection(settings, smtp_factory=smtplib.SMTP, ssl_factory=smtplib.SMTP_SSL) -> dict:
    """Verify a TLS SMTP session and optional authentication without sending mail."""
    status = smtp_status(settings)
    if not status["configured"]:
        raise ValueError("SMTP host, sender address, and secure TLS settings are required.")
    client = None
    try:
        if bool(getattr(settings, "smtp_use_ssl", False)):
            client = ssl_factory(settings.smtp_host, int(settings.smtp_port), timeout=10, context=ssl.create_default_context())
        else:
            client = smtp_factory(settings.smtp_host, int(settings.smtp_port), timeout=10)
            if bool(getattr(settings, "smtp_use_tls", False)):
                client.starttls(context=ssl.create_default_context())
        if getattr(settings, "smtp_username", ""):
            client.login(settings.smtp_username, settings.smtp_password)
        return {"status": "connected", "detail": "Secure SMTP connection and authentication succeeded. No email was sent."}
    except (OSError, smtplib.SMTPException) as error:
        raise RuntimeError(f"SMTP connection test failed ({type(error).__name__}).") from None
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:
                pass


def send_message(settings, recipient: str, subject: str, text: str, html: str | None = None, smtp_factory=smtplib.SMTP, ssl_factory=smtplib.SMTP_SSL) -> dict:
    status = smtp_status(settings)
    if not status["configured"]:
        raise ValueError("SMTP host, sender address, and a valid TLS mode are required.")
    message = EmailMessage()
    sender_name = str(getattr(settings, "smtp_from_name", "STREETLANE AI") or "STREETLANE AI")
    message["From"] = f"{sender_name} <{settings.smtp_from_email}>"
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    client = None
    try:
        if bool(getattr(settings, "smtp_use_ssl", False)):
            client = ssl_factory(settings.smtp_host, int(settings.smtp_port), timeout=10, context=context)
        else:
            client = smtp_factory(settings.smtp_host, int(settings.smtp_port), timeout=10)
            if bool(getattr(settings, "smtp_use_tls", False)):
                client.starttls(context=context)
        if getattr(settings, "smtp_username", ""):
            client.login(settings.smtp_username, settings.smtp_password)
        try:
            refused = client.send_message(message)
        except smtplib.SMTPRecipientsRefused:
            raise SMTPDeliveryRejected("SMTP explicitly refused the recipient.") from None
        except Exception as error:
            # Once send_message begins, transport/protocol failures can happen
            # after DATA was accepted. Never classify these as safe to retry.
            raise SMTPDeliveryUnknown(
                f"SMTP outcome is unknown ({type(error).__name__}); review provider logs before retrying."
            ) from None
        if refused:
            raise SMTPDeliveryRejected("SMTP explicitly refused the recipient.")
        return {"status": "accepted", "detail": "SMTP accepted the message. Recipient delivery is not confirmed."}
    except (OSError, smtplib.SMTPException) as error:
        # Exception text can contain server data; keep it out of API responses.
        raise RuntimeError(f"SMTP test failed ({type(error).__name__}).") from None
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:
                pass
