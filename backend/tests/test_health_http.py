import unittest

from fastapi.testclient import TestClient

from app import main


class HealthHttpTests(unittest.TestCase):
    def setUp(self):
        self.old_backend = main.settings.data_backend
        main.settings.data_backend = "json"
        self.client = TestClient(main.app)

    def tearDown(self):
        main.settings.data_backend = self.old_backend

    def test_http_liveness_and_readiness_responses(self):
        live = self.client.get("/api/health/live")
        ready = self.client.get("/api/health")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json(), {"status": "ok"})
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json(), {"status": "ok", "database": "ready", "data_backend": "json"})


if __name__ == "__main__":
    unittest.main()
