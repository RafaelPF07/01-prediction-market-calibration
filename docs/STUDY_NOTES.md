# Study notes

For Rafael, before talking about this project in an interview. Claude wrote most of
`src/pmcal/core/` (ADR-014), so the project is only yours to claim once you can explain and rebuild
it.

How to use this: read one section, close it, explain the function aloud, then do its exercise at the
end. Every worked number below was produced by running the function.

Contents: 1 Fees. 2 Books and prices. 3 Scores. 4 Uncertainty. 5 Choosing the forecast. 6 Matching.
7 Gaps. 8 Interview questions. 9 Exercises.

---

## 1. Fees (`core/fees.py`)

### `kalshi_fee(price, contracts, maker, multiplier, round_to)`

- **What:** total fee in dollars for one order: `multiplier * 0.07 * C * P * (1 - P)`, rounded up to
  the next cent. Makers (resting orders) use 0.0175 and a default multiplier of 0.
- **Why this way:** `P(1 - P)` is the variance of a yes/no outcome, so the fee is largest where the
  result is least certain. The `- 1e-9` before `ceil` stops floating-point noise turning exactly
  $1.75 into $1.76. The real schedule rounds more finely; rounding up to a cent is the cautious
  choice.
- **Worked number:** 100 contracts at $0.30: 0.07 * 100 * 0.3 * 0.7 = $1.47. One contract at $0.50:
  $0.0175 rounds up to $0.02.
- **Follow-up:** *Why do small orders pay more per contract?* The rounding is per order. One
  contract at 50 cents pays 2 cents; in an order of 100 each pays 1.75.

### `polymarket_fee(price, shares, fee_rate, exponent, maker)`

- **What:** `shares * rate * (p(1 - p)) ^ exponent`, rounded up to 5 decimals. Makers pay nothing.
- **Why this way:** the rate differs by market, so it is an argument, not a constant.
- **Worked number:** 100 shares at $0.30 with rate 0.05: $1.05.
- **Follow-up:** *Is the fee at 30 cents the same as at 70?* Yes, `p(1 - p)` is symmetric. But as a
  share of what you paid, it is much larger at 30.

### `fee_per_contract(venue, price, size)`

- **What:** picks the venue's formula and divides by the size.
- **Why this way:** gaps and returns are per contract, so both venues need the same unit.
- **Worked number:** Kalshi, 2 cents, 100 contracts: $0.14 / 100 = 0.14 cents. That is 7% of the
  price.
- **Follow-up:** *Do fees cause the longshot bias?* No. On Polymarket at 24h the loss below 10 cents
  is 60% before fees and 61% after.

---

## 2. Books and prices (`core/probability.py`)

### `kalshi_yes_book(raw)`

- **What:** turns Kalshi's list of YES bids and NO bids into YES bids and YES asks.
- **Why this way:** someone bidding 57 cents for NO will take the other side of a YES buyer at 43.
  So a YES ask is `1 - NO bid`, and the highest NO bid gives the lowest YES ask. Kalshi sends only
  bids because the asks add no information. Prices are rounded because `1 - 0.58` is
  0.42000000000000004 in floating point.
- **Worked number:** NO bids at 0.55 and 0.57 give YES asks at 0.45 and 0.43. Best ask: 0.43.
- **Follow-up:** *What does the size mean after the flip?* The same number of contracts.

### `polymarket_yes_book(raw)`

- **What:** sorts bids high to low and asks low to high, and drops empty levels.
- **Why this way:** the API's order is the opposite of what the code needs. Never trust the order
  you are sent.
- **Worked number:** bids arriving as 0.40, 0.41, 0.42 become 0.42, 0.41, 0.40.
- **Follow-up:** *What breaks if you forget to sort?* You would read the worst price as the best.

### `best_bid_ask(book)` and `mid_price(book)`

- **What:** the first level of each side, and their average. `None` if a side is empty or the bid is
  above the ask (a crossed book).
