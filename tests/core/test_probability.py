"""Tests for core.probability. Rafael: delete the pytestmark line once your code passes."""

from __future__ import annotations

import math

import pytest

from conftest import load
from pmcal.clients import kalshi as k
from pmcal.clients import polymarket as pm
from pmcal.core import probability as pr
from pmcal.models import Level, YesBook


def _kbook() -> YesBook:
    return pr.kalshi_yes_book(k.parse_orderbook(load("kalshi_orderbook.json"), "T", 0))


def _pbook() -> YesBook:
    return pr.polymarket_yes_book(pm.parse_book(load("polymarket_book.json"), "501", 0))


def test_kalshi_no_bids_become_yes_asks() -> None:
    book = _kbook()
    assert [lvl.price for lvl in book.bids] == pytest.approx([0.41, 0.40, 0.39])
    assert [lvl.price for lvl in book.asks] == pytest.approx([0.43, 0.44, 0.45])
    assert book.asks[0].size == 120.0  # the NO bid at 0.57 had 120 contracts


def test_kalshi_prices_are_rounded() -> None:
    assert _kbook().asks[0].price == 0.43  # not 0.43000000000000005


def test_polymarket_book_sorted_best_first() -> None:
    book = _pbook()
    assert [lvl.price for lvl in book.bids] == [0.44, 0.43, 0.42]
    assert [lvl.price for lvl in book.asks] == [0.45, 0.46, 0.47]


def test_best_bid_ask_and_mid() -> None:
    assert pr.best_bid_ask(_kbook()) == pytest.approx((0.41, 0.43))
    assert pr.mid_price(_kbook()) == pytest.approx(0.42)


def test_mid_none_for_empty_or_crossed() -> None:
    assert pr.mid_price(YesBook((), (Level(0.5, 1),))) is None
    crossed = YesBook((Level(0.6, 1),), (Level(0.5, 1),))
    assert pr.mid_price(crossed) is None


def test_microprice_leans_towards_thin_side() -> None:
    book = YesBook((Level(0.40, 1000),), (Level(0.50, 10),))
    mp = pr.microprice(book)
    assert mp == pytest.approx((0.40 * 10 + 0.50 * 1000) / 1010)
    assert mp is not None and mp > 0.45


def test_implied_probability_methods() -> None:
    assert pr.implied_probability(0.40, 0.44, 0.50, method="mid") == pytest.approx(0.42)
    assert pr.implied_probability(0.30, 0.50, 0.45, method="mid") is None  # spread 0.20
    assert pr.implied_probability(0.30, 0.50, 0.45) == pytest.approx(0.45)  # falls back
    assert pr.implied_probability(None, 0.50, 0.45) == pytest.approx(0.45)
    assert pr.implied_probability(None, None, None) is None


def test_remove_overround() -> None:
    mult = pr.remove_overround([0.5, 0.3, 0.3])
    assert sum(mult) == pytest.approx(1.0)
    assert mult == pytest.approx([0.5 / 1.1, 0.3 / 1.1, 0.3 / 1.1])
    add = pr.remove_overround([0.5, 0.3, 0.3], method="additive")
    assert add == pytest.approx([0.5 - 0.1 / 3, 0.3 - 0.1 / 3, 0.3 - 0.1 / 3])


def test_walk_book() -> None:
    asks = _pbook().asks
    vwap, filled = pr.walk_book(asks, 200)
    assert filled == 200 and vwap == pytest.approx(0.455)
    vwap, filled = pr.walk_book(asks, 1000)
    assert filled == 850 and vwap == pytest.approx(395 / 850)
    vwap, filled = pr.walk_book((), 10)
    assert filled == 0.0 and math.isnan(vwap)


@pytest.mark.parametrize(
    "book",
    [
        YesBook(bids=(), asks=()),
        YesBook(bids=(Level(0.4, 1),), asks=()),
        YesBook(bids=(), asks=(Level(0.4, 1),)),
        YesBook(bids=(Level(0.6, 1),), asks=(Level(0.5, 1),)),  # crossed
    ],
)
def test_no_price_from_an_empty_or_crossed_book(book: YesBook) -> None:
    assert pr.mid_price(book) is None
    assert pr.microprice(book) is None


def test_additive_overround_never_goes_negative() -> None:
    out = pr.remove_overround([0.70, 0.40, 0.01], "additive")
    assert min(out) == 0.0
    assert sum(out) == pytest.approx(1.0)


def test_a_spread_of_exactly_ten_cents_is_allowed_at_every_price() -> None:
    """0.28 - 0.18 is 0.10000000000000003 in floats: the limit must not depend on that."""
    for cents in range(91):
        bid, ask = cents / 100, (cents + 10) / 100
        assert pr.implied_probability(bid, ask, None, method="mid") == (cents + 5) / 100
        assert pr.implied_probability(bid, ask + 0.0001, None, method="mid") is None
