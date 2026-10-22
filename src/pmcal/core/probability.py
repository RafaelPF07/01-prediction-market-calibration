"""From raw prices and order books to an implied probability (CORE: Rafael writes these).

Vocabulary (see CLAUDE.md "Domain primer"):
- A YES contract pays $1 if the event happens. Its price is a (risk-neutral-ish) probability.
- Kalshi books list YES bids and NO bids. A NO bid at q is a YES ask at 1 - q.
- Polymarket books list bids and asks for one token. Bids come sorted ascending and asks
  descending in the docs example (best level LAST). Never trust order: sort yourself.
- Mid = (best bid + best ask) / 2. Microprice weights by opposite-side size.
- Overround: in a multi-outcome event, YES prices across all outcomes sum to more than 1.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pmcal.models import Level, RawBook, YesBook


def kalshi_yes_book(raw: RawBook) -> YesBook:
    """Convert a Kalshi RawBook (YES_BID + NO_BID levels) into a YesBook.

    Rules:
        yes bids  = YES_BID levels, best (highest) first
        yes asks  = for each NO_BID level at q with size s: Level(1 - q, s), best (lowest) first

    Hints:
        - Floating point: 1 - 0.58 is 0.42000000000000004. Round to 4 dp (Kalshi tick
          granularity is at most 1/10 cent on some markets).
        - Predict: NO bids [0.55 x 10, 0.57 x 5] -> what is the best YES ask?
    """
    raise NotImplementedError("Rafael: map NO bids to YES asks (1 - q), sort both sides.")


def polymarket_yes_book(raw: RawBook) -> YesBook:
    """Convert a Polymarket RawBook (YES_BID + YES_ASK for the YES token) into a YesBook.

    Hint: the venue's sort order is the opposite of what you want. Sort explicitly and
    drop zero-size levels.
    """
    raise NotImplementedError("Rafael: sort bids desc and asks asc, drop empty levels.")


def best_bid_ask(book: YesBook) -> tuple[float | None, float | None]:
    """Return (best_bid, best_ask). None for an empty side."""
    raise NotImplementedError("Rafael: first element of each side or None.")


def mid_price(book: YesBook) -> float | None:
    """Simple mid. Return None if either side is empty or the book is crossed (bid > ask)."""
    raise NotImplementedError("Rafael: (bid + ask) / 2 with the edge cases above.")


def microprice(book: YesBook) -> float | None:
    """Size-weighted mid: (bid * ask_size + ask * bid_size) / (bid_size + ask_size).

    Question to answer before coding: if the bid has 1000 contracts and the ask 10, is the
    microprice closer to the bid or the ask? Why does that make sense?
    """
    raise NotImplementedError("Rafael: implement the microprice formula.")


def implied_probability(
    bid: float | None,
    ask: float | None,
    last: float | None,
    *,
    method: Literal["mid", "last", "mid_then_last"] = "mid_then_last",
    max_spread: float = 0.10,
) -> float | None:
    """Pick one probability estimate from a quote.

    Rules to implement (and defend in docs/DECISIONS.md):
        - "mid": mid if both sides exist and spread <= max_spread, else None.
        - "last": last trade price (can be stale; when is that a problem?).
        - "mid_then_last": mid if usable, else last.
    Return values must lie in [0, 1]; clip or reject, but decide which and say why.
    """
    raise NotImplementedError("Rafael: implement the three methods and spread filter.")


def remove_overround(
    prices: Sequence[float],
    method: Literal["multiplicative", "additive"] = "multiplicative",
) -> list[float]:
    """Normalise YES prices of mutually exclusive, exhaustive outcomes to sum to 1.

    multiplicative: p_i / sum(p)
    additive:       p_i - (sum(p) - 1) / n   (can go negative: handle it)

    Ask yourself: which method treats longshots more harshly? Link this to the
    favourite-longshot bias in calibration.py.
    """
    raise NotImplementedError("Rafael: implement both normalisations.")


def walk_book(levels: Sequence[Level], size: float) -> tuple[float, float]:
    """Average fill price for taking `size` against `levels` (best first).

    Returns (vwap, filled). If depth is insufficient, filled < size and vwap covers the
    filled part only. Return (nan, 0.0) for an empty book.

    This is the difference between a quoted gap and a tradeable gap: quotes are for the
    top level only.
    """
    raise NotImplementedError("Rafael: consume levels in order until size is filled.")
