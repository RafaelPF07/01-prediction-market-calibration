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

## ADR-005: the forecast is the mid price, 24 hours and 7 days before the scheduled end

Date: 2026-12-22 (written and committed before any score was computed on the study sample)
Status: accepted. Decided by Claude in Rafael's absence; Rafael should confirm or change it.
Context: each market needs one price to score. The options were the mid, the last trade, or
either one with a fallback, at some horizon before the end.
Decision:
- Kalshi: mid of the hourly YES bid and ask closes (`kalshi_candle_mid`), only when the spread
  is 10 cents or less.
- Polymarket: the Data API v2 hourly series (`poly_data_prices_history`), the only history the
  venue publishes. The docs say "observed price" and do not define it. It sits on half ticks
  (0.945, 0.475) on a one-cent grid, which only a midpoint does, so it is probably a mid.
- Horizons: 24 h is the primary one, 168 h (7 days) the second.
- An as-of lookup with a 6-hour staleness limit; no fallback to another price source.
Reasons: a quote says what the market thinks at that moment, while the last trade can be hours
old and jumps between bid and ask. It is also the closest like-for-like with Polymarket's
series. 24 h is short enough to have a live price for most markets and long enough that the
result is not known; 7 days asks the harder question.
Alternatives: last trade at the horizon (kept as the robustness check, not the headline);
mid-then-last fallback (mixes two definitions in one number).
Consequences: Kalshi markets with a wide or empty book are excluded and counted. No equivalent
spread filter is possible on Polymarket because it publishes no historical bid and ask.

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

Correction, 2026-12-22: the "not very far" conclusion is wrong, see ADR-011. The request asked
for hourly buckets, which are kept for about 90 days. Three-hour buckets are kept permanently:
`bucket_seconds=10800` returned data for the November 2025 New York mayoral market. The CLOB
`/prices-history` endpoint mentioned above now answers HTTP 410 (retired).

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

Follow-up, 2026-12-22: both blind spots are fixed, test-first. The matcher now reads direction,
names (countries, states, parties, offices, capitalised words), dates and percentages. A live run
then showed more false matches, each now a regression test: Manchester City with United, football
teams with Senate races of the same state, Senate with governor, "win" with "win by 35%". It also
showed true pairs being missed because Kalshi labels a party market with the candidate's name.

## ADR-010: score a random sample, not the newest settled markets

