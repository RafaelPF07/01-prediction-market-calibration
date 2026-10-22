"""Tests for core.arbitrage. Rafael: delete the pytestmark line once your code passes."""

from __future__ import annotations

import pytest

from pmcal.core import arbitrage as arb
from pmcal.models import Level, MatchCandidate, YesBook

pytestmark = pytest.mark.xfail(reason="core: not implemented yet", strict=False)


def zero_fee(price: float, size: float) -> float:
    return 0.0


def flat_cent(price: float, size: float) -> float:
    return 0.01 * size


def test_pair_cost() -> None:
    assert arb.pair_cost(0.43, 0.44) == pytest.approx(0.99)


def test_gap_for_direction_no_fees() -> None:
    yes = YesBook(bids=(Level(0.42, 100),), asks=(Level(0.43, 100),))
    other = YesBook(bids=(Level(0.60, 100),), asks=(Level(0.61, 100),))
    gross, fee, filled = arb.gap_for_direction(yes, other, 100, zero_fee, zero_fee)
    assert gross == pytest.approx(0.43 + 0.40)
    assert fee == 0.0 and filled == 100


def test_cross_venue_gaps_both_directions_and_flags() -> None:
    kb = YesBook(bids=(Level(0.42, 50),), asks=(Level(0.43, 50),))
    pb = YesBook(bids=(Level(0.60, 500),), asks=(Level(0.61, 500),))
    match = MatchCandidate("K", "P", 0.9, flags=["different_source"], status="confirmed")
    out = arb.cross_venue_gaps(
        match, kb, pb, ts=1, size=100, kalshi_fee=flat_cent, poly_fee=flat_cent
    )
    assert len(out) == 2
    best = max(out, key=lambda g: g.net_edge)
    assert best.direction == "buy_yes_kalshi_buy_no_poly"
    assert best.net_edge == pytest.approx(1 - (0.43 + 0.40) - 0.02)
    assert "different_source" in best.flags
    assert "insufficient_depth" in best.flags  # only 50 on the Kalshi ask


def test_inverted_match_flips_polymarket_book() -> None:
    kb = YesBook(bids=(Level(0.42, 100),), asks=(Level(0.43, 100),))
    # Polymarket YES here means Kalshi NO. Its YES bid 0.40 is a Kalshi-YES ask of 0.60.
    pb = YesBook(bids=(Level(0.40, 100),), asks=(Level(0.41, 100),))
    match = MatchCandidate("K", "P", 0.9, same_direction=False, status="confirmed")
    out = arb.cross_venue_gaps(match, kb, pb, ts=1, size=10, kalshi_fee=zero_fee, poly_fee=zero_fee)
    k_yes_p_no = next(g for g in out if g.direction == "buy_yes_kalshi_buy_no_poly")
    # Buying "NO on Polymarket" in Kalshi terms = buying Polymarket YES at its ask 0.41
    assert k_yes_p_no.gross_cost == pytest.approx(0.43 + 0.41)


def test_annualised_edge() -> None:
    assert arb.annualised_edge(0.01, 0.99, 365 * 24 * 3600) == pytest.approx(0.01 / 0.99)
    with pytest.raises(ValueError):
        arb.annualised_edge(0.01, 0.99, 0)
