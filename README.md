# Prediction-market calibration

How accurate are prediction-market prices as probabilities? This project collects public,
read-only data from Kalshi and Polymarket, scores resolved markets with proper scoring rules,
and measures how often the same event trades at different prices on the two venues after fees.

**Status:** in progress. Numbers below are placeholders until the study runs.

## Results

| Venue | Resolved markets | Brier (95% CI) | Log loss | Reliability | Resolution |
| --- | --- | --- | --- | --- | --- |
| Kalshi | `[N]` | `[0.xxx] ([lo], [hi])` | `[x.xx]` | `[x.xxxx]` | `[x.xxxx]` |
| Polymarket | `[N]` | `[0.xxx] ([lo], [hi])` | `[x.xx]` | `[x.xxxx]` | `[x.xxxx]` |

- Favourite-longshot bias: contracts priced under `[x]` cents returned `[-y]%` per dollar.
- Cross-venue gaps: `[k]` confirmed equivalent pairs; `[m]%` of snapshots showed a positive
  edge after fees, median `[z]` cents, mostly on pairs with settlement-rule differences.

Charts: `reports/figures/reliability.png`, `reports/figures/favourite_longshot.png`.
Dashboard: `reports/index.html`.

## What it does

1. Collects market listings, top-of-book quotes and order books on a schedule (SQLite).
2. Backfills resolved markets with outcomes and hourly price history.
3. Scores each venue at a fixed horizon before close (Brier, log loss, Murphy decomposition,
   reliability curves, bootstrap confidence intervals clustered by event).
4. Matches equivalent contracts across venues, flags rule differences, and logs gaps net of
   each venue's published fees and order-book depth.

## Method notes

- Forecast = mid price (falls back to last trade) at a fixed horizon before close, with no
  look-ahead and a staleness limit.
- Fees follow the Kalshi fee schedule (July 2026) and Polymarket's per-market `feeSchedule`.
- Matches are confirmed by hand after reading both rule texts.

## Run it (Windows PowerShell)

```powershell
.\setup.ps1
uv run pmcal init-db
uv run pmcal backfill --max-markets 300
uv run pmcal calibrate --horizon-hours 24
uv run pmcal report
```

## Scope and limits

Read-only research. No orders, no accounts, no API keys. Polymarket lists the UK as
close-only and Kalshi restricts UK residents, so nothing here is a trading recommendation.

## Stack

Python 3.11+, httpx, SQLite, pandas, NumPy, matplotlib, Typer, pytest, ruff, mypy, uv.
