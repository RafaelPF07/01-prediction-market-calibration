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

- [ ] Predict Brier for always-0.5 and for a perfect forecaster
- [ ] `brier_score` with validation
- [ ] `log_loss` with clipping
- [ ] `reliability_table` (uniform, then quantile)
- [ ] Work the Murphy example by hand on paper, then implement `murphy_decomposition`
- [ ] `price_at_horizon` and `forecasts_at_horizon`
- [ ] Decision: which price source and horizon(s) to report (write ADR)
- [ ] `uv run pmcal calibrate` prints per-venue numbers; reliability.png exists
- [ ] Done when: calibration tests pass except bootstrap/FLB

## M4. Uncertainty and bias (4-5 h)

- [ ] `bootstrap_ci` row version
- [ ] Cluster version (groups = event_id); compare widths on real data
- [ ] `favourite_longshot_table`; add a fee-adjusted column
- [ ] Short paragraph: is the bias there, how sure are you
- [ ] Done when: all calibration tests pass, CIs printed, FLB chart exists

## M5. Matching (5-6 h)

- [ ] `normalise_question`, `extract_features`
- [ ] `similarity` with hard number/date checks
- [ ] `settlement_flags`
- [ ] `candidate_matches` with blocking on close time
- [ ] `uv run pmcal match`; review 20+ candidates by reading both rule texts
- [ ] Confirm/reject via CLI; record precision in DECISIONS.md
- [ ] Add a test for every false match you saw
- [ ] Done when: 15+ confirmed pairs, matching tests pass

## M6. Gaps after fees (4-5 h)

- [ ] `implied_probability`, `microprice`, `remove_overround`, `walk_book`
- [ ] `pair_cost`, `gap_for_direction`, `cross_venue_gaps`, `annualised_edge`
- [ ] Schedule `pmcal snapshot` every 15 min with Task Scheduler for a week
- [ ] `uv run pmcal gaps` after each day; inspect the biggest gaps against rule texts
- [ ] Done when: probability and arbitrage tests pass, one week of gaps, chart in report

## M7. Write-up and CV version (4-6 h)

- [ ] `reports/WRITEUP.md`: question, data, method, results, limits
- [ ] Robustness: second horizon, other price source, volume filter on/off
- [ ] Paired Brier comparison on matched markets
- [ ] Fill README numbers and chart; `uv run pmcal report`
- [ ] Coverage >= 90% on core; mypy clean
- [ ] Tag v1.0; update CV bullet
- [ ] Done when: CLAUDE.md section 13 checklist complete
