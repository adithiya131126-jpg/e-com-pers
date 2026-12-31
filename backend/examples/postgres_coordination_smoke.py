"""Staging-only, multi-process smoke test for shared coordination tables.

This probe never runs a campaign. It creates short-lived, uniquely named tenant,
schedule, and rate-limit rows, exercises them from independent OS processes, then
removes only those probe rows. It refuses to connect unless the operator supplies
an explicit staging URL, confirmation phrase, test-mode settings, and database
comment marker.
"""

from __future__ import annotations

import multiprocessing
import os
import sys
from hashlib import sha256
from time import time
from uuid import uuid4
from urllib.parse import parse_qs, urlparse

from sqlalchemy import delete, text

from app.database import make_engine, make_session_factory
from app.campaign_safety import SharedCampaignFrequencyCap
from app.models import CampaignFrequencyCounter, CampaignSchedule, CampaignSendReservation, RateLimitBucket, Shop, Tenant
from app.scheduler import SharedCampaignScheduler, utcnow
from app.shared_rate_limit import SharedDatabaseRateLimiter


CONFIRMATION = "STREETLANE_ISOLATED_STAGING_ONLY"
DATABASE_MARKER = "STREETLANE_ISOLATED_STAGING"


def require_staging_configuration() -> str:
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Set DATABASE_URL from the approved staging secret store first.")
    if os.environ.get("APP_ENV", "").strip().lower() != "staging":
        raise RuntimeError("APP_ENV must be explicitly set to staging.")
    if os.environ.get("STREETLANE_STAGING_CONFIRM") != CONFIRMATION:
        raise RuntimeError(f"Set STREETLANE_STAGING_CONFIRM={CONFIRMATION} only after verifying this is isolated staging.")
    if os.environ.get("CAMPAIGN_TEST_MODE", "").strip().lower() != "true":
        raise RuntimeError("CAMPAIGN_TEST_MODE must be explicitly true.")
    if os.environ.get("ALLOW_LIVE_CAMPAIGNS", "").strip().lower() != "false":
        raise RuntimeError("ALLOW_LIVE_CAMPAIGNS must be false.")

    parsed = urlparse(database_url)
    database_name = (parsed.path or "").lstrip("/").lower()
    host = (parsed.hostname or "").lower()
    service = parse_qs(parsed.query).get("service", [""])[0].lower()
    if parsed.scheme.lower() not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise RuntimeError("Refusing connection: DATABASE_URL must identify PostgreSQL.")
    if "staging" not in database_name:
        raise RuntimeError("Refusing connection: the database name must include 'staging'.")
    if not host and service != "streetlane-staging":
        raise RuntimeError("Refusing connection: a hostless URL must use service=streetlane-staging.")
    if host and host not in {"localhost", "127.0.0.1", "::1"} and "stag" not in host:
        raise RuntimeError("Refusing connection: a remote host must be clearly named as staging.")

    # This is the first database contact. The URL itself is never printed.
    engine = make_engine(database_url)
    try:
        with engine.connect() as connection:
            identity = connection.execute(text(
                "SELECT current_database(), COALESCE(obj_description(oid, 'pg_database'), '') "
                "FROM pg_database WHERE datname = current_database()"
            )).one()
            if "staging" not in identity[0].lower() or identity[1] != DATABASE_MARKER:
                raise RuntimeError("Refusing writes: database name or staging marker does not match.")
            if connection.dialect.name != "postgresql":
                raise RuntimeError("This smoke test requires PostgreSQL.")
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            if revision != "20261230_0005":
                raise RuntimeError("Refusing writes: first migrate this staging database to 20261230_0005.")
    finally:
        engine.dispose()
    return database_url


