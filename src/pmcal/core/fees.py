"""Venue fee formulas (CORE: Rafael writes these).

Sources (checked October 2026, re-check before trusting numbers):
- Kalshi fee schedule PDF, "last updated and effective July 7, 2026":
      taker fee = round_up(M * 0.07   * C * P * (1 - P))
      maker fee = round_up(M * 0.0175 * C * P * (1 - P))
  P = price in dollars, C = contracts, M = multiplier (taker default 1, maker default 0;
  per-series values via GET /series/{ticker} -> fee_type, fee_multiplier).
  Rounding: the schedule says round up so that fee + position cost lands on a centicent
  ($0.0001); the API fee-rounding page adds per-order accumulators. For research, rounding
  the fee UP to the next cent per order is a conservative simplification. State which you use.
- Polymarket docs (trading/fees): taker fee = C * feeRate * p * (1 - p); makers pay 0.
  Per-market parameters come from Gamma `feeSchedule` {rate, exponent, takerOnly, rebateRate}.
  Example rates: crypto 0.07, sports 0.05, politics 0.04, geopolitics 0. Fees round to 5 dp.
  The `exponent` field exists in the schema; the docs formula has no exponent. Treat
  exponent == 1 as the documented case and flag anything else.
"""

from __future__ import annotations

import math


def kalshi_fee(
    price: float,
    contracts: float,
    *,
    maker: bool = False,
    multiplier: float | None = None,
    round_to: float = 0.01,
) -> float:
    """Total Kalshi fee in dollars for one order of `contracts` at `price`.

    Args:
        price: execution price in dollars, 0 < price < 1.
        contracts: number of contracts (can be fractional on Kalshi, min 0.01).
        maker: True for resting (maker) fills, which use the 0.0175 rate.
        multiplier: series fee multiplier; None means the default (1 taker, 0 maker).
        round_to: round the fee UP to a multiple of this (0.01 = next cent).

    Hints:
        - Fee peaks at P = 0.5. Predict: fee for 100 contracts at 0.50 as taker? (answer: 1.75)
        - Rounding up with floats: 1.75 might be 1.7500000000000002. Think about math.ceil and
          a small epsilon, or use decimal.Decimal.
        - Validate inputs: raise ValueError for price outside (0, 1) or contracts < 0.
    """
    if (price >= 1) or (price <= 0):
        raise ValueError

    rate = 0.0175 if maker else 0.07
    if multiplier is None:
        multiplier = 0.0 if maker else 1.0

    raw_fee = multiplier * rate * contracts * price * (1 - price)
    fee_cents = math.ceil(100 * raw_fee - 1e-9)
    return fee_cents / 100



def polymarket_fee(
    price: float,
    shares: float,
    *,
    fee_rate: float,
    exponent: float = 1.0,
    maker: bool = False,
) -> float:
    """Total Polymarket taker fee in USDC for `shares` at `price`.

    Args:
        price: execution price, 0 < price < 1.
        shares: number of shares.
        fee_rate: market's feeSchedule.rate (e.g. 0.04 politics). 0 means fee-free.
        exponent: feeSchedule.exponent. Documented formula corresponds to 1.
        maker: makers pay nothing.

    Hints:
        - Docs example: 100 shares at 0.50 with rate 0.07 -> 1.75 USDC.
        - Round to 5 decimal places. Decide: round half up, or round up? Write down why.
        - Symmetry check: fee(0.3) == fee(0.7). Write a test for it.
    """
    if (price >= 1) or (price <= 0):
        raise ValueError

    if maker:
        return 0.0

    raw_fee = shares * fee_rate * (price * (1 - price)) ** exponent
    fee_units = math.ceil(100_000 * raw_fee - 1e-9)
    return float(fee_units) / 100_000


def fee_per_contract(
    venue: str, price: float, size: float, **fee_params: float | bool | None
) -> float:
    """Fee per contract/share for an order of `size` at `price` on `venue`.

    Used by arbitrage.py so it can compare venues per $1 of payout.
    Hint: total fee / size, but note rounding makes this depend on size. Why does that matter
    for small arbitrage sizes?
    """
    total_fee: float
    if venue == "kalshi":
        total_fee = kalshi_fee(price, size, **fee_params)  # type: ignore[arg-type]
    elif venue == "polymarket":
        total_fee = polymarket_fee(price, size, **fee_params)  # type: ignore[arg-type]
    else:
        raise ValueError(f"unknown venue: {venue!r}")

    return total_fee / size
    raise NotImplementedError("Rafael: dispatch to kalshi_fee / polymarket_fee and divide by size.")
