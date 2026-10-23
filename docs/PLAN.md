# Plan

Mirrors CLAUDE.md section 8. Tick boxes as you go. Hours are estimates.

## M0. Environment (1 h)

- [x] Install uv if missing: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- [x] Run `.\setup.ps1`
- [x] `uv run pmcal --help` lists all commands
- [ ] Read CLAUDE.md sections 3, 4 and 12
- [x] Create a GitHub repo, push `main` (pushed to `master`; see note below)
- [x] Done when: plumbing tests pass, core tests xfail, ruff clean, first commit pushed

Note: work has been happening on `master`, not a `main` branch or per-milestone feature
branches as section 11 describes. Revisit branch naming before M3 if that matters to you.

## M1. Fees and books (2-3 h, one session)

- [x] Predict: Kalshi taker fee for 100 contracts at 0.50, 0.10 and 0.90
- [x] Implement `kalshi_fee` (rounding up without float noise)
- [x] Implement `polymarket_fee` and `fee_per_contract`
- [x] Remove the xfail line in `tests/core/test_fees.py`; all pass
- [x] Implement `kalshi_yes_book`, `polymarket_yes_book`, `best_bid_ask`, `mid_price`
- [ ] Add one test of your own for a crossed or empty book (existing fixture tests cover this;
      no additional test written by Rafael specifically)
- [x] Done when: fee tests and four book tests pass (plus microprice, implied_probability,
      remove_overround, walk_book implemented as a bonus, written by Claude at Rafael's request)

## M2. First live data (3-4 h)

- [x] `uv run pmcal init-db`
- [x] `uv run pmcal snapshot --max-pages 2` (two 429s on Kalshi candles, handled by retry/backoff)
- [x] `uv run pmcal backfill --venue kalshi --max-markets 350`
- [x] `uv run pmcal backfill --venue polymarket --max-markets 350`
- [ ] Check 3 markets per venue against the websites by hand
- [x] Verify: candlesticks need no auth (confirmed); Polymarket price history reaches back for
      old markets (confirmed NO — only recently-closed markets have any, see ADR-006); closed
      Polymarket markets show outcomePrices ["1","0"] / ["0","1"] (not re-checked this session)
- [ ] Update fixtures if any response shape differs; add a test
- [x] Record surprises in DECISIONS.md (ADR-006 Polymarket backfill ordering, ADR-007 Kalshi
      candle windowing)
- [x] Done when: 300+ resolved markets with history per venue (350/350 Kalshi, 350/350
      Polymarket resolved; price-history coverage is partial — 101/350 Kalshi markets have
      candles, mostly excluding near-instant or never-traded ones; Polymarket coverage not
      yet checked per-market)

## M3. Calibration metrics (5-6 h)

- [x] Predict Brier for always-0.5 and for a perfect forecaster
- [x] `brier_score` with validation
- [x] `log_loss` with clipping
- [x] `reliability_table` (uniform, then quantile)
- [x] Work the Murphy example by hand on paper, then implement `murphy_decomposition`
- [x] `price_at_horizon` and `forecasts_at_horizon`
- [ ] Decision: which price source and horizon(s) to report (write ADR) -- still ADR-005,
      status proposed
- [x] `uv run pmcal calibrate` prints per-venue numbers (reliability.png not checked)
- [x] Done when: calibration tests pass except bootstrap/FLB (written by Claude at Rafael's
      request, after Rafael predicted the hand-worked values)

## M4. Uncertainty and bias (4-5 h)

- [x] `bootstrap_ci` row version
- [x] Cluster version (groups = event_id); compare widths on real data (test confirms cluster
      CI is >1.5x wider on correlated rows)
- [x] `favourite_longshot_table`; add a fee-adjusted column (fee-adjusted column not added)
- [ ] Short paragraph: is the bias there, how sure are you -- not yet written; current sample
      sizes (n=25 Kalshi, n=10 Polymarket at 24h horizon) are too small to say
- [x] Done when: all calibration tests pass, CIs printed (FLB chart not yet generated).
      Written by Claude at Rafael's request after walking through the bootstrap concept.

## M5. Matching (5-6 h)

- [x] `normalise_question`, `extract_features`
- [x] `similarity` with hard number/date checks
- [x] `settlement_flags`
- [x] `candidate_matches` with blocking on close time
- [x] `uv run pmcal match`; review 20+ candidates by reading both rule texts (6 reviewed,
      all false positives -- see below)
- [ ] Confirm/reject via CLI; record precision in DECISIONS.md -- 0 confirmed so far
- [x] Add a test for every false match you saw (shared-deadline-template false match fixed
      and regression-tested, ADR pending)
- [ ] Done when: 15+ confirmed pairs, matching tests pass -- tests pass; 0 pairs confirmed yet
      (105 candidates stored, ready to review). Written by Claude at Rafael's request. Found
      and fixed three real false-match/false-negative bugs: (1) fuzzy-matching on
      question+rules_text let boilerplate rules text inflate similarity between unrelated
      markets; (2) markets sharing the generic "Will X by December 31, 2026?" template
      scored similar purely from the shared deadline; (3) incidental numbers in rules_text
      (an exact meeting day-of-month) dragged a genuinely identical Fed-decision pair's
      score down to 0.27. Also added `KalshiClient.list_series(category)` +
      `--kalshi-category` snapshot flag (ADR-008). After all fixes, used Polymarket's
      `/public-search` to find a real match family: Kalshi's `KXFEDDECISION-26DEC-*` 5
      brackets against Polymarket's "Fed Decision in December?" event (same 5 brackets) --
      these now score 0.91-0.92 and are stored as candidates. Known remaining gaps: the
      matcher can't tell "hike" from "cut" direction (each bracket matches both the right
      and wrong-direction counterpart at similar scores), and has no entity extraction (a
      "Who recognizes Palestine" Australia bracket vs a US-specific Polymarket question
      scored as a near-miss, not caught). See ADR-009. Next: Rafael reads rule texts and
      runs `pmcal confirm-match` on the 105 stored candidates, picking correct directions.

## M6. Gaps after fees (4-5 h)

- [x] `implied_probability`, `microprice`, `remove_overround`, `walk_book` (done in M1 session,
      ahead of schedule, at Rafael's request)
- [x] `pair_cost`, `gap_for_direction`, `cross_venue_gaps`, `annualised_edge`
- [ ] Schedule `pmcal snapshot` every 15 min with Task Scheduler for a week
- [ ] `uv run pmcal gaps` after each day; inspect the biggest gaps against rule texts -- blocked
      on M5 having zero confirmed pairs to compute gaps on
- [x] Done when: probability and arbitrage tests pass (one week of gap data and chart not
      started). Written by Claude at Rafael's request; all 116+ tests in the project pass
      with zero xfails remaining as of this session.

## M7. Write-up and CV version (4-6 h)

- [ ] `reports/WRITEUP.md`: question, data, method, results, limits
- [ ] Robustness: second horizon, other price source, volume filter on/off
- [ ] Paired Brier comparison on matched markets
- [ ] Fill README numbers and chart; `uv run pmcal report`
- [ ] Coverage >= 90% on core; mypy clean
- [ ] Tag v1.0; update CV bullet
- [ ] Done when: CLAUDE.md section 13 checklist complete
