from __future__ import annotations

import httpx
import pytest

from conftest import load, make_http, router
from pmcal.clients import polymarket as pm
from pmcal.clients.polymarket import PolymarketClient
from pmcal.models import BookSide, Venue


def _markets(name: str) -> list[dict[str, object]]:
    return load(name)["markets"]  # type: ignore[no-any-return]


def test_v1_market_decodes_json_strings() -> None:
    m = pm.parse_market(_markets("polymarket_markets_page1.json")[0])
    assert m.venue is Venue.POLYMARKET
    assert m.market_id == "501"
    assert m.yes_token_id and m.yes_token_id.startswith("7132")
    assert m.no_token_id and m.no_token_id.startswith("5211")
    assert m.fee_info["rate"] == 0.04
    assert m.event_id == "9001"
    assert m.url == "https://polymarket.com/market/fed-cut-25-dec-2026"


def test_v2_market_uses_position_ids_and_finds_yes_index() -> None:
    raw = _markets("polymarket_markets_page1.json")[1]
    assert pm.outcome_token_ids(raw) == ["3333", "4444"]
    m = pm.parse_market(raw)
    # outcomes are ["No", "Yes"], so YES is the second token
    assert (m.yes_token_id, m.no_token_id) == ("4444", "3333")


def test_top_of_book_flips_when_yes_is_second() -> None:
    raw = _markets("polymarket_markets_page1.json")[1]
    tob = pm.parse_top_of_book(raw, ts=1)
    assert tob.yes_bid == pytest.approx(0.69)
    assert tob.yes_ask == pytest.approx(0.72)
    assert tob.last_price == pytest.approx(0.70)


def test_non_binary_market_has_no_yes_token() -> None:
    m = pm.parse_market(_markets("polymarket_markets_page2.json")[0])
    assert m.yes_token_id is None
    assert m.yes_label is None


@pytest.mark.parametrize(("idx", "outcome"), [(0, 1), (1, 0), (2, None)])
def test_resolution_inferred_from_outcome_prices(idx: int, outcome: int | None) -> None:
    res = pm.parse_resolution(_markets("polymarket_markets_closed.json")[idx])
    assert res is not None
    assert res.outcome == outcome
    assert res.status == "resolved"


def test_open_market_has_no_resolution() -> None:
    assert pm.parse_resolution(_markets("polymarket_markets_page1.json")[0]) is None


def test_parse_book_keeps_levels_unsorted() -> None:
    book = pm.parse_book(load("polymarket_book.json"), "501", ts=1)
    asks = [lvl.price for lvl in book.side(BookSide.YES_ASK)]
    assert asks == [0.47, 0.46, 0.45]  # as sent; CORE code sorts
    assert len(book.side(BookSide.YES_BID)) == 3


def test_parse_prices_history_both_shapes() -> None:
    clob = pm.parse_prices_history(load("polymarket_prices_history_clob.json"), "601")
    v2 = pm.parse_prices_history(load("polymarket_prices_history_v2_page1.json"), "601")
    assert [p.price for p in clob] == [0.61, 0.63, 0.66]
    assert {p.source for p in v2} == {"poly_data_prices_history"}


def test_decode_json_list_rejects_non_list() -> None:
    with pytest.raises(ValueError, match="expected JSON list"):
        pm._decode_json_list('{"a": 1}')


def _client(routes: dict[str, object]) -> PolymarketClient:
    t = router(routes)  # type: ignore[arg-type]
    return PolymarketClient(make_http(t), make_http(t), make_http(t))


def test_iter_markets_keyset_pagination() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "offset" not in request.url.params
        page = (
            "polymarket_markets_page2.json"
            if request.url.params.get("after_cursor") == "abc123"
            else "polymarket_markets_page1.json"
        )
        return httpx.Response(200, json=load(page))

    ids = [m["id"] for m in _client({"/markets/keyset": handler}).iter_markets()]
    assert ids == ["501", "502", "503"]


def test_iter_markets_closed_uses_recent_first_endpoint() -> None:
    """Polymarket's price-history API only retains data for recently-closed markets
    (verified by hand: a market closed today has history, one from 2020/2021 doesn't).
    Closed backfill must hit /markets ordered by closedTime desc, not the oldest-first
    /markets/keyset. See docs/DECISIONS.md ADR-006."""

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        assert params["order"] == "closedTime"
        assert params["ascending"] == "false"
        offset = int(params.get("offset", "0"))
        if offset == 0:
            return httpx.Response(200, json=_markets("polymarket_markets_page1.json"))
        return httpx.Response(200, json=_markets("polymarket_markets_page2.json"))

    ids = [m["id"] for m in _client({"/markets": handler}).iter_markets(closed=True, page_size=2)]
    assert ids == ["501", "502", "503"]


def test_get_book_sends_token_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["token_id"] == "TOK"
        return httpx.Response(200, json=load("polymarket_book.json"))

    book = _client({"/book": handler}).get_book("501", "TOK", ts=3)
    assert book.ts == 3 and book.market_id == "501"


def test_prices_history_v2_follows_cursor_and_windows() -> None:
    calls: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        calls.append(params)
        page = (
            "polymarket_prices_history_v2_page2.json"
            if params.get("cursor") == "cur2"
            else "polymarket_prices_history_v2_page1.json"
        )
        return httpx.Response(200, json=load(page))

    client = _client({"/v2/prices-history": handler})
    pts = client.get_prices_history("601", "TOK", start_ts=0, end_ts=20 * 86400)
    # 20 days -> two windows (15 + 5), each with two pages
    assert len(calls) == 4
    assert {c["end"] for c in calls} == {str(15 * 86400), str(20 * 86400)}
    assert len(pts) == 6


def test_midpoint() -> None:
    assert _client({"/midpoint": {"mid": "0.085"}}).get_midpoint("TOK") == 0.085


def test_final_price_row_is_dropped() -> None:
    """Data v2 ends every response with the CURRENT price (resolution_seconds 0). For a resolved
    market that is the answer, even when the window ended days earlier. Real response for the
    2026 House-control market, asked for data up to ten days before the result."""
    raw = {
        "data": [
            {"timestamp": 1792926000, "price": 0.915, "resolution_seconds": 3600},
            {"timestamp": 1792929600, "price": 0.915, "resolution_seconds": 3600},
            {"timestamp": 1792933200, "price": 1.0, "resolution_seconds": 0},
        ]
    }
    assert [p.price for p in pm.parse_prices_history(raw, "562802")] == [0.915, 0.915]