- **Why this way:** half a book is not a price. A crossed book means the two sides were not read at
  the same moment.
- **Worked number:** 42 bid, 43 ask: mid 42.5.
- **Follow-up:** *Can you trade at the mid?* Not normally. A buyer pays the ask, so returns measured
  at the mid are slightly too good.

### `microprice(book)`

- **What:** `(bid * ask_size + ask * bid_size) / (bid_size + ask_size)`.
- **Why this way:** each price is weighted by the *other* side's size. A big bid means buying
  pressure, so the fair price sits nearer the ask.
- **Worked number:** 1,000 bid at 42 and 10 offered at 43 gives 42.99. The mid is 42.5.
- **Follow-up:** *Why not use it in the study?* Candle history has no sizes.

### `implied_probability(bid, ask, last, method, max_spread)`

- **What:** picks one probability: the mid if the spread is narrow enough, the last trade, or the
  mid with the last trade as fallback.
- **Why this way:** an empty Kalshi book reads 0 bid, 1 ask. Its "mid" of 50% would be an invented
  forecast. The study uses `mid` with a 10-cent limit and no fallback, to keep one definition.
- **Worked number:** 40 bid, 44 ask: 0.42. 20 bid, 60 ask: `None`. 18 bid, 28 ask: 0.23, but only
  because of `TOLERANCE`: in floats 0.28 - 0.18 is 0.10000000000000003, "more than" 10 cents.
- **Follow-up:** *Does the limit matter?* A lot. At 24h Kalshi's Brier score is 0.098 with it and
  0.120 without.

### `remove_overround(prices, method)`

- **What:** scales the YES prices of outcomes that exclude each other so they add up to 1.
- **Why this way:** *multiplicative* divides by the sum. *Additive* subtracts the same amount from
  each, sets negatives to 0 and rescales.
- **Worked number:** 0.60 and 0.45 add to 1.05. Multiplicative: 0.571 and 0.429. Additive: 0.575 and
  0.425.
- **Follow-up:** *Which is harsher on longshots?* Additive. With 0.70, 0.40 and 0.01 it sends the
  last one to 0, while multiplicative leaves 0.009.

### `walk_book(levels, size)`

- **What:** the average price for buying `size` contracts, taking the best level first, and how many
  could be filled.
- **Why this way:** the top price is only good for the size shown there.
- **Worked number:** 50 at 40 cents and 50 at 45. Buying 80 costs (50 * 40 + 30 * 45) / 80 = 41.875
  cents.
- **Follow-up:** *What if there is not enough depth?* `filled` is less than `size`, and the average
  covers the filled part only.

---

## 3. Scores (`core/calibration.py`)

### `brier_score(p, y)`

- **What:** the mean of `(p - y)^2`. It rejects bad input instead of guessing.
- **Why this way:** it is strictly proper. If you believe 70%, saying 70% gives the best expected
  score.
- **Worked number:** 0.8 (happened) and 0.3 (did not): (0.04 + 0.09) / 2 = 0.065.
- **Follow-up:** *Is 0.098 good?* Only next to the difficulty. The base rate alone would score 0.194
  on those markets, so the prices removed about half of that.

### `log_loss(p, y)`

- **What:** minus the average log of the probability given to what happened. Prices are clipped to
  `[0.000001, 0.999999]`.
- **Why this way:** it punishes confident mistakes much harder than Brier. Clipping avoids infinity.
- **Worked number:** same two forecasts: 0.290.
- **Follow-up:** *What does clipping hide?* A price of exactly 1 that was wrong deserves an infinite
  loss. The clip caps it at about 13.8.

### `_bin_edges`, `_assign_bins`, `reliability_table(p, y, n_bins, strategy)`

- **What:** puts forecasts into bins and compares the average price with how often YES happened.
- **Why this way:** one event cannot show whether 30% was right; a group can. `searchsorted` finds
  the bin, and clipping puts a price of exactly 1.0 into the last one. Edges are rounded, or 0.3
  would fall below an edge of 0.30000000000000004. Repeated quantile edges are merged, because many
  markets share a price.
