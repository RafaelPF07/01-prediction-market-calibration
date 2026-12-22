"""Kalshi public market-data client (PLUMBING, read-only).

Verified against docs.kalshi.com in October 2026:
- Base URL: https://external-api.kalshi.com/trade-api/v2
  (the older host api.elections.kalshi.com is documented as still supported)
- No auth needed for: GET /series/{ticker}, GET /markets, GET /markets/{ticker},
  GET /events/{ticker}, GET /markets/{ticker}/orderbook.
- Candlesticks: GET /series/{series_ticker}/markets/{ticker}/candlesticks
  (period_interval in minutes: 1, 60 or 1440). Markets settled before the historical cutoff:
  GET /historical/markets/{ticker}/candlesticks. Auth status of candlesticks/historical
  endpoints is not stated on the quick-start page: treated as public, check before relying on it.
- Prices are fixed-point dollar strings (e.g. "0.5600"); counts are fixed-point strings
  ("10.00"). Fields end in `_dollars` and `_fp`.
- The order book returns YES bids and NO bids only, as [price_dollars, count_fp] pairs.
- Pagination: `cursor` in the response; pass it back as `?cursor=`; empty/null means done.

Parsing functions are pure (dict in, dataclass out) so they are tested against JSON fixtures.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import Any

from pmcal.clients.http import JsonHttpClient
from pmcal.models import (
    BookSide,
    Level,
    Market,
    PricePoint,
    RawBook,
    Resolution,
    TopOfBook,
    Venue,
)

log = logging.getLogger(__name__)

# Market statuses after which the result is final enough to score.
# "determined" = outcome known, settlement pending; "finalized" = settled.
# "disputed" and "amended" are excluded on purpose: treat them as not-yet-final.
FINAL_STATUSES = frozenset({"determined", "finalized", "settled"})


def to_float(value: Any) -> float | None:
    """Parse Kalshi fixed-point strings ("0.5600", "10.00") or numbers. Empty -> None."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def iso_to_ts(value: str | None) -> int | None:
    if not value:
        return None
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def series_from_event_ticker(event_ticker: str | None) -> str | None:
    """Heuristic: Kalshi event tickers look like SERIES-SUFFIX (e.g. KXHIGHNY-26OCT21).

    This is a convention, not a documented guarantee. If a candlestick call 404s, fetch the
    event (GET /events/{event_ticker}) and read its `series_ticker` instead.
    """
    if not event_ticker:
        return None
    return event_ticker.split("-", 1)[0]


def parse_market(raw: dict[str, Any]) -> Market:
    rules = "\n\n".join(x for x in (raw.get("rules_primary"), raw.get("rules_secondary")) if x)
    return Market(
        venue=Venue.KALSHI,
        market_id=raw["ticker"],
        question=raw.get("title") or raw.get("yes_sub_title") or raw["ticker"],
        event_id=raw.get("event_ticker"),
        series_id=series_from_event_ticker(raw.get("event_ticker")),
        yes_label=raw.get("yes_sub_title"),
        status=raw.get("status"),
        open_ts=iso_to_ts(raw.get("open_time")),
        close_ts=iso_to_ts(raw.get("close_time")),
        category=raw.get("category"),
        rules_text=rules or None,
        settlement_source=None,  # lives on the series object; see get_series()
        fee_info={},
        url=None,
    )


def parse_top_of_book(raw: dict[str, Any], ts: int) -> TopOfBook:
    return TopOfBook(
        venue=Venue.KALSHI,
        market_id=raw["ticker"],
        ts=ts,
        yes_bid=to_float(raw.get("yes_bid_dollars")),
        yes_ask=to_float(raw.get("yes_ask_dollars")),
        last_price=to_float(raw.get("last_price_dollars")),
        volume=to_float(raw.get("volume_fp")),
        open_interest=to_float(raw.get("open_interest_fp")),
        liquidity=None,
    )


def parse_resolution(raw: dict[str, Any]) -> Resolution | None:
    """Return a Resolution if the market has a final binary result, else None."""
    status = raw.get("status") or ""
    result = raw.get("result") or ""
    if status not in FINAL_STATUSES:
        return None
    outcome: int | None
    if result == "yes":
        outcome = 1
    elif result == "no":
        outcome = 0
    else:
        outcome = None  # scalar or empty: not a clean binary outcome
    resolved_ts = iso_to_ts(raw.get("settlement_ts")) or iso_to_ts(
        raw.get("expiration_time") or raw.get("close_time")
    )
    return Resolution(Venue.KALSHI, raw["ticker"], outcome, resolved_ts, status)


def parse_orderbook(raw: dict[str, Any], market_id: str, ts: int) -> RawBook:
    book = raw.get("orderbook_fp") or {}
    levels: list[tuple[BookSide, Level]] = []
    for key, side in (("yes_dollars", BookSide.YES_BID), ("no_dollars", BookSide.NO_BID)):
        for pair in book.get(key) or []:
            price, size = to_float(pair[0]), to_float(pair[1])
            if price is None or size is None:
                continue
            levels.append((side, Level(price, size)))
    return RawBook(Venue.KALSHI, market_id, ts, tuple(levels))


