"""Cross-venue contract matching (CORE; written by Claude at Rafael's request, see ADR-014).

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

import calendar
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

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
    "u s": "united states",
    "us": "united states",
    "usa": "united states",
    "uk": "united kingdom",
    "democrat": "democratic",
    "democrats": "democratic",
    "democratics": "democratic",
    "governorship": "governor",
    "republicans": "republican",
    "winner": "win",
    "wins": "win",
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
        "vs",
        "before",
        "after",
        "during",
        "between",
        "their",
        "there",
        "who",
        "what",
        "which",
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

# Words that say which way something moves. Checked on the question only: rule texts list every
# possible outcome ("a hike resolves ... a cut resolves ..."), so they always contain both.
_UP_WORDS = r"\b(hikes?|hiked|raises?|raised|increases?|increased)\b"
_DOWN_WORDS = r"\b(cuts?|decreases?|decreased|lowers?|lowered|reduces?|reduced)\b"
_HOLD_WORDS = r"\b(no change|unchanged|maintains?|holds?)\b"
_DIRECTION_TOKENS = frozenset(
    {"hike", "raise", "increase", "cut", "decrease", "lower", "reduce", "maintains", "hold"}
)

# Capitalised words that name nothing. "City" and "United" are NOT here: they are the whole
# difference between the two Manchester clubs.
_NOT_NAMES = frozenset(
    {"fc", "afc", "cf", "sc", "ac", "cd", "club", "party", "both", "teams", "team", "score", "win"}
)

# Names (and offices) where a mismatch settles the question: two markets that each name a
# different one of these are about different things. Multi-word names stay together.
_KNOWN_NAMES = (
    "united states|united kingdom|saudi arabia|south korea|north korea|new zealand|south africa|"
    "israel|lebanon|syria|iran|iraq|qatar|egypt|turkey|jordan|yemen|russia|ukraine|china|taiwan|"
    "japan|india|pakistan|australia|austria|belgium|canada|mexico|brazil|argentina|chile|peru|"
    "colombia|venezuela|cuba|panama|greenland|denmark|norway|sweden|finland|netherlands|germany|"
    "france|spain|portugal|italy|greece|switzerland|poland|hungary|romania|ireland|singapore|"
    "democratic|republican|senate|house|governor|mayor|"
    "new york|new jersey|new hampshire|new mexico|north carolina|south carolina|north dakota|"
    "south dakota|west virginia|rhode island|alabama|alaska|arizona|arkansas|california|"
    "colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|"
    "kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|"
    "montana|nebraska|nevada|ohio|oklahoma|oregon|pennsylvania|tennessee|texas|utah|vermont|"
    "virginia|washington|wisconsin|wyoming"
)
_KNOWN_RE = re.compile(rf"\b(?:{_KNOWN_NAMES})\b")
_KNOWN_SET = frozenset(_KNOWN_NAMES.split("|"))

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
    dates: tuple[str, ...] = ()  # ISO dates found in question + rules
    question_dates: tuple[str, ...] = ()  # ISO dates found in the question itself
    entities: frozenset[str] = field(default_factory=frozenset)  # names, lowercased
    subject: frozenset[str] = field(default_factory=frozenset)  # names in the outcome label
    label_only: frozenset[str] = field(default_factory=frozenset)  # in the label, not the question
    direction: str | None = None  # "up", "down", "hold" or None
    percentages: tuple[float, ...] = ()  # numbers with a % sign in the question
    question_comparator: str | None = None  # same, but only if the question itself says it
    comparator: str | None = None  # ">", ">=", "<", "<=", "=" or None
    negated: bool = False


def normalise_question(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace, expand common abbreviations.

    Examples to make pass: "Fed cuts rates in Dec?" and "Will the Federal Reserve cut rates
    in December?" should normalise to strings that share most tokens.
    """
    plain = unicodedata.normalize("NFKD", text)  # "Atl\u00e9tico" -> "Atletico"
    out = "".join(ch for ch in plain if not unicodedata.combining(ch)).lower()
    # The Fed moves in 25bp steps: ">25bps" (Kalshi) and "50+ bps" (Polymarket) are one bracket.
    out = re.sub(r"(?:>|\bmore than )\s*25\s*(?=bps)", "50 ", out)
    # Kalshi words the hold bracket as "Hike rates by 0bps".
    out = re.sub(r"\b(?:hike|cut) rates by 0\s*bps", "no change in rates", out)
    out = re.sub(r"\bu\.s\.(a\.)?", "us", out)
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


