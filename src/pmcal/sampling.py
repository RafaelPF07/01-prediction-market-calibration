"""Random study sample: census, stratified draw and price windows (PLUMBING).

The first backfills took "the newest N settled markets", which is a convenience sample: 300 of
350 Kalshi rows were combinatorial sports parlays that lived for minutes. This module draws a
sample that can be described in one sentence instead:

    On D random days, list every binary market that was scheduled to finish (Polymarket) or
    that settled (Kalshi), keep those that were still open `horizon` before their SCHEDULED
    end, then draw a fixed number of events per category at random.

The rules are recorded in docs/DECISIONS.md (ADR-010 to ADR-012). Two of them matter most:

- Reference time. `ref_ts` is the scheduled end (Kalshi `expected_expiration_time`, Polymarket
  `endDate`), never the actual close. "Will X happen by Dec 31?" closes early only when X
  happens, so counting back from the actual close would pick YES markets just before the event
  and NO markets just before the deadline: the outcome would leak into the choice of price.
- Panels. The 7-day panel only contains markets that lived 7 days, so comparing horizons on it
  compares prices of the same markets.
"""

from __future__ import annotations

import json
import logging
import random
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from pmcal.clients import kalshi as k
from pmcal.clients import polymarket as pm
from pmcal.clients.http import HttpError
from pmcal.clients.kalshi import KalshiClient
from pmcal.clients.polymarket import PolymarketClient
from pmcal.models import Market, PricePoint, Resolution, Venue
from pmcal.store import Store

log = logging.getLogger(__name__)

HOUR = 3600
DAY = 24 * HOUR
WINDOW_BEFORE_CUTOFF = 12 * HOUR  # price points kept before each cutoff
STORED_HORIZONS_H = (24, 72, 168)
PANELS_H = {"24h": 24, "168h": 168}

KALSHI_STRATA = {
    "Politics": "politics",
    "Elections": "politics",
    "World": "politics",
    "Economics": "economics_finance",
    "Financials": "economics_finance",
    "Commodities": "economics_finance",
    "Companies": "economics_finance",
    "Crypto": "crypto",
    "Climate and Weather": "weather",
    "Sports": "sports",
}

# Checked in order: a Polymarket market carries many tags, the first group that hits wins.
POLY_STRATA: tuple[tuple[str, frozenset[str]], ...] = (
    ("sports", frozenset({"sports", "esports", "games"})),
    ("weather", frozenset({"weather", "temperature", "climate"})),
    ("crypto", frozenset({"crypto", "bitcoin", "ethereum", "crypto-prices"})),
    (
        "economics_finance",
        frozenset({"economy", "finance", "stocks", "business", "fed", "commodities", "oil"}),
    ),
    ("politics", frozenset({"politics", "elections", "geopolitics", "world"})),
)


@dataclass(frozen=True)
class SampleRow:
    """One eligible market in the census, already stripped of everything the study ignores."""

    venue: str
    market_id: str
    category: str
    cluster_id: str
    open_ts: int
    ref_ts: int
    resolved_ts: int
    outcome: int
    volume: float


@dataclass
class DrawnMarket:
    row: SampleRow
    panel: str


def choose_days(start: date, end: date, n: int, seed: int) -> list[date]:
    """`n` distinct random days in [start, end], sorted."""
    span = (end - start).days + 1
    picks = random.Random(seed).sample(range(span), n)
    return [start + timedelta(days=i) for i in sorted(picks)]


def day_bounds(day: date) -> tuple[int, int]:
    lo = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    return lo, lo + DAY


def kalshi_cluster(event_ticker: str, stratum: str) -> str:
    """Markets that share one real-world outcome share a cluster.

    One game appears as several Kalshi events (KXNBAGAME-26DEC21NYKCLE,
    KXNBATOTAL-26DEC21NYKCLE), so for sports the cluster is the part after the series.
    """
    if stratum == "sports" and "-" in event_ticker:
        return "game:" + event_ticker.split("-", 1)[1]
    return event_ticker


_DATED_SLUG = re.compile(r"^(.*?\d{4}-\d{2}-\d{2})")