- **Worked number:** five forecasts of 0.2 with two YES, five of 0.7 with four YES. Rows: 0.2
  against 0.4, and 0.7 against 0.8.
- **Follow-up:** *Why ten bins?* It is the convention, and it was fixed before looking. With other
  bins the picture changes, so choosing after looking would be cheating.

### `murphy_decomposition(p, y, n_bins)`

- **What:** Brier = reliability - resolution + uncertainty (+ a within-bin remainder).
- **Why this way:** it separates being honest (reliability) from being informative (resolution) and
  from how hard the questions were (uncertainty).
- **Worked number**, same ten forecasts, overall YES rate 0.6:
  reliability = (5 * 0.2^2 + 5 * 0.1^2) / 10 = 0.025;
  resolution = (5 * 0.2^2 + 5 * 0.2^2) / 10 = 0.040;
  uncertainty = 0.6 * 0.4 = 0.240. Total 0.225, which is the Brier score.
- **Follow-up:** *When is it exact?* When every forecast in a bin is the same. In the study the
  remainder is about 0.001 or less.

### `reliability_under_perfect_calibration(p, n_bins)`

- **What:** the reliability you would measure by luck if every price were exactly right: average and
  95th percentile.
- **Why this way:** reliability is a sum of squares, so it is never negative and never exactly zero
  in a real sample. It needs a "nothing is wrong" value to compare with. The function invents
  outcomes from the prices 2,000 times.
- **Worked number:** for the ten forecasts above, the average is 0.036. The measured 0.025 is
  therefore no evidence of miscalibration.
- **Follow-up:** *Its weakness?* It treats markets as independent. Related markets vary more, so the
  true threshold is higher.

### `favourite_longshot_table(p, y, edges, fee_per_contract)`

- **What:** per price bucket, the return from buying YES: `win_rate / mean_price - 1`, and the same
  with the fee added to the cost.
- **Why this way:** it turns miscalibration into money. A 1-point error is trivial at 50 cents and
  half your stake at 2 cents.
- **Worked number:** 100 contracts at 2 cents, one wins: 0.01 / 0.02 - 1 = -50%. With a 0.14-cent
  fee: -53.3%.
- **Follow-up:** *How sure are you about the 61% loss after fees on Polymarket?* The exact interval is
  9% to 87%. It rests on 5 wins out of 590 where the prices implied about 12.

---

## 4. Uncertainty (`core/calibration.py`)

### `bootstrap_ci(metric, p, y, n_boot, groups)`

- **What:** redraws the data with replacement 2,000 times, computes the metric each time and returns
  the 2.5% and 97.5% points. With `groups` it redraws whole events.
- **Why this way:** it needs no formula for the spread of the metric. Redrawing single markets would
  pretend that several contracts on one match are separate evidence.
- **Worked number:** ten forecasts of 0.1 in event A and ten of 0.9 in event B, all YES. By rows the
  Brier interval is 0.249 to 0.570. By events it is 0.010 to 0.810, because there are only two
  events.
- **Follow-up:** *What did it do on your data?* It widened the main intervals by 8% to 11%, because
  I drew at most two markets per event. Clustering by category and day widened them more.

### `reliability_intervals(p, y, groups, n_bins)`

- **What:** the same bootstrap inside each bin: the vertical bars on the chart.
- **Why this way:** a bin with 7 markets should not look as solid as one with 590.
- **Worked number:** Polymarket 24h, the 40 to 50 cent bin: 60 markets, 23% YES, interval 13% to
  35%.
- **Follow-up:** *Kalshi's top bin at 168h has an interval of 100% to 100%. Certain?* No. All 59
  resolved YES, and resampling identical outcomes always gives the same answer.

### `paired_brier_difference(p_a, p_b, y, groups)`

