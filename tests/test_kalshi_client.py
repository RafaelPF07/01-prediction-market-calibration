from __future__ import annotations

import httpx
import pytest

from conftest import load, make_http, router
from pmcal.clients import kalshi as k
from pmcal.clients.kalshi import KalshiClient
from pmcal.models import BookSide, Venue


def test_parse_market_fields() -> None:
    raw = load("kalshi_markets_page1.json")["markets"][0]
    m = k.parse_market(raw)
    assert m.venue is Venue.KALSHI
    assert m.market_id == "KXFEDDECISION-26DEC-C25"
    assert m.event_id == "KXFEDDECISION-26DEC"
    assert m.series_id == "KXFEDDECISION"
    assert m.close_ts == 1796842800  # 2026-12-09T19:00:00Z
    assert m.rules_text and "resolves to Yes" in m.rules_text


def test_parse_top_of_book_uses_dollar_strings() -> None:
    raw = load("kalshi_markets_page1.json")["markets"][1]
    tob = k.parse_top_of_book(raw, ts=100)
    assert (tob.yes_bid, tob.yes_ask, tob.last_price) == (0.35, 0.38, 0.36)
    assert tob.volume == 15234.0


@pytest.mark.parametrize(
    ("idx", "outcome", "status"),
    [(0, 1, "finalized"), (1, 0, "determined"), (2, None, "finalized")],
)
def test_parse_resolution(idx: int, outcome: int | None, status: str) -> None:
    raw = load("kalshi_markets_settled.json")["markets"][idx]
    res = k.parse_resolution(raw)
    assert res is not None
    assert res.outcome == outcome
    assert res.status == status


def test_disputed_market_is_not_resolved() -> None:
    raw = load("kalshi_markets_settled.json")["markets"][3]
    assert k.parse_resolution(raw) is None


def test_settlement_ts_preferred_over_close() -> None:
    raw = load("kalshi_markets_settled.json")["markets"][0]
    res = k.parse_resolution(raw)
    assert res is not None and res.resolved_ts == 1791730800  # 2026-10-11T15:00:00Z


def test_parse_orderbook_keeps_raw_sides() -> None:
    book = k.parse_orderbook(load("kalshi_orderbook.json"), "T", ts=5)
    assert len(book.side(BookSide.YES_BID)) == 3
    assert [lvl.price for lvl in book.side(BookSide.NO_BID)] == [0.55, 0.56, 0.57]
    assert book.side(BookSide.YES_ASK) == []  # Kalshi sends no asks


def test_parse_candlesticks_skips_null_trade_close() -> None:
    pts = k.parse_candlesticks(load("kalshi_candlesticks.json"), "T")
    sources = [p.source for p in pts]
    assert sources.count("kalshi_candle_trade_close") == 1  # second candle had no trades
    assert sources.count("kalshi_candle_bid_close") == 2
    assert sources.count("kalshi_candle_ask_close") == 2


def test_to_float_edge_cases() -> None:
    assert k.to_float("") is None
    assert k.to_float(None) is None
    assert k.to_float("abc") is None
    assert k.to_float("0.5600") == 0.56


def test_iter_markets_follows_cursor() -> None:
    def markets(request: httpx.Request) -> httpx.Response:
        page = (
            "kalshi_markets_page2.json"
            if request.url.params.get("cursor")
            else ("kalshi_markets_page1.json")
        )
        return httpx.Response(200, json=load(page))

    client = KalshiClient(make_http(router({"/markets": markets})))
    tickers = [m["ticker"] for m in client.iter_markets(status="open")]
    assert len(tickers) == 3
    assert tickers[-1] == "KXHIGHNY-26OCT21-B60"


def test_iter_markets_respects_max_pages() -> None:
    client = KalshiClient(make_http(router({"/markets": load("kalshi_markets_page1.json")})))
    assert len(list(client.iter_markets(max_pages=1))) == 2


def test_historical_path() -> None:
    client = KalshiClient(
        make_http(router({"/historical/markets": load("kalshi_markets_settled.json")}))
    )
    assert len(list(client.iter_markets(historical=True))) == 4


def test_get_orderbook_and_series() -> None:
    client = KalshiClient(
        make_http(
            router(
                {
                    "/markets/T/orderbook": load("kalshi_orderbook.json"),
                    "/series/KXHIGHNY": load("kalshi_series.json"),
                }
            )
        )
    )
    assert len(client.get_orderbook("T", ts=1).levels) == 6
    series = client.get_series("KXHIGHNY")
    assert series["fee_type"] == "quadratic"


def test_list_series_filters_by_category() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("category") == "Politics"
        return httpx.Response(200, json=load("kalshi_series_list.json"))

    client = KalshiClient(make_http(router({"/series": handler})))
    series = client.list_series("Politics")
    assert [s["ticker"] for s in series] == ["KXFEDDECISION", "KXPRES2028"]


def test_candlesticks_validates_interval() -> None:
    client = KalshiClient(make_http(router({})))
    with pytest.raises(ValueError, match="period_interval"):
        client.get_candlesticks("S", "T", 0, 1, period_interval=5)


def test_candlesticks_request_params() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=load("kalshi_candlesticks.json"))

    client = KalshiClient(make_http(router({"/series/KXHIGHNY/markets/T/candlesticks": handler})))
    pts = client.get_candlesticks("KXHIGHNY", "T", 10, 20, 60)
    assert seen == {"start_ts": "10", "end_ts": "20", "period_interval": "60"}
    assert pts
