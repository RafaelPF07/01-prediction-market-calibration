"""Tests for core.matching. Rafael: delete the pytestmark line once your code passes.

These are a starting point. Add a test for every false match you find in real data.
"""

from __future__ import annotations

from conftest import load
from pmcal.clients import kalshi as k
from pmcal.clients import polymarket as pm
from pmcal.core import matching as mt
from pmcal.models import Market, Venue


def _k() -> list[Market]:
    raw = (
        load("kalshi_markets_page1.json")["markets"] + load("kalshi_markets_page2.json")["markets"]
    )
    return [k.parse_market(m) for m in raw]


def _p() -> list[Market]:
    raw = (
        load("polymarket_markets_page1.json")["markets"]
        + load("polymarket_markets_page2.json")["markets"]
    )
    return [pm.parse_market(m) for m in raw]


def test_normalise_question() -> None:
    out = mt.normalise_question("  Fed cuts rates in Dec?? ")
    assert out == out.lower()
    assert "?" not in out and "  " not in out
    assert "december" in out


def test_extract_features_numbers_and_comparator() -> None:
    cpi = next(m for m in _k() if m.market_id.startswith("KXCPI"))
    f = mt.extract_features(cpi)
    assert 3.0 in f.numbers
    assert f.comparator in {">", ">="}


def test_similarity_threshold_mismatch_is_low() -> None:
    a = Market(Venue.KALSHI, "a", "CPI above 3.0% in October 2026")
    b = Market(Venue.POLYMARKET, "b", "CPI above 3.1% in October 2026")
    fa, fb = mt.extract_features(a), mt.extract_features(b)
    assert mt.similarity(fa, fa) >= 0.99
    assert mt.similarity(fa, fb) < 0.5


def test_similarity_ignores_incidental_rules_text_numbers() -> None:
    """Found on real data (2026-10-23): a real Kalshi/Polymarket Fed-decision pair scored
    only 0.27 similar because each venue's rules_text mentions a different incidental number
    (exact meeting day-of-month) even though both questions agree on the number that
    actually matters (25bps). Numbers must come from the question alone, not rules_text."""
    kalshi = Market(
        Venue.KALSHI,
        "k",
        "Will the Federal Reserve Cut rates by 25bps at their December 2026 meeting?",
        rules_text="If the Federal Reserve does a Cut of 25bps on December 09, 2026, "
        "then the market resolves to Yes.",
    )
    poly = Market(
        Venue.POLYMARKET,
        "p",
        "Will the Fed decrease interest rates by 25 bps after the December 2026 meeting?",
        rules_text="This market will resolve based on the FOMC's statement after its "
        "meeting scheduled for December 8-9, 2026.",
    )
    fk, fp = mt.extract_features(kalshi), mt.extract_features(poly)
    assert mt.similarity(fk, fp) >= 0.75


def test_similarity_rejects_shared_deadline_template() -> None:
    """Found on real data (2026-10-23): a Kalshi SCOTUS-confirmation market and a Polymarket
    OpenAI-IPO market both scored ~0.8 similar, purely from sharing the generic "Will X
    happen by December 31, 2026?" template and the same deadline -- the number-mismatch
    check doesn't catch it because the shared date numbers are equal, not different."""
    a = Market(Venue.KALSHI, "a", "Will a new Supreme Court justice be confirmed by Dec 31, 2026?")
    b = Market(Venue.POLYMARKET, "b", "Will OpenAI IPO by December 31 2026?")
    fa, fb = mt.extract_features(a), mt.extract_features(b)
    assert mt.similarity(fa, fb) < 0.5


def test_settlement_flags_close_gap() -> None:
    a = Market(Venue.KALSHI, "a", "x", close_ts=0, rules_text="r")
    b = Market(Venue.POLYMARKET, "b", "x", close_ts=3 * 86400, rules_text="r")
    assert "close_gap>24h" in mt.settlement_flags(a, b)


def test_candidate_matches_finds_fed_pair() -> None:
    cands = mt.candidate_matches(_k(), _p(), min_score=0.5)
    pairs = {(c.kalshi_id, c.polymarket_id) for c in cands}
    assert ("KXFEDDECISION-26DEC-C25", "501") in pairs
    assert all(c.polymarket_id != "503" for c in cands)  # Lakers vs Celtics matches nothing
    assert all(0.0 <= c.score <= 1.0 for c in cands)
