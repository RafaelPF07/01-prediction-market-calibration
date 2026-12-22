# Are Kalshi and Polymarket prices good probabilities?

22 December 2026. Code and analysis written by Claude for Rafael's project; see "Who did what" at
the end. All numbers come from the commands listed there.

## Summary

A prediction-market contract pays $1 if an event happens, so its price can be read as a
probability. I scored 2,797 market prices that way, on two venues and at two horizons.

- **On the same events the two venues are equally accurate.** Across 591 matched contracts, one
  day ahead, the Brier scores are 0.1600 (Kalshi) and 0.1598 (Polymarket): a difference of
  0.0002, with a 95% interval of -0.0002 to 0.0007. Prices differ by 0.4 cents on average.
- **On different events the scores differ, but that mostly reflects which questions each venue
  lists.** The sign of the gap changes with the horizon, and Kalshi's score depends heavily on how
  one-sided quotes are treated.
- **Polymarket prices ran a little high in the random sample, but six days cannot settle it.** YES
  happened 3.6 percentage points less often than priced at 24 hours (interval 2.1 to 5.1). Treating
  each day as one observation, the interval includes zero (-0.4 to 7.9). The matched contracts show no
  sign of it. Kalshi shows no clear effect.
- **Cheap Polymarket contracts lost money.** Under 10 cents, 5 of 590 paid out against 12 implied by
  the prices: a 61% loss after fees, with an exact interval of 9% to 87%.
- **Almost no cross-venue gap survives fees.** In one snapshot of 73 open pairs, 4 of 139 priced
  directions were positive after fees. The largest was 0.39 cents per contract, and three of the
  four carry a rule difference that can lose both legs.

The main weakness: only six days, in November and December 2026.

## Question

1. Are the prices calibrated? If contracts trade at 30 cents, do about 30% pay out?
2. When an event trades on both venues, does the price gap survive fees and order-book depth?

## Data

Everything comes from public, read-only endpoints that need no account.

Taking "the newest settled markets" would be a bad sample: in an earlier version, 300 of 350 Kalshi
markets were sports parlays that lived for minutes. Instead:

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
| No usable price | 235 | 354 | 1 | 13 |
| Price older than 6 hours | 140 | 151 | 2 | 2 |
| **Scored** | **650** | **443** | **1,018** | **686** |

Kalshi loses far more because its
history includes bids and asks, which show when a quote is too wide. Polymarket publishes one price.

## Method

**Which price.** On Kalshi, the midpoint of bid and ask, if they are at most 10 cents apart. On
Polymarket, the one hourly price it publishes, which its documentation does not define. It is
probably a midpoint too, as it sits on half ticks. This choice, the horizons and the filters were
committed before any score was computed (`docs/DECISIONS.md`, ADR-005). One bug was fixed
afterwards: rounding noise had rejected some quotes exactly 10 cents apart and put some prices in
the wrong bin (ADR-017). It moved Kalshi's 24h score from 0.097 to 0.098.

**When.** 24 hours and 168 hours before the *scheduled* end. Counting from the actual end would
leak the answer: "Will X happen by December?" ends early only if X happens. The price must be the
last one at or before that moment.

**A trap.** Polymarket's price history ends with the final resolved price, whatever end time you ask
for. Left in, it would give near-perfect forecasts. It is dropped and tested for.

**Scores.** The Brier score is the mean of (price - outcome) squared: 0 is perfect, and always
saying 50% gives 0.25. Murphy's decomposition splits it into reliability (distance between prices
and frequencies, lower is better), resolution (how well prices separate events, higher is better)
and uncertainty (how hard the questions were). I used ten equal bins and never changed them.

**Uncertainty.** Markets on one event move together, so the bootstrap redraws whole events, 2,000
times. This widens the main intervals by 8% to 11% compared with redrawing single markets.
Reliability is never negative, so luck alone makes it positive. I therefore simulated the value
that perfectly calibrated prices would give; "chance" is its 95th percentile.

**Fees.** Each market's own taker fee for a 100-contract order.

