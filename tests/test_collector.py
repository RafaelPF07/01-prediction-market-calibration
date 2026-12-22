from __future__ import annotations

import httpx

from conftest import load, make_http, router
from pmcal import collector
from pmcal.clients.kalshi import KalshiClient
from pmcal.clients.polymarket import PolymarketClient
from pmcal.models import Venue
from pmcal.store import Store


def _kalshi() -> KalshiClient:
    def markets(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("status") == "settled":
            return httpx.Response(200, json=load("kalshi_markets_settled.json"))
        page = (
            "kalshi_markets_page2.json"
            if request.url.params.get("cursor")
            else ("kalshi_markets_page1.json")
        )
        return httpx.Response(200, json=load(page))

    def book(request: httpx.Request) -> httpx.Response:
        if "KXCPI" in request.url.path:
            return httpx.Response(404, json={"error": "gone"})
        return httpx.Response(200, json=load("kalshi_orderbook.json"))

    routes = {"/markets": markets}
    for t in ("KXFEDDECISION-26DEC-C25", "KXCPIYOY-26NOV-T3.0", "KXHIGHNY-26OCT21-B60"):
        routes[f"/markets/{t}/orderbook"] = book
    routes["/series/KXHIGHNY/markets/KXHIGHNY-26OCT10-B65/candlesticks"] = lambda r: httpx.Response(
        200, json=load("kalshi_candlesticks.json")
    )
    return KalshiClient(make_http(router(routes)))  # type: ignore[arg-type]


def _poly() -> PolymarketClient:
    def open_markets(request: httpx.Request) -> httpx.Response:
        page = (
            "polymarket_markets_page2.json"
            if request.url.params.get("after_cursor")
            else "polymarket_markets_page1.json"
        )
        return httpx.Response(200, json=load(page))

    def closed_markets(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("offset") == "0":
            return httpx.Response(200, json=load("polymarket_markets_closed.json")["markets"])
        return httpx.Response(200, json=[])

    t = router(
        {
            "/markets/keyset": open_markets,
            "/markets": closed_markets,
            "/book": load("polymarket_book.json"),
            "/v2/prices-history": load("polymarket_prices_history_v2_page2.json"),
        }
    )
    return PolymarketClient(make_http(t), make_http(t), make_http(t))


def test_snapshot_kalshi_counts_errors_and_continues(store: Store) -> None:
    st = collector.snapshot_kalshi(_kalshi(), store, top_n_books=3, clock=lambda: 1000.0)
    assert st.markets == 3
    assert st.books == 2
    assert st.errors == 1
    counts = store.table_counts()
    assert counts["snapshots"] == 3 and counts["books"] == 2 and counts["runs"] == 1


def test_snapshot_kalshi_series_tickers_fetches_each_series(store: Store) -> None:
    """series_tickers fetches each series' open markets separately, instead of one unscoped
    /markets listing that a single huge series could dominate (see DECISIONS.md ADR-008)."""
    st = collector.snapshot_kalshi(
        _kalshi(), store, top_n_books=0, series_tickers=["A", "B"], clock=lambda: 1000.0
    )
    assert st.markets == 6  # 3 markets (2 pages) per ticker, 2 tickers


def test_snapshot_polymarket_skips_non_binary(store: Store) -> None:
    st = collector.snapshot_polymarket(_poly(), store, top_n_books=10, clock=lambda: 1000.0)
    assert st.markets == 3
    assert st.books == 2  # market 503 has no YES token
    assert st.errors == 0


def test_backfill_kalshi(store: Store) -> None:
    st = collector.backfill_kalshi_resolved(_kalshi(), store, max_markets=10)
    assert st.markets == 4
    assert st.resolutions == 3  # disputed market skipped
    assert st.price_points == 5
    # other markets' candle calls 404 -> counted, not fatal
    assert st.errors == 3


def test_backfill_polymarket(store: Store) -> None:
    st = collector.backfill_polymarket_resolved(_poly(), store, max_markets=10, lookback_days=1)
    assert st.resolutions == 3
    df = store.resolved_with_history()
    assert set(df["market_id"]) == {"601", "602"}  # 603 resolved 50-50 -> outcome None


def test_run_every_survives_failures() -> None:
    calls = {"n": 0}

    def job() -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("flaky")

    slept: list[float] = []
    n = collector.run_every(job, 60, 3, sleep=slept.append, clock=lambda: 0.0)
    assert n == 3 and calls["n"] == 3
    assert slept == [60, 60]


def test_fetch_market_families_and_pair_books(store: Store) -> None:
    fixture = load("polymarket_markets_page1.json")["markets"]
    events = {"events": [{"id": "9", "slug": "fed", "markets": fixture}]}

    def tagged(request: httpx.Request) -> httpx.Response:
        assert request.url.params["tag_slug"] == "fed"
        return httpx.Response(200, json=events)

    t = router({"/events/keyset": tagged, "/book": load("polymarket_book.json")})
    poly = PolymarketClient(make_http(t), make_http(t), make_http(t))
    st = collector.fetch_market_families(
        _kalshi(),
        poly,
        store,
        kalshi_series=["KXFEDDECISION"],
        poly_tags=["fed"],
        question_pattern="Fed",
        start_ts=0,
        end_ts=4_000_000_000,
        settled=False,
    )
    kept = store.get_markets(Venue.POLYMARKET)
    assert kept and all("Fed" in m.question for m in kept)
    assert st.markets == 3 + len(kept) == store.table_counts()["snapshots"]
    pairs = [("KXFEDDECISION-26DEC-C25", "501", "TOK"), ("KXCPIYOY-26NOV-T3.0", "502", "TOK")]
    st = collector.snapshot_pairs(_kalshi(), poly, store, pairs)
    assert (st.books, st.errors) == (2, 1)  # a failed leg stores neither book
