# Decisions

One entry per decision that someone could reasonably have made differently. Newest at the
bottom. Template:

```
## ADR-NNN: title
Date: YYYY-MM-DD
Status: proposed | accepted | superseded by ADR-MMM
Context: what forced a choice
Decision: what we chose
Alternatives: what else was considered and why not
Consequences: what this makes easier or harder; how we would notice it was wrong
```

## ADR-001: strictly read-only, public endpoints only

Date: 2026-10-21
Status: accepted
Context: Polymarket lists the UK as close-only and Kalshi restricts UK residents. The research
questions need only public market data.
Decision: the HTTP client exposes only GET; no account, key, wallet or order endpoint is used.
A test asserts the client has no POST/PUT/PATCH/DELETE method.
Alternatives: authenticated Kalshi access for higher rate limits (not needed at 5 req/s, and
would need an account Rafael cannot open from the UK).
Consequences: no fills, so "gaps" are measured from quotes and depth, never realised P&L.

## ADR-002: SQLite (WAL) for storage

Date: 2026-10-21
Status: accepted
Context: the collector writes every few minutes while the report and notebooks read.
Decision: one SQLite file with WAL mode; pandas reads via `read_sql_query`.
Alternatives: DuckDB (faster analytics, but one writer process holds a file lock, which
clashes with a scheduled collector plus a notebook); Parquet files (no upserts).
Consequences: simple and stdlib. If analysis gets slow, export to Parquet and query with
DuckDB (stretch goal) without changing the collector.

## ADR-003: store raw venue-native books; normalise in core

Date: 2026-10-21
Status: accepted
Context: Kalshi sends YES and NO bids; Polymarket sends bids and asks per token. Converting to
one YES book is part of the study.
Decision: `book_levels` keeps the side as the venue sent it (`yes_bid`, `no_bid`, `yes_ask`).
`core/probability.py` builds the YES book.
Alternatives: normalise at ingest (loses the raw form; a bug would corrupt stored data).
Consequences: a normalisation bug can be fixed and re-run over history.

## ADR-004: timestamps as Unix seconds, prices as floats in [0, 1]

Date: 2026-10-21
Status: accepted
Context: Kalshi uses ISO strings and dollar strings; Polymarket mixes ISO strings, epoch
seconds and floats.
Decision: parsers convert everything to int Unix seconds (UTC) and float prices.
Consequences: horizon arithmetic is integer subtraction. Display code converts to datetime.

## ADR-005: (to decide in M3) which price is the forecast

Status: proposed
Options: mid at horizon; last trade at horizon; Kalshi candle trade close vs bid/ask close;
Polymarket price history (which the docs do not define precisely as mid or last).
Decide with data from M2 and write the reasoning here.
