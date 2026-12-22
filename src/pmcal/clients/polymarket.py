"""Polymarket public market-data client (PLUMBING, read-only).

Verified against docs.polymarket.com in October 2026:
- Gamma (discovery/metadata): https://gamma-api.polymarket.com
    GET /markets/keyset?limit<=100&closed=true|false&after_cursor=...
        -> {"markets": [...], "next_cursor": "..."}   (next_cursor omitted on last page)
    GET /markets/{id}
    `outcomes`, `outcomePrices` and (V1) `clobTokenIds` are JSON-encoded STRINGS: decode them.
    V2 markets (`version == "v2"`) carry outcome ids in `positionIds` (a real array) instead.
- CLOB (live state): https://clob.polymarket.com
    GET /book?token_id=...      -> bids/asks as [{"price": "0.08", "size": "123.4"}],
                                   bids ascending and asks descending (best level is LAST).
    GET /midpoint?token_id=...  -> {"mid": "0.085"}
    GET /prices-history?market=<token_id>&interval=...&fidelity=<minutes>
                                -> {"history": [{"t": 1700000000, "p": 0.42}]}
- Data API v2: https://data-api.polymarket.com
    GET /v2/prices-history?token_id=...&start=..&end=..&bucket_seconds=..
        -> {"data": [{"timestamp": ..., "price": ...}], "pagination": {"next_cursor": ...}}
    (start/end windows are limited to 15 days per request.)
- Rate limits are Cloudflare IP limits per 10 s window (e.g. Gamma /markets 300/10s,
  CLOB /book 1500/10s, Data v2 /prices-history 200/10s). We stay far below them.

Market reads need no API key. Trading endpoints are never called by this project.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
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


def _decode_json_list(value: Any) -> list[Any]:
    """Gamma returns some arrays as JSON text ("[\"Yes\", \"No\"]"). Accept both forms."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        decoded = json.loads(value)
        if not isinstance(decoded, list):
            raise ValueError(f"expected JSON list, got {type(decoded).__name__}")
        return decoded
    raise TypeError(f"cannot decode {type(value).__name__} as list")


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso_to_ts(value: str | None) -> int | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    if len(text) == 10:  # bare date, e.g. "2026-11-03"
        text += "T00:00:00+00:00"
    return int(datetime.fromisoformat(text).timestamp())


def outcome_token_ids(raw: dict[str, Any]) -> list[str]:
    """Return outcome asset ids in the same order as `outcomes`.

    Per the Protocol V2 migration guide: choose by `version`; V2 -> positionIds,
    V1 (or missing version) -> decoded clobTokenIds.
    """
    if raw.get("version") == "v2" and raw.get("positionIds"):
        return [str(x) for x in raw["positionIds"]]
    return [str(x) for x in _decode_json_list(raw.get("clobTokenIds"))]


def yes_index(raw: dict[str, Any]) -> int | None:
    """Index of the YES outcome. Returns None for non Yes/No markets (e.g. team names)."""
    outcomes = [str(o).strip().lower() for o in _decode_json_list(raw.get("outcomes"))]
    if len(outcomes) == 2 and "yes" in outcomes and "no" in outcomes:
        return outcomes.index("yes")
    return None


def parse_market(raw: dict[str, Any]) -> Market:
    tokens = outcome_token_ids(raw)
    yi = yes_index(raw)
    yes_tok = no_tok = None
    if yi is not None and len(tokens) == 2:
        yes_tok, no_tok = tokens[yi], tokens[1 - yi]
    events = raw.get("events") or []
    event_id = str(events[0].get("id")) if events and events[0].get("id") is not None else None
    fee_schedule = raw.get("feeSchedule") or {}
    status = "closed" if raw.get("closed") else ("active" if raw.get("active") else "inactive")
    return Market(
        venue=Venue.POLYMARKET,
        market_id=str(raw["id"]),
        question=raw.get("question") or "",
        event_id=event_id,
        series_id=None,
        yes_label="Yes" if yi is not None else None,
        status=status,
        open_ts=_iso_to_ts(raw.get("startDate") or raw.get("startDateIso")),
        close_ts=_iso_to_ts(raw.get("endDate") or raw.get("endDateIso")),
        category=raw.get("category"),
        rules_text=raw.get("description"),
        settlement_source=raw.get("resolutionSource") or None,
        yes_token_id=yes_tok,
        no_token_id=no_tok,
        fee_info={
            "fees_enabled": raw.get("feesEnabled"),
            "rate": fee_schedule.get("rate"),
            "exponent": fee_schedule.get("exponent"),
            "taker_only": fee_schedule.get("takerOnly"),
            "rebate_rate": fee_schedule.get("rebateRate"),
        },
        url=f"https://polymarket.com/market/{raw['slug']}" if raw.get("slug") else None,
    )


