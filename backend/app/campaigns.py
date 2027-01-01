"""Personalized abandoned-cart and inactive-customer email campaigns."""

import html
import logging
import re
import smtplib
import threading
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.analytics import SEGMENT_GUIDANCE, build_rfm
from app.config import gmail_app_password_configuration_error, normalize_gmail_app_password
from app.recommendations import recommend_products
from app.secure_links import sign_link
from app.tenancy import current_scope
from app.smtp_delivery import SMTPDeliveryUnknown, send_message as send_smtp_message, smtp_status


logger = logging.getLogger(__name__)


CAMPAIGNS = {
    "abandoned_cart": {
        "name": "Abandoned cart",
        "description": "Customers whose latest cart activity is at least the configured age.",
    },
    "inactive_customer": {
        "name": "Inactive customers",
        "description": "Customers with no recent activity within the configured window.",
    },
}

GMAIL_RECIPIENT_PATTERN = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{0,62}[A-Za-z0-9]@gmail\.com",
    re.IGNORECASE,
)
TEST_MODE_RUN_LIMIT = 3


def validate_gmail_recipient(value: str) -> str:
    recipient = value.strip()
    if (
        len(recipient) > 254
        or ".." in recipient
        or not GMAIL_RECIPIENT_PATTERN.fullmatch(recipient)
    ):
        raise ValueError("Enter a valid Gmail address, such as name@gmail.com.")
    return recipient


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (TypeError, ValueError):
        return None


