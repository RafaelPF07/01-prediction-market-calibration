"""The study sample: what is eligible, how it is drawn, which price points are kept."""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

import httpx
import pytest

from conftest import load, make_http, router
from pmcal import sampling as sm
from pmcal.clients.kalshi import KalshiClient
from pmcal.clients.polymarket import PolymarketClient
from pmcal.models import PricePoint, Venue
from pmcal.store import Store

H = 3600


def _row(mid: str, cluster: str, category: str = "sports", **over: object) -> sm.SampleRow:
    base: dict[str, object] = {
        "venue": "kalshi",
        "market_id": mid,
        "category": category,
        "cluster_id": cluster,
        "open_ts": 0,
        "ref_ts": 1000 * H,
        "resolved_ts": 1000 * H,
        "outcome": 1,
        "volume": 5.0,
    }
    return sm.SampleRow(**{**base, **over})  # type: ignore[arg-type]


def test_choose_days_is_reproducible_and_in_range() -> None:
    a = sm.choose_days(date(2026, 11, 1), date(2026, 12, 19), 6, 1)
    assert a == sm.choose_days(date(2026, 11, 1), date(2026, 12, 19), 6, 1)
    assert len(set(a)) == 6 and a == sorted(a)
    assert date(2026, 11, 1) <= a[0] and a[-1] <= date(2026, 12, 19)


@pytest.mark.parametrize(
    ("open_h", "resolved_h", "verdict"),
    [
        (0, 100, "ok"),
        (75.5, 100, "opened_too_late"),  # open for only 30 minutes at the 76h cutoff
        (0, 76, "resolved_before_cutoff"),
        (0, 90, "ok"),  # resolved early, but after the cutoff: still a forecast
    ],
)
def test_eligibility(open_h: float, resolved_h: float, verdict: str) -> None:
    assert sm.eligibility(int(open_h * H), 100 * H, int(resolved_h * H), 24) == verdict


def test_kalshi_row_uses_scheduled_end_not_actual_close() -> None:
    raw = {
        "ticker": "KXNBAGAME-26DEC21NYKCLE-NYK",
        "event_ticker": "KXNBAGAME-26DEC21NYKCLE",
        "open_time": "2026-12-01T00:00:00Z",
        "close_time": "2026-12-10T00:00:00Z",
        "expected_expiration_time": "2026-12-31T00:00:00Z",
        "settlement_ts": "2026-12-10T01:00:00Z",
        "status": "finalized",
        "result": "yes",
        "volume_fp": "10.00",
    }
    row = sm.kalshi_row(raw, {"KXNBAGAME": "Sports"})
    assert isinstance(row, sm.SampleRow)
    assert row.ref_ts - row.resolved_ts == 21 * 24 * H
    assert (row.category, row.cluster_id) == ("sports", "game:26DEC21NYKCLE")
    assert sm.kalshi_row({**raw, "volume_fp": "0.00"}, {}) == "never_traded"
    assert sm.kalshi_row({**raw, "result": "scalar"}, {}) == "no_binary_outcome"


def test_one_game_is_one_cluster() -> None:
    assert sm.kalshi_cluster("KXNBATOTAL-26DEC21NYKCLE", "sports") == sm.kalshi_cluster(
        "KXNBAGAME-26DEC21NYKCLE", "sports"
    )
    assert sm.kalshi_cluster("KXFED-26DEC", "economics_finance") == "KXFED-26DEC"
    main = {"id": 1, "events": [{"id": 7, "slug": "nba-nyk-cle-2026-12-21"}]}
    more = {"id": 2, "events": [{"id": 8, "slug": "nba-nyk-cle-2026-12-21-more-markets"}]}
    assert sm.poly_cluster(main, "sports") == sm.poly_cluster(more, "sports")
    assert sm.poly_cluster(main, "politics") == "7"


