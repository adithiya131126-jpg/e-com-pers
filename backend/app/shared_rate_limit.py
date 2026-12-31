"""Atomic fixed-window limits shared by PostgreSQL-backed API instances."""

from datetime import datetime, timezone
from hashlib import sha256
from threading import Lock
from time import time, sleep

from sqlalchemy import case, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError

from app.models import RateLimitBucket


class SharedDatabaseRateLimiter:
    """Use one atomic upsert per check; concurrent instances share a single counter."""

    def __init__(self, sessions):
        self.sessions = sessions
        self.dialect = sessions.kw["bind"].dialect.name
        if self.dialect not in {"postgresql", "sqlite"}:
            raise RuntimeError("Shared rate limiting requires PostgreSQL (SQLite is supported for local tests).")
        self._insert = pg_insert if self.dialect == "postgresql" else sqlite_insert
        self._prune_lock = Lock()
        self._last_prune_hour = -1

    def check(self, key: str, limit: int, window_seconds: int, now: float | None = None) -> tuple[bool, int]:
        current = time() if now is None else now
        window_start = int(current // window_seconds) * window_seconds
        digest = sha256(key.encode("utf-8")).hexdigest()
        hour = int(current // 3600)
        if hour != self._last_prune_hour and self._prune_lock.acquire(blocking=False):
            try:
                if hour != self._last_prune_hour:
                    self.prune(reference_time=current)
                    self._last_prune_hour = hour
            finally:
                self._prune_lock.release()
        for attempt in range(5):
            try:
                with self.sessions.begin() as session:
                    insert = self._insert(RateLimitBucket).values(
                        key_hash=digest, window_started=window_start, count=1,
                        updated_at=datetime.fromtimestamp(current, timezone.utc),
                    )
                    same_window = RateLimitBucket.window_started == window_start
                    statement = insert.on_conflict_do_update(
                        index_elements=[RateLimitBucket.key_hash],
                        set_={
                            "window_started": window_start,
                            "count": case((same_window, RateLimitBucket.count + 1), else_=1),
                            "updated_at": datetime.fromtimestamp(current, timezone.utc),
                        },
                    ).returning(RateLimitBucket.count)
                    count = session.scalar(statement)
                if count <= limit:
                    return True, 0
                return False, max(1, window_start + window_seconds - int(current))
            except OperationalError as error:
                if self.dialect != "sqlite" or "locked" not in str(error).lower() or attempt == 4:
                    raise
                sleep(0.01 * (attempt + 1))
        raise RuntimeError("Shared rate limit update did not complete.")

    def prune(self, older_than_seconds: int = 86400, reference_time: float | None = None) -> int:
        cutoff = int(time() if reference_time is None else reference_time) - older_than_seconds
        with self.sessions.begin() as session:
            result = session.execute(delete(RateLimitBucket).where(RateLimitBucket.window_started < cutoff))
            return result.rowcount or 0
