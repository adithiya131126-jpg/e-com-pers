import io
import json
import unittest
from app.local_ai import OllamaClient


class FakeResponse:
    def __init__(self, body):
        self.body = json.dumps(body).encode()
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def read(self): return self.body


class LocalAiTests(unittest.TestCase):
    def test_missing_model_is_truthfully_unavailable(self):
        result = OllamaClient("http://localhost:11434", "", requester=lambda *_a, **_k: FakeResponse({"models": [{"name": "qwen"}]})).status()
        self.assertEqual(result["status"], "model_required")
        self.assertFalse(result["available"])
        self.assertTrue(result["service_available"])

    def test_status_checks_local_model_inventory(self):
        client = OllamaClient("http://localhost:11434", "qwen2.5:7b", requester=lambda *_a, **_k: FakeResponse({"models": [{"name": "qwen2.5:7b"}]}))
        self.assertEqual(client.status()["status"], "available")
        self.assertEqual(client.status(include_models=True)["installed_models"], ["qwen2.5:7b"])

    def test_generate_uses_only_configured_local_endpoint_and_prompt(self):
        seen = {}
        def request(req, timeout):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data)
            seen["timeout"] = timeout
            return FakeResponse({"response": "Draft"})
        client = OllamaClient("http://localhost:11434", "qwen2.5:7b", requester=request)
        self.assertEqual(client.generate("brief"), "Draft")
        self.assertEqual(seen["url"], "http://localhost:11434/api/generate")
        self.assertEqual(seen["body"]["model"], "qwen2.5:7b")
        self.assertFalse(seen["body"]["stream"])
        self.assertFalse(seen["body"]["think"])
        self.assertEqual(seen["timeout"], 120)

    def test_unavailable_service_is_reported_without_exception_details(self):
        def fail(*_args, **_kwargs): raise OSError("secret response")
        result = OllamaClient("http://localhost:11434", "model", requester=fail).status()
        self.assertEqual(result["status"], "service_unavailable")
        self.assertFalse(result["service_available"])
        self.assertNotIn("secret response", str(result))


if __name__ == "__main__": unittest.main()
