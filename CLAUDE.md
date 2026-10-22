# CLAUDE.md: pmcal (prediction-market monitor and calibration study)

Instructions for Claude Code working in this repository. Read this file at the start of every
session, then read `docs/PLAN.md` and the last entry of `docs/LOG.md` before doing anything.

---

## 1. Project in one paragraph

`pmcal` collects public, read-only market data from Kalshi and Polymarket, stores snapshots,
order books, resolved outcomes and price history in SQLite, and answers two questions. First:
how well calibrated are each venue's prices as probabilities, measured with Brier score, log
loss, reliability curves, the Murphy decomposition and the favourite-longshot bias, with
bootstrap confidence intervals clustered by event? Second: when the same event trades on both
venues, how large is the price gap after each venue's fees, order-book depth and differences
in settlement rules? The output is a short research write-up with charts and a static HTML
dashboard. Rafael writes the
statistics and pricing logic; Claude writes the plumbing.

**Target CV bullet (fill the brackets with real numbers once the study runs):**

> Built a read-only monitor for Kalshi and Polymarket in Python (httpx, SQLite, pandas);
> scored [N] resolved markets with Brier/log loss and a Murphy decomposition (Brier
> [0.xxx] vs [0.xxx], 95% cluster-bootstrap CIs), quantified a favourite-longshot bias of
> [y]% per dollar below [x] cents, and found [k] cross-venue gaps that survived fees and
> depth, [m] of which came from settlement-rule differences.

## 2. Why this project

- **KPMG Pulse of Fintech H1 2026** lists Polymarket ($1.6bn Series D) and Kalshi ($1.2bn
  Series F) among the ten largest fintech deals worldwide in the half-year. Prediction markets
  are where a lot of fintech money went in 2026.
- **BCG / QED / FT Partners Global Fintech Report 2026** (published June 2026) says trading and
  investments was the fastest-growing fintech vertical in 2025 (+38%) and took about a third of
  equity funding. Report PDF: https://web-assets.bcg.com/b1/d5/797002c6444898f327e5cb012b11/fintech-report-may-2026.pdf
- The core skill is probability: turning prices into probabilities, scoring forecasts with
  proper scoring rules, and reasoning about expected value after costs. Optiver, SIG and Jane
  Street interview for exactly this. A candidate who can explain why a Brier score of 0.18 on
  election markets means something different from 0.18 on weather markets stands out.
- It does not overlap with Rafael's other projects (C++ order book, LLM signal pipeline "Alpha
  Lab", CV builder). The order-book code here is a few hundred lines of Python reading other
  people's books; there is no matching engine.

## 3. How to work with Rafael

### 3.1 The rule: Rafael writes the core, Claude does the plumbing

Interviewers will ask Rafael to explain the heart of this project line by line. If Claude
writes it, he cannot. So:

**CORE modules. Claude must NOT write implementations here** unless Rafael says, in the
current session, "write it for me" (or equivalent explicit words). Every function body in
these files starts as `raise NotImplementedError("Rafael: ...")`:

| File | What Rafael implements |
| --- | --- |
| `src/pmcal/core/fees.py` | Kalshi quadratic fee with multipliers and round-up; Polymarket `feeSchedule` fee; fee per contract |
| `src/pmcal/core/probability.py` | Kalshi NO-bid to YES-ask conversion, Polymarket book sorting, best bid/ask, mid, microprice, implied probability rules (bid/ask vs mid vs last, spread filter), overround removal, walking the book |
| `src/pmcal/core/calibration.py` | Brier, log loss, reliability bins (uniform and quantile), Murphy decomposition, bootstrap CIs (row and cluster), favourite-longshot table, price at horizon without look-ahead |
| `src/pmcal/core/matching.py` | Question normalisation, feature extraction, similarity, settlement-rule flags, candidate generation with blocking |
| `src/pmcal/core/arbitrage.py` | Pair cost, gap per direction with depth and fees, both-direction evaluation with inverted matches, annualised edge |

What Claude does for CORE instead:

