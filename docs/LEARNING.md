# Learning

All links checked in October 2026 (DOIs resolved through doi.org). Read in the order given
for each milestone.

## Scoring rules and calibration (M3-M4)

- Brier, G. W. (1950). Verification of forecasts expressed in terms of probability.
  *Monthly Weather Review* 78(1). https://doi.org/10.1175/1520-0493(1950)078%3C0001:VOFEIT%3E2.0.CO;2
  Two pages. The original definition.
- Murphy, A. H. (1973). A new vector partition of the probability score. *Journal of Applied
  Meteorology* 12(4). https://doi.org/10.1175/1520-0450(1973)012%3C0595:ANVPOT%3E2.0.CO;2
  The REL - RES + UNC decomposition.
- Stephenson, D. B., Coelho, C. A. S. and Jolliffe, I. T. (2008). Two extra components in the
  Brier score decomposition. Related: Brocker, J. (2009). Reliability, sufficiency, and the
  decomposition of proper scores. *QJRMS* 135. https://doi.org/10.1002/qj.456
  Why the decomposition is not exact for binned continuous forecasts.
- Brocker, J. and Smith, L. A. (2007). Increasing the reliability of reliability diagrams.
  *Weather and Forecasting* 22(3). https://doi.org/10.1175/WAF993.1
  Consistency bars: how to show uncertainty on a reliability diagram.
- Gneiting, T. and Raftery, A. E. (2007). Strictly proper scoring rules, prediction, and
  estimation. *JASA* 102(477). https://doi.org/10.1198/016214506000001437
  Sections 1-3 only. What "proper" means.
- Niculescu-Mizil, A. and Caruana, R. (2005). Predicting good probabilities with supervised
  learning. *ICML 2005*. https://doi.org/10.1145/1102351.1102430
  Reliability diagrams and recalibration from the ML side; links to the ML module.
- scikit-learn user guide: Probability calibration.
  https://scikit-learn.org/stable/modules/calibration.html
  Compare your reliability_table with `sklearn.calibration.calibration_curve` as a check.

## Prediction markets and the favourite-longshot bias (M4)

- Wolfers, J. and Zitzewitz, E. (2004). Prediction markets. *Journal of Economic
  Perspectives* 18(2). https://doi.org/10.1257/0895330041371321
  The standard introduction.
- Manski, C. F. (2006). Interpreting the predictions of prediction markets. *Economics
  Letters* 91(3). https://doi.org/10.1016/j.econlet.2006.01.004
  Why a price need not equal the mean belief.
- Page, L. and Clemen, R. T. (2013). Do prediction markets produce well-calibrated
  probability forecasts? *The Economic Journal* 123(568).
  https://doi.org/10.1111/j.1468-0297.2012.02561.x
  Closest prior work to this project: calibration vs time to expiry.
- Thaler, R. H. and Ziemba, W. T. (1988). Anomalies: parimutuel betting markets.
  *Journal of Economic Perspectives* 2(2). https://doi.org/10.1257/jep.2.2.161
- Snowberg, E. and Wolfers, J. (2010). Explaining the favorite-long shot bias: is it
  risk-love or misperceptions? *Journal of Political Economy* 118(4).
  https://doi.org/10.1086/655844

## Venue documentation (M2, M5, M6)

- Kalshi API docs: https://docs.kalshi.com (index: https://docs.kalshi.com/llms.txt)
  - Market data quick start: https://docs.kalshi.com/getting_started/quick_start_market_data
  - Historical data: https://docs.kalshi.com/getting_started/historical_data
  - Rate limits: https://docs.kalshi.com/getting_started/rate_limits
  - Fee rounding: https://docs.kalshi.com/getting_started/fee_rounding
- Kalshi fee schedule (PDF): https://kalshi.com/docs/kalshi-fee-schedule.pdf
- Polymarket docs: https://docs.polymarket.com (index: https://docs.polymarket.com/llms.txt)
  - Endpoints: https://docs.polymarket.com/quickstart/reference/endpoints
  - Prices and order books: https://docs.polymarket.com/market-data/prices-order-books
  - Fees: https://docs.polymarket.com/trading/fees
  - Rate limits: https://docs.polymarket.com/api-reference/rate-limits
  - Geographic restrictions: https://docs.polymarket.com/api-reference/geoblock
  - Gamma OpenAPI: https://docs.polymarket.com/api-spec/gamma-openapi.yaml
  - CLOB OpenAPI: https://docs.polymarket.com/api-spec/clob-openapi.yaml

## Tools

- uv: https://docs.astral.sh/uv/
- httpx (MockTransport for tests): https://www.python-httpx.org/
- Typer: https://typer.tiangolo.com/
- Hypothesis: https://hypothesis.readthedocs.io/

## Bootstrap (M4)

- Efron, B. and Tibshirani, R. (1993). *An Introduction to the Bootstrap*. Chapman and Hall.
  Chapters 6 and 13 (standard errors, percentile intervals). University library.

## Concepts to be able to explain

- [ ] Binary contract payoff; why price approximates probability; when it does not
- [ ] Bid, ask, spread, mid, microprice, last trade, staleness
- [ ] Kalshi NO bid as YES ask; walking the book; VWAP
- [ ] Overround and two ways to remove it
- [ ] Kalshi and Polymarket fee formulas; why they peak at 0.5
- [ ] Brier score, log loss, baseline 0.25, Brier skill score
- [ ] Proper vs improper scoring rules
- [ ] Reliability diagram; uniform vs quantile bins; reading bin counts
- [ ] Murphy decomposition: derive it, say when it is exact
- [ ] Favourite-longshot bias and two explanations
- [ ] Percentile bootstrap; cluster bootstrap; paired comparison
- [ ] Look-ahead bias and the as-of lookup
- [ ] Survivorship bias from the Kalshi historical split
- [ ] Cross-venue gap formula, annualised edge, why most gaps are rule differences
- [ ] Token-bucket rate limiting; exponential backoff with jitter; idempotent upserts