def poly_cluster(raw: dict[str, Any], stratum: str) -> str:
    """Same idea for Polymarket: '<game>-2026-12-21-more-markets' belongs to the game."""
    events = raw.get("events") or []
    event = events[0] if events else {}
    if stratum == "sports":
        hit = _DATED_SLUG.match(str(event.get("slug") or ""))
        if hit:
            return "game:" + hit.group(1)
    return str(event.get("id") or raw["id"])


def poly_stratum(raw: dict[str, Any]) -> str:
    tags = {str(t.get("slug")) for t in raw.get("tags") or []}
    for name, slugs in POLY_STRATA:
        if tags & slugs:
            return name
    return "other"


def eligibility(open_ts: int, ref_ts: int, resolved_ts: int, horizon_h: int) -> str:
    """'ok', or why this market cannot be scored `horizon_h` hours before its scheduled end.

    Everything here is knowable at the cutoff itself, so filtering on it cannot leak the
    outcome: the market had been open for an hour and had not resolved yet.
    """
    cutoff = ref_ts - horizon_h * HOUR
    if open_ts > cutoff - HOUR:
        return "opened_too_late"
    if resolved_ts <= cutoff:
        return "resolved_before_cutoff"
    return "ok"


def kalshi_row(raw: dict[str, Any], categories: dict[str, str]) -> SampleRow | str:
    """A SampleRow, or the reason the market is left out."""
    ref = k.iso_to_ts(raw.get("expected_expiration_time") or raw.get("close_time"))
    opened = k.iso_to_ts(raw.get("open_time"))
    res = k.parse_resolution(raw)
    volume = k.to_float(raw.get("volume_fp")) or 0.0
    if res is None or res.outcome is None:
        return "no_binary_outcome"
    if ref is None or opened is None or res.resolved_ts is None:
        return "missing_times"
    if volume <= 0:
        return "never_traded"
    event = str(raw.get("event_ticker") or raw["ticker"])
    stratum = KALSHI_STRATA.get(categories.get(event.split("-", 1)[0], ""), "other")
    # settlement can lag the close by hours; the price stops being a forecast at the close
    closed = k.iso_to_ts(raw.get("close_time")) or res.resolved_ts
    return SampleRow(
        venue=Venue.KALSHI.value,
        market_id=raw["ticker"],
        category=stratum,
        cluster_id=kalshi_cluster(event, stratum),
        open_ts=opened,
        ref_ts=ref,
        resolved_ts=min(closed, res.resolved_ts),
        outcome=res.outcome,
        volume=volume,
    )


def poly_row(raw: dict[str, Any]) -> SampleRow | str:
    if pm.yes_index(raw) is None:
        return "not_yes_no_market"
    market, res = pm.parse_market(raw), pm.parse_resolution(raw)
    volume = pm._to_float(raw.get("volumeNum") or raw.get("volume")) or 0.0
    if res is None or res.outcome is None:
        return "no_binary_outcome"
    if market.close_ts is None or market.open_ts is None or res.resolved_ts is None:
        return "missing_times"
    if market.yes_token_id is None:
        return "no_token_id"
    if volume <= 0:
        return "never_traded"
    stratum = poly_stratum(raw)
    return SampleRow(
        venue=Venue.POLYMARKET.value,
        market_id=market.market_id,
        category=stratum,
        cluster_id=poly_cluster(raw, stratum),
        open_ts=market.open_ts,
        ref_ts=market.close_ts,
        resolved_ts=res.resolved_ts,
        outcome=res.outcome,
        volume=volume,
    )


def _tally(item: SampleRow | str, rows: list[SampleRow], counts: Counter[str]) -> None:
    counts["listed"] += 1
    if isinstance(item, str):
        counts[item] += 1
        return
    verdicts = {
        p: eligibility(item.open_ts, item.ref_ts, item.resolved_ts, h) for p, h in PANELS_H.items()
    }
    for panel, verdict in verdicts.items():
        counts[f"{panel}:{verdict}"] += 1
    if "ok" in verdicts.values():
        rows.append(item)


