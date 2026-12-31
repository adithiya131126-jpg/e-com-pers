"""Database-leased tenant campaign scheduler shared by all API instances."""

from datetime import datetime, timedelta, timezone
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.exc import OperationalError

from app.models import CampaignSchedule
from app.tenancy import reset_scope, set_scope


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SharedCampaignScheduler:
    """Poll a PostgreSQL schedule table and claim jobs with row locks/leases."""

    def __init__(self, sessions, store, campaign_definitions, run_campaign, interval_hours: int = 24,
                 worker_id: str | None = None, lease_seconds: int = 300, max_attempts: int = 6):
        self.sessions = sessions
        self.store = store
        self.campaign_definitions = campaign_definitions
        self.run_campaign = run_campaign
        self.interval_hours = interval_hours
        self.worker_id = worker_id or f"worker-{uuid4().hex}"
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self._stop = Event()
        self._thread: Thread | None = None

    def sync_tenant(self, tenant_id: str, enabled_campaigns: dict[str, bool]) -> None:
        now = utcnow()
        dialect = self.sessions.kw["bind"].dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        with self.sessions.begin() as session:
            for campaign_id in self.campaign_definitions:
                statement = insert(CampaignSchedule).values(
                    tenant_id=tenant_id, campaign_id=campaign_id,
                    enabled=enabled_campaigns.get(campaign_id, True),
                    next_run_at=now + timedelta(hours=self.interval_hours),
                    attempts=0, updated_at=now,
                ).on_conflict_do_update(
                    index_elements=[CampaignSchedule.tenant_id, CampaignSchedule.campaign_id],
                    set_={"enabled": enabled_campaigns.get(campaign_id, True), "updated_at": now},
                )
                session.execute(statement)

    def sync_all_tenants(self) -> None:
        for tenant in self.store.read_collection("tenants"):
            tenant_id = str(tenant.get("id") or "")
            if not tenant_id:
                continue
            token = set_scope(tenant_id)
            try:
                rows = self.store.read_collection("campaigns")
                by_id = {str(row.get("id")): bool(row.get("enabled", True)) for row in rows}
                self.sync_tenant(tenant_id, by_id)
            finally:
                reset_scope(token)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self.sync_all_tenants()
        self._stop.clear()
        self._thread = Thread(target=self._loop, name="streetlane-campaign-worker", daemon=True)
        self._thread.start()

    def shutdown(self, timeout: float = 10) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.sync_all_tenants()
                for _ in range(25):
                    if not self.run_due_once():
                        break
            except Exception:
                # The next poll rechecks durable rows; the API process stays available.
                pass
            self._stop.wait(5)

    def _claim(self) -> dict | None:
        now = utcnow()
        try:
            with self.sessions.begin() as session:
                query = (select(CampaignSchedule)
                .where(
                    CampaignSchedule.enabled.is_(True),
                    CampaignSchedule.next_run_at <= now,
                    CampaignSchedule.attempts < self.max_attempts,
                    or_(CampaignSchedule.lease_until.is_(None), CampaignSchedule.lease_until <= now),
                )
                .order_by(CampaignSchedule.next_run_at, CampaignSchedule.tenant_id, CampaignSchedule.campaign_id)
                .with_for_update(skip_locked=True)
                .limit(1))
                job = session.scalar(query)
                if job is None:
                    return None
                execution_id = job.execution_id or f"run-{uuid4().hex}"
                # Compare-and-set also protects SQLite test/local stores where
                # SELECT FOR UPDATE is not implemented by the database.
                claimed = session.execute(
                    update(CampaignSchedule)
                    .where(
                        CampaignSchedule.tenant_id == job.tenant_id,
                        CampaignSchedule.campaign_id == job.campaign_id,
                        CampaignSchedule.enabled.is_(True),
                        CampaignSchedule.next_run_at <= now,
                        CampaignSchedule.attempts < self.max_attempts,
                        or_(CampaignSchedule.lease_until.is_(None), CampaignSchedule.lease_until <= now),
                    )
                    .values(
                        execution_id=execution_id, lease_owner=self.worker_id,
                        lease_until=now + timedelta(seconds=self.lease_seconds),
                        attempts=CampaignSchedule.attempts + 1, updated_at=now,
                    )
                    .returning(CampaignSchedule.attempts)
                    .execution_options(synchronize_session=False)
                ).scalar_one_or_none()
                if claimed is None:
                    return None
                return {
                    "tenant_id": job.tenant_id, "campaign_id": job.campaign_id,
                    "execution_id": execution_id, "attempts": claimed,
                }
        except OperationalError as error:
            if self.sessions.kw["bind"].dialect.name == "sqlite" and "locked" in str(error).lower():
                return None
            raise

    def run_due_once(self) -> bool:
        job = self._claim()
        if job is None:
            return False
        error_text = None
        try:
            self.run_campaign(job["tenant_id"], job["campaign_id"], job["execution_id"])
        except Exception as error:
            error_text = type(error).__name__
        now = utcnow()
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, (job["tenant_id"], job["campaign_id"]))
            if row is None or row.lease_owner != self.worker_id or row.execution_id != job["execution_id"]:
                return True
            row.lease_owner = None
            row.updated_at = now
            if error_text is None:
                row.next_run_at = now + timedelta(hours=self.interval_hours)
                row.lease_until = None
                row.execution_id = None
                row.attempts = 0
                row.last_error = None
            else:
                row.last_error = error_text
                retry_delay = min(60 * (2 ** (job["attempts"] - 1)), 3600)
                row.lease_until = now + timedelta(seconds=retry_delay) if job["attempts"] < self.max_attempts else None
                if job["attempts"] >= self.max_attempts:
                    row.next_run_at = now + timedelta(days=365)
        return True

    def retry(self, tenant_id: str, campaign_id: str) -> bool:
        with self.sessions.begin() as session:
            row = session.get(CampaignSchedule, (tenant_id, campaign_id))
            if row is None or not row.enabled:
                return False
            row.attempts = 0
            row.last_error = None
            row.lease_owner = None
            row.lease_until = None
            row.execution_id = None
            row.next_run_at = utcnow()
            row.updated_at = utcnow()
            return True
