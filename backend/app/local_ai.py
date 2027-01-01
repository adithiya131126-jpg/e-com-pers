"""Small, local-only Ollama client. No user data leaves the configured host."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class OllamaClient:
    def __init__(self, base_url: str, model: str, timeout: float = 4.0, requester=urlopen):
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()
        self.timeout = timeout
        self.requester = requester

    def status(self, include_models: bool = False) -> dict:
        try:
            request = Request(f"{self.base_url}/api/tags", method="GET")
            with self.requester(request, timeout=self.timeout) as response:
                tags = json.loads(response.read().decode("utf-8"))
            models = [row.get("name", "") for row in tags.get("models", [])]
            inventory = {"installed_models": [name for name in models if name]} if include_models else {}
            if not self.model:
                return {"configured": False, "service_available": True, "available": False, "model": "", "installed_model_count": len(models), "status": "model_required", **inventory}
            found = any(name == self.model or name.startswith(f"{self.model}:") for name in models)
            return {"configured": True, "service_available": True, "available": found, "model": self.model, "installed_model_count": len(models), "status": "available" if found else "model_not_found", **inventory}
        except (OSError, URLError, HTTPError, ValueError):
            result = {"configured": bool(self.model), "service_available": False, "available": False, "model": self.model, "installed_model_count": 0, "status": "service_unavailable"}
            if include_models:
                result["installed_models"] = []
            return result

    def generate(self, prompt: str) -> str:
        if not self.model:
            raise RuntimeError("Configure OLLAMA_MODEL to enable local AI.")
        payload = json.dumps({"model": self.model, "prompt": prompt, "stream": False, "think": False}).encode()
        request = Request(f"{self.base_url}/api/generate", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with self.requester(request, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (OSError, URLError, HTTPError, ValueError) as error:
            raise RuntimeError("Local Ollama is unavailable or returned an invalid response.") from error
        text = result.get("response")
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("Ollama returned no generated text.")
        return text.strip()