def census_kalshi(
    client: KalshiClient, days: Sequence[date], categories: dict[str, str]
) -> tuple[list[SampleRow], Counter[str]]:
    """Every non-combo market that settled on `days` (combo = multi-leg parlay)."""
    rows: list[SampleRow] = []
    counts: Counter[str] = Counter()
    for day in days:
        lo, hi = day_bounds(day)
        for raw in client.iter_markets(
            status="settled",
            min_settled_ts=lo,
            max_settled_ts=hi - 1,
            page_size=1000,
            exclude_combos=True,
        ):
            _tally(kalshi_row(raw, categories), rows, counts)
        log.info(
            "kalshi census %s: %d eligible so far, %d listed", day, len(rows), counts["listed"]
        )
    return rows, counts


def census_polymarket(
    client: PolymarketClient, days: Sequence[date]
) -> tuple[list[SampleRow], Counter[str]]:
    """Every closed market whose scheduled end date falls on `days`."""
    rows: list[SampleRow] = []
    counts: Counter[str] = Counter()
    for day in days:
        lo, hi = day_bounds(day)
        for raw in client.iter_closed_by_end_date(lo, hi - 1):
            ref = pm._iso_to_ts(raw.get("endDate"))
            if ref is None or lo <= ref < hi:  # the API rounds its date filter up
                _tally(poly_row(raw), rows, counts)
        log.info(
            "polymarket census %s: %d eligible so far, %d listed", day, len(rows), counts["listed"]
        )
    return rows, counts


def draw(
    rows: Iterable[SampleRow],
    *,
    panel: str,
    clusters_per_category: int,
    markets_per_cluster: int,
    seed: int,
) -> list[SampleRow]:
    """Stratified cluster sample: random events per category, then random markets per event.

    Rows are sorted before drawing so the result depends on the seed, not on API order.
    """
    horizon = PANELS_H[panel]
    strata: dict[str, dict[str, list[SampleRow]]] = defaultdict(lambda: defaultdict(list))
    for r in {r.market_id: r for r in rows}.values():
        if eligibility(r.open_ts, r.ref_ts, r.resolved_ts, horizon) == "ok":
            strata[r.category][r.cluster_id].append(r)
    out: list[SampleRow] = []
    for category in sorted(strata):
        clusters = strata[category]
        rng = random.Random(f"{seed}:{panel}:{category}")
        names = sorted(clusters)
        for name in rng.sample(names, min(clusters_per_category, len(names))):
            members = sorted(clusters[name], key=lambda r: r.market_id)
            out.extend(rng.sample(members, min(markets_per_cluster, len(members))))
    return out


