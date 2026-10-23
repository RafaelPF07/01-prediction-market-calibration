# Decisions

One entry per decision that someone could reasonably have made differently. Newest at the
bottom. Template:

```
## ADR-NNN: title
Date: YYYY-MM-DD
Status: proposed | accepted | superseded by ADR-MMM
Context: what forced a choice
Decision: what we chose
Alternatives: what else was considered and why not
Consequences: what this makes easier or harder; how we would notice it was wrong
```

## ADR-001: strictly read-only, public endpoints only

Date: 2026-10-21
Status: accepted
Context: Polymarket lists the UK as close-only and Kalshi restricts UK residents. The research
questions need only public market data.
Decision: the HTTP client exposes only GET; no account, key, wallet or order endpoint is used.
A test asserts the client has no POST/PUT/PATCH/DELETE method.
Alternatives: authenticated Kalshi access for higher rate limits (not needed at 5 req/s, and
would need an account Rafael cannot open from the UK).
Consequences: no fills, so "gaps" are measured from quotes and depth, never realised P&L.

## ADR-002: SQLite (WAL) for storage

Date: 2026-10-21
Status: accepted
Context: the collector writes every few minutes while the report and notebooks read.
Decision: one SQLite file with WAL mode; pandas reads via `read_sql_query`.
Alternatives: DuckDB (faster analytics, but one writer process holds a file lock, which
clashes with a scheduled collector plus a notebook); Parquet files (no upserts).
Consequences: simple and stdlib. If analysis gets slow, export to Parquet and query with
DuckDB (stretch goal) without changing the collector.

## ADR-003: store raw venue-native books; normalise in core

Date: 2026-10-21
Status: accepted
Context: Kalshi sends YES and NO bids; Polymarket sends bids and asks per token. Converting to
one YES book is part of the study.
Decision: `book_levels` keeps the side as the venue sent it (`yes_bid`, `no_bid`, `yes_ask`).
`core/probability.py` builds the YES book.
Alternatives: normalise at ingest (loses the raw form; a bug would corrupt stored data).
Consequences: a normalisation bug can be fixed and re-run over history.

## ADR-004: timestamps as Unix seconds, prices as floats in [0, 1]

Date: 2026-10-21
Status: accepted
Context: Kalshi uses ISO strings and dollar strings; Polymarket mixes ISO strings, epoch
seconds and floats.
Decision: parsers convert everything to int Unix seconds (UTC) and float prices.
Consequences: horizon arithmetic is integer subtraction. Display code converts to datetime.

## ADR-005: (to decide in M3) which price is the forecast

Status: proposed
Options: mid at horizon; last trade at horizon; Kalshi candle trade close vs bid/ask close;
Polymarket price history (which the docs do not define precisely as mid or last).
Decide with data from M2 and write the reasoning here.

## ADR-006: backfill closed Polymarket markets newest-first

Date: 2026-10-23
Status: accepted
Context: M2 backfill (100 closed markets via `iter_markets(closed=True)`, which hit
`/markets/keyset`) returned 100 resolutions but 0 price points. Checked by hand: Polymarket's
`/v2/prices-history` returns `{"data": []}` for a token from a market closed in 2020/2021, but
real bucketed prices for a token from a market closed the same day. `/markets/keyset` has no
sort control and returns closed markets oldest-first, so the collector was systematically
fetching the markets least likely to have any usable price history. This answers the
"unverified: how far back does Polymarket price history go" item in CLAUDE.md section 6.2:
not very far — effectively only recently-closed markets are safe to backfill for history.
Decision: for `closed=True`, `PolymarketClient.iter_markets` now calls `/markets` (not
`/markets/keyset`) with `order=closedTime&ascending=false`, paginated via `offset` (which the
keyset endpoint rejects but `/markets` accepts). Open-market listing (`closed=False`) is
unchanged and still uses the keyset endpoint.
Alternatives: keep keyset order and filter out empty-history markets afterward (simpler code,
wastes most of every backfill batch on markets that can never score); request raw Gamma
`outcomePrices` as a last-resort single-point "forecast" for old markets instead of a real
price history (loses the whole point of scoring at a fixed horizon before close).
Consequences: resolved-market sample is now biased toward recent markets, which also biases
toward categories/venues currently popular on Polymarket. State this as a limitation in
WRITEUP.md. If deeper history is ever needed, the CLOB `/prices-history` endpoint (different
from Data API v2) might retain more depth per market — unverified, would need its own check.

## ADR-007: Kalshi candle window is market lifetime, not a fixed lookback