- **What:** the average difference in squared error on the same events, with an interval.
- **Why this way:** a hard event is hard for both venues, so its difficulty cancels. Comparing two
  separate intervals throws that away.
- **Worked number:** A says 0.6 and 0.2, B says 0.5 and 0.3, outcomes 1 and 0. The differences are
  -0.09 and -0.05, average -0.07: A was better.
- **Follow-up:** *Your result?* 0.0002 (-0.0002 to 0.0007) on 591 pairs. No meaningful difference.

### `exact_wins_interval(wins)` and `chance_of_at_most(p, wins)`

- **What:** the first gives the range of true averages that could have produced this few wins. The
  second gives the chance of so few if every price were right.
- **Why this way:** a bootstrap only redraws the wins it has, so with 5 it is too narrow. The number of
  rare wins follows a Poisson distribution closely. The second function adds markets one at a time and
  is exact even when prices differ.
- **Worked number:** 5 wins could come from an average of 1.62 to 11.67. Those 590 contracts cost 12.85
  with fees, so the return is between 1.62 / 12.85 - 1 = -87% and 11.67 / 12.85 - 1 = -9%. One hundred
  contracts at 2 cents have no winner 13% of the time.
- **Follow-up:** *What does it assume?* Independent markets. The 5 wins came from 5 different events.

### `group_mean_interval(values, groups)`

- **What:** averages each group first, then puts a t interval around the average of those averages.
- **Why this way:** I drew six days, not a thousand markets. If news moves a whole day, its markets are
  one piece of evidence. With six values, t (2.571) replaces the usual 1.96.
- **Worked number:** groups a (-0.04, -0.04), b (-0.02), c (0.00): mean -0.020, interval -0.070 to
  +0.030.
- **Follow-up:** *What did it change?* Polymarket's overpricing at 24h went from "2.1 to 5.1 points" to
  "-0.4 to 7.9". It may be real, but six days cannot show it.

### `fit_recalibration(p, y)` and `recalibrate_out_of_sample(p, y, folds)`

- **What:** fits `corrected = sigmoid(a + b * logit(p))`, then corrects each day with a curve that was
  fitted on the other days.
- **Why this way:** fitting and scoring on the same data always looks good. `a` moves all prices up or
  down; `b` stretches them away from 50% or towards it.
- **Worked number:** ten prices of 0.2 with one YES and ten of 0.7 with six give a = -0.58, b = 1.16.
- **Follow-up:** *Did it help?* Polymarket at 24h: 0.0667 to 0.0650, better on 4 of 6 days, but the
  interval for the change (-0.0044 to +0.0012) includes zero. So no usable correction.

---

## 5. Choosing the forecast (`core/calibration.py`)

### `price_at_horizon(ts, price, close_ts, horizon_seconds, max_staleness_seconds)`

- **What:** the last price at or before `close - horizon`, or `None` if it is more than 6 hours old.
- **Why this way:** `searchsorted(..., side="right") - 1` finds the last point not after the cutoff.
  Using anything later is look-ahead: using the future to predict it.
- **Worked number:** prices at hours 0, 10 and 20, end at hour 36, horizon 24h. The cutoff is hour
  12, so the answer is the price from hour 10.
- **Follow-up:** *Where else could the future leak in?* In two places I found. Polymarket's history
  always ends with the final resolved price (ADR-011). And counting back from the *actual* end leaks
  the answer, because "will X happen by" markets end early only if X happens (ADR-012).

### `quote_mid_history(history, max_spread)`

- **What:** joins Kalshi's bid and ask candles by time and makes a midpoint, dropping wide ones.
- **Why this way:** the same rule as `implied_probability`, applied to history.
- **Worked number:** 40 and 44 give 0.42. 0 and 90 give no row. 0 and 4 give 0.02, marked
  `one_sided`.
- **Follow-up:** *A subtle problem?* If the newest quote is wide, the lookup can fall back to an
  older narrow one, up to 6 hours old.

