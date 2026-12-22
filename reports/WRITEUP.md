# Are Kalshi and Polymarket prices good probabilities?

22 December 2026. Code and analysis written by Claude for Rafael's project; see "Who did what" at
the end. All numbers come from the commands listed there.

## Summary

A prediction-market contract pays $1 if an event happens, so its price can be read as a
probability. I scored 2,795 market prices that way, on two venues and at two horizons.

- **On the same events the two venues are equally accurate.** Across 591 matched contracts, one
  day ahead, the Brier scores are 0.1600 (Kalshi) and 0.1598 (Polymarket). The difference is
  0.0002, with a 95% interval of -0.0002 to 0.0007. Their prices differ by 0.4 cents on average.
- **On different events the scores differ, but that mostly reflects which questions each venue
  lists.** The sign of the gap changes with the horizon.
- **Polymarket prices run a little high.** YES happened 3.6 percentage points less often than
  priced at 24 hours (interval 2.1 to 5.1). Its contracts under 10 cents lost 60% before fees.
  Kalshi shows neither effect clearly.
- **Almost no cross-venue gap survives fees.** In one snapshot of 73 open pairs, 4 of 139 priced
  directions were positive after fees. The largest was 0.39 cents per contract, and three of the
  four carry a rule difference that can lose both legs.

The main weakness is the sample: six days in November and December 2026.

## Question

1. How well calibrated are the prices? If contracts trade at 30 cents, do about 30% pay out?
2. When the same event trades on both venues, does the price gap survive fees and order-book
   depth?

## Data

Everything comes from public endpoints that need no account. The program can only read.

"The newest settled markets" would be a bad sample. An earlier version of this project did that,
and 300 of its 350 Kalshi markets were sports parlays that lived for a few minutes. Instead:

1. Six days between 1 November and 19 December were drawn at random with a fixed seed: 6, 13 and
   14 November and 1, 2 and 4 December.
2. Every market that settled (Kalshi) or was scheduled to end (Polymarket) on those days was listed.
3. A market was eligible if it had a yes/no result, had traded, had been open for at least an hour
   at the forecast time and had not already resolved by then.
4. For each venue, horizon and category, up to 100 events were drawn, then up to two markets each.

What each filter removed, before drawing:

| | Kalshi 24h | Kalshi 168h | Polymarket 24h | Polymarket 168h |
| --- | ---: | ---: | ---: | ---: |
| Listed (no parlays) | 630,290 | 630,290 | 160,600 | 160,600 |
| Two named sides, no YES | - | - | 88,959 | 88,959 |
| Never traded | 454,834 | 454,834 | 42,890 | 42,890 |
| No yes/no outcome | 2,499 | 2,499 | 198 | 198 |
| Opened too late | 104,957 | 161,161 | 6,874 | 19,972 |
| Resolved before the forecast time | 6,448 | 5,374 | 2,720 | 1,302 |
| **Eligible** | **61,552** | **6,422** | **18,959** | **7,279** |
| **Drawn** | **1,025** | **948** | **1,021** | **701** |

And after downloading prices for the drawn markets:

| | Kalshi 24h | Kalshi 168h | Polymarket 24h | Polymarket 168h |
| --- | ---: | ---: | ---: | ---: |
| No usable price | 239 | 356 | 1 | 13 |
| Price older than 6 hours | 138 | 149 | 2 | 2 |
| **Scored** | **648** | **443** | **1,018** | **686** |

That is 1,666 markets at 24 hours and 1,129 at 168 hours. Kalshi loses far more because its
history includes bids and asks, so I can see when a quote is too wide to mean anything.
Polymarket publishes a single price and hides that problem.

## Method

**Which price.** On Kalshi, the midpoint of bid and ask, if they are at most 10 cents apart. On
Polymarket, the one hourly price it publishes, which its documentation does not define. It sits on
half ticks, so it is probably a midpoint too. This choice, the horizons and the filters were
committed to the repository before any score was computed (`docs/DECISIONS.md`, ADR-005).

**When.** 24 hours and 168 hours before the *scheduled* end. Counting from the actual end would
leak the answer: "Will X happen by December?" ends early only if X happens. The price must be the
last one at or before that moment.

**A trap.** Polymarket's price history ends with a row holding the final resolved price, whatever
end time you ask for. Left in, it would have produced near-perfect forecasts. It is dropped and
tested for.

**Scores.** The Brier score is the mean of (price - outcome) squared: 0 is perfect, and always
saying 50% gives 0.25. Murphy's decomposition splits it into reliability (distance between prices
and frequencies, lower is better), resolution (how well prices separate events, higher is better)
and uncertainty (how hard the questions were). I used ten equal bins and never changed them.