class EmailCampaignManager:
    def __init__(self, settings, store, frequency_cap=None):
        self.settings = settings
        self.store = store
        self.frequency_cap = frequency_cap
        self._run_lock = threading.Lock()

    def overview(self) -> dict:
        email_configured = smtp_status(self.settings)["configured"]
        delivery_enabled = bool(email_configured and getattr(self.settings, "allow_live_campaigns", False) and not self.settings.campaign_test_mode)
        return {
            "test_mode": self.settings.campaign_test_mode,
            "test_email": self.settings.test_email,
            "email_configured": email_configured,
            "delivery_enabled": delivery_enabled,
            "schedule_hours": self.settings.campaign_schedule_hours,
            "send_log": self.send_log(50),
            "campaigns": [
                {"id": campaign_id, **details}
                for campaign_id, details in CAMPAIGNS.items()
            ],
        }

    def preview_campaign(self, campaign_id: str) -> dict:
        """Build the exact personalized test email without sending or logging it."""
        if campaign_id not in CAMPAIGNS:
            raise ValueError("Unknown email campaign")
        customers = self._customer_rows()
        products = self.store.read_collection("products")
        carts = self.store.read_collection("carts")
        candidates = self._candidates(campaign_id, customers, products, carts)
        return {
            "campaign_id": campaign_id,
            "campaign_name": CAMPAIGNS[campaign_id]["name"],
            "test_mode": self.settings.campaign_test_mode,
            "recipient": self.settings.test_email.strip() if self.settings.campaign_test_mode else "",
            "candidate_count": len(candidates),
            "previews": [
                {
                    "customer_name": candidate["customer"].get("name") or "there",
                    "recipient": self.settings.test_email.strip() if self.settings.campaign_test_mode else "",
                    **self._build_message(campaign_id, candidate),
                }
                for candidate in candidates
            ],
        }

    def reset_test_log(self) -> dict:
        """Remove test-mode log rows only; refuse this operation outside test mode."""
        if not self.settings.campaign_test_mode:
            raise RuntimeError("Reset test log is available only when CAMPAIGN_TEST_MODE=true.")
        log = self.store.read_collection("campaign_logs")
        kept = [entry for entry in log if entry.get("test_mode") is not True]
        removed = len(log) - len(kept)
        self.store.write_collection("campaign_logs", kept)
        return {"removed": removed, "send_log": kept[-50:][::-1]}

    def run_campaign(self, campaign_id: str, scheduled_run_id: str | None = None) -> dict:
        if campaign_id not in CAMPAIGNS:
            raise ValueError("Unknown email campaign")

        with self._run_lock:
            customers = self._customer_rows()
            products = self.store.read_collection("products")
            carts = self.store.read_collection("carts")
            candidates = self._candidates(campaign_id, customers, products, carts)
            return self._run_candidates(
                campaign_id, CAMPAIGNS[campaign_id]["name"], candidates,
                scheduled_run_id=scheduled_run_id,
            )

    def preview_target(self, target_type: str, target_id: str) -> dict:
        with self._run_lock:
            campaign_id, campaign_name, candidates, note = self._target(target_type, target_id)
            sent_keys = {
                (entry.get("campaign_id"), entry.get("customer_id"))
                for entry in self.store.read_collection("campaign_logs")
                if entry.get("status") in {"sent", "sending", "delivery_unknown"}
            }
            already_sent_count = sum(
                (campaign_id, candidate["customer"].get("id")) in sent_keys
                for candidate in candidates
            )
            previews = []
            log = self.store.read_collection("campaign_logs")
            for candidate in candidates[:TEST_MODE_RUN_LIMIT]:
                message = self._build_message(campaign_id, candidate)
                previews.append({
                    "customer_name": candidate["customer"].get("name") or "there",
                    "recipient": self.settings.test_email.strip() if self.settings.campaign_test_mode else "",
                    **message,
                })
                log.append(self._preview_log_entry(
                    campaign_id, campaign_name, target_type, target_id, candidate, message,
                ))
            if previews:
                self.store.write_collection("campaign_logs", log)
            return {
                "target_type": target_type,
                "target_id": target_id,
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "test_mode": self.settings.campaign_test_mode,
                "test_email": self.settings.test_email.strip(),
                "email_configured": smtp_status(self.settings)["configured"],
                "delivery_enabled": bool(smtp_status(self.settings)["configured"] and getattr(self.settings, "allow_live_campaigns", False) and not self.settings.campaign_test_mode),
                "candidate_count": len(candidates),
                "already_sent_count": already_sent_count,
                "eligible_count": max(0, len(candidates) - already_sent_count),
                "preview_limit": TEST_MODE_RUN_LIMIT,
                "data_note": note,
                "previews": previews,
            }

    def send_log(self, limit: int = 200) -> list[dict]:
        """Return only safe, displayable log fields and redact configured secrets."""
        allowed_fields = (
            "id", "campaign_id", "campaign_name", "target_type", "target_id", "segment",
            "customer_name", "status", "detail", "timestamp", "test_mode",
        )
        secrets = {
            value for value in (
                self.settings.gmail_address.strip(),
                self.settings.gmail_app_password,
                normalize_gmail_app_password(self.settings.gmail_app_password),
                self.settings.test_email.strip(),
            ) if value
        }
        result = []
        for row in self.store.read_collection("campaign_logs")[-limit:][::-1]:
            entry = {key: row.get(key) for key in allowed_fields if key in row}
            campaign_id = str(row.get("campaign_id") or "")
            if campaign_id.startswith("segment:"):
                entry.setdefault("target_type", "segment")
                entry.setdefault("target_id", campaign_id.partition(":")[2])
                entry.setdefault("segment", campaign_id.partition(":")[2])
            elif campaign_id in CAMPAIGNS:
                entry.setdefault("target_type", "rule")
                entry.setdefault("target_id", campaign_id)
                entry.setdefault("segment", "")
            for key, value in entry.items():
                if isinstance(value, str):
                    safe_value = value
                    for secret in secrets:
                        safe_value = safe_value.replace(secret, "[redacted]")
                    entry[key] = safe_value[:1000]
            result.append(entry)
        return result

    def _preview_log_entry(self, campaign_id, campaign_name, target_type, target_id, candidate, message):
        segment = target_id if target_type == "segment" else ""
        return {
            "id": f"campaign-{uuid4().hex[:12]}",
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "target_type": target_type,
            "target_id": target_id,
            "segment": segment,
            "customer_id": candidate["customer"].get("id"),
            "customer_name": candidate["customer"].get("name") or "Customer",
            "test_mode": self.settings.campaign_test_mode,
            "status": "preview",
            "subject": message["subject"],
            "detail": "Personalized email preview generated; no email was sent.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def run_target(self, target_type: str, target_id: str) -> dict:
        if not self.settings.campaign_test_mode:
            raise RuntimeError("Target simulation is available only when campaign test mode is enabled.")
        with self._run_lock:
            campaign_id, campaign_name, candidates, _note = self._target(target_type, target_id)
            return self._run_candidates(campaign_id, campaign_name, candidates)

    def run_live_target(self, target_type: str, target_id: str) -> dict:
        if self.settings.campaign_test_mode or not getattr(self.settings, "allow_live_campaigns", False):
            raise RuntimeError("Live campaign sending is disabled. Set CAMPAIGN_TEST_MODE=false and ALLOW_LIVE_CAMPAIGNS=true after configuring SMTP.")
        if not smtp_status(self.settings)["configured"]:
            raise RuntimeError("SMTP is not configured; live campaign sending is blocked.")
        with self._run_lock:
            campaign_id, campaign_name, candidates, note = self._target(target_type, target_id)
            eligible_users = {str(row.get("id")) for row in self.store.read_collection("users") if row.get("role") == "customer" and not row.get("disabled_at")}
            candidates = [candidate for candidate in candidates if str(candidate.get("customer", {}).get("id")) in eligible_users]
            result = self._run_candidates(campaign_id, campaign_name, candidates)
            result["data_note"] = note
            return result

    def _target(self, target_type: str, target_id: str) -> tuple[str, str, list[dict], str]:
        customers = self._customer_rows()
        products = self.store.read_collection("products")
        carts = self.store.read_collection("carts")
        note = ""
        if target_type == "rule":
            if target_id not in CAMPAIGNS:
                raise ValueError("Unknown campaign rule.")
            campaign_id = target_id
            campaign_name = CAMPAIGNS[target_id]["name"]
            candidates = self._candidates(target_id, customers, products, carts)
            if target_id == "abandoned_cart" and not carts:
                note = "No cart records are stored. CSV uploads do not include carts, so this rule currently has 0 recipients."
            elif target_id == "abandoned_cart" and not candidates:
                note = "No stored carts currently meet the abandoned-cart age rule."
        elif target_type == "segment":
            if target_id not in SEGMENT_GUIDANCE:
                raise ValueError("Unknown customer segment.")
            campaign_id = f"segment:{target_id}"
            campaign_name = f"{target_id} segment"
            events = self.store.read_collection("events")
            segment_by_customer = {
                row["customer_id"]: row["segment"]
                for row in build_rfm(customers, events, products)
            }
            candidates = [
                {"customer": customer, "cart_items": []}
                for customer in customers
                if segment_by_customer.get(customer.get("id")) == target_id
            ]
            self._add_recommendations(candidates, products, events)
        else:
            raise ValueError("Choose a segment or a campaign rule.")
        return campaign_id, campaign_name, candidates, note

    def _customer_rows(self) -> list[dict]:
        rows = self.store.read_collection("customers")
        by_id = {str(row.get("id")): index for index, row in enumerate(rows) if row.get("id")}
        for user in self.store.read_collection("users"):
            if user.get("role") != "customer" or not user.get("id"):
                continue
            user_id = str(user["id"])
            if user_id in by_id:
                rows[by_id[user_id]] = {**user, **rows[by_id[user_id]]}
            else:
                by_id[user_id] = len(rows)
                rows.append(user)
        return rows

    def _run_candidates(self, campaign_id: str, campaign_name: str, candidates: list[dict], scheduled_run_id: str | None = None) -> dict:
        target_type = "segment" if campaign_id.startswith("segment:") else "rule"
        target_id = campaign_id.partition(":")[2] if target_type == "segment" else campaign_id
        segment = target_id if target_type == "segment" else ""
        log = self.store.read_collection("campaign_logs")
        sent_keys = {
            (entry.get("campaign_id"), entry.get("customer_id"))
            for entry in log if entry.get("status") in {"sent", "sending", "delivery_unknown"}
        }
        prior_status = {
            (entry.get("campaign_id"), entry.get("customer_id")): entry.get("status")
            for entry in log if entry.get("status") in {"sent", "sending", "delivery_unknown"}
        }
        legacy_gmail_configured = bool(self.settings.gmail_address.strip() and not gmail_app_password_configuration_error(self.settings.gmail_app_password))
        email_configured = bool(smtp_status(self.settings)["configured"] or legacy_gmail_configured)
        can_send = email_configured and bool(self.settings.test_email.strip()) if self.settings.campaign_test_mode else email_configured and bool(getattr(self.settings, "allow_live_campaigns", False))
        consents = self.store.read_collection("marketing_consents")
        counts = {"sent": 0, "preview": 0, "skipped": 0, "already_sent": 0, "failed": 0, "delivery_unknown": 0, "capped": 0}
        previews = []
        run_limit = TEST_MODE_RUN_LIMIT if self.settings.campaign_test_mode else None
        eligible_keys = {
            (campaign_id, candidate["customer"].get("id"))
            for candidate in candidates
            if (campaign_id, candidate["customer"].get("id")) not in sent_keys
        }
        if run_limit is not None:
            counts["capped"] = max(0, len(eligible_keys) - run_limit)
        attempts = 0

        for candidate in candidates:
            customer_id = candidate["customer"]["id"]
            key = (campaign_id, customer_id)
            if key in sent_keys:
                counts["skipped"] += 1
                counts["already_sent"] += 1
                log.append({
                    "id": f"campaign-{uuid4().hex[:12]}", "campaign_id": campaign_id,
                    "campaign_name": campaign_name, "target_type": target_type,
                    "target_id": target_id, "segment": segment, "customer_id": customer_id,
                    "customer_name": candidate["customer"].get("name", "Customer"),
                    "recipient": self.settings.test_email.strip() if self.settings.campaign_test_mode else (candidate["customer"].get("email") or "").strip(),
                    "test_mode": self.settings.campaign_test_mode, "status": "skipped",
                    "detail": "SMTP outcome is uncertain; this customer was not resent." if prior_status.get(key) == "delivery_unknown" else "Already sent for this campaign and customer.",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
                continue
            if run_limit is not None and attempts >= run_limit:
                break
            attempts += 1

            message = self._build_message(campaign_id, candidate)
            recipient = self.settings.test_email.strip() if self.settings.campaign_test_mode else (candidate["customer"].get("email") or "").strip()
            entry = {
                "id": f"campaign-{uuid4().hex[:12]}", "campaign_id": campaign_id,
                "campaign_name": campaign_name, "target_type": target_type,
                "target_id": target_id, "segment": segment, "customer_id": customer_id,
                "customer_name": candidate["customer"].get("name", "Customer"),
                "recipient": recipient, "test_mode": self.settings.campaign_test_mode,
                "subject": message["subject"], "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            if scheduled_run_id:
                entry["scheduled_run_id"] = scheduled_run_id

            consent_recorded = any(
                consent.get("consented") is True and consent.get("channel") == "email"
                and (consent.get("user_id") or consent.get("customer_id")) == customer_id
                for consent in consents
            )
            if not self.settings.campaign_test_mode and (
                not consent_recorded or candidate["customer"].get("marketing_consent") is not True
            ):
                entry["status"] = "skipped"
                entry["detail"] = "Email marketing consent is not recorded."
                log.append(entry)
                counts["skipped"] += 1
                continue

            if not can_send or not recipient:
                entry["status"] = "preview"
                entry["detail"] = self._preview_reason(recipient)
                log.append(entry)
                counts["preview"] += 1
                if len(previews) < TEST_MODE_RUN_LIMIT:
                    previews.append({**entry, **message})
                continue

            if not self.settings.campaign_test_mode and getattr(self.settings, "data_backend", "json").lower() == "postgres":
                scope = current_scope()
                if self.frequency_cap is None or scope is None or not scope.tenant_id:
                    raise RuntimeError("Shared tenant campaign frequency enforcement is unavailable; live send was blocked.")
                reserved, reason = self.frequency_cap.reserve(scope.tenant_id, campaign_id, str(customer_id))
                if not reserved:
                    entry["status"] = "skipped"
                    entry["detail"] = (
                        "Customer already has an idempotent campaign send reservation in this window."
                        if reason == "duplicate" else
                        "Tenant-wide customer campaign frequency cap reached for this window."
                    )
                    log.append(entry)
                    counts["skipped"] += 1
                    counts["capped"] += 1
                    continue

            entry["status"] = "sending"
            log.append(entry)
            self.store.write_collection("campaign_logs", log)
            try:
                self._send_email(recipient, message)
                entry["status"] = "sent"
                entry["detail"] = "SMTP accepted the message; recipient delivery is not confirmed."
                counts["sent"] += 1
            except Exception as error:
                entry["status"] = "delivery_unknown" if isinstance(error, (SMTPDeliveryUnknown, smtplib.SMTPServerDisconnected, TimeoutError, ConnectionError)) else "failed"
                entry["detail"] = self._delivery_error(error)
                if entry["status"] == "delivery_unknown":
                    entry["detail"] = "SMTP connection ended before acceptance could be confirmed. Review provider logs before any retry."
                    counts["delivery_unknown"] += 1
                else:
                    counts["failed"] += 1
            self.store.write_collection("campaign_logs", log)

        if counts["preview"] or counts["skipped"]:
            self.store.write_collection("campaign_logs", log)
        return {
            "campaign_id": campaign_id, "campaign_name": campaign_name,
            "test_mode": self.settings.campaign_test_mode,
            "email_configured": email_configured,
            "delivery_enabled": bool(email_configured and getattr(self.settings, "allow_live_campaigns", False) and not self.settings.campaign_test_mode),
            "candidate_count": len(candidates), "summary": counts,
            "previews": previews, "send_log": log[-50:][::-1],
        }

    def send_test_email(self) -> dict:
        """Send one manual diagnostic email to TEST_EMAIL only."""
        with self._run_lock:
            recipient = self.settings.test_email.strip()
            message = {
                "subject": "STREETLANE Gmail SMTP test",
                "text": "This is a one-message Gmail SMTP test from STREETLANE. It was addressed only to TEST_EMAIL.",
                "html": (
                    '<div style="font-family:Arial,sans-serif;color:#161616">'
                    '<h1 style="color:#e5232d">STREETLANE</h1>'
                    '<p>This is a one-message Gmail SMTP test. It was addressed only to TEST_EMAIL.</p>'
                    '</div>'
                ),
            }
            entry = {
                "id": f"campaign-{uuid4().hex[:12]}",
                "campaign_id": "test_email",
                "campaign_name": "Send test email",
                "customer_id": "test-email",
                "customer_name": "Manual test",
                "recipient": recipient,
                "test_mode": True,
                "subject": message["subject"],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            log = self.store.read_collection("campaign_logs")
            if (
                not recipient
                or not self.settings.gmail_address.strip()
                or gmail_app_password_configuration_error(self.settings.gmail_app_password)
            ):
                entry["status"] = "preview"
                entry["detail"] = self._preview_reason(recipient)
                log.append(entry)
                self.store.write_collection("campaign_logs", log)
                return {**entry, "text": message["text"], "status": "preview", "send_log": log[-50:][::-1]}

            # The recipient is taken only from TEST_EMAIL; this method accepts no
            # customer ID or arbitrary address from the request.
            entry["status"] = "sending"
            log.append(entry)
            self.store.write_collection("campaign_logs", log)
            try:
                self._send_email(recipient, message)
                entry["status"] = "sent"
                entry["detail"] = "Gmail SMTP accepted the test message."
            except Exception as error:
                entry["status"] = "failed"
                entry["detail"] = self._delivery_error(error)
            self.store.write_collection("campaign_logs", log)
            return {**entry, "text": message["text"], "send_log": log[-50:][::-1]}

    def send_manual_test_email(self, recipient: str) -> dict:
        """Send one test message only to the explicitly authorized recipient."""
        if not self.settings.campaign_test_mode:
            raise RuntimeError("Manual test email is available only when CAMPAIGN_TEST_MODE=true.")
        recipient = validate_gmail_recipient(recipient)
        configured_test_email = self.settings.test_email.strip()
        if not configured_test_email or recipient.casefold() != configured_test_email.casefold():
            raise ValueError("Test email can be sent only to the configured TEST_EMAIL.")
        with self._run_lock:
            message = {
                "subject": "STREETLANE campaign email test",
                "text": (
                    "This is a one-message test campaign email requested from the "
                    "STREETLANE admin dashboard. It was sent only to the address entered."
                ),
                "html": (
                    '<div style="font-family:Arial,sans-serif;color:#161616">'
                    '<h1 style="color:#e5232d">STREETLANE</h1>'
                    '<p>This is a one-message test campaign email requested from the admin dashboard. '
                    'It was sent only to the address entered.</p></div>'
                ),
            }
            entry = {
                "id": f"campaign-{uuid4().hex[:12]}",
                "campaign_id": "manual_test_email",
                "campaign_name": "Manual recipient test email",
                "customer_id": "manual-test",
                "customer_name": "Admin test",
                "recipient": recipient,
                "test_mode": True,
                "subject": message["subject"],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            log = self.store.read_collection("campaign_logs")
            if not self.settings.gmail_address.strip() or gmail_app_password_configuration_error(
                self.settings.gmail_app_password
            ):
                entry["status"] = "preview"
                entry["detail"] = self._preview_reason(recipient)
                log.append(entry)
                self.store.write_collection("campaign_logs", log)
                return {**entry, "text": message["text"], "send_log": log[-50:][::-1]}

            entry["status"] = "sending"
            log.append(entry)
            self.store.write_collection("campaign_logs", log)
            try:
                self._send_email(recipient, message)
                entry["status"] = "sent"
                entry["detail"] = "Gmail SMTP accepted the one-message test email."
            except Exception as error:
                entry["status"] = "failed"
                entry["detail"] = self._delivery_error(error)
            self.store.write_collection("campaign_logs", log)
            return {**entry, "text": message["text"], "send_log": log[-50:][::-1]}

    def _candidates(self, campaign_id, customers, products, carts):
        now = datetime.now(timezone.utc)
        products_by_id = {product["id"]: product for product in products}
        events = self.store.read_collection("events")
        result = []
        carts_by_customer = {}
        for row in carts:
            product = products_by_id.get(row.get("product_id"))
            if product:
                carts_by_customer.setdefault(row["customer_id"], []).append({
                    **product,
                    "quantity": row.get("quantity", 1),
                    "added_at": row.get("added_at"),
                })

        if campaign_id == "abandoned_cart":
            cutoff = now - timedelta(hours=self.settings.campaign_abandoned_hours)
            for customer in customers:
                items = carts_by_customer.get(customer["id"], [])
                latest = max(
                    (timestamp for item in items if (timestamp := parse_datetime(item.get("added_at")))),
                    default=None,
                )
                if items and latest and latest <= cutoff:
                    result.append({"customer": customer, "cart_items": items})
        else:
            cutoff = now - timedelta(days=self.settings.campaign_inactive_days)
            for customer in customers:
                last_active = parse_datetime(customer.get("last_active_at"))
                is_inactive = bool(customer.get("is_inactive")) or bool(last_active and last_active <= cutoff)
                if is_inactive:
                    result.append({"customer": customer, "cart_items": carts_by_customer.get(customer["id"], [])})

        return self._add_recommendations(result, products, events)

    @staticmethod
    def _add_recommendations(candidates, products, events):
        for candidate in candidates:
            suggestions = recommend_products(
                candidate["customer"]["id"], products, events, limit=len(products),
            )
            cart_ids = {item["id"] for item in candidate["cart_items"]}
            candidate["recommendations"] = [
                product for product in suggestions if product["id"] not in cart_ids
            ][:5]
        return candidates

    def _build_message(self, campaign_id: str, candidate: dict) -> dict:
        customer = candidate["customer"]
        name = customer.get("name") or "there"
        recommendations = candidate.get("recommendations", [])
        tracking = self._tracking_context(campaign_id, candidate)
        lines = [f"Hi {name},", ""]
        cart_items = candidate.get("cart_items", [])
        if campaign_id == "abandoned_cart":
            lines.append("Your STREETLANE cart is still here:")
            for product in cart_items:
                lines.append(f"- {product['name']} × {product['quantity']} — ₹{product['price']:,}")
            lines.append("")
        else:
            lines.extend(["A few fresh picks are ready for your next rotation:", ""])
        lines.append("Picked for you:")
        for product in recommendations:
            lines.append(f"- {product['name']} — ₹{product['price']:,} — {product.get('reason') or 'Popular with shoppers'}")
        lines.extend(["", "Browse the latest at STREETLANE.", "This is a fictional demo store email."])
        if tracking.get("click_url"):
            lines.extend(["", f"Browse the connected shop: {tracking['click_url']}"])
        if tracking.get("unsubscribe_url"):
            lines.extend(["", f"Unsubscribe from marketing: {tracking['unsubscribe_url']}"])
        plain_text = "\n".join(lines)
        cart_html = "".join(
            '<li style="padding:7px 0;border-bottom:1px solid #eee">'
            f"{html.escape(str(product['name']))} × {int(product.get('quantity', 1))}"
            f" <strong>₹{int(product.get('price') or 0):,}</strong></li>"
            for product in cart_items
        )
        recommendation_html = "".join(
            '<li style="padding:10px 0;border-bottom:1px solid #eee">'
            f"<a href=\"{html.escape(tracking.get('click_url', ''), quote=True)}\"><strong>{html.escape(str(product.get('name') or 'Product'))}</strong></a>"
            f" <span style=\"color:#e5232d;font-weight:bold\">₹{int(product.get('price') or 0):,}</span>"
            f"<br><span style=\"color:#555\">{html.escape(str(product.get('reason') or 'Popular with shoppers'))}</span></li>"
            for product in recommendations
        )
        cart_section = (
            f'<h2 style="font-size:17px">Your cart</h2><ul style="padding-left:20px">{cart_html}</ul>'
            if cart_items else ""
        )
        recommendation_section = (
            '<h2 style="font-size:17px">Five picks for you</h2>'
            f'<ol style="padding-left:20px">{recommendation_html}</ol>'
        )
        subject = (
            f"{name}, your STREETLANE cart is waiting"
            if campaign_id == "abandoned_cart"
            else f"{name}, fresh STREETLANE picks for you"
        )
        return {
            "subject": subject,
            "text": plain_text,
            "html": (
                '<div style="font-family:Arial,sans-serif;max-width:600px;margin:24px auto;padding:24px;'
                'color:#161616;line-height:1.5;border:1px solid #e5e5e5">'
                '<h1 style="margin:0 0 18px;color:#e5232d">STREETLANE</h1>'
                f'<p style="font-size:16px">Hi {html.escape(str(name))},</p>'
                f'{"<p>Your STREETLANE cart is still here:</p>" if campaign_id == "abandoned_cart" else "<p>A few fresh picks are ready for your next rotation.</p>"}'
                f"{cart_section}{recommendation_section}"
                '<p style="margin-top:22px">Browse the latest at STREETLANE.</p>'
                f'<p style="font-size:12px"><a href="{html.escape(tracking.get("unsubscribe_url", ""), quote=True)}">Unsubscribe</a></p>'
                f'<img src="{html.escape(tracking.get("open_url", ""), quote=True)}" width="1" height="1" alt="" style="display:none" />'
                '<p style="color:#777;font-size:12px">This is a fictional demo store email.</p></div>'
            ),
        }

    def _tracking_context(self, campaign_id: str, candidate: dict) -> dict:
        scope = current_scope()
        public_api_url = str(getattr(self.settings, "public_api_url", "") or "").strip().rstrip("/")
        secret = str(getattr(self.settings, "jwt_secret_key", "") or "")
        if not scope or not public_api_url or len(secret) < 32:
            return {}
        customer_id = str(candidate["customer"].get("id") or "")
        common = {"tenant_id": scope.tenant_id, "shop_id": scope.shop_id, "campaign_id": campaign_id, "customer_id": customer_id}
        open_token = sign_link(secret, "campaign-open", {**common, "jti": uuid4().hex}, timedelta(days=180))
        unsubscribe_token = sign_link(secret, "unsubscribe", {**common, "jti": uuid4().hex}, timedelta(days=3650))
        shop_id = candidate["customer"].get("shop_id") or scope.shop_id
        shops = self.store.read_collection("shops")
        shop = next((row for row in shops if str(row.get("id")) == str(shop_id)), None) if shop_id else (shops[0] if shops else None)
        destination = str((shop or {}).get("base_url") or "").strip()
        click_url = ""
        if destination.startswith(("https://", "http://")):
            click_token = sign_link(secret, "campaign-click", {
                **common, "jti": uuid4().hex, "destination": destination,
            }, timedelta(days=180))
            click_url = f"{public_api_url}/api/campaign-tracking/click/{click_token}"
        return {
            "open_url": f"{public_api_url}/api/campaign-tracking/open/{open_token}",
            "click_url": click_url,
            "unsubscribe_url": f"{public_api_url}/api/unsubscribe/{unsubscribe_token}",
        }

    def _send_email(self, recipient: str, message: dict) -> None:
        if self.settings.campaign_test_mode:
            if not self.settings.test_email.strip() or recipient.casefold() != self.settings.test_email.strip().casefold():
                raise EmailDeliveryDisabled("Test mode permits sending only to TEST_EMAIL.")
        elif not getattr(self.settings, "allow_live_campaigns", False):
            raise EmailDeliveryDisabled("Live SMTP campaign delivery is disabled by configuration.")
        if smtp_status(self.settings)["configured"]:
            send_smtp_message(self.settings, recipient, message["subject"], message["text"], message.get("html"))
            return
        if self.settings.gmail_address.strip() and not gmail_app_password_configuration_error(self.settings.gmail_app_password):
            with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as client:
                client.ehlo()
                client.starttls()
                client.ehlo()
                client.login(self.settings.gmail_address.strip(), normalize_gmail_app_password(self.settings.gmail_app_password))
                mail = EmailMessage()
                mail["From"] = self.settings.gmail_address.strip()
                mail["To"] = recipient
                mail["Subject"] = message["subject"]
                mail.set_content(message["text"])
                if message.get("html"):
                    mail.add_alternative(message["html"], subtype="html")
                client.send_message(mail)
            return
        raise EmailDeliveryDisabled("SMTP is not configured.")

    def _preview_reason(self, recipient: str) -> str:
        return "Simulation only: SMTP is not configured or live campaign sending is disabled."

    def _delivery_error(self, error: Exception) -> str:
        if isinstance(error, EmailDeliveryDisabled):
            return "Outbound email delivery is disabled by system policy."
        if isinstance(error, GmailAppPasswordConfigurationError):
            return str(error)
        if isinstance(error, smtplib.SMTPRecipientsRefused):
            response = next(iter(error.recipients.values()), None)
            if response:
                code, raw_message = response
                detail = self._safe_delivery_detail(raw_message, error)
                return f"Gmail SMTP recipient error {code}: {detail[:240]}"
        if isinstance(error, smtplib.SMTPAuthenticationError):
            code, raw_message = error.smtp_code, error.smtp_error
            detail = self._safe_delivery_detail(raw_message, error)
            return f"Gmail SMTP authentication error {code}: {detail[:240]}"
        if isinstance(error, smtplib.SMTPResponseException):
            code, raw_message = error.smtp_code, error.smtp_error
            detail = self._safe_delivery_detail(raw_message, error)
            return f"Gmail SMTP error {code}: {detail[:240]}"
        detail = self._safe_delivery_detail(str(error) or type(error).__name__, error)
        return f"Gmail SMTP error: {detail[:240]}"

    def _safe_delivery_detail(self, raw_detail, error: Exception) -> str:
        detail = raw_detail.decode("utf-8", "replace") if isinstance(raw_detail, bytes) else str(raw_detail)
        sensitive_values = [
            self.settings.gmail_app_password,
            normalize_gmail_app_password(self.settings.gmail_app_password),
            self.settings.gmail_address.strip(),
            self.settings.test_email.strip(),
        ]
        if isinstance(error, smtplib.SMTPRecipientsRefused):
            sensitive_values.extend(str(address) for address in error.recipients)
        for value in sensitive_values:
            if value:
                detail = detail.replace(value, "[redacted]")
        return " ".join(detail.split())


class GmailAppPasswordConfigurationError(ValueError):
    """Safe, actionable configuration error that never includes a password."""


class EmailDeliveryDisabled(RuntimeError):
    """Raised before any SMTP connection or message transmission can occur."""
