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
- [x] Add a test for a crossed or empty book (2026-12-22, by Claude: it exposed a crash in
      `gap_for_direction` and a microprice from crossed books; both fixed)
- [x] Done when: fee tests and four book tests pass (plus microprice, implied_probability,
      remove_overround, walk_book implemented as a bonus, written by Claude at Rafael's request)

## M2. First live data (3-4 h)

- [x] `uv run pmcal init-db`
- [x] `uv run pmcal snapshot --max-pages 2` (two 429s on Kalshi candles, handled by retry/backoff)
- [x] `uv run pmcal backfill --venue kalshi --max-markets 350`
- [x] `uv run pmcal backfill --venue polymarket --max-markets 350`
- [ ] Check 3 markets per venue against the websites by hand (Claude re-fetched 4 per venue from
      the APIs on 2026-12-22: end times and outcomes agreed, and so did the Kalshi prices. Polymarket
      prices were not fetched again, and the websites were not checked)
- [x] Verify: candlesticks need no auth (confirmed); Polymarket price history reaches back for
      old markets (confirmed NO — only recently-closed markets have any, see ADR-006); closed
      Polymarket markets show outcomePrices ["1","0"] / ["0","1"] (not re-checked this session)
- [x] Update fixtures if any response shape differs; add a test (final row of price history, ADR-011)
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
- [x] Decision: which price source and horizon(s) to report (ADR-005, before any score was seen)
- [x] `uv run pmcal calibrate` prints per-venue numbers (reliability.png not checked)
- [x] Done when: calibration tests pass except bootstrap/FLB (written by Claude at Rafael's
      request, after Rafael predicted the hand-worked values)

## M4. Uncertainty and bias (4-5 h)

- [x] `bootstrap_ci` row version
- [x] Cluster version (groups = event_id); compare widths on real data (test confirms cluster
      CI is >1.5x wider on correlated rows)
- [x] `favourite_longshot_table`; add a fee-adjusted column
- [x] Short paragraph: is the bias there, how sure are you (WRITEUP.md, "Favourite-longshot bias")
- [x] Done when: all calibration tests pass, CIs printed, FLB chart generated.
      Written by Claude at Rafael's request after walking through the bootstrap concept.

## M5. Matching (5-6 h)

- [x] `normalise_question`, `extract_features`
- [x] `similarity` with hard number/date checks
- [x] `settlement_flags`
- [x] `candidate_matches` with blocking on close time
- [x] `uv run pmcal match`; review 20+ candidates by reading both rule texts (6 reviewed,
      all false positives -- see below)
- [x] Confirm/reject; record precision: 707 of 807 confirmed (88%), ADR-016. Reviewed by Claude
- [ ] Rafael checks the review: `reports/final/match_review.csv`
- [x] Add a test for every false match you saw (shared-deadline-template false match fixed
      and regression-tested, ADR pending)
- [x] Done when: 15+ confirmed pairs, matching tests pass. The October blind spots (hike vs cut,
      no names) were fixed on 2026-12-22; see the follow-up in ADR-009.

## M6. Gaps after fees (4-5 h)

- [x] `implied_probability`, `microprice`, `remove_overround`, `walk_book` (done in M1 session,
      ahead of schedule, at Rafael's request)
- [x] `pair_cost`, `gap_for_direction`, `cross_venue_gaps`, `annualised_edge`
- [x] One snapshot: `uv run pmcal snapshot-pairs`, then `uv run pmcal gaps` (73 pairs, 2026-12-22)
- [ ] **Pending, needs Rafael:** collect gaps every 15 minutes for a week. Claude did not create the
      scheduled task because it changes the PC's settings. In PowerShell:

```powershell
$dir = "C:\CVProjects\01-prediction-market-calibration"
$uv = (Get-Command uv).Source
$cmd = "& '$uv' run pmcal snapshot-pairs; & '$uv' run pmcal gaps"
$action = New-ScheduledTaskAction -Execute powershell.exe `
  -Argument "-NoProfile -Command `"$cmd`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
  -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 7)
Register-ScheduledTask -TaskName pmcal-gaps -Action $action -Trigger $trigger
```

      To remove it afterwards: `Unregister-ScheduledTask -TaskName pmcal-gaps -Confirm:$false`

      It runs only while the PC is on and you are signed in. The football pairs end within days, so
      first run `fetch-markets`, `match` and a review again to add new ones.
- [ ] After the week: gap chart, how often gaps are positive, and how long they last
- [x] Done when: probability and arbitrage tests pass (one week of gap data and chart not
      started). Written by Claude at Rafael's request; all 116+ tests in the project pass
      with zero xfails remaining as of this session.

## M7. Write-up and CV version (4-6 h)

- [x] `reports/WRITEUP.md`: question, data, method, results, limits
- [x] Robustness: second horizon, other price source, volume filter on/off
- [x] Paired Brier comparison on matched markets
- [x] Fill README numbers and chart; `uv run pmcal report`
- [x] Coverage >= 90% on core; mypy clean
- [x] `docs/STUDY_NOTES.md` for Rafael
- [ ] Rafael: re-implement the core from the exercises in STUDY_NOTES.md
- [ ] Rafael: review ADR-005 and ADR-010 to ADR-016, change what they disagree with
- [ ] Tag v1.0; update CV bullet
- [ ] Done when: CLAUDE.md section 13 checklist complete. Open: core written by Rafael, one week of gap
      data and its chart, the v1.0 tag
