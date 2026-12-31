import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base
from app.shared_rate_limit import SharedDatabaseRateLimiter


class SharedRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        path = Path(self.temp_dir.name) / "limits.sqlite"
        self.engine = create_engine(
            f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False, "timeout": 30},
        )
        Base.metadata.create_all(self.engine, tables=[Base.metadata.tables["rate_limit_buckets"]])
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_two_instances_share_atomic_limit_under_concurrency(self):
        first_instance = SharedDatabaseRateLimiter(self.sessions)
        second_instance = SharedDatabaseRateLimiter(self.sessions)
        limit = 17

        def check(index):
            limiter = first_instance if index % 2 else second_instance
            return limiter.check("tenant:acme:shop:storefront", limit, 60, now=120)[0]

        with ThreadPoolExecutor(max_workers=12) as pool:
            accepted = list(pool.map(check, range(80)))
        self.assertEqual(sum(accepted), limit)

    def test_rate_limit_keys_are_isolated_by_tenant_and_shop(self):
        limiter = SharedDatabaseRateLimiter(self.sessions)
        self.assertTrue(limiter.check("tenant:a:shop:1", 1, 60, now=120)[0])
        self.assertFalse(limiter.check("tenant:a:shop:1", 1, 60, now=120)[0])
        self.assertTrue(limiter.check("tenant:b:shop:1", 1, 60, now=120)[0])
        self.assertTrue(limiter.check("tenant:a:shop:2", 1, 60, now=120)[0])


if __name__ == "__main__":
    unittest.main()
