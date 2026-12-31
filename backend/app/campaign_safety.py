"""Shared, tenant-wide campaign send caps and idempotency reservations."""

from datetime import datetime, timezone
from time import sleep, time

from sqlalchemy import case, delete, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError

from app.models import CampaignFrequencyCounter, CampaignSendReservation


class SharedCampaignFrequencyCap:
    """Reserve at most N live campaign attempts per tenant/customer/fixed window.

    Reservations and counters are committed atomically. A unique reservation per
    tenant, campaign, customer and window makes retries/double claims idempotent;
    the counter upsert is an atomic shared database compare-and-increment.
    """

    def __init__(self, sessions, limit: int, window_seconds: int):
        if limit < 1 or window_seconds < 1:
            raise ValueError("Campaign frequency cap and window must be positive.")
        self.sessions = sessions
        self.limit = limit
        self.window_seconds = window_seconds
        self.dialect = sessions.kw["bind"].dialect.name
        if self.dialect == "postgresql":
            self._insert = pg_insert
        elif self.dialect == "sqlite":
            self._insert = sqlite_insert
        else:
            raise RuntimeError("Shared campaign frequency caps require PostgreSQL.")

    def reserve(self, tenant_id: str, campaign_id: str, customer_id: str, now: float | None = None) -> tuple[bool, str]:
        if not tenant_id or not campaign_id or not customer_id:
            return False, "missing_scope"
        current = time() if now is None else now
        window_started = int(current // self.window_seconds) * self.window_seconds
        timestamp = datetime.fromtimestamp(current, timezone.utc)

        for attempt in range(5):
            try:
                with self.sessions.begin() as session:
                    session.execute(delete(CampaignSendReservation).where(
                        CampaignSendReservation.tenant_id == tenant_id,
                        CampaignSendReservation.window_started < window_started,
                    ))
                    reservation_insert = self._insert(CampaignSendReservation).values(
                        tenant_id=tenant_id, campaign_id=campaign_id,
                        customer_id=customer_id, window_started=window_started,
                        created_at=timestamp,
                    ).on_conflict_do_nothing(index_elements=[
                        CampaignSendReservation.tenant_id,
                        CampaignSendReservation.campaign_id,
                        CampaignSendReservation.customer_id,
                        CampaignSendReservation.window_started,
                    ]).returning(CampaignSendReservation.customer_id)
                    inserted = session.scalar(reservation_insert)
                    if inserted is None:
                        return False, "duplicate"

                    counter_insert = self._insert(CampaignFrequencyCounter).values(
                        tenant_id=tenant_id, customer_id=customer_id,
                        window_started=window_started, count=1, updated_at=timestamp,
                    )
                    same_window = CampaignFrequencyCounter.window_started == window_started
                    counter_statement = counter_insert.on_conflict_do_update(
                        index_elements=[CampaignFrequencyCounter.tenant_id, CampaignFrequencyCounter.customer_id],
                        set_={
                            "window_started": window_started,
                            "count": case((same_window, CampaignFrequencyCounter.count + 1), else_=1),
                            "updated_at": timestamp,
                        },
                        where=or_(~same_window, CampaignFrequencyCounter.count < self.limit),
                    ).returning(CampaignFrequencyCounter.count)
                    count = session.scalar(counter_statement)
                    if count is None:
                        session.execute(delete(CampaignSendReservation).where(
                            CampaignSendReservation.tenant_id == tenant_id,
                            CampaignSendReservation.campaign_id == campaign_id,
                            CampaignSendReservation.customer_id == customer_id,
                            CampaignSendReservation.window_started == window_started,
                        ))
                        return False, "frequency_cap"
                    return True, "reserved"
            except OperationalError as error:
                if self.dialect != "sqlite" or "locked" not in str(error).lower() or attempt == 4:
                    raise
                sleep(0.01 * (attempt + 1))
        raise RuntimeError("Campaign frequency reservation did not complete.")
