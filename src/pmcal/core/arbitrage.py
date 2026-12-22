"""Cross-venue price gaps after fees (CORE; written by Claude at Rafael's request, see ADR-014).

The trade being measured (never executed; this project is read-only):
    Buy 1 YES on venue A at ask_A and 1 NO on venue B at (1 - bid_B).
    If both contracts settle on the same event, exactly one pays $1.
    Gross cost per pair = ask_A + (1 - bid_B).  Net edge = 1 - gross cost - fees.
    Check both directions (A=Kalshi/B=Polymarket and the reverse).

What makes a positive "net edge" not real money:
    - depth: the top-of-book size is small; use walk_book for a target size
    - fees: rounding makes small orders proportionally expensive
    - settlement differences: see matching.settlement_flags; a gap on a flagged pair is a
      bet on the difference in rules, not an arbitrage
    - capital lock-up: $1 per pair tied up until settlement; annualise the edge
    - stale quotes: Kalshi and Polymarket snapshots are taken seconds apart, not at once
    - access: Polymarket is close-only from the UK and Kalshi restricts UK residents, so
      this is a measurement exercise only
"""

from __future__ import annotations

import math
from collections.abc import Callable

from pmcal.core.probability import TOLERANCE, walk_book
from pmcal.models import GapResult, Level, MatchCandidate, YesBook

FeeFn = Callable[[float, float], float]  # (price, size) -> total fee in dollars

_SECONDS_PER_YEAR = 365 * 24 * 3600


def pair_cost(yes_ask_a: float, yes_bid_b: float) -> float:
    """Gross cost of YES on A plus NO on B, per contract: yes_ask_a + (1 - yes_bid_b)."""
    return yes_ask_a + (1 - yes_bid_b)


def gap_for_direction(
    book_yes: YesBook,
    book_no_side: YesBook,
    size: float,
    fee_yes: FeeFn,
    fee_no: FeeFn,
) -> tuple[float, float, float]:
    """Return (gross_cost_per_contract, fees_per_contract, filled_size) for buying `size`
    YES against book_yes.asks and `size` NO against book_no_side.bids (NO price = 1 - bid).

    The pair size is what BOTH books can fill, and both legs are priced at that size. If either
    side is empty no pair can be built: returns (nan, nan, 0.0).
    """
    filled = min(walk_book(book_yes.asks, size)[1], walk_book(book_no_side.bids, size)[1])
    if filled <= 0:
        return math.nan, math.nan, 0.0
    yes_vwap, _ = walk_book(book_yes.asks, filled)
    bid_vwap, _ = walk_book(book_no_side.bids, filled)

    no_vwap = 1 - bid_vwap
    gross_cost = yes_vwap + no_vwap
    fees = (fee_yes(yes_vwap, filled) + fee_no(no_vwap, filled)) / filled
    return gross_cost, fees, filled


def _flip_book(book: YesBook) -> YesBook:
    """Invert a YesBook so its YES corresponds to the other venue's NO: swap bids/asks and
    replace every price with 1 - price (the asks, reversed, become the new bids and vice
    versa, since 1 - price reverses the ranking of best-to-worst)."""
    new_bids = tuple(Level(1 - lvl.price, lvl.size) for lvl in reversed(book.asks))
    new_asks = tuple(Level(1 - lvl.price, lvl.size) for lvl in reversed(book.bids))
    return YesBook(bids=new_bids, asks=new_asks)


def cross_venue_gaps(
    match: MatchCandidate,
    kalshi_book: YesBook,
    poly_book: YesBook,
    *,
    ts: int,
    size: float,
    kalshi_fee: FeeFn,
    poly_fee: FeeFn,
) -> list[GapResult]:
    """Evaluate both directions for one confirmed match: one GapResult per direction that has
    depth on both legs (so none for an empty book).

    If match.same_direction is False, Kalshi YES corresponds to Polymarket NO: flip the
    Polymarket book first (bids <-> asks, price -> 1 - price). Carry match.flags into
    each GapResult and add "insufficient_depth" when filled < size.
    """
    if not match.same_direction:
        poly_book = _flip_book(poly_book)

    directions = [
        ("buy_yes_kalshi_buy_no_poly", kalshi_book, poly_book, kalshi_fee, poly_fee),
        ("buy_yes_poly_buy_no_kalshi", poly_book, kalshi_book, poly_fee, kalshi_fee),
    ]
    results: list[GapResult] = []
    for direction, book_a, book_b, fee_a, fee_b in directions:
        gross_cost, fees, filled = gap_for_direction(book_a, book_b, size, fee_a, fee_b)
        if filled <= 0:
            continue
        net_edge = 1 - gross_cost - fees
        flags = list(match.flags)
        if filled < size - TOLERANCE:
            flags.append("insufficient_depth")
        results.append(
            GapResult(
                ts=ts,
                kalshi_id=match.kalshi_id,
                polymarket_id=match.polymarket_id,
                direction=direction,
                size=filled,
                gross_cost=gross_cost,
                fees=fees,
                net_edge=net_edge,
                flags=flags,
            )
        )
    return results


def annualised_edge(net_edge: float, cost: float, seconds_to_settlement: int) -> float:
    """Simple annualised return: (net_edge / cost) * (365*24*3600 / seconds_to_settlement).

    Ask: why does a 1-cent edge on a market settling in 11 months beat nothing but lose to
    a UK savings account?
    """
    if seconds_to_settlement <= 0:
        raise ValueError("seconds_to_settlement must be positive")
    return (net_edge / cost) * (_SECONDS_PER_YEAR / seconds_to_settlement)