### `one_sided_at_cutoff(mids, horizon_seconds)`

- **What:** the markets whose forecast comes from a quote with no bid (0) or no ask (1).
- **Why this way:** it looks only at the quote actually used, so removing these markets changes the
  sample and no other price.
- **Worked number:** at 24h, 265 of Kalshi's 650 scored markets. They score 0.019; the other 385
  score 0.153; together (265 * 0.0185 + 385 * 0.1527) / 650 = 0.098.
- **Follow-up:** *So is Kalshi really worse than you said?* No. Those markets were easy, priced at 5
  cents or less or 95 or more. Without them uncertainty rises from 0.194 to 0.232. Reliability rises
  from 0.0056 to 0.0093, but its chance level rises too, from 0.0048 to 0.0083.

### `quote_in_force(history, horizon_seconds)`

- **What:** keeps only the newest quote before the cutoff. Used for one robustness check.
- **Why this way:** Kalshi writes no candle in an hour without changes, so an old quote may still
  stand. It also fixes the problem above.
- **Worked number:** quotes at seconds 10,000 (40/44) and 20,000 (0/90), cutoff after both: only the
  second is kept, and it is too wide, so there is no forecast.
- **Follow-up:** *Why is it not the main method?* I thought of it after seeing the first results.
  Swapping it in then would be choosing a method by its answer.

### `_forecast_or_reason`, `forecasts_at_horizon`, `exclusion_counts`

- **What:** the first returns either a price or the reason there is none. The other two use it to
  build the scored table and to count exclusions.
- **Why this way:** one function decides both, so the counts always add up to the sample.
- **Worked number:** Kalshi 24h: 1,025 drawn = 650 scored + 235 no price + 140 stale.
- **Follow-up:** *Could the exclusions bias the result?* Yes. The Kalshi markets that remain have
  tighter quotes. That is why the write-up shows other filters.

---

## 6. Matching (`core/matching.py`)

The idea: text similarity proposes, hard rules reject, a person decides.

### `normalise_question(text)`

- **What:** lower case, no accents or punctuation, abbreviations expanded.
- **Why this way:** so that "Fed" and "Federal Reserve" compare equal. It also knows that Kalshi's
  ">25bps" and Polymarket's "50+ bps" are the same bracket.
- **Worked number:** "Fed hikes rates by >25bps in Dec?" becomes "federal reserve hikes rates by 50
  basis points in december".
- **Follow-up:** *Is that bracket rule always right?* Only if rates move in steps of 25. See section
  7.

### `_extract_comparator`, `_extract_dates`, `_extract_direction`, `_extract_entities`

- **What:** pull out "above/at least/below", dates, up/down/hold, and names.
- **Why this way:** each is a way for similar sentences to be different bets. Names come from
  capital letters plus a list of countries, US states, parties and offices.
- **Worked number:** "December 8-9, 2026" gives 2026-12-09. "hike or cut" gives no direction.
  "Will Italy recognize Palestine before 2027?" gives italy and palestine.
- **Follow-up:** *Why not use a language model?* Rules are free, repeatable and testable. They only
  need to propose pairs for review.

### `extract_features(market)`

- **What:** gathers all of that into one `MatchFeatures` record.
- **Why this way:** numbers come from the question only. Rule texts contain extra ones, such as the
  day of a meeting, which once pushed a true Fed pair down to 0.27.
- **Worked number:** on "Will the Fed increase interest rates by 25 bps after the December 2026
  meeting?", the numbers are 25 and 2026 and the direction is up.
- **Follow-up:** *What is `subject`?* The names in Kalshi's outcome label. In "Who will recognize
  Palestine?" the country appears only there.

### `_date_conflict`, `_subject_conflict`, `_entity_conflict`, `_content_tokens`

- **What:** decide whether two markets name different days or different things. `_content_tokens`
  removes template words such as "will" and "by".