## Results

### Calibration

| Horizon | Venue | Markets | Events | Brier (95% interval) | Log loss | Reliability (chance) | Resolution | Uncertainty |
| --- | --- | ---: | ---: | --- | ---: | --- | ---: | ---: |
| 24h | Kalshi | 650 | 379 | 0.098 (0.081 to 0.116) | 0.310 | 0.0056 (0.0048) | 0.101 | 0.194 |
| 24h | Polymarket | 1,018 | 571 | 0.067 (0.057 to 0.077) | 0.217 | 0.0045 (0.0031) | 0.075 | 0.137 |
| 168h | Kalshi | 443 | 291 | 0.076 (0.059 to 0.096) | 0.264 | 0.0057 (0.0070) | 0.134 | 0.205 |
| 168h | Polymarket | 686 | 433 | 0.099 (0.087 to 0.113) | 0.306 | 0.0075 (0.0047) | 0.065 | 0.156 |

![Reliability diagram, 24 hours](final/reliability_24h.png)

At 24 hours, prices remove about half of the uncertainty. Reliability is small everywhere. It is
above the chance level in three of the four rows, but that level assumes independent markets, so the
Kalshi 24h case is borderline.

Polymarket's error has a direction. YES happened less often than priced: by 3.6 points at 24 hours
(interval 2.1 to 5.1) and 5.7 points at 168 hours (3.2 to 8.0). On Kalshi the figures are 0.9
points (-1.3 to 3.3) and 0.6 points (-2.1 to 3.1), so no clear effect.

**How solid is that?** I added four checks after seeing the result (ADR-019).

- *Days as the unit.* The sample is six random days, so something that moves a whole day counts once.
  With one average per day, Polymarket's excess is 3.8 points (-0.4 to 7.9) at 24h and 7.0 (0.1 to
  13.8) at 168h. At 24h one of the six days went the other way.
- *Out of sample.* I fitted a logistic correction on five days and applied it to the sixth, in turn.
  Polymarket's Brier score went from 0.0667 to 0.0650 at 24h (change -0.0044 to +0.0012) and from
  0.0992 to 0.0975 at 168h (-0.0061 to +0.0030). It helped on 4 and 3 of the 6 days. That is not
  reliable.
- *Dead prices.* An empty book could fake a high price. But the excess is just as large where the price
  had moved in the previous 12 hours: 3.5 points (1.7 to 5.3) on 834 markets, against 4.2 (1.8 to
  6.6) on the 184 where it had not. So dead prices are not the main cause at 24h. A price can move in
  a thin book, so this does not clear thin books entirely.
- *The matched contracts.* There, YES happened 0.2 points *more* often than Polymarket's price
  (-2.2 to +2.6). In the 133 that are not football this is forced, or nearly: the pairs cover the main
  outcomes of each race or rate decision, and exactly one of them won. On the 458 football contracts alone it is also 0.2 (-2.8 to +3.3).

![Matched contracts and overpricing](final/overview.png)

Rows contain different markets, so they do not rank the venues.

### Comparing the venues

**Different markets.** Averaging category by category, Kalshi's Brier score is 0.032 higher at 24
hours (0.014 to 0.051) and 0.020 lower at 168 hours (-0.043 to 0.004). The questions differ: in
sport at 24 hours, 42% of the sampled Kalshi markets resolved YES against 17% on Polymarket.

**The same markets.** For confirmed pairs, both prices are read for the same moment (hourly data; the two
readings are within an hour of each other in 99.7% of pairs at 24h):

| Horizon | Pairs | Events | Kalshi | Polymarket | Difference (95% interval) | Mean price gap |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| 24h | 591 | 343 | 0.1600 | 0.1598 | +0.0002 (-0.0002 to 0.0007) | 0.44 cents |
| 168h | 591 | 343 | 0.1609 | 0.1611 | -0.0001 (-0.0007 to 0.0004) | 0.55 cents |

