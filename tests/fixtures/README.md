# Test fixtures

Hand-made JSON files that copy the response shapes documented at docs.kalshi.com and
docs.polymarket.com (checked October 2026). The values are invented. They are not real
market data.

When you record a real response to add a fixture:

1. Fetch it once with `curl.exe` or a browser and save the JSON here.
2. Trim it to 2-3 markets so diffs stay readable.
3. Keep the field names exactly as the venue sends them. Do not "fix" JSON-encoded strings
   such as Polymarket `outcomes`: the parser has to handle them.
4. Never include anything tied to an account (orders, fills, balances, API keys).

| File | Mimics |
| --- | --- |
| kalshi_markets_page1.json / page2 | `GET /markets` with cursor pagination |
| kalshi_markets_settled.json | settled markets: finalized yes, determined no, scalar, disputed |
| kalshi_orderbook.json | `GET /markets/{ticker}/orderbook` (`orderbook_fp`, YES and NO bids only) |
| kalshi_candlesticks.json | `GET /series/{s}/markets/{t}/candlesticks` incl. a no-trade candle |
| kalshi_series.json | `GET /series/{ticker}` with fee_type and fee_multiplier |
| polymarket_markets_page1.json / page2 | Gamma `GET /markets/keyset` (V1 and V2 markets, a No/Yes-ordered market, a non-binary market) |
| polymarket_markets_closed.json | closed markets: YES won, NO won, 50-50 |
| polymarket_book.json | CLOB `GET /book` (bids ascending, asks descending) |
| polymarket_prices_history_clob.json | CLOB `GET /prices-history` (`history: [{t, p}]`) |
| polymarket_prices_history_v2_page1/2 | Data API `GET /v2/prices-history` with cursor |
