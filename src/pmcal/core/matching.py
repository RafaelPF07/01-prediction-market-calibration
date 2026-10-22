"""Cross-venue contract matching (CORE: Rafael writes these).

Goal: pair a Kalshi market with a Polymarket market that pays out on the SAME event.
Text similarity finds candidates; rules decide whether they are truly equivalent; a human
confirms (`pmcal confirm-match`). Never compute gaps on unconfirmed matches in the write-up.

Things that make two similar-looking contracts different (each should become a flag):
- different close / expiry dates or time zones ("by end of 2026" ET vs UTC)
- different thresholds or inclusivity ("above 3.0%" vs "3.0% or higher")
- different resolution sources (BLS first print vs revised; AP call vs certification)
- different handling of edge cases (postponed game, candidate withdraws, 50-50 resolution)
- inverted direction (Kalshi "Will X stay below" vs Polymarket "Will X exceed")
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from pmcal.models import Market, MatchCandidate


@dataclass(frozen=True)
class MatchFeatures:
    """Structured facts pulled out of a market's question and rules."""

    normalised_text: str
    numbers: tuple[float, ...] = ()
    dates: tuple[str, ...] = ()  # ISO dates found in text
    entities: frozenset[str] = field(default_factory=frozenset)
    comparator: str | None = None  # ">", ">=", "<", "<=", "=" or None
    negated: bool = False


def normalise_question(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace, expand common abbreviations.

    Examples to make pass: "Fed cuts rates in Dec?" and "Will the Federal Reserve cut rates
    in December?" should normalise to strings that share most tokens.
    """
    raise NotImplementedError("Rafael: implement text normalisation.")


def extract_features(market: Market) -> MatchFeatures:
    """Pull numbers, dates, comparator words and negation out of question + rules_text.

    Start simple with regex. Do not try to parse every English sentence: aim for the
    categories you actually match (economics prints, Fed decisions, elections, sports).
    """
    raise NotImplementedError("Rafael: regex out numbers, dates, comparators.")


def similarity(a: MatchFeatures, b: MatchFeatures) -> float:
    """Score in [0, 1]. Suggested: rapidfuzz.fuzz.token_set_ratio / 100 on text, then
    penalise number or date mismatches hard (a CPI 3.0 vs 3.1 bracket is a different bet)."""
    raise NotImplementedError("Rafael: combine fuzzy text score with hard feature checks.")


def settlement_flags(kalshi: Market, poly: Market) -> list[str]:
    """Return flags for every known way the two contracts could settle differently.

    Suggested flag names: "close_gap>24h", "different_source", "threshold_mismatch",
    "comparator_mismatch", "direction_inverted", "poly_5050_possible", "missing_rules".
    """
    raise NotImplementedError("Rafael: compare close_ts, settlement_source, features.")


def candidate_matches(
    kalshi_markets: Sequence[Market],
    poly_markets: Sequence[Market],
    *,
    min_score: float = 0.75,
    max_close_gap_seconds: int = 3 * 24 * 3600,
    top_k: int = 3,
) -> list[MatchCandidate]:
    """Return up to top_k candidates per Kalshi market, best first.

    Blocking first: only compare pairs whose close times are within max_close_gap_seconds,
    otherwise this is O(n*m) fuzzy comparisons. Then score, filter by min_score, attach
    settlement_flags and same_direction.
    """
    raise NotImplementedError("Rafael: block on close time, score, flag, keep top_k.")
