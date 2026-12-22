"""From raw prices and order books to an implied probability (CORE).

Written by Claude at Rafael's request, see ADR-014.

Vocabulary (see CLAUDE.md "Domain primer"):
- A YES contract pays $1 if the event happens. Its price is a (risk-neutral-ish) probability.
- Kalshi books list YES bids and NO bids. A NO bid at q is a YES ask at 1 - q.
- Polymarket books list bids and asks for one token. Bids come sorted ascending and asks
  descending in the docs example (best level LAST). Never trust order: sort yourself.
- Mid = (best bid + best ask) / 2. Microprice weights by opposite-side size.
- Overround: in a multi-outcome event, YES prices across all outcomes sum to more than 1.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

from pmcal.models import BookSide, Level, RawBook, YesBook

# Prices and sizes are floats, so 0.28 - 0.18 is 0.10000000000000003. Compare with this slack.
TOLERANCE = 1e-9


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
    yes_bids = sorted(raw.side(BookSide.YES_BID), key=lambda lvl: lvl.price, reverse=True)
    yes_asks = sorted(
        (Level(round(1 - lvl.price, 4), lvl.size) for lvl in raw.side(BookSide.NO_BID)),
        key=lambda lvl: lvl.price,
    )
    return YesBook(bids=tuple(yes_bids), asks=tuple(yes_asks))


def polymarket_yes_book(raw: RawBook) -> YesBook:
    """Convert a Polymarket RawBook (YES_BID + YES_ASK for the YES token) into a YesBook.

    Hint: the venue's sort order is the opposite of what you want. Sort explicitly and
    drop zero-size levels.
    """
    bids = sorted(
        (lvl for lvl in raw.side(BookSide.YES_BID) if lvl.size > 0),
        key=lambda lvl: lvl.price,
        reverse=True,
    )
    asks = sorted(
        (lvl for lvl in raw.side(BookSide.YES_ASK) if lvl.size > 0),
        key=lambda lvl: lvl.price,
    )
    return YesBook(bids=tuple(bids), asks=tuple(asks))


def best_bid_ask(book: YesBook) -> tuple[float | None, float | None]:
    """Return (best_bid, best_ask). None for an empty side."""
    bid = book.bids[0].price if book.bids else None
    ask = book.asks[0].price if book.asks else None
    return bid, ask


def mid_price(book: YesBook) -> float | None:
    """Simple mid. Return None if either side is empty or the book is crossed (bid > ask)."""
    bid, ask = best_bid_ask(book)
    if bid is None or ask is None or bid > ask:
        return None
    return (bid + ask) / 2


def microprice(book: YesBook) -> float | None:
    """Size-weighted mid: (bid * ask_size + ask * bid_size) / (bid_size + ask_size).

    Question to answer before coding: if the bid has 1000 contracts and the ask 10, is the
    microprice closer to the bid or the ask? Why does that make sense?
    """
    if mid_price(book) is None:  # empty side or crossed book
        return None
    bid, bid_size = book.bids[0].price, book.bids[0].size
    ask, ask_size = book.asks[0].price, book.asks[0].size
    return (bid * ask_size + ask * bid_size) / (bid_size + ask_size)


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

    def _mid() -> float | None:
        if bid is None or ask is None:
            return None
        if ask - bid > max_spread + TOLERANCE:
            return None
        return round((bid + ask) / 2, 6)  # ticks are 0.0001 at the finest

    if method == "mid":
        value = _mid()
    elif method == "last":
        value = last
    else:
        value = _mid()
        if value is None:
            value = last

    if value is None:
        return None
    return min(1.0, max(0.0, value))


def remove_overround(
    prices: Sequence[float],
    method: Literal["multiplicative", "additive"] = "multiplicative",
) -> list[float]:
    """Normalise YES prices of mutually exclusive, exhaustive outcomes to sum to 1.

    multiplicative: p_i / sum(p)
    additive:       p_i - (sum(p) - 1) / n, negatives set to 0 and the rest rescaled

    Ask yourself: which method treats longshots more harshly? Link this to the
    favourite-longshot bias in calibration.py.
    """
    total = sum(prices)
    n = len(prices)
    if method == "multiplicative":
        return [p / total for p in prices]
    overround = total - 1
    shifted = [max(0.0, p - overround / n) for p in prices]
    return [p / sum(shifted) for p in shifted]


def walk_book(levels: Sequence[Level], size: float) -> tuple[float, float]:
    """Average fill price for taking `size` against `levels` (best first).

    Returns (vwap, filled). If depth is insufficient, filled < size and vwap covers the
    filled part only. Return (nan, 0.0) for an empty book.

    This is the difference between a quoted gap and a tradeable gap: quotes are for the
    top level only.
    """
    if not levels:
        return math.nan, 0.0

    filled = 0.0
    cost = 0.0
    for lvl in levels:
        if filled >= size - TOLERANCE:
            break
        take = min(lvl.size, size - filled)
        cost += take * lvl.price
        filled += take

    if filled == 0.0:
        return math.nan, 0.0
    return cost / filled, filled