def test_poly_row_reasons() -> None:
    raws = load("polymarket_markets_closed.json")["markets"]
    results = [sm.poly_row(r) for r in raws]
    assert "no_binary_outcome" in results  # the 50-50 market
    assert sm.poly_row({"outcomes": '["Knicks", "Cavaliers"]'}) == "not_yes_no_market"
    assert sm.poly_stratum({"tags": [{"slug": "politics"}, {"slug": "sports"}]}) == "sports"
    assert sm.poly_stratum({"tags": []}) == "other"


def test_draw_respects_quotas_and_ignores_input_order() -> None:
    rows = [_row(f"m{c}_{i}", f"c{c}") for c in range(20) for i in range(5)]
    rows += [_row("w1", "w", category="weather")]
    rows += [_row("short", "s", open_ts=999 * H)]  # not eligible
    kw = {"panel": "24h", "clusters_per_category": 6, "markets_per_cluster": 2, "seed": 3}
    out = sm.draw(rows, **kw)  # type: ignore[arg-type]
    assert [r.market_id for r in out] == [
        r.market_id
        for r in sm.draw(list(reversed(rows)), **kw)  # type: ignore[arg-type]
    ]
    sports = Counter(r.cluster_id for r in out if r.category == "sports")
    assert len(sports) == 6 and set(sports.values()) == {2}
    assert [r.market_id for r in out if r.category == "weather"] == ["w1"]
    assert "short" not in {r.market_id for r in out}


def test_census_round_trip(tmp_path: Path) -> None:
    rows, counts = [_row("a", "c")], Counter({"listed": 3})
    sm.save_census(tmp_path / "x" / "c.jsonl", rows, counts)
    assert sm.load_census(tmp_path / "x" / "c.jsonl") == (rows, counts)


def test_price_window_never_keeps_points_after_the_cutoff() -> None:
    ref = 1000 * H
    assert sm.in_any_window(ref - 24 * H, ref)
    assert sm.in_any_window(ref - 30 * H, ref)
    assert not sm.in_any_window(ref - 24 * H + 1, ref)
    assert not sm.in_any_window(ref, ref)


def test_candle_batches_stay_under_the_limit() -> None:
    refs = {f"t{i:03d}": 1000 * H + i * H for i in range(200)}
    batches = sm.candle_batches(refs)
    assert sorted(t for b in batches for t in b) == sorted(refs)
    for b in batches:
        span = (max(refs[t] for t in b) - min(refs[t] for t in b)) / H + 168 + 12 - 24
        assert len(b) <= 100 and span * len(b) <= 10_000


