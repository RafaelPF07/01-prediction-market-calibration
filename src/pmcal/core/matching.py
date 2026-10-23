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

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from pmcal.models import Market, MatchCandidate

_ABBREVIATIONS = {
    "jan": "january",
    "feb": "february",
    "mar": "march",
    "apr": "april",
    "jun": "june",
    "jul": "july",
    "aug": "august",
    "sep": "september",
    "sept": "september",
    "oct": "october",
    "nov": "november",
    "dec": "december",
    "fed": "federal reserve",
    "bps": "basis points",
    "cpi": "consumer price index",
}

_TEMPLATE_WORDS = frozenset(
    {
        "will",
        "a",
        "an",
        "the",
        "to",
        "by",
        "in",
        "on",
        "of",
        "for",
        "is",
        "are",
        "be",
        "if",
        "then",
        "this",
        "that",
        "market",
        "resolves",
        "resolve",
        "yes",
        "no",
        "and",
        "or",
        "at",
        "new",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    }
)

_GT_WORDS = r"\b(above|more than|greater than|exceeds|over)\b"
_GTE_WORDS = r"\b(at least|or higher|or more)\b"
_LT_WORDS = r"\b(below|less than|under)\b"
_LTE_WORDS = r"\b(at most|or lower|or less)\b"
_EQ_WORDS = r"\b(equal to|exactly)\b"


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
    out = text.lower()
    # split "25bps" / "60f" into separate tokens before expanding abbreviations
    out = re.sub(r"(\d)([a-z])", r"\1 \2", out)
    out = re.sub(r"([a-z])(\d)", r"\1 \2", out)
    for abbrev, expansion in _ABBREVIATIONS.items():
        out = re.sub(rf"\b{abbrev}\b", expansion, out)
    out = re.sub(r"[^a-z0-9\s]", " ", out)
    return re.sub(r"\s+", " ", out).strip()


def _extract_comparator(normalised_text: str) -> str | None:
    if re.search(_GT_WORDS, normalised_text):
        return ">"
    if re.search(_GTE_WORDS, normalised_text):
        return ">="
    if re.search(_LT_WORDS, normalised_text):
        return "<"
    if re.search(_LTE_WORDS, normalised_text):
        return "<="
    if re.search(_EQ_WORDS, normalised_text):
        return "="
    return None


def extract_features(market: Market) -> MatchFeatures:
    """Pull numbers, dates, comparator words and negation out of question + rules_text.

    Start simple with regex. Do not try to parse every English sentence: aim for the
    categories you actually match (economics prints, Fed decisions, elections, sports).
    """
    # Rules text tends to end in boilerplate ("...the market resolves to Yes if...") that is
    # nearly identical across unrelated markets; fuzzy-matching on it would score two
    # unrelated markets as similar just because they share that boilerplate. Use the question
    # alone for the text that similarity() compares AND for the hard number-mismatch check:
    # rules_text often repeats the question's number but adds its own incidental ones (an
    # exact meeting day-of-month, a specific calendar date) that differ between venues'
    # wording even for a genuinely identical bet -- found on real data, where a Kalshi and
    # Polymarket market both betting on "Fed cuts 25bps in December 2026" scored only 0.27
    # similar because their rules text mentioned different meeting-day numbers. Comparator
    # and dates still read question + rules, since the precise wording sometimes only
    # appears there and they don't suffer the same false-mismatch problem.
    raw = f"{market.question} {market.rules_text or ''}"
    negated = bool(re.search(r"\bnot\b|n't\b", raw.lower()))
    normalised = normalise_question(market.question)
    numbers = tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", normalised))
    dates = tuple(re.findall(r"\d{4}-\d{2}-\d{2}", raw))
    comparator = _extract_comparator(normalise_question(raw))
    return MatchFeatures(
        normalised_text=normalised,
        numbers=numbers,
        dates=dates,
        entities=frozenset(),
        comparator=comparator,
        negated=negated,
    )