Of 634 confirmed and resolved pairs, 19 were second Polymarket matches for the same Kalshi market
and were dropped. At 24h another 23 lacked a recent price and 1 had already resolved; at 168h 24
lacked a price. No scored pair settled differently. Dropping pairs whose Kalshi quote is one-sided
removes 4 and 3 pairs and leaves both differences unchanged. The pairs are mostly football matches,
plus US Senate and governor races: famous events, where equal prices are least surprising.

### Favourite-longshot bias

At racetracks, cheap, unlikely bets lose the most per dollar. Buying every YES contract priced below
10 cents returned:

| Horizon | Venue | Contracts | Wins | Before fees | After fees (95% interval) |
| --- | --- | ---: | ---: | ---: | --- |
| 24h | Kalshi | 345 | 8 | +9% | +2% (-56% to +101%) |
| 24h | Polymarket | 590 | 5 | -60% | -61% (-87% to -9%) |
| 168h | Kalshi | 218 | 10 | +34% | +25% (-40% to +131%) |
| 168h | Polymarket | 312 | 1 | -88% | -89% (-100% to -36%) |

These intervals are exact, from the Poisson distribution of the number of wins. An earlier version
gave bootstrap intervals, such as -92% to -22% for Polymarket at 24h. With 5 wins the bootstrap is
too narrow, because it can only redraw the wins it has seen. If every Polymarket price had been right,
5 or fewer wins would have a chance of 1.3%, and 1 or fewer at 168h a chance of 0.2%. Both
calculations assume independent markets; the wins did come from different events.

![Returns by price, before and after fees](final/favourite_longshot_24h.png)

Polymarket fits that pattern. Kalshi does not, but its intervals are too wide to rule it out. The
table assumes buying at the midpoint. A real buyer pays the ask, which is twice the midpoint when there
is no bid. Kalshi publishes past asks, and at those prices its cheap contracts lost 36% at 24h (-72%
to +26%) and 22% at 168h (-63% to +43%). So a positive return at the midpoint was not money anyone
could have made. The same sum is impossible for Polymarket. (The bars in the chart are bootstrap
intervals per bucket, so read the lowest buckets with the same caution.)

Favourites above 90 cents returned between -4% and +4% after fees in all four cases. At 168h every
favourite won (59 and 22 contracts), so those intervals cannot show the chance of a loss.

### Robustness

All checks are in `reports/final/scores.csv` and `longshots.csv`. The main ones:

- **Last trade instead of midpoint (Kalshi).** 24h: 0.097 on 369 markets, close to the
  headline. At 168h only 99 markets had a recent trade: 0.135 (0.094 to 0.181).
- **Volume of at least 1,000.** Polymarket still prices YES too high, by 2.6 points at 24h (0.4 to
  4.7) and 5.2 at 168h (2.6 to 8.0). The longshot loss at 24h falls to 46% and its interval
  includes zero (-100% to +21%). At 168h it is 84% (50% to 100%).
- **One market per event.** Similar scores; both Polymarket findings remain.
- **Kalshi filters (added after seeing the first results).** Counting the last standing quote,
  however old, adds markets and gives 0.085 at 24h and 0.056 at 168h. Accepting any spread gives
  0.120 at both.
- **One-sided quotes (added after an outside check of the results).** Of the scored Kalshi markets,
  265 of 650 at 24h and 121 of 443 at 168h had no bid or no ask. All were priced at 5 cents or less,
  or 95 or more. Without them the Brier score rises to 0.153 (0.129 to 0.177) and 0.099 (0.077 to
  0.123). The sample got harder: the removed markets were easy calls, scoring 0.019 and 0.016.
  Of the 0.055 rise at 24h, 0.038 is uncertainty, 0.013 resolution and 0.004
  reliability; at 168h, of 0.023, the parts are 0.009, 0.012 and 0.002. Reliability relative to its
  chance level barely moves, so this is not evidence of worse calibration. Falling back on an older
  two-sided quote gives 0.137 (434 markets) and 0.098 (326).
- **Clustering by category and day.** Intervals widen to 0.071 to 0.133 for Kalshi and
  0.048 to 0.085 for Polymarket at 24h.

