"""Shared HTTP layer: rate limiting, retries, read-only guard (PLUMBING).

Design:
- `TokenBucket` limits our own request rate. Clock and sleep are injectable so tests run instantly.
- `JsonHttpClient.get_json` retries on 429, 5xx and transport errors with exponential backoff
  plus jitter. Kalshi documents that 429s carry no Retry-After header; if one is present we
  honour it anyway.
- Only GET exists on this client. The project is read-only by design: there is no code path that
  can place, amend or cancel an order.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class TokenBucket:
    """Classic token bucket. `rate` tokens per second, holds at most `capacity` tokens."""

    def __init__(
        self,
        rate: float,
        capacity: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        self.rate = rate
        self.capacity = capacity if capacity is not None else max(1.0, rate)
        self._tokens = self.capacity
        self._clock = clock
        self._sleep = sleep
        self._last = clock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._last)
        self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
        self._last = now

    def acquire(self, cost: float = 1.0) -> float:
        """Block until `cost` tokens are available. Returns seconds spent waiting."""
        if cost > self.capacity:
            raise ValueError("cost exceeds bucket capacity")
        waited = 0.0
        self._refill()
        # The tolerance stops an endless loop when float rounding leaves the bucket a hair
        # short (e.g. 0.9999999999 tokens) and the tiny sleep no longer moves the clock.
        while self._tokens < cost - 1e-9:
            deficit = cost - self._tokens
            pause = deficit / self.rate
            self._sleep(pause)
            waited += pause
            self._refill()
        self._tokens = max(0.0, self._tokens - cost)
        return waited


class HttpError(RuntimeError):
    def __init__(self, status: int | None, url: str, body: str = "") -> None:
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")
        self.status = status
        self.url = url


class JsonHttpClient:
    """A small GET-only JSON client with rate limiting and retries."""

    def __init__(
        self,
        base_url: str,
        *,
        requests_per_second: float = 5.0,
        timeout: float = 20.0,
        max_retries: int = 5,
        backoff_base: float = 0.5,
        backoff_cap: float = 30.0,
        user_agent: str = "pmcal/0.1",
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            transport=transport,
        )
        self._bucket = TokenBucket(requests_per_second, clock=clock, sleep=sleep)
        self._sleep = sleep
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._rng = rng or random.Random()
        self.request_count = 0

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> JsonHttpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(self._backoff_cap, float(retry_after))
            except ValueError:
                pass
        # Full jitter: uniform(0, base * 2^attempt), capped.
        ceiling = min(self._backoff_cap, self._backoff_base * (2**attempt))
        return self._rng.uniform(0, ceiling)

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET `path` and return the decoded JSON. Retries transient failures."""
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            self._bucket.acquire()
            self.request_count += 1
            try:
                resp = self._client.get(path, params=clean)
            except httpx.TransportError as exc:
                last_exc = exc
                log.warning("transport error on %s (attempt %d): %s", path, attempt, exc)
                self._sleep(self._backoff(attempt, None))
                continue
            if resp.status_code in RETRY_STATUSES and attempt < self._max_retries:
                pause = self._backoff(attempt, resp.headers.get("Retry-After"))
                log.warning("HTTP %s on %s, retrying in %.2fs", resp.status_code, path, pause)
                self._sleep(pause)
                continue
            if resp.status_code >= 400:
                raise HttpError(resp.status_code, str(resp.request.url), resp.text)
            return resp.json()
        raise HttpError(None, f"{self.base_url}{path}", f"gave up after retries: {last_exc}")