_MONTHS = tuple(calendar.month_name[1:])
_WRITTEN_DATE = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? "
    r"(?:\d{1,2}\s*[-\u2013]\s*)?(\d{1,2})(?:st|nd|rd|th)?,? (\d{4})\b"
)


def _extract_dates(text: str) -> tuple[str, ...]:
    """Full dates as ISO strings: "2026-12-26", "Dec 26, 2026", "December 8-9, 2026" (last day)."""
    found = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    for month, day, year in _WRITTEN_DATE.findall(text.lower()):
        number = next(i for i, name in enumerate(_MONTHS, 1) if name.lower().startswith(month))
        found.append(f"{year}-{number:02d}-{int(day):02d}")
    return tuple(found)


def _days_apart(a: str, b: str) -> int:
    try:
        return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except ValueError:  # "2026-13-45" is a number that looks like a date
        return 0


def _date_conflict(a: MatchFeatures, b: MatchFeatures) -> bool:
    """One question names a day and the other market only mentions other days.

    One day of slack: "by December 31" and "before January 1" are the same deadline, and US
    evening games fall on the next day in UTC.
    """
    for x, y in ((a, b), (b, a)):
        apart = [_days_apart(d, e) > 1 for d in x.question_dates for e in y.dates]
        if apart and all(apart):
            return True
    return False


def _extract_direction(normalised_text: str) -> str | None:
    """Which way the question says something moves. None if it says nothing, or says both."""
    text = re.sub(r"\bor lower\b", " ", normalised_text)  # a comparator, not a move
    if re.search(_HOLD_WORDS, text):
        return "hold"
    up, down = re.search(_UP_WORDS, text), re.search(_DOWN_WORDS, text)
    if bool(up) == bool(down):
        return None
    return "up" if up else "down"