Date: 2026-12-22
Status: accepted (Claude's decision, for Rafael to review)
Context: the October backfill took the newest 350 settled markets per venue. 300 of the 350
Kalshi rows were combinatorial parlays (`KXMVECROSSCATEGORY`) that lived for minutes, all from
one afternoon. No conclusion about "Kalshi" follows from that sample.
Decision: `pmcal build-sample` draws the study sample in four steps.
1. Six random days between 2026-11-01 and 2026-12-19 (seed 20261222): 6, 13, 14 November and
   1, 2, 4 December.
2. A full list of each day: every non-combo market Kalshi settled that day, every closed
   Polymarket market with its scheduled end that day.
3. Keep markets that have a yes/no result, traded at least once, had been open for an hour at the
   cutoff and had not resolved by then.
4. Per venue, panel and category, draw up to 100 events at random, then up to 2 markets each.
   The 24h panel and the 168h panel are drawn separately.
Alternatives: newest N (above); top N by volume (busy markets are the best calibrated ones);
every eligible market (tens of thousands of price downloads, and sport would swamp the rest).
Consequences: categories have equal event quotas, so the pooled score describes "an even mix of
categories", not the average dollar traded. Always read it next to the per-category table. Six
days is few: anything shared by a whole day (one market crash) is not captured by the intervals.
Polymarket markets between two named teams have no YES side and are left out, so its sports
sample is props, soccer "will X win" and totals rather than US moneylines.
The October data stays in the database but is not scored in the study.

## ADR-011: drop the final row of Polymarket's price history (it contains the answer)

Date: 2026-12-22
Status: accepted
Context: Data API v2 ends each response with a row whose `resolution_seconds` is 0. For a
resolved market that row holds the FINAL price, whatever end time was requested. Example: House
control 2026 (market 562802), requested up to ten days before the result: 0.915, 0.915, 1.0.
Decision: `parse_prices_history` discards rows with `resolution_seconds == 0`; a test covers it.
Hourly rows are stamped with the START of their bucket and carry the price at that moment
(checked against one-minute data on three live markets), so they do not look ahead.
Consequences: without this, any window ending at the horizon would score a perfect forecast.
The October rows were fetched with the window ending at the close, so their 24h scores did not
use it, but they are excluded anyway (ADR-010).

## ADR-012: count the horizon back from the SCHEDULED end

Date: 2026-12-22
Status: accepted (Claude's decision, for Rafael to review)
Context: "Will X happen by 31 December?" closes early only if X happens. Counting back from the
actual close therefore looks at YES markets one day before the event and at NO markets one day
before the deadline. The outcome decides which price is read, which makes a perfectly calibrated
market look as if it underprices YES.
Decision: reference time = Kalshi `expected_expiration_time`, Polymarket `endDate`. A market
already closed at the cutoff is excluded; that is known at the cutoff, so it leaks nothing.
Alternatives: actual close (biased as above); excluding all early-closing markets (conditions on
the outcome).
Consequences: markets that wait for paperwork long after the event (certified vote counts) mostly
drop out as "resolved before cutoff". Assumes the venues do not edit the scheduled time after the
fact, which cannot be checked from here.

## ADR-013: what counts as one independent observation

Date: 2026-12-22
Status: accepted (Claude's decision, for Rafael to review)
Context: one basketball game is several Kalshi events (winner, total, spread) and several
Polymarket events.
Decision: bootstrap clusters are events, and for sports the whole game (Kalshi ticker without the
series prefix; Polymarket slug up to the date). Headline intervals use 2,000 cluster resamples.
Primary inclusion rule: traded at least once. Robustness: lifetime volume of at least 1,000
(contracts on Kalshi, dollars on Polymarket, so the two filters are not the same size).
Consequences: same-day weather in two cities, or two coins in one hour, still count as separate.
A second, harsher clustering by category and day is reported as a check.

## ADR-014: Claude wrote the core modules

Date: 2026-12-22
Status: accepted
Context: CLAUDE.md section 3.1 says Rafael writes `src/pmcal/core/` so that they can explain it.
On 2026-12-22 Rafael was asked who should write the core and chose "Write it all, plus study
notes".
Decision: Claude may write and change core code. Rafael wrote the taker case of `kalshi_fee`;
Claude wrote the rest of the core in October and December 2026. README and LOG say so.
Consequences: the definition-of-done line "implemented by Rafael" is not met and stays unticked.
`docs/STUDY_NOTES.md` explains each function and lists exercises to re-implement them from memory
against the existing tests. Until that is done, do not claim to have written the core.

## ADR-015: robustness checks added after the first results

Date: 2026-12-22 Status: accepted (Claude's decision, for Rafael to review) Context: the first run
dropped 377 of 1,025 Kalshi markets at 24h. Two reasons: spreads above 10 cents, and Kalshi writing
no candle in hours without a change, which our 6-hour limit reads as stale. Decision: keep the
headline method as fixed in ADR-005. Add two checks to `pmcal study`: "standing quote" (the last
quote however old, looked up to 30 days back by `pmcal fill-quotes`) and "any spread". They are
labelled as added after seeing results. Alternatives: switching the headline to standing quotes,
which is arguably the better rule. Rejected because the change would have been made after seeing
scores. Consequences: Kalshi's 24h Brier score is 0.098 (headline, after the fix in ADR-017), 0.085
(standing quote) or 0.120 (any spread). It depends on the filter, which the write-up says.

## ADR-016: when a pair counts as the same bet, and the matcher's precision

Date: 2026-12-22 Status: accepted, but every decision was made by Claude and awaits Rafael's check
Context: strictly identical rules are rare. Cancellations, ties and odd-sized rate moves are almost
always worded differently. Decision: confirm a pair if it is the same bet in every ordinary outcome,
and write the unusual cases in its note. Reject if an ordinary outcome could split it: Kalshi pays
when a judge has left office, Polymarket when it is announced. Reject when unclear. Outcomes were
not used to decide. How it was done: rule texts were read for each family. For football, each kind
of rule text was read, the wording on 90 minutes was checked by program in every market, and club
names were read as a list. Result: 707 confirmed of 807 (88%). Resolved markets: 634 of 731. Open
markets: 73 of 76. Consequences: the precision is optimistic. The matcher was fixed on the same
resolved markets, the families were chosen because both venues list them, and football dominates
(504 of 707). Recall was not measured.

## ADR-017: bug fix, price comparisons ignored float rounding

Date: 2026-12-22
Status: accepted. Made after scores were seen; it restores the rule fixed in ADR-005.
Context: a recomputation outside this code found that the spread filter compared `ask - bid` with
0.10 exactly. In floats 0.28 - 0.18 is 0.10000000000000003, so 19 of the 91 possible whole-cent
quotes with a true 10-cent spread were rejected, although ADR-005 says "10 cents or less".
Decision: compare with a tolerance of 1e-9 and round midpoints to 6 decimals. The same fault was
found and fixed in two other places: a price of exactly 0.3, 0.6 or 0.7 fell one reliability bin too
low, and order sizes that add up to the target could be flagged as insufficient depth. Each has a
test that failed first.
Consequences, old to new:
- Kalshi 24h: 648 to 650 markets, Brier 0.09705 to 0.09802. Kalshi 168h: 443 both, 0.07652 to
  0.07649.
- Polymarket Brier scores do not change. Its reliability does, because of the bins: 0.0048 to 0.0045
  at 24h and 0.0071 to 0.0075 at 168h.
- Matched pairs: 24h unchanged. 168h: 590 to 591 pairs, difference -0.00015 to -0.00013.
- Headline longshot results and the four positive gaps: unchanged. No conclusion changes.

## ADR-018: quotes with an empty side stay in the headline, with a check beside it

Date: 2026-12-22 Status: accepted (for Rafael to review). Added after scores were seen, following an
outside check. Context: a Kalshi quote of 0 bid and 4 ask passes the 10-cent rule although nobody is
bidding. That is the case for 265 of 650 scored markets at 24h and 121 of 443 at 168h. Decision:
keep the rule of ADR-005 for the headline. `pmcal study` gains two checks. "Two-sided quote" drops
markets whose forecast is one-sided. "Two-sided or older" skips such quotes and uses an earlier
two-sided one if it is at most 6 hours old. Result: Brier 0.153 (n=385) and 0.137 (n=434) at 24h;
0.099 (n=322) and 0.098 (n=326) at 168h. The write-up uses the first check, because it changes only
the sample. The dropped markets score 0.019 and 0.016. The rise comes mainly from uncertainty and
resolution; reliability stays at about the same multiple of its chance level (24h: 1.2 to 1.1; 168h:
0.8 in both). Alternatives: making two-sided quotes the headline rule. Rejected, because it would be
chosen after seeing scores; and "nobody bids, someone asks 2 cents" is real information about an
unlikely event. Consequences: matched pairs are unaffected (4 and 3 pairs drop, same differences).
Kalshi's unmatched score should never be quoted without its filter.

## ADR-019: follow-up checks on the overpricing and longshot findings

Date: 2026-12-22
Status: accepted (Claude's decision, for Rafael to review). Post-hoc: added in a review, after all
scores were known. No headline forecast, filter or score changes.
Context: three claims rested on intervals that were too confident. The bootstrap redraws events, but
the sample is six days. A bootstrap over 5 wins cannot produce wins it has not seen. And returns were
measured at midpoints nobody can buy at.
Decision: `pmcal study` also writes `bias.csv`, `longshots_exact.csv`, `recalibration.csv` and
`overview.png`:
- YES rate minus price with one average per sampled day and a t interval (5 degrees of freedom), and
  separately for Polymarket prices that did or did not move in the 12 hours before the forecast, and
  for matched pairs. "Moved at all in the stored window" was chosen because it has no threshold to tune
  and uses nothing after the forecast.
- An exact Poisson (Garwood) interval for longshot returns. The write-up now quotes this one.
- Kalshi longshots bought at the ask of the scored quote, with the fee at that price.
- A two-parameter logistic correction fitted on five days and scored on the sixth.
Alternatives: bootstrapping six days (too narrow with so few); isotonic regression (too flexible for
this little data); splitting by lifetime volume (includes trades after the forecast).
Consequences: Polymarket's longshot loss after fees keeps its point estimate, 61%, but its interval goes
from 22%-92% to 9%-87%. Its overpricing at 24h is no longer called established: 3.8 points by day, -0.4
to 7.9. A new week of days would test it properly.
Also fixed: `import-review` stored inverted pairs as same-direction. No reviewed pair is inverted, so no
result changed.
