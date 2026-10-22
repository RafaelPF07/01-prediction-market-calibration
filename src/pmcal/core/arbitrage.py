"""Cross-venue price gaps after fees (CORE: Rafael writes these).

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

from collections.abc import Callable

from pmcal.models import GapResult, MatchCandidate, YesBook

FeeFn = Callable[[float, float], float]  # (price, size) -> total fee in dollars


def pair_cost(yes_ask_a: float, yes_bid_b: float) -> float:
    """Gross cost of YES on A plus NO on B, per contract: yes_ask_a + (1 - yes_bid_b)."""
    raise NotImplementedError("Rafael: one line, but write the test that proves the sign.")


def gap_for_direction(
    book_yes: YesBook,
    book_no_side: YesBook,
    size: float,
    fee_yes: FeeFn,
    fee_no: FeeFn,
) -> tuple[float, float, float]:
    """Return (gross_cost_per_contract, fees_per_contract, filled_size) for buying `size`
    YES against book_yes.asks and `size` NO against book_no_side.bids (NO price = 1 - bid).

    Use probability.walk_book on both legs. The pair size is min(filled_yes, filled_no).
    """
    raise NotImplementedError("Rafael: walk both books, compute VWAPs, fees per contract.")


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
    """Evaluate both directions for one confirmed match and return two GapResults.

    If match.same_direction is False, Kalshi YES corresponds to Polymarket NO: flip the
    Polymarket book first (bids <-> asks, price -> 1 - price). Carry match.flags into
    each GapResult and add "insufficient_depth" when filled < size.
    """
    raise NotImplementedError("Rafael: both directions, flip if inverted, attach flags.")


def annualised_edge(net_edge: float, cost: float, seconds_to_settlement: int) -> float:
    """Simple annualised return: (net_edge / cost) * (365*24*3600 / seconds_to_settlement).

    Ask: why does a 1-cent edge on a market settling in 11 months beat nothing but lose to
    a UK savings account?
    """
    raise NotImplementedError("Rafael: implement and guard seconds_to_settlement <= 0.")
