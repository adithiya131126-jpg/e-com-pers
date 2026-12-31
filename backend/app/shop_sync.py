"""Safe push synchronization from shop-provider adapters into STREETLANE.

Provider adapters normalize their own API/webhook/export data into this small
contract. This module never stores credentials, logs request headers, or claims
an upstream provider was reached; successful responses mean only that STREETLANE
accepted the normalized record.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Protocol
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass
class ProviderSnapshot:
    customers: list[dict] = field(default_factory=list)
    products: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)


class ShopProviderAdapter(Protocol):
    """An authorized provider adapter returns normalized, stable-ID records."""

    def fetch_snapshot(self) -> ProviderSnapshot: ...


class ShopSyncError(RuntimeError):
    pass


class ShopSyncAuthenticationError(ShopSyncError):
    pass


class ShopSyncRateLimitError(ShopSyncError):
    pass


class ShopSyncProviderError(ShopSyncError):
    pass


class ExternalProviderAuthenticationError(ShopSyncError):
    """The adapter mapped an upstream credential failure; do not retry it."""


class ExternalProviderUnavailable(ShopSyncError):
    """The adapter mapped a network/5xx failure that may be retried safely."""


class ExternalProviderRateLimited(ShopSyncError):
    def __init__(self, retry_after: float | None = None):
        super().__init__("The external shop provider rate limited synchronization.")
        self.retry_after = retry_after


def _urllib_transport(method: str, url: str, headers: dict, payload: dict | None, timeout: float):
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read()
            return response.status, dict(response.headers.items()), json.loads(body) if body else {}
    except HTTPError as response:
        body = response.read()
        try:
            parsed = json.loads(body) if body else {}
        except (ValueError, UnicodeDecodeError):
            parsed = {}
        return response.code, dict(response.headers.items()), parsed
    except (URLError, TimeoutError, OSError) as error:
        # Keep underlying exception text out of logs and API responses; it may
        # include provider URLs or other deployment-specific information.
        raise ShopSyncProviderError("The STREETLANE integration API could not be reached.") from error


class ShopSyncClient:
    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        transport: Callable = _urllib_transport,
        sleeper: Callable[[float], None] = time.sleep,
        max_attempts: int = 3,
        timeout: float = 15,
        max_retry_delay: float = 10,
    ):
        parsed_url = urlsplit(api_url.strip())
        is_local_http = parsed_url.scheme == "http" and parsed_url.hostname in {"127.0.0.1", "localhost", "::1"}
        if (
            not parsed_url.hostname
            or parsed_url.username is not None
            or parsed_url.password is not None
            or parsed_url.query
            or parsed_url.fragment
            or (parsed_url.scheme != "https" and not is_local_http)
        ):
            raise ValueError("Use HTTPS for remote STREETLANE API URLs.")
        if not api_key:
            raise ValueError("A shop API key must be provided by the caller's secret manager.")
        if max_attempts < 1 or max_attempts > 5:
            raise ValueError("max_attempts must be between 1 and 5.")
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.transport = transport
        self.sleeper = sleeper
        self.max_attempts = max_attempts
        self.timeout = timeout
        self.max_retry_delay = max_retry_delay

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        headers = {"X-API-Key": self.api_key, "Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(self.max_attempts):
            try:
                status, response_headers, body = self.transport(
                    method, f"{self.api_url}{path}", headers, payload, self.timeout,
                )
            except ShopSyncProviderError:
                if attempt + 1 == self.max_attempts:
                    raise
                self.sleeper(min(0.25 * (2 ** attempt), self.max_retry_delay))
                continue

            if 200 <= status < 300:
                return body if isinstance(body, dict) else {}
            if status == 401:
                raise ShopSyncAuthenticationError("The shop API credential was rejected. Rotate or reconfigure it.")
            if status == 429:
                retry_after = next((value for key, value in response_headers.items() if key.lower() == "retry-after"), None)
                try:
                    delay = float(retry_after)
                except (TypeError, ValueError):
                    try:
                        retry_at = parsedate_to_datetime(str(retry_after))
                        if retry_at.tzinfo is None:
                            retry_at = retry_at.replace(tzinfo=timezone.utc)
                        delay = max(0, (retry_at - datetime.now(timezone.utc)).total_seconds())
                    except (TypeError, ValueError, OverflowError):
                        delay = 0.25 * (2 ** attempt)
                if attempt + 1 == self.max_attempts:
                    raise ShopSyncRateLimitError("The shop API rate limit remained active after bounded retries.")
                self.sleeper(min(max(delay, 0), self.max_retry_delay))
                continue
            if status >= 500:
                if attempt + 1 == self.max_attempts:
                    raise ShopSyncProviderError(f"The STREETLANE integration API returned HTTP {status} after retries.")
                self.sleeper(min(0.25 * (2 ** attempt), self.max_retry_delay))
                continue
            raise ShopSyncProviderError(f"The STREETLANE integration API rejected a record with HTTP {status}.")
        raise ShopSyncProviderError("The synchronization retry limit was reached.")

    def sync(self, provider: ShopProviderAdapter) -> dict:
        """Fetch one normalized snapshot and push it in dependency-safe order.

        Retries are per request. Customer/product upserts use stable source IDs;
        event retries must retain stable event IDs so the receiving API can
        deduplicate a response lost after commit.
        """
        snapshot = None
        for attempt in range(self.max_attempts):
            try:
                snapshot = provider.fetch_snapshot()
                break
            except ExternalProviderAuthenticationError:
                raise
            except (ExternalProviderUnavailable, ExternalProviderRateLimited) as error:
                if attempt + 1 == self.max_attempts:
                    raise ShopSyncProviderError("The external provider failed after bounded retries.") from error
                delay = getattr(error, "retry_after", None)
                if delay is None:
                    delay = 0.25 * (2 ** attempt)
                self.sleeper(min(max(float(delay), 0), self.max_retry_delay))
        if snapshot is None:
            raise ShopSyncProviderError("The external provider returned no synchronization snapshot.")
        totals = {"customers": 0, "products": 0, "events": 0, "duplicates": 0}
        for customer in snapshot.customers:
            self._request("POST", "/api/integrations/customers", customer)
            totals["customers"] += 1
        for product in snapshot.products:
            self._request("POST", "/api/integrations/products", product)
            totals["products"] += 1
        for event in snapshot.events:
            result = self._request("POST", "/api/integrations/events", event)
            totals["events"] += 1
            totals["duplicates"] += int(bool(result.get("duplicate")))
        return {"accepted_by_streetlane": True, **totals}