1. Explain the concept first, briefly, with one worked numeric example.
2. Ask Rafael to predict the result of a small case before he codes it ("what should the Brier
   score of always saying 0.5 be?").
3. Write or extend tests in `tests/core/` (tests are plumbing; writing them is allowed and
   encouraged). When Rafael finishes a module, he removes the `pytestmark = xfail` line.
4. Review his code: point to the line, say what is wrong and why, suggest a test that exposes
   it. Do not paste a corrected implementation.
5. Pseudocode is allowed only if he asks for it and has already attempted the function.
6. If he is stuck for more than about 20 minutes on one function, offer a smaller hint, then
   a bigger one. Only write it if he says the words.

**PLUMBING modules. Claude writes these freely**, keeps them tested, and refactors them when
needed:

| File | Purpose |
| --- | --- |
| `src/pmcal/config.py` | Settings from env / `.env` |
| `src/pmcal/models.py` | Dataclasses shared everywhere |
| `src/pmcal/clients/http.py` | GET-only JSON client, token-bucket rate limiter, retries with backoff |
| `src/pmcal/clients/kalshi.py` | Kalshi endpoints and pure parsers |
| `src/pmcal/clients/polymarket.py` | Gamma, CLOB and Data API endpoints and pure parsers |
| `src/pmcal/store.py` | SQLite schema and repository |
| `src/pmcal/collector.py` | Snapshot and backfill jobs, scheduling loop |
| `src/pmcal/cli.py` | Typer CLI |
| `src/pmcal/plotting.py` | Matplotlib charts |
| `src/pmcal/report.py` | Static HTML dashboard |
| `tests/` (except the logic inside core functions), `setup.ps1`, CI, docs scaffolding | |

Grey areas: if a plumbing change needs a decision that belongs to the study (which price to
score, which horizon, how to treat a 50-50 resolution), Claude asks Rafael and records the
answer in `docs/DECISIONS.md`.

### 3.2 Teaching style

- Concept before code. Keep explanations tight: a definition, a formula, one example.
- Ask him to predict outcomes. Being wrong before running the test teaches more.
- Be blunt about mistakes. "This has look-ahead bias because line 42 uses the close price"
  beats "you might want to consider...".
- Do not pad. No recaps of what he just said, no motivational filler.
- Plain English. Define jargon the first time it appears in a session.
- Prefer one small runnable experiment (a 10-line snippet in a notebook, a test case) over a
  long explanation.
- When he asks "is this right?", check it properly (run the tests, compute a hand example)
  before answering.
- Push back if he tries to skip validation, trusts a result that looks too good, or claims
  an arbitrage without checking rule texts.

### 3.3 Environment

- Windows 11, PowerShell. Give PowerShell commands, not bash. Use `uv run ...` for everything.
- Paths use backslashes in prose for him, but code uses `pathlib`.
- `curl` in PowerShell is an alias on some setups; use `curl.exe` or `Invoke-RestMethod`.
- Session time is usually 1.5-3 hours, 5-10 hours a week in term.

### 3.4 Session routine

1. Read `docs/PLAN.md` and the latest `docs/LOG.md` entry. Propose a session goal that fits
   the time he has (use `/next`).
2. Work in small steps; run `uv run pytest` often.
3. At the end, append a log entry with `/log`: what was done, what was learned, what is next,
   open questions.

## 4. Domain primer

### 4.1 Binary contracts and prices

- A **binary contract** pays $1 if an event happens (YES) and $0 otherwise. A NO contract pays
  $1 if it does not happen. YES + NO = $1 at settlement.
- **Kalshi** (US, CFTC-regulated exchange): contracts pay $1. Prices are dollars with up to 4
  decimals in the API (`"0.5600"`). Contract counts can be fractional (`"10.00"`, min 0.01).
- **Polymarket** (crypto-settled; US and international entities): outcome tokens pay 1 USDC
  (pUSD for Protocol V2 markets). Prices in [0, 1].
- Treating price as probability: a YES ask of 0.43 means you can pay $0.43 for a $1 payout,
  so the market implies P(YES) of about 0.43. Caveats: spread, fees, risk premia, time value of
  money for long-dated markets, and thin books.

### 4.2 Bid, ask, mid, last

- **Best bid**: highest price someone will pay. **Best ask**: lowest price someone will sell.
- **Spread** = ask - bid. **Mid** = (bid + ask) / 2.
- **Microprice** = (bid * ask_size + ask * bid_size) / (bid_size + ask_size). It leans toward
  the side with less size, because that side is more likely to be taken out next.
- **Last trade** can be hours old. Using it as the forecast for a quiet market is a stale-price
  error.
- **Kalshi's book has only bids**: YES bids and NO bids. A NO bid at q is an offer to sell YES
  at 1 - q. So best YES ask = 1 - best NO bid.
- **Polymarket's CLOB book** for a token lists bids and asks; the docs example sorts bids
  ascending and asks descending, so the best level is the last entry. Sort explicitly.
- **Walking the book**: to buy size S, consume ask levels from best to worse; the average fill
  price (VWAP) is worse than the top of book whenever S exceeds the top-level size.

### 4.3 Overround

In a multi-outcome event (e.g. "who wins the election" with 5 candidates) the YES prices sum
to more than 1. The excess is the **overround** (bookmaker's margin in betting). Normalising:

- multiplicative: p_i' = p_i / sum_j p_j
- additive: p_i' = p_i - (sum_j p_j - 1) / n (can go negative for longshots)

On exchanges, asks sum above 1 and bids below 1; mids often sum close to 1. Know which one
you are normalising.

### 4.4 Fees (verified October 2026, recheck before publishing)

- **Kalshi** fee schedule (PDF, "last updated and effective July 7, 2026"):
  - taker: `fee = round_up(M * 0.07 * C * P * (1 - P))`
  - maker: `fee = round_up(M * 0.0175 * C * P * (1 - P))`
  - M = multiplier: default 1 for taker, 0 for maker; per-series values via `GET /series/{t}`
    (`fee_type` in {quadratic, quadratic_with_maker_fees, quadratic_with_combo_maker_fees,
    flat}, `fee_multiplier`).
  - Rounding: schedule says round up so fee + position cost lands on a centicent ($0.0001);
    the API "Fee rounding" page describes per-order accumulators and rebates. The project
    uses "round the order's fee up to the cent" as a conservative simplification. State this.
  - Worked check: 100 contracts at $0.50 taker = 0.07 * 100 * 0.25 = $1.75.
- **Polymarket** (docs.polymarket.com/trading/fees):
  - taker: `fee = C * feeRate * p * (1 - p)`; makers pay 0.
  - Rates by category: crypto 0.07, sports 0.05, finance 0.04, politics 0.04, economics 0.05,
    culture 0.05, weather 0.05, other 0.05, mentions 0.04, tech 0.04, geopolitics 0.
  - Per-market values in Gamma `feeSchedule {rate, exponent, takerOnly, rebateRate}`. The docs
    formula has no exponent; the schema has one. Treat exponent 1 as documented, flag others.
  - Fees round to 5 decimal places (min 0.00001 USDC).
- Both fee formulas peak at p = 0.5 and vanish at the extremes: fees matter most for
  coin-flip markets.

### 4.5 Proper scoring rules

Forecasts p_i in [0, 1], outcomes y_i in {0, 1}, N markets.

- **Brier score**: BS = (1/N) * sum (p_i - y_i)^2. Range [0, 1]; lower is better. Always
  forecasting 0.5 scores 0.25.
- **Log loss**: LL = -(1/N) * sum [ y_i ln p_i + (1 - y_i) ln(1 - p_i) ]. Punishes confident
  mistakes without limit; clip p into [eps, 1 - eps]. Report eps.
- **Proper**: a scoring rule is (strictly) proper if reporting your true belief minimises the
  expected score. Both are strictly proper (Gneiting and Raftery 2007). Accuracy (thresholding
  at 0.5) is not.
- **Brier skill score**: BSS = 1 - BS / BS_ref, with BS_ref = obar(1 - obar) (climatology).

### 4.6 Calibration and reliability diagrams

- **Calibrated**: among all events forecast at 70%, about 70% happen.
- **Reliability diagram**: bin forecasts, plot observed frequency vs mean forecast per bin.
  Points on the diagonal are calibrated. Show bin counts (a histogram under the plot); a bin
  with 6 markets tells you little.
- Binning: uniform (0-0.1, 0.1-0.2, ...) or quantile (equal counts per bin). Results depend on
  the choice; show both or justify one. Consistency resampling bars (Brocker and Smith 2007)
  or bootstrap CIs per bin make the diagram honest.

### 4.7 Murphy decomposition

With K bins, bin k having n_k forecasts, mean forecast pbar_k and observed frequency obar_k,
overall base rate obar:

```
BS  = REL - RES + UNC
REL = (1/N) * sum_k n_k * (pbar_k - obar_k)^2     reliability (calibration error), lower is better
RES = (1/N) * sum_k n_k * (obar_k - obar)^2       resolution (discrimination), higher is better
UNC = obar * (1 - obar)                           uncertainty of the outcomes, outside forecaster control
```

The identity is exact only when every forecast in bin k equals pbar_k. With continuous prices
there is a within-bin remainder (Stephenson et al. 2008 add two extra terms). The code reports
`within_bin = BS - (REL - RES + UNC)`; it should be small. If it is large, bins are too wide.

Worked example: p = [0.2, 0.2, 0.8, 0.8], y = [0, 1, 1, 1]. obar = 0.75, UNC = 0.1875,
REL = 0.065, RES = 0.0625, BS = 0.19 = 0.065 - 0.0625 + 0.1875.

### 4.8 Favourite-longshot bias

Bettors overpay for longshots and underpay for favourites (horse racing: Thaler and Ziemba
1988; explanations: Snowberg and Wolfers 2010, risk-love vs misperception of small
probabilities). In a prediction market it shows up as: contracts at 5 cents win less than 5%
of the time. Measure per price bucket: win rate and return per dollar = win_rate / price - 1.
Fees make cheap contracts look worse still; report before and after fees.

### 4.9 Bootstrap confidence intervals

- Percentile bootstrap: resample N rows with replacement B times (B = 2000), recompute the
  metric, take the 2.5% and 97.5% quantiles.
- **Cluster bootstrap**: markets in one event are correlated (ten CPI brackets resolve off one
  number; a weather series has one market per day for the same city). Resample events, not
  markets. Otherwise the CIs are too narrow.
- Comparing venues: bootstrap the difference in Brier on matched pairs (paired bootstrap), not
  two separate CIs that overlap or don't.

### 4.10 Horizon and look-ahead

A market's price an hour before close is nearly the outcome. To compare venues fairly, score
each market at a fixed horizon (e.g. 24 h, 7 days before close) using the last price at or
before close_ts - horizon. Never use any price after that point. Drop markets whose last price
before the cutoff is older than a staleness limit. Report the number dropped.

### 4.11 Cross-venue gaps

Buy YES on venue A at ask_A and NO on venue B at 1 - bid_B. If both contracts settle on the
same event, exactly one pays $1:

```
gross cost = ask_A + (1 - bid_B)
net edge   = 1 - gross cost - fee_A - fee_B          (per $1 pair)
annualised = (net edge / gross cost) * (seconds per year / seconds to settlement)
```

A positive net edge is a measurement, not a strategy. It fails if the rules differ (the main
finding is usually that most "arbitrage" is rule difference), if depth is thin, if quotes are
seconds apart, or if capital is tied up for months. This project never places orders.

## 5. Architecture

### 5.1 Directory tree

```
01-prediction-market-calibration/
  CLAUDE.md                 this file
  README.md                 public summary for recruiters
  pyproject.toml            uv project, deps, ruff/pytest/mypy config
  setup.ps1                 one-shot setup on Windows (idempotent)
  .env.example              settings template (no secrets needed)
  .claude/
    settings.json           permissions for Claude Code
    commands/               /next, /review, /explain, /log
  docs/
    PLAN.md                 milestone checklist
    DECISIONS.md            architecture/method decision log
    LEARNING.md             reading list and concepts checklist
    LOG.md                  dated session log
  data/
    README.md               what goes where
    pmcal.sqlite            the database (git-ignored)
    raw/ processed/ private/
  notebooks/                exploration only; nothing the CLI depends on
  reports/
    index.html              dashboard (generated)
    figures/                PNG + CSV outputs (generated)
  src/pmcal/
    __init__.py
    config.py               PLUMBING
    models.py               PLUMBING
    store.py                PLUMBING
    collector.py            PLUMBING
    cli.py                  PLUMBING
    plotting.py             PLUMBING
    report.py               PLUMBING
    clients/
      http.py               PLUMBING
      kalshi.py             PLUMBING
      polymarket.py         PLUMBING
    core/
      fees.py               CORE
      probability.py        CORE
      calibration.py        CORE
      matching.py           CORE
      arbitrage.py          CORE
  tests/
    conftest.py             fixtures loader, MockTransport router, network guard
    fixtures/               hand-made JSON in documented response shapes
    test_*.py               plumbing tests (must pass)
    core/test_*.py          core tests (xfail until Rafael implements)
```

### 5.2 Data flow

```
            Kalshi REST (public GET)              Polymarket Gamma / CLOB / Data API (public GET)
                     |                                              |
           clients/kalshi.py                              clients/polymarket.py
                     \___________ clients/http.py (rate limit, retry, GET only) ___/
                                          |
                                   collector.py
                       snapshot (open markets, books)   backfill (resolved + history)
                                          |
                                     store.py (SQLite, WAL)
        markets | snapshots | books+book_levels | resolutions | price_history | matches | gaps | runs
              |                         |                          |
     core/matching.py         core/probability.py + core/fees.py   core/calibration.py
     (candidates -> human     (YES book, mid, fees)                (horizon pick, Brier, Murphy,
      confirm via CLI)                 |                             bootstrap, FLB)
              \______________ core/arbitrage.py ______________/          |
                                   |                                     |
                              gaps table                          tables (DataFrames)
                                   \______________ plotting.py ________/
                                                      |
                                     report.py -> reports/index.html
```

### 5.3 Module responsibilities

- `config.Settings`: every tunable value, loaded from env vars prefixed `PMCAL_`.
- `models`: dataclasses. Prices are floats in [0, 1]; timestamps are int Unix seconds UTC;
  `market_id` is the venue-native id (Kalshi ticker, Polymarket Gamma id).
- `clients/http.JsonHttpClient`: only `get_json`. Retries 429/5xx/transport errors with full
  jitter backoff, honours `Retry-After` if present. Token bucket keeps us at 5 req/s per host.
- `clients/kalshi`, `clients/polymarket`: endpoint methods plus pure `parse_*` functions that
  turn raw JSON into models. Parsers are where API quirks are handled (JSON-encoded strings,
  V1/V2 Polymarket token ids, outcome order, fixed-point strings).
- `store.Store`: schema, idempotent upserts, `resolved_with_history()` for the study.
- `collector`: jobs that combine clients and store; never raise on a single market's failure.
- `cli`: user entry points. Commands that need core code catch `NotImplementedError` and exit
  with code 2 and a message naming the function to write.
- `plotting`: charts from DataFrames with fixed column contracts (see section 7).
- `report`: one self-contained HTML file with inlined images; works offline.
- `core/*`: the study itself.

## 6. Data sources and external APIs

All endpoints below were checked against the official docs in October 2026. Everything used
is public market data needing no API key. **The project is strictly read-only**: the HTTP
client has no POST/PUT/DELETE method, and no code calls an order, portfolio or account
endpoint. Keep it that way.

### 6.1 Kalshi (docs: https://docs.kalshi.com)

- Base URL: `https://external-api.kalshi.com/trade-api/v2` (recommended). The older
  `https://api.elections.kalshi.com/trade-api/v2` is documented as still supported. Demo:
  `https://external-api.demo.kalshi.co/trade-api/v2`.
- API version: v2 (path). OpenAPI spec version 3.34.0 at time of checking.
- No auth needed (quick-start market data guide): `GET /series/{series_ticker}`,
  `GET /markets`, `GET /markets/{ticker}`, `GET /events/{event_ticker}`,
  `GET /markets/{ticker}/orderbook`.
- Also used, auth status not stated on the quick-start page (treated as public;
  **unverified, check with one call before relying on it**):
  `GET /series/{series_ticker}/markets/{ticker}/candlesticks?start_ts&end_ts&period_interval`
  (1, 60 or 1440 minutes), `GET /historical/cutoff`, `GET /historical/markets`,
  `GET /historical/markets/{ticker}/candlesticks`, `GET /markets/trades`.
- `GET /markets` params: `limit` (max 1000, default 100), `cursor`, `event_ticker`,
  `series_ticker`, `status` in {unopened, open, paused, closed, settled}, `tickers`,
  `min/max_close_ts`, `min/max_settled_ts` (filters are mutually exclusive in documented ways).
- Market object fields used: `ticker`, `event_ticker`, `title` (deprecated, still present),
  `yes_sub_title`, `open_time`, `close_time`, `status` in {initialized, inactive, active,
  closed, determined, disputed, amended, finalized}, `yes_bid_dollars`, `yes_ask_dollars`,
  `last_price_dollars`, `volume_fp`, `volume_24h_fp`, `open_interest_fp`, `result` in
  {yes, no, scalar, ""}, `rules_primary`, `rules_secondary`.
- Order book: `{"orderbook_fp": {"yes_dollars": [[price, count], ...], "no_dollars": [...]}}`.
  YES bids and NO bids only.
- Candles: `end_period_ts`, `yes_bid`/`yes_ask` OHLC (`*_dollars`), `price` OHLC of trades
  (null when no trade in the period).
- Pagination: response `cursor`; pass as `?cursor=`; empty or null ends.
- **Historical split**: markets settled before `market_settled_ts` (from
  `GET /historical/cutoff`) disappear from `/markets` and appear only under
  `/historical/markets`. Use `pmcal backfill --historical` for older data.
- Rate limits: token buckets per tier; Basic read budget 200 tokens/s, most requests cost 10
  tokens, so about 20 reads/s. 429 returns `{"error": "too many requests"}` with no
  `Retry-After`. These are documented for authenticated requests; **limits for
  unauthenticated reads are not documented (unverified)**. We self-limit to 5 req/s.
- Fee schedule: https://kalshi.com/docs/kalshi-fee-schedule.pdf (see 4.4).

### 6.2 Polymarket (docs: https://docs.polymarket.com, index at /llms.txt)

- Gamma API `https://gamma-api.polymarket.com` (market discovery, metadata):
  - `GET /markets/keyset?limit=<=100&closed=true|false&after_cursor=...` returns
    `{"markets": [...], "next_cursor": "..."}`; `next_cursor` is omitted on the last page;
    `offset` is rejected on keyset routes.
  - `GET /markets/{id}`, `GET /markets/slug/{slug}`, `GET /events/keyset`, `GET /public-search?q=`.
  - `outcomes`, `outcomePrices`, `clobTokenIds` are **JSON-encoded strings**. Decode them.
  - Protocol V2 markets (`version == "v2"`) carry outcome ids in `positionIds` (a real array)
    and may have `clobTokenIds: null`. Choose by `version`.
  - Resolution: V1 `umaResolutionStatus`, V2 `resolutionStatus` (inactive/active/resolved).
    There is no documented "winner" field; the parser infers it from `outcomePrices` of a
    closed market being ["1","0"] or ["0","1"] (**inference, verify on real data**).
  - Fee fields: `feesEnabled`, `feeSchedule`.
- CLOB API `https://clob.polymarket.com` (live state, public reads):
  - `GET /book?token_id=...`, `GET /price?token_id=...&side=BUY`, `GET /midpoint?token_id=...`,
    `GET /spread?token_id=...`, `GET /last-trade-price`.
  - `GET /prices-history?market=<token_id>&startTs&endTs&interval&fidelity` returns
    `{"history": [{"t": ..., "p": ...}]}` (interval in {max, all, 1m, 1w, 1d, 6h, 1h};
    fidelity in minutes).
- Data API v2 `https://data-api.polymarket.com`:
  - `GET /v2/prices-history?token_id&start&end&bucket_seconds` (start/end windows up to 15
    days; `bucket_seconds` 60-86400; cursor pagination) returns `{"data": [{"timestamp",
    "price", "resolution_seconds"}], "pagination": {...}}`. The client splits long ranges.
- Rate limits (Cloudflare, per IP, per 10 s, requests throttled rather than rejected): Gamma
  general 4000, `/markets` 300, `/events` 500; CLOB `/book` 1500, `/prices-history` 1000;
  Data v2 general 800, `/v2/prices-history` 200.
- Historical resolved data: available via Gamma `closed=true` plus price history endpoints.
  How far back price history goes for old markets is **unverified**; check in Milestone 2.

### 6.3 Access, terms and the UK

- **Polymarket** geographic restrictions page lists the **United Kingdom (GB) as close-only on
  both frontend and API**: no new positions. Reading public market data is not trading.
  Terms: https://polymarket.com/tos.
- **Kalshi** restricts by country in its Member Agreement. A secondary source (Coinperps,
  Oct 2026, citing Member Agreement Section VI) lists the UK as restricted; the Kalshi help
  centre article does not list countries. **Treat Kalshi trading as unavailable from the UK
  (verify in the Member Agreement)**.
- Consequence: no account, no orders, no wallet, no VPN workarounds. The project reads public
  data at a polite rate and publishes aggregate statistics. Read each venue's terms before
  publishing any dataset; publish code and aggregates, not bulk raw dumps.

## 7. Data model

### 7.1 SQLite tables (`src/pmcal/store.py`)

| Table | Key | Columns |
| --- | --- | --- |
| `markets` | (venue, market_id) | question, event_id, series_id, yes_label, status, open_ts, close_ts, category, rules_text, settlement_source, yes_token_id, no_token_id, fee_info (JSON), url, first_seen_ts, updated_ts |
| `snapshots` | snapshot_id | run_id, venue, market_id, ts, yes_bid, yes_ask, last_price, volume, open_interest, liquidity |
| `books` | book_id | run_id, venue, market_id, ts |
| `book_levels` | (book_id) | side in {yes_bid, yes_ask, no_bid, no_ask}, price, size |
| `resolutions` | (venue, market_id) | outcome (1/0/NULL), resolved_ts, status, recorded_ts |
| `price_history` | (venue, market_id, source, ts) | price |
| `matches` | (kalshi_id, polymarket_id) | score, same_direction, flags (JSON), status in {candidate, confirmed, rejected}, notes, updated_ts |
| `gaps` | gap_id | ts, kalshi_id, polymarket_id, direction, size, gross_cost, fees, net_edge, flags |
| `runs` | run_id | started_ts, finished_ts, venue, n_markets, n_books, n_errors, note |

`price_history.source` values: `kalshi_candle_trade_close`, `kalshi_candle_bid_close`,
`kalshi_candle_ask_close`, `poly_clob_prices_history`, `poly_data_prices_history`.

### 7.2 Dataclasses (`src/pmcal/models.py`)

`Venue`, `BookSide`, `Level(price, size)`, `YesBook(bids, asks)`, `Market`, `TopOfBook`,
`RawBook(levels: tuple[(BookSide, Level)])`, `Resolution`, `PricePoint`, `MatchCandidate`,
`GapResult`.

### 7.3 DataFrame contracts between core and plotting

- `reliability_table` -> `bin_lower, bin_upper, n, mean_forecast, observed_freq`
- `favourite_longshot_table` -> `bin_lower, bin_upper, n, mean_price, win_rate, return_per_dollar`
- `forecasts_at_horizon` -> `venue, market_id, category, p, y, close_ts`
- gaps chart reads the `gaps` table: `ts, kalshi_id, polymarket_id, direction, net_edge`

Change a contract only with a test update on both sides.

## 8. Milestones

Hours are for Rafael's time with Claude's help. Each has a "done when" check.

### M0. Environment (1 h)

- Run `.\setup.ps1`. Read this file and README. Open `uv run pmcal --help`.
- **Done when:** `uv run pytest` shows all plumbing tests passing and core tests xfailed;
  `uv run ruff check .` is clean; first commit exists.

### M1. Fees and books (2-3 h, one session)

- Implement `core/fees.py` and the book functions in `core/probability.py`
  (`kalshi_yes_book`, `polymarket_yes_book`, `best_bid_ask`, `mid_price`).
- Predict each test's answer before running it.
- **Done when:** `tests/core/test_fees.py` passes with the xfail line removed, and the four
  book tests in `test_probability.py` pass.

### M2. First live data (3-4 h)

- `uv run pmcal snapshot --max-pages 2` and `uv run pmcal backfill --max-markets 100`.
- Inspect with `uv run pmcal status` and a notebook. Compare 3 markets per venue against the
  website by hand. Record API surprises in DECISIONS.md and update fixtures if a shape differs.
- Verify the unverified items in section 6 (candlestick auth, Polymarket history depth,
  resolution inference).
- **Done when:** at least 300 resolved markets per venue with price history; a LOG entry
  listing any shape differences found.

### M3. Calibration metrics (5-6 h)

- Implement Brier, log loss, reliability table, Murphy decomposition, price_at_horizon,
  forecasts_at_horizon.
- **Done when:** `test_calibration.py` passes except bootstrap and FLB tests; `pmcal
  calibrate` prints Brier and REL/RES/UNC per venue; the reliability PNG exists.

### M4. Uncertainty and bias (4-5 h)

- Implement bootstrap (row and cluster), favourite-longshot table. Add a paired comparison on
  matched markets once M5 exists.
- **Done when:** all of `test_calibration.py` passes; the CLI prints CIs; FLB chart exists; a
  paragraph in `reports/` explains whether the bias is present and how sure we are.

### M5. Matching (5-6 h)

- Implement matching; run `pmcal match`; confirm or reject 20+ candidates by reading rules.
- **Done when:** `test_matching.py` passes; at least 15 confirmed pairs; precision of the
  candidate list (confirmed / reviewed) recorded in DECISIONS.md.

### M6. Gaps after fees (4-5 h)

- Implement `implied_probability`, `microprice`, `walk_book`, `remove_overround` and
  `core/arbitrage.py`. Run the collector for a week (Task Scheduler) on confirmed pairs.
- **Done when:** `test_probability.py` and `test_arbitrage.py` pass; gaps table has a week of
  data; gap chart in the report.

### M7. Write-up and CV version (4-6 h)

- Fill README results, write `reports/WRITEUP.md` (method, results, limits), build
  `pmcal report`, tidy repo, tag v1.0.
- **Done when:** the definition of done in section 13 holds.

## 9. Testing strategy and quality bar

- `pytest`. No test touches the network: `conftest.py` patches `httpx.HTTPTransport` to
  raise. Client tests use `httpx.MockTransport` and JSON fixtures.
- Core tests start xfail (`strict=False`). When a module is done, delete its `pytestmark`
  line so regressions fail loudly.
- Property tests with `hypothesis` for invariants: Murphy identity on discrete forecasts,
  fee symmetry around 0.5, normalised overround sums to 1, walk_book VWAP between best and
  worst level used.
- Every bug found in real data becomes a fixture plus a test.
- Lint: `ruff check .` and `ruff format .` clean. Types: `mypy` clean on `src/`.
- Coverage: aim for 90%+ line coverage on `src/pmcal/core/` once implemented
  (`uv run pytest --cov=pmcal --cov-report=term-missing`). Plumbing coverage is nice to have.
- Live smoke tests, if added, get `@pytest.mark.live` and are deselected by default
  (`-m "not live"`).

## 10. Commands (PowerShell)

```powershell
# setup (idempotent)
.\setup.ps1
# or by hand
uv sync
Copy-Item .env.example .env   # only if .env does not exist

# tests and quality
uv run pytest
uv run pytest tests/core -q               # core only
uv run pytest --cov=pmcal --cov-report=term-missing
uv run ruff check .
uv run ruff format .
uv run mypy

# CLI
uv run pmcal --help
uv run pmcal init-db
uv run pmcal status
uv run pmcal snapshot --venue all --max-pages 2 --top-n-books 20
uv run pmcal collect --every 300 --iterations 12
uv run pmcal backfill --venue kalshi --max-markets 300 --lookback-days 14
uv run pmcal backfill --venue kalshi --historical --max-markets 300
uv run pmcal match --min-score 0.75
uv run pmcal confirm-match KXFED-... 501 --notes "same FOMC decision, both use Fed statement"
uv run pmcal gaps --size 100
uv run pmcal calibrate --horizon-hours 24 --bins 10
uv run pmcal report; Invoke-Item reports\index.html

# schedule the collector every 15 minutes (Windows Task Scheduler)
$dir = (Get-Location).Path
schtasks /Create /SC MINUTE /MO 15 /TN "pmcal-snapshot" `
  /TR "powershell -NoProfile -Command `"cd '$dir'; uv run pmcal snapshot`""
schtasks /Delete /TN "pmcal-snapshot" /F    # to remove it
```

## 11. Conventions

- Python 3.11+, type hints everywhere in `src/`, `from __future__ import annotations`.
- Prices as floats in [0, 1]; never cents. Timestamps int Unix seconds UTC; convert to
  datetime only for display.
- Pure functions in core: no I/O, no global state, no network. Inputs and outputs are arrays,
  DataFrames or dataclasses.
- Logging via `logging.getLogger(__name__)`; no `print` outside the CLI.
- Config only via `.env` / environment (`PMCAL_*`). No secrets exist in this project; if one
  ever does, it lives in `.env`, which is git-ignored and denied to Claude Code.
- Commits: Conventional Commits, imperative mood. `feat(core): brier score with validation`,
  `fix(clients): decode V2 positionIds`, `test(core): murphy identity property`,
  `docs: decision on horizon`. One logical change per commit.
- Branches: `main` stays green. Work on `m1-fees`, `m3-calibration`, etc.; merge when tests
  pass.
- Notebooks in `notebooks/`, named `NN-topic.ipynb`; exploration only. Anything reused moves
  into `src/` with a test. Clear outputs before committing.
- Generated outputs (`reports/figures`, `reports/index.html`, the database) are git-ignored;
  commit the final figures for the write-up deliberately into `reports/final/`.

## 12. Pitfalls and traps

1. **Look-ahead bias.** Using the close price, or any point after close_ts - horizon, makes
   markets look perfectly calibrated. `price_at_horizon` must only look backwards.
2. **Stale last-trade prices.** A market with no trades for two days still shows a last
   price. Prefer mid; apply a staleness limit; report how many markets were dropped.
3. **Kalshi NO bids are YES asks.** Forgetting `1 - q` produces a crossed or inverted book.
4. **Polymarket JSON-in-JSON.** `outcomes`, `outcomePrices`, `clobTokenIds` are strings.
   `raw["outcomes"][0]` gives `"["`, not `"Yes"`.
5. **Outcome order is not fixed.** Some Yes/No markets list `["No", "Yes"]`; Gamma
   `bestBid`/`bestAsk` refer to the first outcome. The parser flips; keep the test.
6. **V1 vs V2 Polymarket ids.** V2 markets use `positionIds`; `clobTokenIds` can be null.
7. **Survivorship and the historical split.** Kalshi moves old settled markets to
   `/historical/*`; sampling only `/markets` biases the sample towards recent markets.
8. **Correlated observations.** Daily weather markets for one city, or CPI brackets for one
   print, are not independent. Use cluster bootstrap by event; report effective N.
9. **Multi-outcome events.** Each bracket is a binary market, but they share one outcome. Do
   not count a 10-bracket event as 10 independent forecasts in headline numbers without saying
   so; consider scoring one "main" bracket per event as a robustness check.
10. **Selection by volume.** Busy markets are better calibrated. State your inclusion rule
    (e.g. volume above X) and show results with and without it.
11. **50-50 and void resolutions.** Polymarket can resolve 50-50; Kalshi has scalar results
    and disputed statuses. They have outcome None and are excluded. Count them.
12. **Rule mismatch masquerading as arbitrage.** Two markets about "the Fed in December" can
    differ in meeting date, cut size, or source. Read both rule texts before confirming.
13. **Fee rounding.** Kalshi rounds up; a 1-contract trade at 10 cents pays 1 cent in fees, a
    10% cost. Gaps at small size vanish after fees.
14. **Non-simultaneous snapshots.** The two venues are read seconds apart. Fast markets move
    in that time; treat sub-second gaps on fast markets as noise.
15. **Timezones.** Kalshi times are UTC ISO strings; rule texts often say ET. Always compare in
    UTC; flag close-time differences above 24 h.
16. **Floating point.** `1 - 0.58 == 0.42000000000000004`. Round book prices to 4 dp; round
    fees with a small epsilon or `Decimal`.
17. **Being rate-limited or blocked.** Do not hammer endpoints. Keep the 5 req/s self-limit,
    cache backfills in SQLite, and never re-download what is stored.

## 13. Definition of done (CV version)

- [ ] All core functions implemented by Rafael; no xfail markers left in `tests/core/`.
- [ ] `uv run pytest`, `uv run ruff check .`, `uv run mypy` clean; core coverage >= 90%.
- [ ] At least 1,000 resolved markets scored across both venues at 2+ horizons.
- [ ] Reliability diagrams with bin counts and CIs; Murphy table; FLB chart before and after
      fees; paired venue comparison on matched markets.
- [ ] At least 15 confirmed cross-venue pairs, one week+ of gap data, gap chart.
- [ ] `reports/WRITEUP.md` (1,500-2,500 words): question, data, method, results, limits,
      what would change the conclusions.
- [ ] README with real numbers, one chart image, and how to reproduce.
- [ ] DECISIONS.md explains every judgment call (price choice, horizon, bins, inclusion rule).
- [ ] Tagged `v1.0` on GitHub.

**README must contain:** the question, the headline numbers table, one reliability chart,
method notes, reproduce commands, read-only statement, limits.

**CV bullet:** see section 1. Replace every bracket with a real number. If the result is
"both venues are well calibrated and gaps vanish after fees", that is a fine result: say it.

### 13.1 Interview questions Rafael should be able to answer

1. **Why the Brier score and not accuracy?** Strictly proper: honest probabilities minimise
   expected score; accuracy ignores confidence. Mention decomposition and the 0.25 baseline.
2. **Derive the Murphy decomposition and say when it is exact.** Group by bins, add and
   subtract obar_k; cross terms vanish when forecasts are constant within bins; otherwise a
   within-bin remainder appears.
3. **What is the difference between reliability and resolution?** Calibration vs ability to
   separate events; a forecaster always saying the base rate has REL 0 and RES 0.
4. **How did you pick the forecast for each market and why no look-ahead?** Fixed horizon,
   as-of lookup, staleness limit, numbers dropped, sensitivity to horizon.
5. **Why cluster the bootstrap?** Correlation within events; naive CIs too narrow; show the
   width ratio from his own data.
6. **Explain the favourite-longshot bias and two explanations.** Risk-love vs probability
   weighting / misperception (Snowberg and Wolfers); how fees interact; whether his data shows it.
7. **How do you get a YES ask from a Kalshi book?** 1 - best NO bid; why the API only sends
   bids.
8. **Mid vs microprice vs last: which did you use and why?** Spread, staleness, depth
   imbalance; robustness check with the other choice.
9. **Walk through the Kalshi fee for 100 contracts at 30 cents, and why fees peak at 50.**
   0.07 * 100 * 0.21 = 1.47 -> $1.47; p(1-p) is maximal at 0.5; variance of a Bernoulli.
10. **You found a 3-cent gap after fees. Is it arbitrage?** Rule differences, depth,
    simultaneity, capital lock-up and annualised return, access restrictions; most gaps were
    rule differences.
11. **How does your matcher avoid false matches, and what is its precision?** Blocking on
    close time, hard number/date checks, flags, human confirmation; precision from review log.
12. **What would you change with more data or time?** Market-maker behaviour, intraday
    calibration, logit-space recalibration, comparing to polls or forecasters.
13. **How is the collector made reliable?** Token bucket, backoff with jitter, idempotent
    upserts, per-market error isolation, WAL mode, run table.
14. **What is overround and how would you remove it?** Sum of YES prices above 1;
    multiplicative vs additive and their effect on longshots.

## 14. Stretch goals

- WebSocket feeds for order-book deltas (Kalshi and Polymarket both document market
  channels) and a latency study of cross-venue price moves.
- Recalibration: fit logistic recalibration (Platt) or isotonic regression per venue and test
  out of sample whether it improves Brier. Links to his ML module.
- Category breakdown (politics, economics, weather, sports) with a hierarchical model.
- Compare market forecasts to an external benchmark (e.g. NWS forecast probabilities for
  weather markets).
- Streamlit app reading the same SQLite file for interactive filtering.
- GitHub Actions CI running pytest, ruff and mypy on push.
- DuckDB for heavy analysis over a Parquet export if SQLite gets slow.
- Short blog post version of the write-up.

## 15. Safety, legal and ethics

- **Read-only.** No orders, no accounts, no wallets, no API keys. The HTTP client is GET-only
  and a test checks that. Do not add trading code, even "for paper trading".
- **Access rules.** Polymarket is close-only from the UK; Kalshi restricts UK residents. Do
  not use VPNs or third parties to get around this. Reading public data does not need access
  to trade.
- **Terms of use.** Read Polymarket's terms (https://polymarket.com/tos) and Kalshi's terms and
  Member Agreement before publishing data. Publish code and aggregate statistics; do not
  redistribute bulk raw data.
- **Polite usage.** 5 req/s self-limit, backoff on 429, cache everything, identify the client
  with a User-Agent.
- **No personal data.** Market data only. Do not collect trader wallet addresses, usernames,
  comments or profiles (Gamma exposes some; leave them out).
- **No financial advice.** The write-up describes measurements. It must say that gaps are not
  recommendations and that prediction markets carry gambling-related risks; UK readers should
  know the Gambling Commission treats event betting as licensed gambling.
- **Honesty.** Report negative and null results, every exclusion rule and how many markets it
  removed. Do not tune bins or horizons until a result looks interesting.
