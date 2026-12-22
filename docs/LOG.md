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

## 2026-10-23 (M3, M4, M5, M6 core; two real bugs found and fixed)
Goal: finish the remaining core modules (calibration, matching, arbitrage) and verify against
real data as each one lands.
Done: Rafael predicted Brier-of-always-0.5 and the Murphy worked example by hand first; all
core/calibration.py, core/matching.py and core/arbitrage.py functions were then written by
Claude at Rafael's explicit request. All 116 tests in the project pass with zero xfails
remaining (core/fees.py and core/probability.py were finished in the prior session). Verified
`pmcal calibrate` end to end against real backfilled data (kalshi n=25 brier=0.18 CI=[0.096,
0.273]; polymarket n=10 brier=0.218).
Learned / found bugs:
  1. Fuzzy-matching markets on question+rules_text let two unrelated markets (a Fed decision,
     a Lakers/Celtics game) score 0.68 similar purely from shared rules-text boilerplate
     ("...the market resolves to Yes if..."). Fixed by scoring similarity on the question
     text only.
  2. Kalshi's unscoped open-markets listing was ~97% one combinatorial sports series
     (KXMVECROSSCATEGORY), leaving almost no room for politics/economics markets in a
     page-limited snapshot -- added KalshiClient.list_series(category) and
     `pmcal snapshot --kalshi-category Politics` (ADR-008) to fetch by category instead.
  3. After re-snapshotting 3,036 real Kalshi political markets, a live `pmcal match` run
     found 6 "matches" that were all false positives: markets sharing the generic "Will X by
     December 31, 2026?" template and the same deadline scored ~0.8 similar with zero real
     subject overlap (Supreme Court confirmation vs OpenAI IPO, etc.). The existing
     number-mismatch check didn't catch it because the shared date numbers were equal, not
     different. Fixed with a content-word-overlap check (strip template words/months/bare
     numbers, require some overlap in what's left); added the SCOTUS/OpenAI pair as a
     regression test. Re-ran live: 0 false positives, but also 0 confirmable real pairs --
     this Polymarket sample (~1,000 markets, mostly 2028 primary nominations) just doesn't
     overlap with what's open on Kalshi politics right now. Recorded as ADR-009.
Stuck on / open questions: M5 is code-complete (tests pass, two real false-match bugs fixed)
but not data-complete -- 0/0 confirmed pairs, not 15/20. M6 is blocked on M5 for the same
reason (no confirmed pairs to compute gaps on). The favourite-longshot and horizon-choice
paragraphs (M3 ADR-005, M4 bias writeup) are still unwritten -- need bigger sample sizes
first. GitHub repo work has all been on `master`, not `main` or per-milestone branches.
Next: pull a wider/differently-targeted Polymarket sample (mirroring the Kalshi category
fix) to find real cross-venue pairs, then do the actual rule-text-reading confirm/reject
step for M5; after that M6's `pmcal gaps` can run on confirmed pairs for real.

Same-day follow-up: used Polymarket's `/public-search?q=...` (no clean category filter
there, unlike Kalshi) to search for specific topics the Kalshi political sample covers.
Found a real match family -- Kalshi's `KXFEDDECISION-26DEC-*` (5 brackets: Hike >25bps/25bps,
Hold, Cut 25bps/>25bps) against Polymarket's "Fed Decision in December?" event (same 5
brackets). Fetched and stored both sets of 5 real markets; found a third matching bug along
the way -- numbers was built from question+rules_text combined, so each venue's incidental
rules-text number (exact meeting day-of-month) tanked this genuinely identical pair's score
to 0.27. Fixed (numbers now from question only), regression-tested, pair now scores
0.91-0.92. Rerunning `pmcal match` found 105 candidates total, including the 5 real Fed
pairs. Spot-checked a few others by hand: mostly more shared-template false positives, plus
one genuine near-miss (a "who recognizes Palestine" Australia bracket vs a Polymarket
US-specific question) that the matcher can't catch because MatchFeatures.entities is defined
but never populated. Also found the matcher can't distinguish "hike" from "cut" direction,
so each Fed bracket matches both its correct counterpart and the opposite-direction one at
nearly the same score. All recorded in ADR-009.
Next: read the KXFEDDECISION rule text pairs and the rest of the 105 stored candidates by
hand, confirm/reject via `pmcal confirm-match` (picking the correct direction per bracket),
then M6's `pmcal gaps` can finally run on real confirmed pairs.

## 2026-12-22 (study run, pairs reviewed, write-up; all by Claude)
Goal: finish M2 to M7. Rafael chose "Write it all, plus study notes", so Claude wrote and changed
core code in this session (ADR-014). Done:
- Fixed the matcher's hike/cut and missing-names gaps (ADR-009) and a crash on empty order books.
- Drew a random sample from six days and scored 1,668 markets at 24h (1,666 before the fix below)
  and 1,129 at 168h.
- Reviewed 807 proposed pairs: 707 confirmed, 100 rejected. Compared both venues on 591 of them.
- Took one snapshot of 73 open pairs: 4 of 139 directions positive after fees, at most 0.39 cents.
- Wrote reports/WRITEUP.md, README.md and docs/STUDY_NOTES.md.
Learned:
- Polymarket's price history ends with the final resolved price whatever end time is requested. It
  would have been look-ahead (ADR-011).
- October's claim that Polymarket keeps no old history was wrong: 3-hour buckets are kept (ADR-006).
- 300 of October's 350 Kalshi markets were parlays from one afternoon, so those scores mean little.
- Football rule texts changed during the period: recent Polymarket ones match Kalshi's more closely.
  Open questions: do Polymarket's high YES prices come partly from empty books? Is the "standing
  quote" rule better than the headline one (ADR-015)? Next, for Rafael: check match_review.csv,
  compare three markets per venue with the websites, start the week of gap collection (PLAN.md, M6),
  and work through the study-note exercises. Not done: a week of gap data, the gap chart and the
  v1.0 tag.

## 2026-12-22, later (two corrections after an outside check; by Claude)
Goal: fix what an independent recomputation of the headline scores found.
Done:
- Bug fix that restores the rule fixed in advance: float rounding had rejected some quotes exactly
  10 cents apart. Kalshi 24h goes from 648 markets and 0.0970 to 650 and 0.0980 (ADR-017). Prices on
  a bin edge and full-depth checks had the same fault.
- New check without one-sided Kalshi quotes: 0.153 at 24h and 0.099 at 168h (ADR-018). The sample
  gets harder; matched pairs do not change. Learned: compare prices with a tolerance, and ask what a
  filter lets through as well as what it stops.

## 2026-12-22, review (by Claude, on branch `review-improvements`)
Goal: a fresh look for wrong or overconfident claims.
Done:
- Reran the study: every existing table came out identical.
- Added the checks of ADR-019 and led the README with the like-for-like comparison.
- Fixed `import-review` losing the direction of inverted pairs (none exist today).
- Checked the pairs without using the review: 634 of 634 resolved confirmed pairs agree on the outcome;
  504 of 504 football pairs agree on the date.
Learned: ask what the independent unit is (here, days), and do not bootstrap five events.
Next, for Rafael: as in the previous entry, plus review ADR-019.