- **Why this way:** one day of slack, because "by 31 December" and "before 1 January" are the same
  deadline. A candidate's name in the label is allowed to be missing on Polymarket.
- **Worked number:** "Manchester City wins" scores 1.00 with Manchester City's match and 0.25 with
  Manchester United's.
- **Follow-up:** *A bug you found?* I first treated "City" and "United" as filler like "FC". That
  made the two Manchester clubs the same team.

### `similarity(a, b)`

- **What:** starts from fuzzy text similarity and multiplies it down for every conflict.
- **Why this way:** `token_set_ratio` ignores word order, but gives 1.0 when one text contains the
  other. So shared content is checked separately. The factors (0.3 and 0.5) were chosen by hand.
- **Worked number:** hike 25 against increase 25: 0.91. Cut 25 against increase 25: 0.27.
- **Follow-up:** *How would you improve it?* Fit the weights to the 807 reviewed pairs, and test on
  families the matcher has not seen.

### `settlement_flags(kalshi, poly)`

- **What:** lists differences worth a look: close times, sources, thresholds, direction, names.
- **Why this way:** a warning for the reviewer, not a decision.
- **Worked number:** close times 3 days apart give `close_gap>24h`.
- **Follow-up:** *Does it catch real rule differences?* Rarely. The differences in the review notes
  were found by reading the rules.

### `candidate_matches(kalshi, poly, min_score, max_close_gap, top_k)`

- **What:** the best three Polymarket markets for each Kalshi market.
- **Why this way:** blocking. Only markets ending within 3 days are compared. Sorting by close time
  and using `bisect` finds them quickly.
- **Worked number:** 731 proposals from the resolved markets, 634 confirmed (87%).
- **Follow-up:** *What does blocking cost?* It misses true pairs with distant end times. Recall was
  not measured.

---

## 7. Gaps (`core/arbitrage.py`)

### `pair_cost(yes_ask_a, yes_bid_b)`

- **What:** YES on one venue plus NO on the other: `ask_a + (1 - bid_b)`.
- **Why this way:** exactly one side pays $1 if the contracts are the same bet, so a total cost
  below $1 is a gap.
- **Worked number:** ask 43, bid 47: 0.43 + 0.53 = 0.96, so 4 cents before fees.
- **Follow-up:** *When do both sides lose?* When the rules differ. See question 10.

### `gap_for_direction(book_yes, book_no_side, size, fee_yes, fee_no)`

- **What:** cost, fees and size for a real order, using `walk_book` on both sides.
- **Why this way:** you need equal amounts of both sides, so both are priced at the size the thinner
  book can fill. An empty side gives no gap; the first version crashed on that.
- **Worked number:** asks 50 at 40 and 50 at 60, against a bid for only 50 at 50. Both sides are
  priced at 50 contracts: 0.40 + 0.50 = 0.90. The old code averaged over 100 and said 1.00.
- **Follow-up:** *Is the fee exact when several levels are used?* It is computed at the average
  price, which slightly overstates it. That is the cautious direction.

### `_flip_book(book)` and `cross_venue_gaps(match, ...)`

- **What:** price both directions. If the contracts are opposites, the Polymarket book is flipped
  first (bids become asks at `1 - price`).
- **Why this way:** a gap can exist in one direction only.
- **Worked number:** Kalshi 42/43 and Polymarket 47/48, 100 contracts, rate 0.04. Buying YES on
  Kalshi costs 0.96 plus 2.72 cents in fees and leaves 1.28 cents. The other direction loses 8.7
  cents.
- **Follow-up:** *What happened on real books?* 4 of 139 directions were positive, at most 0.39
  cents.

### `annualised_edge(net_edge, cost, seconds)`

- **What:** the return scaled to one year.
- **Why this way:** the money is locked up until the event settles.
- **Worked number:** 0.39 cents over 22.9 days is about 6.2% a year. One cent over 335 days is 1.1%.
- **Follow-up:** *So is 6.2% attractive?* On 100 contracts it is 39 cents, with a rule risk that can
  lose the whole stake.