def _content_tokens(normalised_text: str) -> set[str]:
    """Tokens with the generic "Will X happen by <month> <day>, <year>?" template words,
    month names and bare numbers removed, leaving the words that actually name the event."""
    return {
        token
        for token in normalised_text.split()
        if token not in _TEMPLATE_WORDS and not token.isdigit()
    }


def similarity(a: MatchFeatures, b: MatchFeatures) -> float:
    """Score in [0, 1]. Suggested: rapidfuzz.fuzz.token_set_ratio / 100 on text, then
    penalise number or date mismatches hard (a CPI 3.0 vs 3.1 bracket is a different bet)."""
    score = fuzz.token_set_ratio(a.normalised_text, b.normalised_text) / 100
    if a.numbers and b.numbers and set(a.numbers) != set(b.numbers):
        score *= 0.3
    if a.comparator and b.comparator and a.comparator != b.comparator:
        score *= 0.5
    if a.negated != b.negated:
        score *= 0.5

    # Many markets share the same "Will X happen by <date>?" template and the same
    # deadline, with zero real overlap in what X actually is (e.g. "Will a new Supreme
    # Court justice be confirmed by Dec 31, 2026?" vs "Will OpenAI IPO by December 31
    # 2026?"). The number check above doesn't catch this because the shared date numbers
    # match exactly; only the template, not the subject, is shared. Require some overlap
    # in the non-template content words too.
    content_a, content_b = _content_tokens(a.normalised_text), _content_tokens(b.normalised_text)
    if content_a and content_b:
        overlap = len(content_a & content_b) / min(len(content_a), len(content_b))
        if overlap < 0.2:
            score *= 0.3

    return max(0.0, min(1.0, score))


def settlement_flags(kalshi: Market, poly: Market) -> list[str]:
    """Return flags for every known way the two contracts could settle differently.

    Suggested flag names: "close_gap>24h", "different_source", "threshold_mismatch",
    "comparator_mismatch", "direction_inverted", "poly_5050_possible", "missing_rules".
    """
    flags: list[str] = []
    if (
        kalshi.close_ts is not None
        and poly.close_ts is not None
        and abs(kalshi.close_ts - poly.close_ts) > 24 * 3600
    ):
        flags.append("close_gap>24h")
    if (
        kalshi.settlement_source
        and poly.settlement_source
        and kalshi.settlement_source != poly.settlement_source
    ):
        flags.append("different_source")

    fk, fp = extract_features(kalshi), extract_features(poly)
    if fk.numbers and fp.numbers and set(fk.numbers) != set(fp.numbers):
        flags.append("threshold_mismatch")
    if fk.comparator and fp.comparator and fk.comparator != fp.comparator:
        flags.append("comparator_mismatch")
    if fk.negated != fp.negated:
        flags.append("direction_inverted")
    if not kalshi.rules_text or not poly.rules_text:
        flags.append("missing_rules")
    return flags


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
    poly_features = [(pmkt, extract_features(pmkt)) for pmkt in poly_markets]
    results: list[MatchCandidate] = []

    for kmkt in kalshi_markets:
        fk = extract_features(kmkt)
        scored: list[tuple[float, Market]] = []
        for pmkt, fp in poly_features:
            if (
                kmkt.close_ts is not None
                and pmkt.close_ts is not None
                and abs(kmkt.close_ts - pmkt.close_ts) > max_close_gap_seconds
            ):
                continue
            score = similarity(fk, fp)
            if score < min_score:
                continue
            scored.append((score, pmkt))

        scored.sort(key=lambda item: item[0], reverse=True)
        for score, pmkt in scored[:top_k]:
            flags = settlement_flags(kmkt, pmkt)
            results.append(
                MatchCandidate(
                    kalshi_id=kmkt.market_id,
                    polymarket_id=pmkt.market_id,
                    score=score,
                    same_direction="direction_inverted" not in flags,
                    flags=flags,
                )
            )
    return results