Date: 2026-10-23
Status: accepted
Context: `backfill --venue kalshi --max-markets 350` returned 350 resolutions but only 181
price points, and checking the database showed 786/850 stored Kalshi markets had zero price
history. Most of those are short-lived sports/esports markets (e.g. `KXISLGAME-...`,
`KXCS2MAP-...`) that trade for a couple of hours total. The collector was requesting **hourly**
candles over a fixed **14-day** lookback window regardless of how long the market actually
ran, so almost every hourly bucket for a 2-hour-lived market had no trade in it. Tried fixing
by requesting 1-minute candles over the full 14-day window instead; Kalshi's API rejected it
with `"max candlesticks: 5000"` (14 days of 1-min bars = 20,160 bars).
Decision: `backfill_kalshi_resolved` now windows candles to the market's own lifetime
(`open_ts` to `close_ts`), capped at `lookback_days`, and picks the finest interval (1, 60 or
1440 minutes — Kalshi's only documented options) that keeps the request under the
5000-candle cap for that window. The `period_interval` parameter was removed since the
interval is now derived, not chosen by the caller.
Alternatives: keep a fixed window and accept the data gap, filtering sparse markets out later
by a volume/liquidity rule (defers the fix to M3/M4 inclusion-rule work, but then "inclusion
rule" would really be masking a collection bug, not a real methodology choice); always use
1-minute candles and cap the window instead of the interval (would silently truncate long
political/economic markets to their last ~3.5 days only, losing most of their real history).
Consequences: short-lived markets now get real price history; long-running markets (politics,
weather series) still get at most `lookback_days` of hourly-or-coarser history, same as
before. Worth re-checking market-category mix after a larger backfill to confirm the fix
actually improved coverage, not just moved where the gap sits.

## ADR-008: fetch Kalshi open markets by series/category, not the unscoped listing

Date: 2026-10-23
Status: accepted
Context: M5 matching needs comparable live events on both venues. The unscoped `/markets`
listing (used by `snapshot_kalshi`) can be dominated by one huge series: a snapshot of ~2,700
Kalshi open markets was 97% a single combinatorial sports series
(`KXMVECROSSCATEGORY`), leaving almost no room for politics/economics markets that might
have a genuine Polymarket twin. Paging further just pulls more of the same series. Found
`GET /series?category=...` (public, no auth needed, verified by hand) which lists every
series in a category in one response (the `limit` param appears to be ignored -- passing
`limit=5` still returned 2,284 series for no category filter). This endpoint is not one of
the ones CLAUDE.md section 6.1 had already checked.
Decision: added `KalshiClient.list_series(category)` and an optional `series_tickers`
parameter on `snapshot_kalshi` that fetches each series' open markets individually via the
existing `series_ticker` filter on `/markets`, instead of one unscoped call. Wired into the
CLI as `pmcal snapshot --kalshi-category Politics`.
Alternatives: keep paging the unscoped listing and hope a wide enough snapshot eventually
includes the categories we want (wasteful -- would need to page through the dominant series
entirely first); call `/events` or search endpoints instead (not confirmed to support
category filtering as directly).
Consequences: one API call per series in the category instead of one call per page, which is
slower for categories with many series (Politics alone has enough series that a 3-page-per-
series fetch took several minutes) -- worth adding a per-series page cap or a shorter series
list (e.g. only series with recent activity) if this is used routinely rather than for one-off
matching research.

## ADR-009: M5 matching precision -- real Fed-decision pairs found, still 0 confirmed

Date: 2026-10-23
Status: proposed (0 pairs confirmed yet -- confirming is Rafael's manual step)
Context: M5's done-criterion is 15+ confirmed pairs out of 20+ reviewed. A first live
`pmcal match --min-score 0.75` against 3,036 Kalshi political markets (ADR-008) and ~1,000
generic Polymarket open markets found 0 candidates: the Polymarket sample happened to be
dominated by 2028 presidential-nomination markets with no Kalshi counterpart present.
Targeted search (Gamma `/public-search?q=...` for specific topics the Kalshi sample covers,
since Polymarket has no clean category filter like Kalshi's `/series?category=`) found a
genuine match family: Kalshi's `KXFEDDECISION-26DEC-*` brackets (Hike >25bps / Hike 25bps /
Hold / Cut 25bps / Cut >25bps) against Polymarket's "Fed Decision in December?" event, which
has the identical five brackets. Fetched and stored both sets of 5 markets, reran
`pmcal match`: found the correct pairs at 0.92/0.91 similarity -- but also found a second
matching bug along the way (see the matching.py commit after this one): rules_text brings in
incidental numbers (an exact meeting day-of-month) that differ between venues' wording even
for a genuinely identical bet, which had been dragging the real Fed pair's score down to 0.27
before the fix.
Known limitation surfaced while spot-checking the wider candidate list: the matcher cannot
tell "hike" from "cut" (no directional keyword extraction, only magnitude), so each Kalshi
Fed bracket matched BOTH the correct Polymarket bracket and the opposite-direction one at
nearly the same score -- a human has to pick the right one. Also found a near-miss, not a
clean false positive: "Who will recognize Palestine?" (Kalshi, an Australia bracket) vs
"Will the US recognize Palestine before 2027?" (Polymarket) -- same topic, different country.
`MatchFeatures.entities` is defined but never populated, so the matcher has no way to catch
a country/entity mismatch; this is a known gap, not a new bug to fix now.
Decision: record the real finding and the remaining limitations honestly. The Fed-decision
pairs are the first strong, code-and-eyeball-verified candidates this project has found; they
are stored as `status=candidate` in the `matches` table, ready for Rafael to review the rule
texts and run `pmcal confirm-match` himself, picking the correct direction for each bracket.
Consequences: M5 is closer to done but still not at 15 confirmed pairs. The directional
(hike/cut) and entity (country) blind spots are real, bounded limitations of a regex/fuzzy
matcher -- exactly why CLAUDE.md requires human confirmation before any gap is computed, not
scope to try to close with more regex. Next session: confirm/reject the Fed pairs and the
rest of the current 105 candidates, and consider adding a small direction-keyword or
entity-keyword check only if false positives from this specific pattern keep recurring.