**Uncertainty.** Markets on one event move together, so the bootstrap redraws whole events, 2,000
times. This widens the main intervals by 9% to 11% compared with redrawing single markets.
Reliability is never negative, so luck alone makes it positive. I therefore simulated the value
that perfectly calibrated prices would give and report its 95th percentile as "chance".

**Fees.** Each market's own taker fee for a 100-contract order.

## Results

### Calibration

| Horizon | Venue | Markets | Events | Brier (95% interval) | Log loss | Reliability (chance) | Resolution | Uncertainty |
| --- | --- | ---: | ---: | --- | ---: | --- | ---: | ---: |
| 24h | Kalshi | 648 | 378 | 0.097 (0.080 to 0.114) | 0.307 | 0.0057 (0.0049) | 0.101 | 0.193 |
| 24h | Polymarket | 1,018 | 571 | 0.067 (0.057 to 0.077) | 0.217 | 0.0048 (0.0030) | 0.075 | 0.137 |
| 168h | Kalshi | 443 | 291 | 0.077 (0.059 to 0.096) | 0.264 | 0.0057 (0.0070) | 0.134 | 0.206 |
| 168h | Polymarket | 686 | 433 | 0.099 (0.087 to 0.113) | 0.306 | 0.0071 (0.0047) | 0.063 | 0.156 |

![Reliability diagram, 24 hours](final/reliability_24h.png)

Both venues are useful forecasters: at 24 hours, prices remove about half of the uncertainty.
Reliability is small everywhere. It is above the chance level in three of the four rows, but that
level assumes independent markets, so the Kalshi 24h case is borderline.

Polymarket's error has a direction. YES happened less often than priced: by 3.6 points at 24 hours
(interval 2.1 to 5.1) and 5.7 points at 168 hours (3.2 to 8.0). On Kalshi the figures are 1.1
points (-1.2 to 3.4) and 0.6 points (-2.1 to 3.1), so no clear effect.

Do not compare the rows to rank the venues. The 24h and 168h rows contain different markets, and so
do the Kalshi and Polymarket rows.

### Comparing the venues

**Different markets.** Averaging category by category, Kalshi's Brier score is 0.030 higher at 24
hours (0.013 to 0.049) and 0.020 lower at 168 hours (-0.043 to 0.004). One venue cannot be both
better and worse at forecasting; the questions differ. In sport at 24 hours, for example, 41% of
the sampled Kalshi markets resolved YES against 17% on Polymarket.

**The same markets.** For confirmed pairs, both prices are read at the same moment:

| Horizon | Pairs | Events | Kalshi | Polymarket | Difference (95% interval) | Mean price gap |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| 24h | 591 | 343 | 0.1600 | 0.1598 | +0.0002 (-0.0002 to 0.0007) | 0.44 cents |
| 168h | 590 | 342 | 0.1608 | 0.1610 | -0.0002 (-0.0007 to 0.0004) | 0.55 cents |

Of 634 confirmed and resolved pairs, 19 were second Polymarket matches for the same Kalshi market
and were dropped. At 24h another 23 lacked a recent price and 1 had already resolved; at 168h 25
lacked a price. No scored pair settled differently on the two venues. The pairs are mostly football matches, plus US
Senate and governor races: widely followed events, where equal prices are least surprising.

### Favourite-longshot bias

The classic finding at racetracks is that cheap, unlikely bets lose the most per dollar. Buying
every YES contract priced below 10 cents returned:

| Horizon | Venue | Contracts | Wins | Before fees | After fees (95% interval) |
| --- | --- | ---: | ---: | ---: | --- |
| 24h | Kalshi | 345 | 8 | +9% | +2% (-62% to +79%) |
| 24h | Polymarket | 590 | 5 | -60% | -61% (-92% to -22%) |
| 168h | Kalshi | 218 | 10 | +34% | +25% (-46% to +103%) |
| 168h | Polymarket | 312 | 1 | -88% | -89% (-100% to -63%) |

![Returns by price, before and after fees](final/favourite_longshot_24h.png)

Polymarket fits the classic pattern. Kalshi does not show it here, but its intervals are so wide
that a sizeable bias cannot be ruled out. These results rest on very few wins. They also assume
buying at the midpoint, when a real buyer pays the ask.

Favourites above 90 cents returned between -4% and +4% after fees in all four cases. The two
positive 168h figures come from samples in which every favourite won (59 and 22 contracts), so
their intervals cannot show the chance of a loss.

### Robustness

Every check that was run is in `reports/final/scores.csv` and `longshots.csv`. The important ones:

