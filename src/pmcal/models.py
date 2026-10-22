"""Data models shared by clients, store, core and report (PLUMBING).

These are plain dataclasses with no behaviour beyond small conveniences. The interesting
logic that operates on them lives in `pmcal.core` (Rafael's code).

Conventions:
- Every price is a float in [0, 1], in dollars per $1 contract (Kalshi) or USDC per share
  (Polymarket). Never cents.
- Every timestamp is an int of Unix seconds, UTC.
- `market_id` is venue-native: Kalshi market ticker, Polymarket Gamma market id.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Venue(StrEnum):
    KALSHI = "kalshi"
    POLYMARKET = "polymarket"


class BookSide(StrEnum):
    """Which raw ladder a price level came from, exactly as the venue reports it.

    Kalshi returns YES bids and NO bids only (no asks).
    Polymarket returns bids and asks for one outcome token; we store the YES token's book.
    Converting both to one YES bid/ask book is CORE work (pmcal.core.probability).
    """

    YES_BID = "yes_bid"
    YES_ASK = "yes_ask"
    NO_BID = "no_bid"
    NO_ASK = "no_ask"


@dataclass(frozen=True)
class Level:
    """One price level: `size` contracts/shares resting at `price`."""

    price: float
    size: float


@dataclass(frozen=True)
class YesBook:
    """Order book for the YES outcome after normalisation.

    bids: sorted best (highest) first. asks: sorted best (lowest) first.
    Produced by pmcal.core.probability (CORE).
    """

    bids: tuple[Level, ...]
    asks: tuple[Level, ...]


@dataclass
class Market:
    """Venue-agnostic description of one binary contract."""

    venue: Venue
    market_id: str
    question: str
    event_id: str | None = None
    series_id: str | None = None
    yes_label: str | None = None
    status: str | None = None
    open_ts: int | None = None
    close_ts: int | None = None
    category: str | None = None
    rules_text: str | None = None
    settlement_source: str | None = None
    # Polymarket: asset id of YES and NO outcome tokens (used by CLOB /book).
    yes_token_id: str | None = None
    no_token_id: str | None = None
    # Fee parameters as reported by the venue (raw dict, interpreted by core.fees).
    fee_info: dict[str, object] = field(default_factory=dict)
    url: str | None = None


@dataclass(frozen=True)
class TopOfBook:
    """A point-in-time quote summary taken from a market listing."""

    venue: Venue
    market_id: str
    ts: int
    yes_bid: float | None
    yes_ask: float | None
    last_price: float | None
    volume: float | None = None
    open_interest: float | None = None
    liquidity: float | None = None


@dataclass(frozen=True)
class RawBook:
    """Full depth as the venue returned it, before CORE normalisation."""

    venue: Venue
    market_id: str
    ts: int
    levels: tuple[tuple[BookSide, Level], ...]

    def side(self, side: BookSide) -> list[Level]:
        return [lvl for s, lvl in self.levels if s == side]


@dataclass(frozen=True)
class Resolution:
    """Outcome of a finished market. outcome: 1 = YES won, 0 = NO won, None = void/unknown."""

    venue: Venue
    market_id: str
    outcome: int | None
    resolved_ts: int | None
    status: str


@dataclass(frozen=True)
class PricePoint:
    venue: Venue
    market_id: str
    ts: int
    price: float
    source: str  # e.g. "kalshi_candle_close", "kalshi_candle_mid", "poly_prices_history"


@dataclass
class MatchCandidate:
    """A proposed Kalshi <-> Polymarket pairing. Produced by pmcal.core.matching (CORE)."""

    kalshi_id: str
    polymarket_id: str
    score: float
    same_direction: bool = True  # False if Kalshi YES == Polymarket NO
    flags: list[str] = field(default_factory=list)
    status: str = "candidate"  # candidate | confirmed | rejected


@dataclass
class GapResult:
    """A cross-venue price gap. Produced by pmcal.core.arbitrage (CORE)."""

    ts: int
    kalshi_id: str
    polymarket_id: str
    direction: str  # "buy_yes_kalshi_buy_no_poly" or "buy_yes_poly_buy_no_kalshi"
    size: float
    gross_cost: float  # cost of one YES + one NO, before fees, per contract
    fees: float  # total fees per contract
    net_edge: float  # 1 - gross_cost - fees, per contract (positive = locked-in profit)
    flags: list[str] = field(default_factory=list)