### Price gaps between the venues

A text matcher proposed 807 pairs. After comparing the rules, 707 were confirmed as the same bet and
100 rejected, a precision of 88%. This flatters the matcher: I had fixed it using errors from the
same markets.

Two checks that did not use the review itself support it. All 634 confirmed pairs that have resolved
settled the same way on both venues, while 39 of the 97 resolved rejects did not. And in all 504
football pairs the match date in Kalshi's ticker equals the date in Polymarket's question. Neither can
detect a rule difference that has not mattered yet.
At 02:36 UTC on 22 December I took both order books for the 73 open confirmed pairs and
priced buying YES on one venue and NO on the other, 100 contracts per side.

- Before fees, 6 of 139 directions cost less than the $1 payout.
- After fees, 4 did: by 0.12 to 0.39 cents per contract, or 12 to 39 cents for 100 contracts.
- The median direction lost 3.2 cents.

The best one is not free money. It buys "hike of 50+ bps" on Polymarket and NO
on "hike of more than 25 bps" on Kalshi, for the Bank of Korea's January meeting. Polymarket rounds
to the nearest 25, so after a 30-point hike **both** sides lose. Two of the other three positive
gaps have the same hole.

One snapshot cannot say how often gaps appear or how long they last.

## Limits

- **Six days.** The event intervals barely capture anything that affected a whole day. The day-level
  ones do, but from only six observations.
- **Lifetime volume is hindsight.** "Had traded" and "volume of at least 1,000" use a market's whole
  life, including trades after the forecast time. A longshot that comes alive attracts trades, so
  these filters may favour surprises. The stored data has no volume as of the forecast time.
- **An even mix of categories, not the average trade.**
- **Kalshi's score depends on the quote filter.** Two fifths of the scored 24h markets had an empty
  side. Across filters the score ranges from 0.085 to 0.153.
- **Polymarket's thin markets are invisible.** An empty book quoted at 0 and 50 cents looks
  like a 25-cent forecast. Prices that moved were just as high, so this is not the whole story.
- **"24 hours" is not identical on both venues.** Kalshi's scheduled end can be hours after the
  event, as with daily temperatures, so some outcomes were partly known at the forecast time.
- **Pairs were reviewed by Claude, not yet by Rafael.** A pair was confirmed if it is
  the same bet in every ordinary outcome; the unusual cases are noted in
  `reports/final/match_review.csv`. For football, each kind of rule text was read and the key
  wording checked by program in every market.
- **Many comparisons.** With this many bins and checks, a few odd ones are expected by chance.

## What would change these conclusions

- Rafael finding wrongly confirmed pairs.
- New days without high Polymarket YES prices.
- Polymarket bids and asks showing that the excess comes from thin books.
- A week of snapshots with frequent, larger gaps between rule-identical pairs.

## Not advice

A gap or a biased price is not a recommendation to trade.
Prediction markets carry gambling risks. In the UK the Gambling Commission treats betting on
events as licensed gambling, Polymarket is close-only and Kalshi restricts UK residents. No orders
were placed and no accounts were used.

## Reproducing the numbers

| Section | Command | Output |
| --- | --- | --- |
| Data, first table | `uv run pmcal build-sample` | printed counts |
| Calibration, comparison, longshots, robustness | `uv run pmcal study` | `reports/final/*.csv` |
| Pairs | `uv run pmcal match --settled`, `uv run pmcal match`, `uv run pmcal export-review` | `match_review.csv` |
| Gaps | `uv run pmcal snapshot-pairs`, `uv run pmcal gaps` | `gaps` table; live, so it will differ |

The README gives the full order. Venues can change old data, so a rebuild may not match exactly.

## Who did what

Claude wrote the analysis code, almost all of the core statistics, the pair review and this text, at
Rafael's request. Rafael wrote the Kalshi taker-fee formula and worked the first Brier and Murphy
examples by hand. Method decisions are in `docs/DECISIONS.md`, marked for Rafael to review.
