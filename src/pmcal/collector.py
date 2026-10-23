"""Snapshot and backfill jobs (PLUMBING).

Each job takes a client and a Store, so tests pass fake clients built on httpx.MockTransport
and an in-memory Store. No job ever calls a trading endpoint.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from pmcal.clients import kalshi as k
from pmcal.clients import polymarket as pm
from pmcal.clients.http import HttpError
from pmcal.clients.kalshi import KalshiClient
from pmcal.clients.polymarket import PolymarketClient
from pmcal.models import Venue
from pmcal.store import Store

log = logging.getLogger(__name__)


@dataclass
class RunStats:
    venue: str
    markets: int = 0
    books: int = 0
    resolutions: int = 0
    price_points: int = 0
    errors: int = 0


def _top_ids(raw_markets: list[dict[str, object]], key: str, id_key: str, n: int) -> set[str]:
    def vol(m: dict[str, object]) -> float:
        try:
            return float(m.get(key) or 0)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 0.0

    ranked = sorted(raw_markets, key=vol, reverse=True)
    return {str(m[id_key]) for m in ranked[:n]}


def snapshot_kalshi(
    client: KalshiClient,
    store: Store,
    *,
    max_pages: int | None = 5,
    top_n_books: int = 20,
    extra_book_ids: Iterable[str] = (),
    series_tickers: Iterable[str] | None = None,
    clock: Callable[[], float] = time.time,
) -> RunStats:
    """Store top-of-book for open Kalshi markets and full books for the busiest ones.

    The unscoped /markets listing can be dominated by one huge series (seen in practice:
    a single combinatorial sports series was ~97% of all open markets), starving smaller
    categories like politics/economics of any chance to appear in a page-limited snapshot.
    Pass `series_tickers` (e.g. from KalshiClient.list_series(category=...)) to fetch only
    those series' open markets instead. See DECISIONS.md ADR-008.
    """
    stats = RunStats(Venue.KALSHI.value)
    run_id = store.start_run(stats.venue, "snapshot")
    ts = int(clock())
    if series_tickers is None:
        raw = list(client.iter_markets(status="open", max_pages=max_pages))
    else:
        raw = []
        for ticker in series_tickers:
            raw.extend(
                client.iter_markets(status="open", series_ticker=ticker, max_pages=max_pages)
            )
    store.upsert_markets([k.parse_market(m) for m in raw], ts)
    store.insert_snapshots([k.parse_top_of_book(m, ts) for m in raw], run_id)
    stats.markets = len(raw)
    want = _top_ids(raw, "volume_24h_fp", "ticker", top_n_books) | set(extra_book_ids)
    for ticker in sorted(want):
        try:
            store.insert_book(client.get_orderbook(ticker, int(clock())), run_id)
            stats.books += 1
        except HttpError as exc:
            stats.errors += 1
            log.warning("kalshi book %s failed: %s", ticker, exc)
    store.finish_run(run_id, stats.markets, stats.books, stats.errors)
    return stats


def snapshot_polymarket(
    client: PolymarketClient,
    store: Store,
    *,
    max_pages: int | None = 5,
    top_n_books: int = 20,
    extra_book_ids: Iterable[str] = (),
    clock: Callable[[], float] = time.time,
) -> RunStats:
    """Store top-of-book for open Polymarket markets and CLOB books for the busiest ones."""
    stats = RunStats(Venue.POLYMARKET.value)
    run_id = store.start_run(stats.venue, "snapshot")
    ts = int(clock())
    raw = list(client.iter_markets(closed=False, max_pages=max_pages))
    markets = [pm.parse_market(m) for m in raw]
    store.upsert_markets(markets, ts)
    store.insert_snapshots([pm.parse_top_of_book(m, ts) for m in raw], run_id)
    stats.markets = len(raw)
    by_id = {m.market_id: m for m in markets}
    want = _top_ids(raw, "volume24hr", "id", top_n_books) | set(extra_book_ids)
    for mid in sorted(want):
        market = by_id.get(mid)
        if market is None or market.yes_token_id is None:
            continue
        try:
            store.insert_book(client.get_book(mid, market.yes_token_id, int(clock())), run_id)
            stats.books += 1
        except HttpError as exc:
            stats.errors += 1
            log.warning("polymarket book %s failed: %s", mid, exc)
    store.finish_run(run_id, stats.markets, stats.books, stats.errors)
    return stats


_MAX_CANDLES_PER_REQUEST = 5000
_CANDLE_INTERVALS_MIN = (1, 60, 1440)  # Kalshi's documented period_interval options


def _pick_candle_interval(window_seconds: float) -> int:
    """Finest Kalshi candle interval (minutes) that keeps a window under the API's
    5000-candles-per-request cap."""
    window_minutes = window_seconds / 60
    for interval in _CANDLE_INTERVALS_MIN:
        if window_minutes / interval <= _MAX_CANDLES_PER_REQUEST:
            return interval
    return _CANDLE_INTERVALS_MIN[-1]


def backfill_kalshi_resolved(
    client: KalshiClient,
    store: Store,
    *,
    min_settled_ts: int | None = None,
    max_markets: int = 500,
    lookback_days: int = 14,
    historical: bool = False,
) -> RunStats:
    """Fetch settled markets, store outcomes, and pull candles before close.

    Candle window is the market's own lifetime (open_ts..close_ts), capped at
    lookback_days, with the finest interval (1/60/1440 min) that fits Kalshi's
    5000-candle-per-request limit for that window. See DECISIONS.md ADR-007.
    """
    stats = RunStats(Venue.KALSHI.value)
    run_id = store.start_run(stats.venue, "backfill")
    raw: list[dict[str, object]] = []
    for m in client.iter_markets(
        status=None if historical else "settled",
        min_settled_ts=min_settled_ts,
        historical=historical,
    ):
        raw.append(m)
        if len(raw) >= max_markets:
            break
    markets = [k.parse_market(m) for m in raw]
    store.upsert_markets(markets)
    resolutions = [r for r in (k.parse_resolution(m) for m in raw) if r is not None]
    store.upsert_resolutions(resolutions)
    stats.markets, stats.resolutions = len(markets), len(resolutions)
    for market in markets:
        if market.close_ts is None or market.series_id is None:
            continue
        # Use the market's actual trading lifetime, capped at lookback_days, instead of
        # always pulling a fixed 14-day window: a short-lived sports market (open for a
        # couple of hours) gets almost no hourly candles over 14 days, so hourly-over-fixed-
        # window silently starved most Kalshi markets of price history (see DECISIONS.md
        # ADR-007). Pick the finest interval (1/60/1440 min) that stays under Kalshi's
        # 5000-candle-per-request cap for that window.
        max_lookback = lookback_days * 24 * 3600
        lifetime = market.close_ts - (market.open_ts or (market.close_ts - max_lookback))
        window = min(lifetime, max_lookback)
        start = market.close_ts - window
        interval = _pick_candle_interval(window)
        try:
            pts = client.get_candlesticks(
                market.series_id,
                market.market_id,
                start,
                market.close_ts,
                interval,
                historical=historical,
            )
            stats.price_points += store.upsert_price_history(pts)
        except HttpError as exc:
            stats.errors += 1
            log.warning("kalshi candles %s failed: %s", market.market_id, exc)
    store.finish_run(run_id, stats.markets, 0, stats.errors)
    return stats


def backfill_polymarket_resolved(
    client: PolymarketClient,
    store: Store,
    *,
    max_markets: int = 500,
    lookback_days: int = 14,
    bucket_seconds: int = 3600,
) -> RunStats:
    """Fetch closed markets, infer outcomes, and pull price history before close."""
    stats = RunStats(Venue.POLYMARKET.value)
    run_id = store.start_run(stats.venue, "backfill")
    raw: list[dict[str, object]] = []
    for m in client.iter_markets(closed=True):
        raw.append(m)
        if len(raw) >= max_markets:
            break
    markets = [pm.parse_market(m) for m in raw]
    store.upsert_markets(markets)
    resolutions = [r for r in (pm.parse_resolution(m) for m in raw) if r is not None]
    store.upsert_resolutions(resolutions)
    stats.markets, stats.resolutions = len(markets), len(resolutions)
    for market in markets:
        if market.close_ts is None or market.yes_token_id is None:
            continue
        start = market.close_ts - lookback_days * 24 * 3600
        try:
            pts = client.get_prices_history(
                market.market_id,
                market.yes_token_id,
                start_ts=start,
                end_ts=market.close_ts,
                bucket_seconds=bucket_seconds,
            )
            stats.price_points += store.upsert_price_history(pts)
        except HttpError as exc:
            stats.errors += 1
            log.warning("polymarket history %s failed: %s", market.market_id, exc)
    store.finish_run(run_id, stats.markets, 0, stats.errors)
    return stats


def run_every(
    job: Callable[[], object],
    interval_seconds: int,
    iterations: int | None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """Run `job` every interval_seconds (start-to-start). Returns the number of runs.

    A failing job is logged and does not stop the loop. iterations=None runs forever.
    """
    done = 0
    while iterations is None or done < iterations:
        started = clock()
        try:
            job()
        except Exception:  # keep the collector alive overnight
            log.exception("collector job failed")
        done += 1
        if iterations is not None and done >= iterations:
            break
        sleep(max(0.0, interval_seconds - (clock() - started)))
    return done