def save_census(path: Path, rows: Sequence[SampleRow], counts: Counter[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({"counts": dict(counts)}) + "\n")
        for r in rows:
            fh.write(json.dumps(asdict(r)) + "\n")


def load_census(path: Path) -> tuple[list[SampleRow], Counter[str]]:
    with path.open(encoding="utf-8") as fh:
        counts: Counter[str] = Counter(json.loads(next(fh))["counts"])
        return [SampleRow(**json.loads(line)) for line in fh], counts


# ----- price windows ------------------------------------------------------------------------


def in_any_window(ts: int, ref_ts: int) -> bool:
    """Is `ts` in the 12 hours up to one of the stored cutoffs? Later points are never kept."""
    return any(0 <= (ref_ts - h * HOUR) - ts <= WINDOW_BEFORE_CUTOFF for h in STORED_HORIZONS_H)


def candle_batches(
    refs: dict[str, int], *, max_periods: int = 9_500, max_tickers: int = 100
) -> list[list[str]]:
    """Group tickers with nearby reference times so each batch call stays under Kalshi's
    10,000-candle limit (hours in the window x number of tickers)."""
    base = max(STORED_HORIZONS_H) + WINDOW_BEFORE_CUTOFF // HOUR + 2
    batches: list[list[str]] = []
    current: list[str] = []
    first_ref = 0
    for ticker, ref in sorted(refs.items(), key=lambda kv: (kv[1], kv[0])):
        hours = (ref - first_ref) // HOUR + base
        if current and (len(current) >= max_tickers or hours * (len(current) + 1) > max_periods):
            batches.append(current)
            current = []
        if not current:
            first_ref = ref
        current.append(ticker)
    if current:
        batches.append(current)
    return batches


def fetch_kalshi_windows(client: KalshiClient, store: Store, refs: dict[str, int]) -> int:
    n = 0
    lead = max(STORED_HORIZONS_H) * HOUR + WINDOW_BEFORE_CUTOFF
    for batch in candle_batches(refs):
        lo = min(refs[t] for t in batch) - lead
        hi = max(refs[t] for t in batch) - min(STORED_HORIZONS_H) * HOUR
        points = client.get_candlesticks_batch(batch, lo, hi, 60)
        n += store.upsert_price_history(p for p in points if in_any_window(p.ts, refs[p.market_id]))
    return n


def fetch_standing_quotes(
    client: KalshiClient, store: Store, refs: dict[str, int], horizon_h: int, *, lookback_days: int
) -> int:
    """The last bid/ask candle before the cutoff, looking back up to `lookback_days`.

    Kalshi omits hours without a change, so a quiet market can have no candle in the stored
    12-hour window although its quote still stands.
    """
    n = 0
    batch_size = 9_500 // (lookback_days * 24 + 24)
    items = sorted(refs.items(), key=lambda kv: (kv[1], kv[0]))
    while items:
        first_ref = items[0][1]
        batch = [kv for kv in items[:batch_size] if kv[1] - first_ref <= DAY]
        items = items[len(batch) :]
        last_ref = batch[-1][1]
        lo = first_ref - horizon_h * HOUR - lookback_days * DAY
        points = client.get_candlesticks_batch(
            [m for m, _ in batch], lo, last_ref - horizon_h * HOUR, 60
        )
        newest: dict[tuple[str, str], PricePoint] = {}
        for p in points:
            if (
                p.source == "kalshi_candle_trade_close"
                or p.ts > refs[p.market_id] - horizon_h * HOUR
            ):
                continue
            key = (p.market_id, p.source)
            if key not in newest or p.ts > newest[key].ts:
                newest[key] = p
        n += store.upsert_price_history(newest.values())
    return n


def fetch_poly_windows(
    client: PolymarketClient, store: Store, refs: dict[str, int], tokens: dict[str, str]
) -> tuple[int, int]:
    n = errors = 0
    lead = max(STORED_HORIZONS_H) * HOUR + WINDOW_BEFORE_CUTOFF
    for i, (market_id, ref) in enumerate(sorted(refs.items())):
        try:
            points: list[PricePoint] = client.get_prices_history(
                market_id,
                tokens[market_id],
                start_ts=ref - lead,
                end_ts=ref - min(STORED_HORIZONS_H) * HOUR + 1,
                bucket_seconds=HOUR,
            )
        except HttpError as exc:
            errors += 1
            log.warning("polymarket history %s failed: %s", market_id, exc)
            continue
        n += store.upsert_price_history(p for p in points if in_any_window(p.ts, ref))
        if i % 200 == 199:
            log.info("polymarket history: %d/%d markets", i + 1, len(refs))
    return n, errors


def store_details(
    kalshi: KalshiClient,
    poly: PolymarketClient,
    store: Store,
    rows: Sequence[SampleRow],
    categories: dict[str, str],
    multipliers: dict[str, float],
) -> dict[str, str]:
    """Upsert full market records for sampled rows. Returns Polymarket YES token ids."""
    markets: list[Market] = []
    resolutions: list[Resolution] = []
    tokens: dict[str, str] = {}
    by_id = {(r.venue, r.market_id): r for r in rows}
    tickers = sorted(m for v, m in by_id if v == Venue.KALSHI.value)
    for i in range(0, len(tickers), 100):
        for raw in kalshi.get_markets_by_ticker(tickers[i : i + 100]):
            market, res = k.parse_market(raw), k.parse_resolution(raw)
            series = market.series_id or ""
            market.category = categories.get(series)
            market.fee_info = {"multiplier": multipliers.get(series, 1.0)}
            markets.append(market)
            if res is not None:
                resolutions.append(res)
    ids = sorted(m for v, m in by_id if v == Venue.POLYMARKET.value)
    for i in range(0, len(ids), 50):
        for raw in poly.get_markets_by_id(ids[i : i + 50], closed=True):
            market, res = pm.parse_market(raw), pm.parse_resolution(raw)
            markets.append(market)
            if market.yes_token_id:
                tokens[market.market_id] = market.yes_token_id
            if res is not None:
                resolutions.append(res)
    store.upsert_markets(markets)
    store.upsert_resolutions(resolutions)
    return tokens
