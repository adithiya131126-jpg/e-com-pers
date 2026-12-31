import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from time import sleep
from threading import Lock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, CampaignSchedule, Tenant
from app.scheduler import SharedCampaignScheduler, utcnow


class SharedSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        path = Path(self.temp_dir.name) / "scheduler.sqlite"
        self.engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False, "timeout": 30})
        Base.metadata.create_all(self.engine, tables=[Tenant.__table__, CampaignSchedule.__table__])
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.sessions.begin() as session:
            session.add(Tenant(id="tenant-a", name="A"))
            session.add(Tenant(id="tenant-b", name="B"))
        self.calls = []
        self.calls_lock = Lock()

        def run(tenant_id, campaign_id, execution_id):
            with self.calls_lock:
                self.calls.append((tenant_id, campaign_id, execution_id))

        self.first = SharedCampaignScheduler(self.sessions, None, {"welcome": {}}, run, worker_id="one")
        self.second = SharedCampaignScheduler(self.sessions, None, {"welcome": {}}, run, worker_id="two")
        self.first.sync_tenant("tenant-a", {"welcome": True})
        self.first.sync_tenant("tenant-b", {"welcome": False})
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            row.next_run_at = utcnow() - timedelta(seconds=1)
            paused = session.get(CampaignSchedule, ("tenant-b", "welcome"))
            paused.next_run_at = utcnow() - timedelta(seconds=1)

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_shared_schedule_is_claimed_once_and_paused_tenant_is_ignored(self):
        self.assertTrue(self.first.run_due_once())
        self.assertFalse(self.second.run_due_once())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0:2], ("tenant-a", "welcome"))
        with self.sessions() as session:
            paused = session.get(CampaignSchedule, ("tenant-b", "welcome"))
            self.assertFalse(paused.enabled)

    def test_concurrent_scheduler_instances_cannot_claim_the_same_due_job(self):
        calls = []
        lock = Lock()

        def slow_run(tenant_id, campaign_id, execution_id):
            sleep(0.08)
            with lock:
                calls.append(execution_id)

        first = SharedCampaignScheduler(self.sessions, None, {"welcome": {}}, slow_run, worker_id="parallel-one")
        second = SharedCampaignScheduler(self.sessions, None, {"welcome": {}}, slow_run, worker_id="parallel-two")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda scheduler: scheduler.run_due_once(), (first, second)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(len(calls), 1)

    def test_failed_execution_is_retried_and_retry_keeps_same_execution_id(self):
        attempts = []

        def fails_once(tenant_id, campaign_id, execution_id):
            attempts.append(execution_id)
            if len(attempts) == 1:
                raise RuntimeError("temporary failure")

        scheduler = SharedCampaignScheduler(self.sessions, None, {"welcome": {}}, fails_once, worker_id="retry-worker")
        scheduler.sync_tenant("tenant-a", {"welcome": True})
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            row.next_run_at = utcnow() - timedelta(seconds=1)
            row.lease_until = None
        self.assertTrue(scheduler.run_due_once())
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            row.lease_until = utcnow() - timedelta(seconds=1)
        self.assertTrue(scheduler.run_due_once())
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        with self.sessions() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            self.assertIsNone(row.last_error)
            self.assertEqual(row.attempts, 0)

    def test_retries_stop_at_the_configured_attempt_limit(self):
        attempts = []

        def always_fails(tenant_id, campaign_id, execution_id):
            attempts.append(execution_id)
            raise RuntimeError("persistent failure")

        scheduler = SharedCampaignScheduler(
            self.sessions, None, {"welcome": {}}, always_fails,
            worker_id="bounded-retry-worker", max_attempts=2,
        )
        scheduler.sync_tenant("tenant-a", {"welcome": True})
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            row.next_run_at = utcnow() - timedelta(seconds=1)

        self.assertTrue(scheduler.run_due_once())
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            row.lease_until = utcnow() - timedelta(seconds=1)
        self.assertTrue(scheduler.run_due_once())
        self.assertFalse(scheduler.run_due_once())
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        with self.sessions() as session:
            row = session.get(CampaignSchedule, ("tenant-a", "welcome"))
            self.assertEqual(row.attempts, 2)
            self.assertEqual(row.last_error, "RuntimeError")
            self.assertIsNone(row.lease_until)
            next_run_at = row.next_run_at
            if next_run_at.tzinfo is None:
                next_run_at = next_run_at.replace(tzinfo=utcnow().tzinfo)
            self.assertGreater(next_run_at, utcnow() + timedelta(days=364))


if __name__ == "__main__":
    unittest.main()