def parse_top_of_book(raw: dict[str, Any], ts: int) -> TopOfBook:
    """Gamma's bestBid/bestAsk/lastTradePrice refer to the FIRST outcome token.

    For Yes/No markets the first outcome is normally "Yes", but check `yes_index`; if YES is
    the second outcome, flip: yes_bid = 1 - bestAsk, yes_ask = 1 - bestBid.
    """
    bid, ask, last = (
        _to_float(raw.get("bestBid")),
        _to_float(raw.get("bestAsk")),
        _to_float(raw.get("lastTradePrice")),
    )
    if yes_index(raw) == 1:
        bid, ask = (None if ask is None else 1 - ask), (None if bid is None else 1 - bid)
        last = None if last is None else 1 - last
    return TopOfBook(
        venue=Venue.POLYMARKET,
        market_id=str(raw["id"]),
        ts=ts,
        yes_bid=bid,
        yes_ask=ask,
        last_price=last,
        volume=_to_float(raw.get("volumeNum") or raw.get("volume")),
        open_interest=None,
        liquidity=_to_float(raw.get("liquidityNum") or raw.get("liquidity")),
    )


def parse_resolution(raw: dict[str, Any]) -> Resolution | None:
    """Infer the outcome of a closed Yes/No market.

    Gamma has no single documented "winner" field. A closed, resolved market reports
    outcomePrices of ["1", "0"] or ["0", "1"]; that is what we read. Anything else
    (e.g. ["0.5", "0.5"] for a 50-50 resolution, or prices not yet settled) -> outcome None.
    V1 markets expose `umaResolutionStatus`; V2 expose `resolutionStatus`.
    """
    if not raw.get("closed"):
        return None
    yi = yes_index(raw)
    status = str(raw.get("resolutionStatus") or raw.get("umaResolutionStatus") or "closed")
    prices = [_to_float(p) for p in _decode_json_list(raw.get("outcomePrices"))]
    outcome: int | None = None
    if yi is not None and len(prices) == 2 and None not in prices:
        p_yes = prices[yi]
        if p_yes is not None and p_yes >= 0.99:
            outcome = 1
        elif p_yes is not None and p_yes <= 0.01:
            outcome = 0
    resolved_ts = _iso_to_ts(raw.get("closedTime")) or _iso_to_ts(raw.get("endDate"))
    return Resolution(Venue.POLYMARKET, str(raw["id"]), outcome, resolved_ts, status)


def parse_book(raw: dict[str, Any], market_id: str, ts: int) -> RawBook:
    """Parse a CLOB /book response for the YES token into YES_BID / YES_ASK levels.

    Levels are stored as returned (order not trusted); CORE code sorts them.
    """
    levels: list[tuple[BookSide, Level]] = []
    for key, side in (("bids", BookSide.YES_BID), ("asks", BookSide.YES_ASK)):
        for lvl in raw.get(key) or []:
            price, size = _to_float(lvl.get("price")), _to_float(lvl.get("size"))
            if price is None or size is None:
                continue
            levels.append((side, Level(price, size)))
    return RawBook(Venue.POLYMARKET, market_id, ts, tuple(levels))


def parse_prices_history(raw: dict[str, Any], market_id: str) -> list[PricePoint]:
    """Accept both the CLOB shape {"history":[{t,p}]} and Data v2 {"data":[{timestamp,price}]}.

    Data v2 appends one row with `resolution_seconds` 0 at the end of the requested window. For
    a resolved market that row carries the FINAL price (0 or 1) whatever `end` was: asking for
    data up to ten days before the 2026 House result returned 0.915, 0.915, 1.0. Keeping it
    would be look-ahead bias, so it is dropped here (docs/DECISIONS.md ADR-011).
    """
    out: list[PricePoint] = []
    for row in raw.get("history") or []:
        out.append(
            PricePoint(
                Venue.POLYMARKET,
                market_id,
                int(row["t"]),
                float(row["p"]),
                "poly_clob_prices_history",
            )
        )
    for row in raw.get("data") or []:
        if row.get("resolution_seconds") == 0:
            continue
        out.append(
            PricePoint(
                Venue.POLYMARKET,
                market_id,
                int(row["timestamp"]),
                float(row["price"]),
                "poly_data_prices_history",
            )
        )
    return out


