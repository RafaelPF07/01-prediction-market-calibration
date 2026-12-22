"""Tests for core.matching.
These are a starting point. Add a test for every false match you find in real data.
"""

from __future__ import annotations

import pytest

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


# ----- direction, entity and subject checks (all cases below are real markets) -------------


def _pair(kq: str, label: str | None, pq: str) -> float:
    a = Market(Venue.KALSHI, "k", kq, yes_label=label)
    b = Market(Venue.POLYMARKET, "p", pq, yes_label="Yes")
    return mt.similarity(mt.extract_features(a), mt.extract_features(b))


_K_FED = "Will the Federal Reserve {} at their December 2026 meeting?"
_P_FED = "Will the Fed {} after the December 2026 meeting?"


@pytest.mark.parametrize(
    ("text", "direction"),
    [
        ("Will the Federal Reserve Hike rates by 25bps?", "up"),
        ("Will the Fed increase interest rates by 25 bps?", "up"),
        ("Will the Federal Reserve Cut rates by 25bps?", "down"),
        ("Will the Fed decrease interest rates by 50+ bps?", "down"),
        ("Will the Federal Reserve Hike rates by 0bps?", "hold"),
        ("Will there be no change in Fed interest rates?", "hold"),
        ("Will it rain in London?", None),
        ("Will rates be cut or raised?", None),  # both words: ambiguous, claim nothing
        ("Will CPI be 3.0% or lower?", None),  # a comparator, not a move
    ],
)
def test_direction_extraction(text: str, direction: str | None) -> None:
    assert mt.extract_features(Market(Venue.KALSHI, "k", text)).direction == direction


def test_hike_never_matches_cut() -> None:
    """ADR-009: each Fed bracket used to match its mirror image at nearly the same score."""
    right = _pair(
        _K_FED.format("Hike rates by 25bps"),
        "Hike 25bps",
        _P_FED.format("increase interest rates by 25 bps"),
    )
    wrong = _pair(
        _K_FED.format("Hike rates by 25bps"),
        "Hike 25bps",
        _P_FED.format("decrease interest rates by 25 bps"),
    )
    assert right >= 0.75
    assert wrong < 0.5


def test_hold_matches_no_change_and_not_a_move() -> None:
    hold = _K_FED.format("Hike rates by 0bps")
    no_change = "Will there be no change in Fed interest rates after the December 2026 meeting?"
    assert _pair(hold, "Fed maintains rate", no_change) >= 0.75
    assert (
        _pair(hold, "Fed maintains rate", _P_FED.format("increase interest rates by 25 bps")) < 0.5
    )


def test_more_than_25bps_is_50_plus() -> None:
    """The Fed moves in 25bp steps, so Kalshi's ">25bps" is Polymarket's "50+ bps"."""
    big = _K_FED.format("Cut rates by >25bps")
    assert _pair(big, "Cut >25bps", _P_FED.format("decrease interest rates by 50+ bps")) >= 0.75
    assert _pair(big, "Cut >25bps", _P_FED.format("decrease interest rates by 25 bps")) < 0.5


def test_entities_are_populated() -> None:
    f = mt.extract_features(Market(Venue.KALSHI, "k", "Will the US recognize Palestine?"))
    assert {"united states", "palestine"} <= f.entities


def test_country_in_kalshi_label_must_match() -> None:
    """ADR-009: "Who will recognize Palestine?" keeps the country in yes_label only."""
    q, p = "Who will recognize Palestine?", "Will Italy recognize Palestine before 2027?"
    assert _pair(q, "Italy", p) >= 0.6
    assert _pair(q, "Austria", p) < 0.5
    assert _pair(q, "USA", "Will the US recognize Palestine before 2027?") >= 0.6


@pytest.mark.parametrize(
    ("kq", "label", "pq"),
    [
        (
            "Will Israel and Qatar normalize relations before 2027?",
            "Before Jan 1, 2027",
            "Israel and Lebanon normalize relations before 2027?",
        ),
        (
            "Will Kash Patel be arrested before Jan 2027?",
            "Kash Patel",
            "Will BP be acquired before 2027?",
        ),
        (
            "Will Donald Trump sue Michael Wolff before 2027?",
            "Michael Wolff",
            "Will Trump resign before 2027?",
        ),
        (
            "Will John Fetterman endorse Susan Collins in the 2026 Maine Senate election before "
            "Nov 3, 2026?",
            "John Fetterman",
            "Will the Republicans win the Ohio Senate race in 2026?",
        ),
    ],
)
def test_real_false_matches_now_score_low(kq: str, label: str, pq: str) -> None:
    assert _pair(kq, label, pq) < 0.5


def test_team_label_picks_the_right_side_of_a_game() -> None:
    q = "{} wins"
    assert _pair(q.format("Arsenal"), "Arsenal", "Will Arsenal FC win on 2026-12-26?") > _pair(
        q.format("Chelsea"), "Chelsea", "Will Arsenal FC win on 2026-12-26?"
    )
    assert _pair(q.format("Chelsea"), "Chelsea", "Will Arsenal FC win on 2026-12-26?") < 0.5


def test_boilerplate_not_in_rules_is_not_negation() -> None:
    a = Market(Venue.KALSHI, "k", "Will X win?", rules_text="Ties do not count.")
    b = Market(Venue.POLYMARKET, "p", "Will X win?", rules_text="Highest vote share wins.")
    assert "direction_inverted" not in mt.settlement_flags(a, b)
    assert mt.extract_features(Market(Venue.KALSHI, "k", "Will X not win?")).negated