- **Last trade instead of midpoint (Kalshi).** 24h: 0.097, unchanged, on 369 markets. At 168h only
  99 markets had a recent trade, and the score is 0.135 (0.094 to 0.181).
- **Volume of at least 1,000.** Polymarket still prices YES too high, by 2.6 points at 24h (0.4 to
  4.7) and 5.2 at 168h (2.6 to 8.0). The longshot loss at 24h falls to 46% and its interval now
  includes zero (-100% to +21%). At 168h it stays at 84% (50% to 100%).
- **One market per event.** Similar scores; both Polymarket findings remain.
- **Kalshi filters (added after seeing the first results).** Kalshi records nothing in hours
  without a change. Counting its last standing quote however old adds markets and gives 0.085 at
  24h and 0.056 at 168h. Accepting any spread gives 0.120 at both. So Kalshi's score depends
  heavily on the filter, another reason not to rank the venues on unmatched markets.
- **Clustering by category and day.** Intervals become wider: 0.070 to 0.132 for Kalshi and 0.048
  to 0.085 for Polymarket at 24h.

### Price gaps between the venues

A text matcher proposed 807 pairs. After comparing the rules, 707 were confirmed as the same bet and
100 rejected, a precision of 88%. This flatters the matcher: I had fixed it using errors
from the same resolved markets, and a few repetitive families dominate.

At 02:36 to 02:38 UTC on 22 December I took both order books for the 73 confirmed pairs that were
still open, and priced buying YES on one venue and NO on the other, 100 contracts per side.

- Before fees, 6 of 139 directions cost less than the $1 they pay out.
- After fees, 4 did: by 0.12 to 0.39 cents per contract, or 12 to 39 cents for 100 contracts.
- The median direction lost 3.2 cents.

The best one shows why such a gap is not free money. It buys "hike of 50+ bps" on Polymarket and NO
on "hike of more than 25 bps" on Kalshi, for the Bank of Korea's January meeting. Polymarket rounds
to the nearest 25, so after a 30-point hike **both** sides lose. Two of the other three positive
gaps have the same hole.

This is one snapshot. It says nothing about how often gaps appear or how long they last.

## Limits

- **Six days.** Anything that affected a whole day is barely captured by the intervals. One week
  of elections or one market crash could move these numbers.
- **An even mix of categories, not the average trade.** Pooled scores depend on that choice.
- **Polymarket's thin markets are invisible.** Without bids and asks, an empty book quoted at 0 and
  50 cents looks like a 25-cent forecast. This could cause part of its high prices. The volume
  filter helps but does not settle it.
- **"24 hours" is not identical on both venues.** Kalshi's scheduled end can be hours after the
  event: a market on Chicago's temperature on 1 December was scheduled to end at 20:00 UTC the
  next day. Some outcomes were partly known at the forecast time.
- **Pairs were reviewed by Claude, not yet by Rafael.** Strictly identical rules are rare. A pair
  was confirmed if it is the same bet in every ordinary outcome; the unusual cases are noted in
  `reports/final/match_review.csv`. For the football games, each kind of rule text was read and
  the key wording was then checked by program in every market.
- **Many comparisons.** Ten bins, two venues, two horizons and several checks: a few odd bins are
  expected by chance.

## What would change these conclusions

- Rafael finding wrongly confirmed pairs, especially any with large price gaps.
- A new sample of days in which Polymarket's YES prices are not too high.
- Historical Polymarket bids and asks showing that the excess comes from empty books.
- A week of regular order-book snapshots with frequent, larger gaps between rule-identical pairs.

## Not advice

This describes past measurements. A gap or a biased price is not a recommendation to trade.
Prediction markets carry the risks of gambling. In the UK the Gambling Commission treats betting on
events as licensed gambling, Polymarket is close-only and Kalshi restricts UK residents. No orders
were placed and no accounts were used.

## Reproducing the numbers

| Section | Command | Output |
| --- | --- | --- |
| Data, first table | `uv run pmcal build-sample` | printed counts |
| Calibration, comparison, longshots, robustness | `uv run pmcal study` | `reports/final/*.csv` |
| Pairs | `uv run pmcal match --settled`, `uv run pmcal match`, `uv run pmcal export-review` | `match_review.csv` |
| Gaps | `uv run pmcal snapshot-pairs`, `uv run pmcal gaps` | `gaps` table; live, so it will differ |

The README gives the full order. Venues can change or remove old data, so a rebuild may not match
exactly.

## Who did what

Claude wrote the analysis code, almost all of the core statistics, the pair review and this text, at
Rafael's request. Rafael wrote the Kalshi taker-fee formula and worked the first Brier and Murphy
examples by hand. Method decisions are in `docs/DECISIONS.md`, marked for Rafael to review.