def _rate_worker(database_url: str, key: str, limit: int, ready, start, results) -> None:
    sessions = make_session_factory(database_url)
    limiter = SharedDatabaseRateLimiter(sessions)
    # Avoid running the limiter's global stale-row cleanup as part of this probe.
    limiter._last_prune_hour = int(time() // 3600)
    ready.put(True)
    start.wait()
    accepted = sum(limiter.check(key, limit, 600)[0] for _ in range(30))
    results.put(accepted)
    sessions.kw["bind"].dispose()


def _claim_worker(database_url: str, tenant_id: str, campaign_id: str, ready, start, results) -> None:
    sessions = make_session_factory(database_url)
    scheduler = SharedCampaignScheduler(sessions, None, {campaign_id: {}}, lambda *_: None)
    ready.put(True)
    start.wait()
    results.put(scheduler._claim())
    sessions.kw["bind"].dispose()


def _frequency_worker(database_url: str, tenant_id: str, customer_id: str, campaign_prefix: str,
                      limit: int, ready, start, results) -> None:
    sessions = make_session_factory(database_url)
    cap = SharedCampaignFrequencyCap(sessions, limit=limit, window_seconds=86400)
    ready.put(True)
    start.wait()
    accepted = sum(
        cap.reserve(tenant_id, f"{campaign_prefix}-{index}", customer_id)[0]
        for index in range(30)
    )
    results.put(accepted)
    sessions.kw["bind"].dispose()


def _run_pair(context, target, args: tuple) -> list:
    ready = context.Queue()
    results = context.Queue()
    start = context.Event()
    workers = [context.Process(target=target, args=(*args, ready, start, results)) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        for _ in workers:
            ready.get(timeout=30)
        start.set()
        values = [results.get(timeout=60) for _ in workers]
        for worker in workers:
            worker.join(timeout=60)
            if worker.is_alive():
                raise RuntimeError("A staging worker timed out.")
            if worker.exitcode != 0:
                raise RuntimeError(f"A staging worker exited with status {worker.exitcode}.")
        return values
    except Exception:
        start.set()
        for worker in workers:
            if worker.pid is not None and worker.is_alive():
                worker.terminate()
                worker.join()
        raise


def main() -> int:
    database_url = require_staging_configuration()
    context = multiprocessing.get_context("spawn")
    probe_id = uuid4().hex
    tenant_id = f"staging-probe-a-{probe_id}"
    tenant_b_id = f"staging-probe-b-{probe_id}"
    shop_id = f"staging-shop-a-{probe_id}"
    shop_b_id = f"staging-shop-b-{probe_id}"
    campaign_id = f"claim-probe-{probe_id}"
    customer_id = f"frequency-probe-{probe_id}"
    frequency_limit = 11
    rate_key = f"tenant:{tenant_id}:shop:{shop_id}"
    tenant_b_rate_key = f"tenant:{tenant_b_id}:shop:{shop_b_id}"
    engine = make_engine(database_url)
    sessions = make_session_factory(database_url)

    try:
        with sessions.begin() as session:
            session.add(Tenant(id=tenant_id, name="Temporary PostgreSQL coordination probe"))
            session.add(Tenant(id=tenant_b_id, name="Temporary PostgreSQL isolation probe"))
            session.add(Shop(tenant_id=tenant_id, id=shop_id, name="Temporary probe shop A"))
            session.add(Shop(tenant_id=tenant_b_id, id=shop_b_id, name="Temporary probe shop B"))
            session.add(CampaignSchedule(
                tenant_id=tenant_id, campaign_id=campaign_id, enabled=True,
                next_run_at=utcnow(), attempts=0, updated_at=utcnow(),
            ))

        rate_results = _run_pair(context, _rate_worker, (database_url, rate_key, 37))
        if sum(rate_results) != 37:
            raise RuntimeError(f"Shared rate-limit mismatch: expected 37 accepts, got {sum(rate_results)}.")

        # A second synthetic tenant/shop key must receive its own full budget.
        limiter = SharedDatabaseRateLimiter(sessions)
        if not limiter.check(tenant_b_rate_key, 1, 600)[0]:
            raise RuntimeError("Tenant/shop rate-limit isolation failed.")

        claims = _run_pair(context, _claim_worker, (database_url, tenant_id, campaign_id))
        claimed = [item for item in claims if item is not None]
        if len(claimed) != 1:
            raise RuntimeError(f"Scheduler claim mismatch: expected one claim, got {len(claimed)}.")

        frequency_results = _run_pair(
            context, _frequency_worker,
            (database_url, tenant_id, customer_id, f"frequency-a-{probe_id}", frequency_limit),
        )
        accepted = sum(frequency_results)
        if accepted != frequency_limit:
            raise RuntimeError(
                f"Shared campaign frequency-cap mismatch: expected {frequency_limit} accepts, got {accepted}."
            )
        tenant_b_cap = SharedCampaignFrequencyCap(sessions, limit=frequency_limit, window_seconds=86400)
        if not tenant_b_cap.reserve(tenant_b_id, f"frequency-b-{probe_id}", customer_id)[0]:
            raise RuntimeError("Campaign frequency-cap tenant isolation failed.")

        print("PASS: two independent processes shared one atomic rate-limit budget (37 accepted total).")
        print("PASS: a separate tenant/shop key received an independent budget.")
        print("PASS: two independent processes produced exactly one scheduler claim.")
        print(f"PASS: two independent processes shared one campaign/customer frequency cap ({frequency_limit} accepted total).")
        print("PASS: a separate tenant received an independent campaign frequency cap.")
        print("PASS: no campaign callback ran and no email was sent.")
        return 0
    finally:
        # Remove only records whose IDs/keys were generated in this invocation.
        rate_hashes = [sha256(key.encode("utf-8")).hexdigest() for key in (rate_key, tenant_b_rate_key)]
        with sessions.begin() as session:
            session.execute(delete(RateLimitBucket).where(RateLimitBucket.key_hash.in_(rate_hashes)))
            session.execute(delete(CampaignSchedule).where(
                CampaignSchedule.tenant_id == tenant_id,
                CampaignSchedule.campaign_id == campaign_id,
            ))
            session.execute(delete(CampaignSendReservation).where(
                CampaignSendReservation.tenant_id.in_([tenant_id, tenant_b_id]),
            ))
            session.execute(delete(CampaignFrequencyCounter).where(
                CampaignFrequencyCounter.tenant_id.in_([tenant_id, tenant_b_id]),
            ))
            session.execute(delete(Shop).where(
                (Shop.tenant_id == tenant_id) | (Shop.tenant_id == tenant_b_id),
            ))
            session.execute(delete(Tenant).where(Tenant.id.in_([tenant_id, tenant_b_id])))
        engine.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"FAIL: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(1)