def test_census_and_fetch_against_fake_venues(store: Store) -> None:
    day = date(2026, 12, 5)
    lo, _ = sm.day_bounds(day)
    settled = {
        "ticker": "KXCPI-26NOV-T3",
        "event_ticker": "KXCPI-26NOV",
        "title": "CPI above 3%?",
        "open_time": "2026-11-01T00:00:00Z",
        "close_time": "2026-12-05T12:00:00Z",
        "expected_expiration_time": "2026-12-05T12:00:00Z",
        "settlement_ts": "2026-12-05T13:00:00Z",
        "status": "finalized",
        "result": "no",
        "volume_fp": "10.00",
    }
    ref = lo + 12 * H

    def k_markets(request: httpx.Request) -> httpx.Response:
        if "tickers" not in request.url.params:
            assert request.url.params["mve_filter"] == "exclude"
        return httpx.Response(200, json={"markets": [settled], "cursor": ""})

    def candles(request: httpx.Request) -> httpx.Response:
        side = {"close_dollars": "0.4000"}
        candle = {"yes_bid": side, "yes_ask": side, "price": {}}
        return httpx.Response(
            200,
            json={
                "markets": [
                    {
                        "market_ticker": "KXCPI-26NOV-T3",
                        "candlesticks": [
                            {**candle, "end_period_ts": ref - 25 * H},
                            {**candle, "end_period_ts": ref - 20 * H},  # after the cutoff
                        ],
                    }
                ]
            },
        )

    kc = KalshiClient(make_http(router({"/markets": k_markets, "/markets/candlesticks": candles})))
    rows, counts = sm.census_kalshi(kc, [day], {"KXCPI": "Economics"})
    assert [r.market_id for r in rows] == ["KXCPI-26NOV-T3"] and counts["24h:ok"] == 1

    closed = {
        "id": "9",
        "question": "Rain?",
        "outcomes": '["Yes", "No"]',
        "outcomePrices": '["0", "1"]',
        "clobTokenIds": '["11", "12"]',
        "closed": True,
        "startDate": "2026-11-01T00:00:00Z",
        "endDate": "2026-12-05T12:00:00Z",
        "closedTime": "2026-12-05T14:00:00Z",
        "volumeNum": 50,
        "tags": [{"slug": "weather"}],
        "events": [{"id": "77", "slug": "rain"}],
    }
    next_day = {**closed, "id": "10", "endDate": "2026-12-06T00:00:00Z"}
    history = {
        "data": [
            {"timestamp": ref - 26 * H, "price": 0.2, "resolution_seconds": H},
            {"timestamp": ref - 24 * H, "price": 0.0, "resolution_seconds": 0},
        ]
    }
    t = router(
        {
            "/markets/keyset": {"markets": [closed, next_day]},
            "/markets": [closed],
            "/v2/prices-history": history,
        }
    )
    pc = PolymarketClient(make_http(t), make_http(t), make_http(t))
    poly_rows, _ = sm.census_polymarket(pc, [day])
    assert [r.market_id for r in poly_rows] == ["9"]  # the API's date filter is inclusive

    everything = rows + poly_rows
    tokens = sm.store_details(kc, pc, store, everything, {"KXCPI": "Economics"}, {"KXCPI": 1.0})
    assert tokens == {"9": "11"}
    assert sm.fetch_kalshi_windows(kc, store, {"KXCPI-26NOV-T3": ref}) == 2  # bid and ask
    assert sm.fetch_poly_windows(pc, store, {"9": ref}, tokens) == (1, 0)
    store.replace_study_sample(
        ("24h", r.venue, r.market_id, r.category, r.cluster_id, r.ref_ts, r.volume)
        for r in everything
    )
    hist = store.study_history("24h")
    assert hist[hist["venue"] == "polymarket"]["price"].tolist() == [0.2]
    assert store.markets_with_history() == {("kalshi", "KXCPI-26NOV-T3"), ("polymarket", "9")}


def test_study_history_keeps_markets_without_prices(store: Store) -> None:
    from pmcal.models import Market, Resolution

    store.upsert_markets([Market(Venue.KALSHI, "A", "q"), Market(Venue.KALSHI, "B", "q")])
    store.upsert_resolutions([Resolution(Venue.KALSHI, x, 1, 5, "finalized") for x in "AB"])
    store.upsert_price_history([PricePoint(Venue.KALSHI, "A", 1, 0.5, "s")])
    store.replace_study_sample([("24h", "kalshi", x, "sports", "c", 9, 1.0) for x in "AB"])
    hist = store.study_history("24h")
    assert set(hist["market_id"]) == {"A", "B"}
    assert hist.set_index("market_id")["price"].isna().to_dict() == {"A": False, "B": True}


def test_standing_quote_keeps_only_the_newest_before_the_cutoff(store: Store) -> None:
    ref = 1000 * H

    def candles(request: httpx.Request) -> httpx.Response:
        def c(ts: int, price: str) -> dict[str, object]:
            side = {"close_dollars": price}
            return {"end_period_ts": ts, "yes_bid": side, "yes_ask": side, "price": side}

        times = [(ref - 60 * H, "0.1000"), (ref - 50 * H, "0.2000"), (ref - 20 * H, "0.9000")]
        rows = [c(t, p) for t, p in times]
        return httpx.Response(200, json={"markets": [{"market_ticker": "A", "candlesticks": rows}]})

    client = KalshiClient(make_http(router({"/markets/candlesticks": candles})))
    assert sm.fetch_standing_quotes(client, store, {"A": ref}, 24, lookback_days=10) == 2
    prices = store.frame("SELECT DISTINCT price FROM price_history")["price"].tolist()
    assert prices == [0.2]
