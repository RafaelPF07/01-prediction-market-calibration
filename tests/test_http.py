from __future__ import annotations

import httpx
import pytest

from pmcal.clients.http import HttpError, JsonHttpClient, TokenBucket


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


def test_token_bucket_allows_burst_then_throttles() -> None:
    clk = FakeClock()
    bucket = TokenBucket(rate=2.0, capacity=2.0, clock=clk.now, sleep=clk.sleep)
    assert bucket.acquire() == 0.0
    assert bucket.acquire() == 0.0
    waited = bucket.acquire()
    assert waited == pytest.approx(0.5)
    assert clk.t == pytest.approx(0.5)


def test_token_bucket_sustained_rate() -> None:
    clk = FakeClock()
    bucket = TokenBucket(rate=5.0, capacity=1.0, clock=clk.now, sleep=clk.sleep)
    for _ in range(11):
        bucket.acquire()
    # first is free, the next 10 need 0.2 s each
    assert clk.t == pytest.approx(2.0)


def test_token_bucket_rejects_bad_args() -> None:
    with pytest.raises(ValueError, match="rate"):
        TokenBucket(rate=0)
    with pytest.raises(ValueError, match="capacity"):
        TokenBucket(rate=1, capacity=1).acquire(cost=5)


def _client(handler, sleeps: list[float]) -> JsonHttpClient:  # type: ignore[no-untyped-def]
    return JsonHttpClient(
        "https://example.test",
        requests_per_second=1000,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        max_retries=3,
    )


def test_retries_429_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, json={"error": "too many requests"})
        return httpx.Response(200, json={"ok": True})

    sleeps: list[float] = []
    assert _client(handler, sleeps).get_json("/x") == {"ok": True}
    assert calls["n"] == 3
    assert len([s for s in sleeps if s >= 0]) >= 2


def test_honours_retry_after_header() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, headers={"Retry-After": "7"})
        return httpx.Response(200, json=[])

    sleeps: list[float] = []
    _client(handler, sleeps).get_json("/x")
    assert 7.0 in sleeps


def test_gives_up_after_max_retries() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with pytest.raises(HttpError) as info:
        _client(handler, []).get_json("/x")
    assert info.value.status == 500


def test_does_not_retry_404() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404, json={"error": "nope"})

    with pytest.raises(HttpError):
        _client(handler, []).get_json("/x")
    assert calls["n"] == 1


def test_transport_error_is_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, json={"ok": 1})

    assert _client(handler, []).get_json("/x") == {"ok": 1}


def test_none_params_are_dropped() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={})

    _client(handler, []).get_json("/x", {"a": 1, "b": None})
    assert seen == {"a": "1"}


def test_client_is_get_only() -> None:
    public = {n for n in dir(JsonHttpClient) if not n.startswith("_")}
    assert not public & {"post", "put", "patch", "delete", "request"}
