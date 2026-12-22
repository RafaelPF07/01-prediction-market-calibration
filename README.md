# Prediction-market calibration

How accurate are prediction-market prices as probabilities, and does the same event trade at
different prices on two venues after fees? This project scores public Kalshi and Polymarket data
with proper scoring rules. It is read-only: no orders, no accounts, no API keys.

**Full write-up:** [reports/WRITEUP.md](reports/WRITEUP.md)

## What I found

**On the same events, the two venues are equally accurate.** For 591 contracts listed on both, read at
the same time a day ahead, the Brier scores (mean squared error, lower is better) are 0.1600 on Kalshi
and 0.1598 on Polymarket. The difference is 0.0002 (95% interval -0.0002 to 0.0007), because the
prices themselves differ by only 0.4 cents on average.

![Left: both venues' prices match outcomes equally well on the same contracts. Right: YES looks overpriced in the random Polymarket sample but not in matched pairs.](reports/final/overview.png)

- **Polymarket's YES prices looked too high in a random sample, but this is not settled.** YES happened
  3.6 points less often than priced (2.1 to 5.1). Counting each of the six sampled days as one
  observation, the interval includes zero (-0.4 to 7.9). Correcting for it did not reliably improve
  days the correction had not seen, and there is no sign of it on the matched contracts.
- **Cheap Polymarket contracts lost money.** Under 10 cents, 5 of 590 paid out where prices implied 12:
  a 61% loss after fees. With so few wins, the exact interval is a loss of 9% to 87%.
- **Almost no price gap survives fees.** In one snapshot of 73 open pairs, 4 of 139 directions were
  positive, by at most 0.39 cents per contract. Three of the four carry a rule difference that can lose
  both legs.

### All markets, not only matched ones

A random sample from six days in November and December 2026. **These rows contain different markets, so
they do not rank the venues.**

| Horizon | Venue | Markets | Brier (95% interval) | Log loss | Reliability | Resolution |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 24h | Kalshi | 650 | 0.098 (0.081 to 0.116) | 0.310 | 0.0056 | 0.101 |
| 24h | Polymarket | 1,018 | 0.067 (0.057 to 0.077) | 0.217 | 0.0045 | 0.075 |
| 168h | Kalshi | 443 | 0.076 (0.059 to 0.096) | 0.264 | 0.0057 | 0.134 |
| 168h | Polymarket | 686 | 0.099 (0.087 to 0.113) | 0.306 | 0.0075 | 0.065 |

## Method in short

- Forecast: the last midpoint at or before the horizon, at most 6 hours old. Kalshi quotes wider than
  10 cents are excluded. Polymarket publishes one undocumented price, probably a midpoint.
- The horizon counts back from the *scheduled* end, because the actual end depends on the outcome.
- Intervals: bootstrap over events, 2,000 draws. Fees: each market's own taker fee, 100 contracts.
- Pairs: proposed by a text matcher, then decided by comparing the rules. 707 of 807 were confirmed.
  Claude did this review; Rafael's own check is still to come. All 634 confirmed pairs that have
  resolved settled the same way on both venues; 39 of 97 rejected ones did not.

## Limits

- Kalshi's score depends on the quote filter. Of its scored markets, 265 of 650 at 24h and 121 of 443
  at 168h had no bid or no ask. All were priced at 5 cents or less, or 95 or more: easy calls. Leaving them out
  raises the Brier score to 0.153 and 0.099, because the remaining sample is harder. That is not
  evidence of worse calibration, and the matched-pair result does not change.
- Six days, and an even mix of categories instead of the average trade.
- Polymarket has no historical bids and asks, so prices from nearly empty books cannot be removed.
- Longshot results rest on very few wins, and use midpoints. Paying the ask, as a buyer must, turns
  Kalshi's +2% on cheap contracts into -36% (-72% to +26%). Polymarket publishes no past asks.
- The day-level interval, exact interval and out-of-sample correction were added after the first
  results were known (ADR-019).
- The gap numbers are one snapshot. A week of collection has not been run.

## Run it (Windows PowerShell)

```powershell
.\setup.ps1
uv run pytest                  # no network needed
uv run pmcal init-db
uv run pmcal build-sample      # lists six full days and downloads prices: slow, can be resumed
uv run pmcal fill-quotes
uv run pmcal study             # tables and charts in reports/final/
uv run pmcal report            # reports/index.html
```

For the matched pairs, before `study`:

```powershell
uv run pmcal fetch-markets --settled --start 2026-11-01 --end 2026-12-21 `
  --kalshi-series "SENATE??,GOVPARTY??,KXFEDDECISION,KXEPLGAME,KXUCLGAME,KXLALIGAGAME,KXBUNDESLIGAGAME,KXLIGUE1GAME" `
  --poly-tags "midterms,fed,epl,ucl,la-liga,bundesliga,ligue-1" `
  --question "win on \d{4}|win the .*(senate|governor)|interest rates"
uv run pmcal match --settled   # proposes pairs
uv run pmcal import-review     # loads the reviewed decisions from reports/final/match_review.csv
uv run pmcal backfill-pairs
```

For gaps today: `uv run pmcal snapshot-pairs`, then `uv run pmcal gaps`. To collect a week of them, see
[docs/PLAN.md](docs/PLAN.md), M6. Venues can change or remove old data, so a rebuild may differ slightly.

## Who wrote it

This is Rafael's project. They wrote the Kalshi taker-fee formula. Claude wrote the rest of the code
and the write-up at Rafael's request. [docs/STUDY_NOTES.md](docs/STUDY_NOTES.md) explains every core
function, with exercises. Method decisions are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Not advice

These are past measurements, not trading recommendations. Prediction markets carry gambling-related
risks, and in the UK the Gambling Commission treats event betting as licensed gambling. Polymarket is
close-only in the UK and Kalshi restricts UK residents.

## Stack

Python 3.11+, httpx, SQLite, pandas, NumPy, matplotlib, Typer, pytest, ruff, mypy, uv.