class PolymarketClient:
    """Read-only access to Gamma, CLOB and Data API market data."""

    def __init__(self, gamma: JsonHttpClient, clob: JsonHttpClient, data: JsonHttpClient) -> None:
        self.gamma = gamma
        self.clob = clob
        self.data = data

    def iter_markets(
        self,
        *,
        closed: bool = False,
        page_size: int = 100,
        max_pages: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        if closed:
            # /markets/keyset returns closed markets oldest-first with no sort control.
            # Polymarket's prices-history API only retains data for recently-closed
            # markets (verified: a market closed the same day has history, one from
            # 2020/2021 returns an empty "data" list). Use the non-keyset /markets
            # endpoint instead, which supports order + offset, so backfill sees the
            # markets most likely to still have usable price history first. See
            # docs/DECISIONS.md ADR-006.
            yield from self._iter_markets_recent_first(page_size, max_pages, extra)
            return

        cursor: str | None = None
        pages = 0
        while True:
            params: dict[str, Any] = {
                "limit": min(page_size, 100),
                "closed": "false",
                "after_cursor": cursor,
                **(extra or {}),
            }
            data = self.gamma.get_json("/markets/keyset", params)
            yield from data.get("markets") or []
            pages += 1
            cursor = data.get("next_cursor") or None
            if not cursor or (max_pages is not None and pages >= max_pages):
                return

    def _iter_markets_recent_first(
        self,
        page_size: int,
        max_pages: int | None,
        extra: dict[str, Any] | None,
    ) -> Iterator[dict[str, Any]]:
        offset = 0
        pages = 0
        while True:
            params: dict[str, Any] = {
                "limit": min(page_size, 100),
                "offset": offset,
                "closed": "true",
                "order": "closedTime",
                "ascending": "false",
                **(extra or {}),
            }
            page = self.gamma.get_json("/markets", params)
            if not page:
                return
            yield from page
            offset += len(page)
            pages += 1
            if len(page) < params["limit"] or (max_pages is not None and pages >= max_pages):
                return

    def iter_closed_by_end_date(self, start_ts: int, end_ts: int) -> Iterator[dict[str, Any]]:
        """Every closed, traded market whose scheduled end is in [start_ts, end_ts], with tags."""
        cursor: str | None = None
        while True:
            data = self.gamma.get_json(
                "/markets/keyset",
                {
                    "limit": 100,
                    "closed": "true",
                    "end_date_min": datetime.fromtimestamp(start_ts, UTC).isoformat(),
                    "end_date_max": datetime.fromtimestamp(end_ts, UTC).isoformat(),
                    "include_tag": "true",
                    "after_cursor": cursor,
                },
            )
            yield from data.get("markets") or []
            cursor = data.get("next_cursor") or None
            if not cursor:
                return

    def iter_markets_by_tag(
        self, tag_slug: str, *, closed: bool, start_ts: int | None = None, end_ts: int | None = None
    ) -> Iterator[dict[str, Any]]:
        """Markets of every event with `tag_slug`, scheduled to end in [start_ts, end_ts]."""
        cursor: str | None = None
        bounds = {
            "end_date_min": start_ts and datetime.fromtimestamp(start_ts, UTC).isoformat(),
            "end_date_max": end_ts and datetime.fromtimestamp(end_ts, UTC).isoformat(),
        }
        while True:
            data = self.gamma.get_json(
                "/events/keyset",
                {
                    "limit": 100,
                    "closed": "true" if closed else "false",
                    "tag_slug": tag_slug,
                    "after_cursor": cursor,
                    **bounds,
                },
            )
            for event in data.get("events") or []:
                stub = {"id": event.get("id"), "slug": event.get("slug")}
                for market in event.get("markets") or []:
                    yield {**market, "events": [stub]}
            cursor = data.get("next_cursor") or None
            if not cursor:
                return

    def get_markets_by_id(self, ids: Sequence[str], *, closed: bool) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = self.gamma.get_json(
            "/markets",
            {"id": list(ids), "closed": "true" if closed else "false", "limit": len(ids)},
        )
        return data

    def get_market(self, market_id: str) -> dict[str, Any]:
        data: dict[str, Any] = self.gamma.get_json(f"/markets/{market_id}")
        return data

    def get_book(self, market_id: str, yes_token_id: str, ts: int) -> RawBook:
        data = self.clob.get_json("/book", {"token_id": yes_token_id})
        return parse_book(data, market_id, ts)

    def get_midpoint(self, token_id: str) -> float | None:
        return _to_float(self.clob.get_json("/midpoint", {"token_id": token_id}).get("mid"))

    def get_prices_history_clob(
        self,
        market_id: str,
        token_id: str,
        *,
        start_ts: int | None = None,
        end_ts: int | None = None,
        interval: str | None = None,
        fidelity_minutes: int | None = None,
    ) -> list[PricePoint]:
        data = self.clob.get_json(
            "/prices-history",
            {
                "market": token_id,
                "startTs": start_ts,
                "endTs": end_ts,
                "interval": interval,
                "fidelity": fidelity_minutes,
            },
        )
        return parse_prices_history(data, market_id)

    def get_prices_history(
        self,
        market_id: str,
        token_id: str,
        *,
        start_ts: int,
        end_ts: int,
        bucket_seconds: int = 3600,
    ) -> list[PricePoint]:
        """Data API v2 price history. Splits the range into <=15-day windows and follows cursors."""
        window = 15 * 24 * 3600
        out: list[PricePoint] = []
        lo = start_ts
        while lo < end_ts:
            hi = min(lo + window, end_ts)
            cursor: str | None = None
            while True:
                data = self.data.get_json(
                    "/v2/prices-history",
                    {
                        "token_id": token_id,
                        "start": lo,
                        "end": hi,
                        "bucket_seconds": bucket_seconds,
                        "cursor": cursor,
                    },
                )
                out.extend(parse_prices_history(data, market_id))
                pag = data.get("pagination") or {}
                cursor = pag.get("next_cursor") if pag.get("has_more") else None
                if not cursor:
                    break
            lo = hi
        return out
