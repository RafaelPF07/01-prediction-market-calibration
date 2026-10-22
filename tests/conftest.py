"""Shared test helpers. No test in this suite touches the network."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from pmcal.clients.http import JsonHttpClient
from pmcal.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


Route = Callable[[httpx.Request], httpx.Response]


def router(routes: dict[str, Route | Any]) -> httpx.MockTransport:
    """Map URL path -> handler or static JSON. Unknown paths return 404.

    A handler receives the request so it can branch on query params (e.g. cursor).
    """

    def handle(request: httpx.Request) -> httpx.Response:
        target = routes.get(request.url.path)
        if target is None:
            return httpx.Response(404, json={"error": "not found"})
        if callable(target):
            result: httpx.Response = target(request)
            return result
        return httpx.Response(200, json=target)

    return httpx.MockTransport(handle)


def make_http(transport: httpx.MockTransport, base: str = "https://example.test") -> JsonHttpClient:
    return JsonHttpClient(
        base, requests_per_second=1000, transport=transport, sleep=lambda s: None, max_retries=3
    )


@pytest.fixture
def store() -> Store:
    s = Store(":memory:")
    s.init_schema()
    return s


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any test builds a real transport and sends a request."""

    def refuse(self: object, request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"network access attempted in tests: {request.url}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
