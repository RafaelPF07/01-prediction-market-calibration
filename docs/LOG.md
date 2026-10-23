# Work log

One entry per session, newest at the bottom. Claude Code appends a summary at the end of each
session (`/log`). Keep entries short.

Template:

```
## YYYY-MM-DD (N h)
Goal:
Done:
Learned:
Stuck on / open questions:
Next:
```

## 2026-10-21 (scaffold)
Goal: set up the repository.
Done: plumbing written and tested (HTTP client with rate limit and retries, Kalshi and
Polymarket parsers against JSON fixtures, SQLite store, collector, CLI, plots, HTML report).
Core modules stubbed with failing (xfail) tests. API facts checked against official docs.
Learned: Polymarket Gamma returns some arrays as JSON strings; V2 markets use positionIds;
Kalshi moves old settled markets to /historical.
Next: M0 then M1 (fees and books).

## 2026-10-22 to 2026-10-23 (M1 fees/books, M2 first live data)
Goal: implement kalshi_fee/polymarket_fee, the four book functions, then pull real data.
Done: Rafael implemented kalshi_fee step by step (boundary validation, taker rate, float-noise
epsilon before math.ceil for round-up-to-cent); maker/multiplier logic and polymarket_fee were
written by Claude at Rafael's explicit request after he'd finished the taker case himself.
Claude implemented the four required book functions plus microprice/implied_probability/
remove_overround/walk_book (bonus, M6 work pulled forward) at Rafael's request. Created a
GitHub remote and pushed. Ran init-db, snapshot, and backfill (350 markets/venue) against the
live Kalshi and Polymarket APIs.
Learned: Polymarket's /v2/prices-history only retains data for recently-closed markets, not
old ones (a 2020/2021 market returns empty; one closed same-day has real data) -- the
backfill was pulling oldest-closed markets first via the keyset endpoint, which has no sort
control, so it was fetching exactly the markets least likely to have history. Fixed by
switching closed-market listing to /markets with order=closedTime desc (ADR-006). Separately,
Kalshi candle backfill used a fixed 14-day hourly window regardless of a market's actual
lifetime, starving short-lived sports/esports markets (open a few hours) of any candles;
fixed by windowing to the market's own open_ts..close_ts, capped at lookback_days, with the
finest interval that stays under Kalshi's 5000-candles-per-request limit (ADR-007). Verified
both fixes against the live APIs (Polymarket: 0 -> 1,398 price points on a 350-market sample;
Kalshi: 181 -> 64,570).
Stuck on / open questions: ~250/350 Kalshi markets still have zero price history even after
the fix -- about half of those are near-instant markets (<60s lifetime, nothing could trade),
the rest appear to be genuinely untraded/illiquid. This is a real selection-by-volume issue
for M3/M4's inclusion rule, not a collection bug. Haven't hand-checked any markets against the
venues' own websites yet (M2 checklist item). Haven't re-verified the Polymarket 50/50
resolution-inference assumption this session.
Next: M2's remaining checklist items (hand-check 3 markets per venue, confirm resolution
inference), then M3 (Brier, log loss, reliability table, Murphy decomposition).
