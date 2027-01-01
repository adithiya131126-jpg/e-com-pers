import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.campaign_safety import SharedCampaignFrequencyCap
from app.campaigns import EmailCampaignManager
from app.models import Base, CampaignFrequencyCounter, CampaignSendReservation, Tenant
from app.tenancy import reset_scope, set_scope


class MemoryStore:
    def __init__(self):
        self.rows = {"campaign_logs": [], "marketing_consents": []}

    def read_collection(self, name):
        return list(self.rows.get(name, []))

    def write_collection(self, name, rows):
        self.rows[name] = list(rows)


class SharedCampaignFrequencyCapTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        database = Path(self.directory.name) / "frequency-cap.sqlite"
        self.engine = create_engine(
            f"sqlite:///{database.as_posix()}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        Base.metadata.create_all(self.engine, tables=[
            Tenant.__table__, CampaignFrequencyCounter.__table__, CampaignSendReservation.__table__,
        ])
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.sessions.begin() as session:
            session.add_all([Tenant(id="tenant-a", name="A"), Tenant(id="tenant-b", name="B")])

    def tearDown(self):
        self.engine.dispose()
        self.directory.cleanup()

    def test_concurrent_campaigns_share_tenant_customer_cap(self):
        limit = 2
        caps = [SharedCampaignFrequencyCap(self.sessions, limit, 86400) for _ in range(4)]

        def reserve(index):
            return caps[index % len(caps)].reserve("tenant-a", f"campaign-{index}", "customer-1", now=200000)

        with ThreadPoolExecutor(max_workers=12) as pool:
            outcomes = list(pool.map(reserve, range(24)))
        self.assertEqual(sum(allowed for allowed, _reason in outcomes), limit)
        with self.sessions() as session:
            counter = session.get(CampaignFrequencyCounter, ("tenant-a", "customer-1"))
            reservations = session.scalars(select(CampaignSendReservation).where(
                CampaignSendReservation.tenant_id == "tenant-a",
                CampaignSendReservation.customer_id == "customer-1",
            )).all()
        self.assertEqual(counter.count, limit)
        self.assertEqual(len(reservations), limit)

    def test_campaign_customer_reservation_is_idempotent_and_tenants_are_isolated(self):
        first = SharedCampaignFrequencyCap(self.sessions, 2, 3600)
        second_instance = SharedCampaignFrequencyCap(self.sessions, 2, 3600)
        self.assertEqual(first.reserve("tenant-a", "campaign-one", "customer-1", now=3601), (True, "reserved"))
        self.assertEqual(second_instance.reserve("tenant-a", "campaign-one", "customer-1", now=3601), (False, "duplicate"))
        self.assertEqual(second_instance.reserve("tenant-a", "campaign-two", "customer-1", now=3601), (True, "reserved"))
        self.assertEqual(second_instance.reserve("tenant-a", "campaign-three", "customer-1", now=3601), (False, "frequency_cap"))
        self.assertEqual(second_instance.reserve("tenant-b", "campaign-one", "customer-1", now=3601), (True, "reserved"))

    def test_window_rollover_allows_new_reservation_and_removes_old_idempotency_slot(self):
        cap = SharedCampaignFrequencyCap(self.sessions, 1, 3600)
        self.assertTrue(cap.reserve("tenant-a", "campaign-one", "customer-1", now=3599)[0])
        self.assertTrue(cap.reserve("tenant-a", "campaign-one", "customer-1", now=3600)[0])
        with self.sessions() as session:
            reservations = session.scalars(select(CampaignSendReservation).where(
                CampaignSendReservation.tenant_id == "tenant-a",
            )).all()
        self.assertEqual(len(reservations), 1)
        self.assertEqual(reservations[0].window_started, 3600)

    def test_live_campaign_manager_applies_shared_cap_after_consent_check(self):
        store = MemoryStore()
        store.write_collection("marketing_consents", [{
            "user_id": "customer-1", "channel": "email", "consented": False,
        }])
        settings = SimpleNamespace(
            data_backend="postgres", campaign_test_mode=False,
            gmail_address="sender@example.test", gmail_app_password="abcdefghijklmnop",
            test_email="", public_api_url="", jwt_secret_key="x" * 40,
            allow_live_campaigns=True,
        )
        cap = SharedCampaignFrequencyCap(self.sessions, 1, 86400)
        manager = EmailCampaignManager(settings, store, cap)
        delivered = []
        manager._send_email = lambda recipient, _message: delivered.append(recipient)
        candidate = {"customer": {
            "id": "customer-1", "name": "One", "email": "customer@example.test",
            "marketing_consent": True,
        }, "cart_items": [], "recommendations": []}

        scope_token = set_scope("tenant-a")
        try:
            unsubscribed = manager._run_candidates("campaign-one", "Campaign One", [candidate])
            self.assertEqual(unsubscribed["summary"]["skipped"], 1)
            self.assertEqual(delivered, [])
            store.write_collection("marketing_consents", [{
                "user_id": "customer-1", "channel": "email", "consented": True,
            }])
            sent = manager._run_candidates("campaign-one", "Campaign One", [candidate])
            capped = manager._run_candidates("campaign-two", "Campaign Two", [candidate])
        finally:
            reset_scope(scope_token)

        self.assertEqual(sent["summary"]["sent"], 1)
        self.assertEqual(capped["summary"]["capped"], 1)
        self.assertEqual(delivered, ["customer@example.test"])


if __name__ == "__main__":
    unittest.main()
