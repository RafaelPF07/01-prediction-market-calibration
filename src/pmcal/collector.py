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
    clock: Callable[[], float] = time.time,
) -> RunStats:
    """Store top-of-book for open Kalshi markets and full books for the busiest ones."""
    stats = RunStats(Venue.KALSHI.value)
    run_id = store.start_run(stats.venue, "snapshot")
    ts = int(clock())
    raw = list(client.iter_markets(status="open", max_pages=max_pages))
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


def backfill_kalshi_resolved(
    client: KalshiClient,
    store: Store,
    *,
    min_settled_ts: int | None = None,
    max_markets: int = 500,
    lookback_days: int = 14,
    period_interval: int = 60,
    historical: bool = False,
) -> RunStats:
    """Fetch settled markets, store outcomes, and pull hourly candles before close."""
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
        start = market.close_ts - lookback_days * 24 * 3600
        try:
            pts = client.get_candlesticks(
                market.series_id,
                market.market_id,
                start,
                market.close_ts,
                period_interval,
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