---

## 8. Interview questions (CLAUDE.md 13.1)

Say these in your own words, and be open about who wrote what: "An AI assistant wrote most of the
code. I reviewed the method, checked the matched pairs and re-implemented the core to make sure I
understood it." Say each of those only once it is true.

1. **Why Brier and not accuracy?** Accuracy treats 51% and 99% the same. Brier is strictly proper,
   so honest probabilities score best. Always saying 50% gives 0.25. My four scores were between
   0.067 and 0.099, and they need the base rate beside them.

2. **Derive the Murphy decomposition. When is it exact?** Group forecasts into bins. In each, write
   `p - y` as `(p - obar_k) + (obar_k - y)`, square and average. If all prices in a bin are equal
   the cross term is zero. That leaves reliability plus the spread of outcomes inside bins, and the
   second part equals uncertainty minus resolution. With varying prices there is a remainder: about
   0.001 or less here.

3. **Reliability against resolution?** Reliability: does 30% mean 30%? Resolution: do prices tell
   events apart? Always quoting the base rate gives 0 for both: honest and useless. Kalshi at 24h:
   reliability 0.006, resolution 0.101, uncertainty 0.194.

4. **How did you pick the forecast, without look-ahead?** The last midpoint at or before 24h and
   168h before the scheduled end, at most 6 hours old. That was committed before any score was
   computed. It dropped 375 of 1,025 Kalshi markets and 3 of 1,021 on Polymarket. Two leaks had to
   be closed: Polymarket's last row holds the answer, and counting from the actual end depends on
   the outcome.

5. **Why cluster the bootstrap?** Contracts on one event succeed or fail together. Clustering
   widened my intervals by 8% to 11%. It is that small because I drew at most two markets per event.
   By category and day, Kalshi's went from 0.081-0.116 to 0.071-0.133.

6. **Favourite-longshot bias, and two explanations?** Cheap bets lose more per dollar. Either people
   enjoy risk, or they overestimate small probabilities (Snowberg and Wolfers, 2010, favour the
   second). On Polymarket, contracts under 10 cents lost 61% after fees at 24h (exact interval 9% to
   87%). On Kalshi it ran from -56% to +101%, so I cannot say. Those use midpoints: at the ask,
   Kalshi's lost 36%. Fees changed the Polymarket figure by about one point.

7. **A YES ask from a Kalshi book?** `1 - best NO bid`. Buying YES at 43 and selling NO at 57 are
   the same trade, so listing bids is enough.

8. **Mid, microprice or last?** Mid, because the last trade can be hours old and jumps between bid
   and ask. Microprice needs sizes, which history lacks. With last trades, Kalshi's 24h score was
   0.097 (against 0.098), but on 369 markets instead of 650.

9. **Kalshi fee for 100 contracts at 30 cents? Why the peak at 50?** 0.07 * 100 * 0.3 * 0.7 = $1.47.
   `p(1 - p)` is the variance of a yes/no outcome and is largest at one half.

10. **You found a gap after fees. Is it arbitrage?** Mine were at most 0.39 cents, and that one was
    not. It bought "50+ bps" on Polymarket and NO on "more than 25 bps" on Kalshi. Polymarket rounds
    to the nearest 25, so after a 30-point hike both sides lose. Then come depth, books read seconds
    apart, money locked until January, and that I may not trade there from the UK. Do not claim
    "most gaps came from rule differences": there were 4, and 3 had this one.

11. **How does the matcher avoid false matches? Precision?** Blocking on end time; hard checks on
    numbers, dates, direction and names; then review. 707 of 807 were confirmed, 88%. That is
    optimistic, because I fixed the matcher on the same resolved markets. On the open markets it was
    73 of 76. Claude did the review and mine is still to come (update this when it is done). Recall
    is unknown.

