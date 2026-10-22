"""Tests for core.fees. Rafael: delete the pytestmark line once your code passes."""

from __future__ import annotations

import pytest

from pmcal.core import fees

pytestmark = pytest.mark.xfail(reason="core: not implemented yet", strict=False)


def test_kalshi_taker_fee_at_half() -> None:
    # 0.07 * 100 * 0.5 * 0.5 = 1.75 (worked example from the fee schedule formula)
    assert fees.kalshi_fee(0.50, 100) == pytest.approx(1.75)


def test_kalshi_rounds_up_to_cent() -> None:
    assert fees.kalshi_fee(0.10, 1) == pytest.approx(0.01)  # 0.0063 -> 0.01
    assert fees.kalshi_fee(0.30, 10) == pytest.approx(0.15)  # 0.147 -> 0.15


def test_kalshi_fee_exact_cent_is_not_bumped() -> None:
    # Float noise must not turn 1.75 into 1.76.
    assert fees.kalshi_fee(0.50, 100) == pytest.approx(1.75, abs=1e-12)


def test_kalshi_maker_default_multiplier_is_zero() -> None:
    assert fees.kalshi_fee(0.50, 100, maker=True) == 0.0


def test_kalshi_maker_with_multiplier() -> None:
    # 0.0175 * 100 * 0.25 = 0.4375 -> 0.44
    assert fees.kalshi_fee(0.50, 100, maker=True, multiplier=1.0) == pytest.approx(0.44)


def test_kalshi_symmetric() -> None:
    assert fees.kalshi_fee(0.3, 10) == fees.kalshi_fee(0.7, 10)


@pytest.mark.parametrize("price", [0.0, 1.0, -0.1, 1.5])
def test_kalshi_rejects_bad_price(price: float) -> None:
    with pytest.raises(ValueError):
        fees.kalshi_fee(price, 10)


def test_polymarket_docs_example() -> None:
    assert fees.polymarket_fee(0.50, 100, fee_rate=0.07) == pytest.approx(1.75)


def test_polymarket_symmetric_and_rate() -> None:
    a = fees.polymarket_fee(0.30, 100, fee_rate=0.04)
    b = fees.polymarket_fee(0.70, 100, fee_rate=0.04)
    assert a == pytest.approx(0.84) and a == pytest.approx(b)


def test_polymarket_maker_and_fee_free() -> None:
    assert fees.polymarket_fee(0.5, 100, fee_rate=0.05, maker=True) == 0.0
    assert fees.polymarket_fee(0.5, 100, fee_rate=0.0) == 0.0


def test_polymarket_rounds_to_5dp() -> None:
    fee = fees.polymarket_fee(0.01, 1, fee_rate=0.04)  # 0.000396
    assert fee == pytest.approx(0.0004, abs=1e-9) or fee == pytest.approx(0.0004)


def test_fee_per_contract() -> None:
    assert fees.fee_per_contract("kalshi", 0.5, 100) == pytest.approx(0.0175)