def test_opposite_direction_is_flagged() -> None:
    a = Market(Venue.KALSHI, "k", "Will the Fed hike rates by 25bps?", rules_text="r")
    b = Market(Venue.POLYMARKET, "p", "Will the Fed cut rates by 25bps?", rules_text="r")
    assert "opposite_direction" in mt.settlement_flags(a, b)


def test_same_team_on_another_day_is_another_game() -> None:
    """Kalshi soccer titles are just "Chelsea wins"; the fixture date is only in the rules, and
    a team can play twice inside the 3-day close-time window over Christmas."""
    rules = (
        "If Chelsea wins the Chelsea vs Aston Villa professional EPL soccer game originally "
        "scheduled for Dec 21, 2026 after 90 minutes plus stoppage time, then the market "
        "resolves to Yes."
    )
    k_mkt = Market(Venue.KALSHI, "k", "Chelsea wins", yes_label="Chelsea", rules_text=rules)
    day = Market(Venue.POLYMARKET, "p", "Will Chelsea FC win on 2026-12-21?", rules_text="r")
    other = Market(Venue.POLYMARKET, "q", "Will Chelsea FC win on 2026-12-24?", rules_text="r")
    fk = mt.extract_features(k_mkt)
    assert mt.similarity(fk, mt.extract_features(day)) >= 0.75
    assert mt.similarity(fk, mt.extract_features(other)) < 0.5
    assert "date_mismatch" in mt.settlement_flags(k_mkt, other)


def test_date_extraction() -> None:
    text = "on 2026-12-26, Jan 5, 2027, December 8-9, 2026 and September 1st 2026"
    f = mt.extract_features(Market(Venue.KALSHI, "k", text))
    assert f.question_dates == ("2026-12-26", "2027-01-05", "2026-12-09", "2026-09-01")


def test_deadline_wording_one_day_apart_is_not_a_conflict() -> None:
    a = Market(Venue.KALSHI, "k", "Will X happen before Jan 1, 2027?")
    b = Market(Venue.POLYMARKET, "p", "Will X happen by December 31, 2026?")
    assert "date_mismatch" not in mt.settlement_flags(a, b)


@pytest.mark.parametrize(
    ("kq", "label", "pq", "same"),
    [
        # Kalshi labels a party market with the candidate's name
        (
            "Will Democratics win the Senate race in Texas?",
            "James Talarico",
            "Will the Democrats win the Texas Senate race in 2026?",
            True,
        ),
        (
            "Will Democratics win the Senate race in Texas?",
            "James Talarico",
            "Will the Republicans win the Texas Senate race in 2026?",
            False,
        ),
        (
            "Will the Republican party win the governorship in Texas",
            "Greg Abbott",
            "Will the Republicans win the Texas governor race in 2026?",
            True,
        ),
        (
            "Will Democrats win the House in 2026?",
            "Democratic Party",
            "Will the Democrats win the Arizona governor race in 2026?",
            False,
        ),
        (
            "Manchester City wins",
            "Manchester City",
            "Will Manchester United FC win on 2026-12-08?",
            False,
        ),
        (
            "Real Madrid wins",
            "Real Madrid",
            "Will Club Atl\u00e9tico de Madrid win on 2026-12-02?",
            False,
        ),
        (
            "Real Sociedad wins",
            "Real Sociedad",
            "Will Real Sociedad de F\u00fatbol win on 2026-12-02?",
            True,
        ),
        ("Virginia wins", "Virginia", "Will Person A win the Virginia Senate race in 2026?", False),
        (
            "Both Teams To Score",
            "Both Teams To Score",
            "SD Huesca vs. Girona FC: Both Teams to Score",
            False,
        ),
    ],
)
def test_real_pairs_from_december(kq: str, label: str, pq: str, same: bool) -> None:
    score = _pair(kq, label, pq)
    assert score >= 0.75 if same else score < 0.75


@pytest.mark.parametrize(
    "pq",
    [
        "Will the Republicans win the Alabama governor race in 2026?",
        "Will the Republican Party candidate win the 2026 Alabama Senate election by 35% or more?",
    ],
)
def test_office_and_margin_must_match(pq: str) -> None:
    q = "Will Republicans win the Senate race in Alabama?"
    assert _pair(q, "Barry Moore", pq) < 0.75
    assert (
        _pair(q, "Barry Moore", "Will the Republicans win the Alabama Senate race in 2026?") > 0.9
    )


def test_more_than_25bps_in_words() -> None:
    q = "Will the Reserve Bank of India hike more than 25bps at the December meeting?"
    p = "Will the Reserve Bank of India increase the repo rate by 25 bps at the December meeting?"
    assert _pair(q, "Hike more than 25bps", p) < 0.5


def test_comparators_quoted_in_rules_do_not_break_a_pair() -> None:
    """Kalshi's Fed rules quote the other brackets, Polymarket's do not."""
    k_mkt = Market(
        Venue.KALSHI,
        "k",
        _K_FED.format("Hike rates by 25bps"),
        yes_label="Hike 25bps",
        rules_text="a 50-basis-point hike resolves Hike more than 25 bps to Yes",
    )
    p_mkt = Market(
        Venue.POLYMARKET,
        "p",
        _P_FED.format("increase interest rates by 25 bps"),
        rules_text="Changes of 25 bps or lower are rounded up.",
    )
    assert mt.similarity(mt.extract_features(k_mkt), mt.extract_features(p_mkt)) >= 0.75