def _extract_entities(text: str) -> frozenset[str]:
    """Names in `text`: known places and parties, plus every other capitalised word.

    Capital letters are a cheap proper-noun detector and need the original text, before
    normalise_question() lowercases it. Template words ("Will"), months, club prefixes ("FC")
    and Kalshi's capitalised verbs ("Cut") are removed.
    """
    normalised = normalise_question(text)
    names = set(_KNOWN_RE.findall(normalised))
    inside_known = {word for name in names for word in name.split()}
    for word in re.findall(r"\b[^\W\d_a-z][\w.'-]*", text):
        for token in normalise_question(word).split():
            if (
                len(token) > 1
                and not token.isdigit()
                and token not in _TEMPLATE_WORDS
                and token not in _DIRECTION_TOKENS
                and token not in _NOT_NAMES
                and token not in inside_known
            ):
                names.add(token)
    return frozenset(names)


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
    # Question only: nearly every rule text contains "not" somewhere ("ties do not count").
    negated = bool(re.search(r"\bnot\b|n't\b", market.question.lower()))
    normalised = normalise_question(market.question)
    numbers = tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", normalised))
    dates = _extract_dates(raw)
    comparator = _extract_comparator(normalise_question(raw))
    # Kalshi often keeps the thing being bet on in the outcome label ("Who will recognize
    # Palestine?" + "Italy"), so the label's names are the subject of the market.
    label = market.yes_label or ""
    subject = _extract_entities(label) if label.lower() not in {"yes", "no"} else frozenset()
    question_names = _extract_entities(market.question)
    return MatchFeatures(
        normalised_text=normalised,
        numbers=numbers,
        dates=dates,
        question_dates=_extract_dates(market.question),
        entities=question_names | subject,
        subject=subject,
        label_only=subject - question_names,
        direction=_extract_direction(normalised),
        percentages=tuple(float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", market.question)),
        question_comparator=_extract_comparator(normalised),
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


def _subject_conflict(a: MatchFeatures, b: MatchFeatures) -> bool:
    """a's outcome label names something that b never mentions.

    Not applied when a's question already names every place and party in b: Kalshi labels
    "Will Democrats win the Senate race in Texas?" with the candidate, which Polymarket omits.
    """
    if not a.subject or not b.entities or a.subject & b.entities:
        return False
    known_b = b.entities & _KNOWN_SET
    return not (known_b and known_b <= a.entities)


def _entity_conflict(a: MatchFeatures, b: MatchFeatures) -> bool:
    """True if the names in the two markets show they are about different things."""
    only_a, only_b = a.entities - b.entities, b.entities - a.entities
    if only_a - a.label_only and only_b - b.label_only:  # each question has a name the other lacks
        return True
    return _subject_conflict(a, b) or _subject_conflict(b, a)


def similarity(a: MatchFeatures, b: MatchFeatures) -> float:
    """Score in [0, 1]. Suggested: rapidfuzz.fuzz.token_set_ratio / 100 on text, then
    penalise number or date mismatches hard (a CPI 3.0 vs 3.1 bracket is a different bet)."""
    score = fuzz.token_set_ratio(a.normalised_text, b.normalised_text) / 100
    if a.numbers and b.numbers and set(a.numbers) != set(b.numbers):
        score *= 0.3
    if bool(a.percentages) != bool(b.percentages):  # "win" vs "win by 35% or more"
        score *= 0.5
    # Rule texts explain other brackets too ("a hike of more than 25bps resolves ..."), so only
    # comparators in the questions count against a pair; the rules version is just a flag.
    if (
        a.question_comparator
        and b.question_comparator
        and a.question_comparator != b.question_comparator
    ):
        score *= 0.5
    if a.negated != b.negated:
        score *= 0.5

    if a.direction and b.direction and a.direction != b.direction:
        score *= 0.3
    if _entity_conflict(a, b):
        score *= 0.3
    if bool(a.entities) != bool(b.entities):  # "Both Teams To Score" could be any game
        score *= 0.5
    if _date_conflict(a, b):
        score *= 0.3

    # Many markets share the same "Will X happen by <date>?" template and the same
    # deadline, with zero real overlap in what X actually is (e.g. "Will a new Supreme
    # Court justice be confirmed by Dec 31, 2026?" vs "Will OpenAI IPO by December 31
    # 2026?"). The number check above doesn't catch this because the shared date numbers
    # match exactly; only the template, not the subject, is shared. Require some overlap
    # in the non-template content words too.
    content_a, content_b = _content_tokens(a.normalised_text), _content_tokens(b.normalised_text)
    if content_a and content_b:
        shared = len(content_a & content_b)
        if shared / min(len(content_a), len(content_b)) < 0.2:
            score *= 0.3
        # token_set_ratio gives 1.0 when one text contains the other, so "Virginia wins" (a
        # football game) matched "Will Person A win the Virginia Senate race" perfectly.
        elif shared / max(len(content_a), len(content_b)) < 0.5:
            score *= 0.5
        # Sharing only a name is not enough either: "Trump sue Wolff" vs "Trump resign".
        names = {word for name in a.entities | b.entities for word in name.split()}
        rest_a, rest_b = content_a - names, content_b - names
        if rest_a and rest_b and not rest_a & rest_b:
            score *= 0.5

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
    if fk.direction and fp.direction and fk.direction != fp.direction:
        flags.append("opposite_direction")
    if _date_conflict(fk, fp):
        flags.append("date_mismatch")
    if _entity_conflict(fk, fp):
        flags.append("entity_mismatch")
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
    # Sort Polymarket markets by close time so each Kalshi market only looks at a slice.
    dated = sorted(
        (m for m in poly_markets if m.close_ts is not None), key=lambda m: m.close_ts or 0
    )
    undated = [(m, extract_features(m)) for m in poly_markets if m.close_ts is None]
    poly_features = [(m, extract_features(m)) for m in dated]
    close_times = [m.close_ts or 0 for m in dated]
    results: list[MatchCandidate] = []

    for kmkt in kalshi_markets:
        fk = extract_features(kmkt)
        scored: list[tuple[float, Market]] = []
        nearby = poly_features
        if kmkt.close_ts is not None:
            lo = bisect_left(close_times, kmkt.close_ts - max_close_gap_seconds)
            hi = bisect_right(close_times, kmkt.close_ts + max_close_gap_seconds)
            nearby = poly_features[lo:hi]
        for pmkt, fp in nearby + undated:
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