12. **With more data or time?** More days first, because six is the main weakness. Then a week of
    order books, bids and asks from Polymarket, the recalibration tested on later months, and an outside
    benchmark such as weather forecasts.

13. **How is the collector reliable?** A token bucket limits it to 5 requests a second. Errors and
    "too many requests" are retried with growing, randomised waits. Writes can be repeated without
    duplicates. One bad market does not stop a run. SQLite's WAL mode allows reading during writing,
    and each snapshot run is logged.

14. **What is overround?** The YES prices of outcomes that exclude each other add to more than 1.
    Dividing by the sum keeps longshots alive; subtracting equally pushes them towards zero.

Two more that are likely:

15. **Which venue is better?** On the same 591 contracts, neither. The unmatched samples even
    disagree about the sign: Kalshi's score is 0.032 worse at 24h and 0.020 better at 168h. They ask
    different questions.

16. **What did a check of your work find?** Two things. Rounding noise broke the 10-cent rule for
    quotes exactly 10 cents apart; fixing it moved Kalshi's 24h score from 0.097 to 0.098. And 41%
    of those markets had an empty side. Leaving them out gives 0.153, because easy markets leave the
    sample.

17. **What are you least sure about?** Whether Polymarket's high YES prices are real. They show up in
    the random sample, also where the price was moving, but not on matched contracts, and six days are
    too few to be sure.

---

## 9. Exercises

Make a practice branch, replace the body of one function with `raise NotImplementedError`, rewrite
it from memory and run its tests. For example:

```powershell
git switch -c practice
uv run pytest tests/core/test_calibration.py -k brier
git restore src/pmcal/core      # throws away the attempt and brings the original back
```

In order. The first eight matter most.

| # | Rewrite | Tests | First, on paper |
| --- | --- | --- | --- |
| 1 | `brier_score` | `test_calibration.py -k brier` | Score of 0.9, 0.2, 0.6 with outcomes 1, 0, 0 |
| 2 | `murphy_decomposition` | `-k murphy` | The ten-forecast example in section 3 |
| 3 | `price_at_horizon` | `-k price_at_horizon` | Why `side="right"` and then `- 1`? |
| 4 | `bootstrap_ci`, rows then groups | `-k bootstrap` | What if there is only one group? |
| 5 | `kalshi_fee` | `test_fees.py -k kalshi` | Fee for 7 contracts at 13 cents |
| 6 | `kalshi_yes_book` | `test_probability.py -k kalshi` | Asks from NO bids 0.31, 0.35, 0.33 |
| 7 | `walk_book` | `-k walk_book` | Cost of 120 from 100 at 20 and 100 at 25 |
| 8 | `gap_for_direction` | `test_arbitrage.py` | Which size prices each side? |
| 9 | `log_loss` | `test_calibration.py -k log_loss` | Loss for 0.99 when it did not happen |
| 10 | `reliability_table` | `-k reliability` | Where does 1.0 go? |
| 11 | `favourite_longshot_table` | `-k "longshot or flb"` | Return at 5 cents with 3 wins in 100 |
| 12 | `paired_brier_difference` | `-k paired` | Why redraw both prices together? |
| 13 | `quote_mid_history` | `-k quote_mid` | What is the mid of an empty book? |
| 14 | `microprice`, `remove_overround` | `test_probability.py` | Which side does a large bid push towards? |
| 15 | `similarity` | `test_matching.py` | List five ways two similar titles differ |

Then, without tests:

- Read 20 rows of `reports/final/match_review.csv`, open both rule texts, and decide before reading
  the note. Correct any with `uv run pmcal reject-match`.
- Check three markets per venue against the venue's website: price, end time and outcome.
- Break something on purpose: use `side="left"`, or cluster by nothing. Predict which test fails.
- Give the two-minute version aloud: question, sample, main result, main weakness.

Answers: 1) 0.137. 5) $0.06. 6) 0.65, 0.67, 0.69. 7) 20.83 cents. 9) 4.61. 11) -40%.