def parse_candlesticks(raw: dict[str, Any], market_id: str) -> list[PricePoint]:
    """Flatten candles into three price series: trade close, YES bid close, YES ask close."""
    out: list[PricePoint] = []
    for candle in raw.get("candlesticks") or []:
        ts = int(candle["end_period_ts"])
        for source, block in (
            ("kalshi_candle_trade_close", candle.get("price") or {}),
            ("kalshi_candle_bid_close", candle.get("yes_bid") or {}),
            ("kalshi_candle_ask_close", candle.get("yes_ask") or {}),
        ):
            p = to_float(block.get("close_dollars"))
            if p is not None:
                out.append(PricePoint(Venue.KALSHI, market_id, ts, p, source))
    return out


class KalshiClient:
    """Read-only wrapper around the endpoints listed in the module docstring."""

    def __init__(self, http: JsonHttpClient) -> None:
        self.http = http

    def iter_markets(
        self,
        *,
        status: str | None = None,
        series_ticker: str | None = None,
        event_ticker: str | None = None,
        min_settled_ts: int | None = None,
        max_settled_ts: int | None = None,
        page_size: int = 200,
        max_pages: int | None = None,
        historical: bool = False,
        exclude_combos: bool = False,
    ) -> Iterator[dict[str, Any]]:
        """Yield raw market dicts across pages. `status` in {unopened, open, closed, settled}.

        `exclude_combos` drops multivariate (parlay) markets, which otherwise swamp the list.
        """
        path = "/historical/markets" if historical else "/markets"
        cursor: str | None = None
        pages = 0
        while True:
            params: dict[str, Any] = {
                "limit": page_size,
                "cursor": cursor,
                "status": status,
                "series_ticker": series_ticker,
                "event_ticker": event_ticker,
                "min_settled_ts": min_settled_ts,
                "max_settled_ts": max_settled_ts,
                "mve_filter": "exclude" if exclude_combos else None,
            }
            data = self.http.get_json(path, params)
            yield from data.get("markets") or []
            pages += 1
            cursor = data.get("cursor") or None
            if not cursor or (max_pages is not None and pages >= max_pages):
                return

    def get_market(self, ticker: str, *, historical: bool = False) -> dict[str, Any]:
        path = f"/historical/markets/{ticker}" if historical else f"/markets/{ticker}"
        data: dict[str, Any] = self.http.get_json(path)["market"]
        return data

    def get_markets_by_ticker(self, tickers: Sequence[str]) -> list[dict[str, Any]]:
        """Up to 100 markets in one call."""
        data = self.http.get_json("/markets", {"tickers": ",".join(tickers), "limit": 1000})
        result: list[dict[str, Any]] = data.get("markets") or []
        return result

    def get_candlesticks_batch(
        self, tickers: Sequence[str], start_ts: int, end_ts: int, period_interval: int = 60
    ) -> list[PricePoint]:
        """Candles for up to 100 markets: GET /markets/candlesticks (max 10,000 periods)."""
        data = self.http.get_json(
            "/markets/candlesticks",
            {
                "market_tickers": ",".join(tickers),
                "start_ts": start_ts,
                "end_ts": end_ts,
                "period_interval": period_interval,
            },
        )
        out: list[PricePoint] = []
        for entry in data.get("markets") or []:
            out.extend(parse_candlesticks(entry, entry["market_ticker"]))
        return out

    def get_orderbook(self, ticker: str, ts: int, depth: int | None = None) -> RawBook:
        data = self.http.get_json(f"/markets/{ticker}/orderbook", {"depth": depth})
        return parse_orderbook(data, ticker, ts)

    def get_series(self, series_ticker: str) -> dict[str, Any]:
        data: dict[str, Any] = self.http.get_json(f"/series/{series_ticker}")["series"]
        return data

    def list_series(self, category: str | None = None) -> list[dict[str, Any]]:
        """List series, optionally filtered by category (e.g. "Politics", "Economics").

        Verified public (no auth header sent, 200 OK) in October 2026 but not one of the
        endpoints CLAUDE.md section 6.1 had already checked: GET /series?category=...
        Returns everything in one response; the `limit` param is accepted but appears to be
        ignored (passing limit=5 still returned 2284 series), so there is no pagination here.
        """
        data = self.http.get_json("/series", {"category": category})
        result: list[dict[str, Any]] = data.get("series") or []
        return result

    def get_historical_cutoff(self) -> dict[str, Any]:
        data: dict[str, Any] = self.http.get_json("/historical/cutoff")
        return data

    def get_candlesticks(
        self,
        series_ticker: str,
        ticker: str,
        start_ts: int,
        end_ts: int,
        period_interval: int = 60,
        *,
        historical: bool = False,
    ) -> list[PricePoint]:
        if period_interval not in (1, 60, 1440):
            raise ValueError("period_interval must be 1, 60 or 1440 minutes")
        if historical:
            path = f"/historical/markets/{ticker}/candlesticks"
        else:
            path = f"/series/{series_ticker}/markets/{ticker}/candlesticks"
        data = self.http.get_json(
            path,
            {"start_ts": start_ts, "end_ts": end_ts, "period_interval": period_interval},
        )
        return parse_candlesticks(data, ticker)
