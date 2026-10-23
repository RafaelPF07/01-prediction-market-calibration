"""Tests for core.calibration. Rafael: delete the pytestmark line once your code passes."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pmcal.core import calibration as cal

_xfail_m4 = pytest.mark.xfail(reason="core: M4 (bootstrap/FLB) not implemented yet", strict=False)


# ---- Brier and log loss ------------------------------------------------------------------
def test_brier_known_values() -> None:
    assert cal.brier_score([1, 0], [1, 0]) == 0.0
    assert cal.brier_score([0.5] * 4, [1, 0, 1, 0]) == pytest.approx(0.25)
    assert cal.brier_score([0.8, 0.3], [1, 0]) == pytest.approx(0.065)


@pytest.mark.parametrize(
    ("p", "y"),
    [([], []), ([0.5], [1, 0]), ([1.2], [1]), ([0.5], [2])],
)
def test_brier_validates(p: list[float], y: list[int]) -> None:
    with pytest.raises(ValueError):
        cal.brier_score(p, y)


def test_log_loss_and_clipping() -> None:
    assert cal.log_loss([0.5], [1]) == pytest.approx(math.log(2))
    assert cal.log_loss([1.0], [0]) == pytest.approx(-math.log(1e-6))


# ---- Reliability table -------------------------------------------------------------------
def test_reliability_table_uniform_bins() -> None:
    t = cal.reliability_table([0.05, 0.15, 0.95, 1.0], [0, 0, 1, 1], n_bins=10)
    assert list(t.columns[:5]) == ["bin_lower", "bin_upper", "n", "mean_forecast", "observed_freq"]
    assert list(t["n"]) == [1, 1, 2]  # 1.0 lands in the last bin
    assert t["observed_freq"].iloc[-1] == 1.0


def test_reliability_table_quantile_handles_ties() -> None:
    p = [0.01] * 50 + list(np.linspace(0.2, 0.9, 50))
    y = [0] * 50 + [1] * 50
    t = cal.reliability_table(p, y, n_bins=10, strategy="quantile")
    assert t["n"].sum() == 100
    assert (t["bin_upper"] > t["bin_lower"]).all()


# ---- Murphy decomposition ----------------------------------------------------------------
def test_murphy_worked_example() -> None:
    # p = [.2,.2,.8,.8], y = [0,1,1,1]: REL .065, RES .0625, UNC .1875, BS .19
    m = cal.murphy_decomposition([0.2, 0.2, 0.8, 0.8], [0, 1, 1, 1], n_bins=10)
    assert m.reliability == pytest.approx(0.065)
    assert m.resolution == pytest.approx(0.0625)
    assert m.uncertainty == pytest.approx(0.1875)
    assert m.brier == pytest.approx(0.19)
    assert m.within_bin == pytest.approx(0.0, abs=1e-12)


@settings(max_examples=50, deadline=None)
@given(
    st.lists(st.sampled_from([0.05, 0.25, 0.45, 0.65, 0.85]), min_size=5, max_size=200),
    st.data(),
)
def test_murphy_identity_exact_for_discrete_forecasts(p: list[float], data: st.DataObject) -> None:
    y = data.draw(st.lists(st.integers(0, 1), min_size=len(p), max_size=len(p)))
    m = cal.murphy_decomposition(p, y, n_bins=10)
    assert m.brier == pytest.approx(m.reliability - m.resolution + m.uncertainty, abs=1e-12)
    obar = float(np.mean(y))
    assert m.uncertainty == pytest.approx(obar * (1 - obar))


# ---- Bootstrap ---------------------------------------------------------------------------
def _sample(n: int = 1000, seed: int = 1) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.05, 0.95, n)
    y = (rng.uniform(size=n) < p).astype(float)
    return p, y


@_xfail_m4
def test_bootstrap_contains_estimate_and_is_reproducible() -> None:
    p, y = _sample()
    lo, hi = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500, seed=7)
    assert lo <= cal.brier_score(p, y) <= hi
    assert (lo, hi) == cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500, seed=7)


@_xfail_m4
def test_cluster_bootstrap_is_wider_for_correlated_rows() -> None:
    base_p, base_y = _sample(100, seed=3)
    p, y = np.repeat(base_p, 10), np.repeat(base_y, 10)  # 10 identical copies per event
    groups = [str(i) for i in np.repeat(np.arange(100), 10)]
    lo_r, hi_r = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500)
    lo_c, hi_c = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500, groups=groups)
    assert (hi_c - lo_c) > 1.5 * (hi_r - lo_r)


# ---- Favourite-longshot ------------------------------------------------------------------
@_xfail_m4
def test_favourite_longshot_table() -> None:
    p = [0.1] * 10 + [0.9] * 10
    y = [1] + [0] * 9 + [1] * 9 + [0]
    t = cal.favourite_longshot_table(p, y, edges=(0.0, 0.5, 1.0))
    assert set(t.columns) >= {
        "bin_lower",
        "bin_upper",
        "n",
        "mean_price",
        "win_rate",
        "return_per_dollar",
    }
    assert t["return_per_dollar"].tolist() == pytest.approx([0.0, 0.0])


# ---- Horizon selection -------------------------------------------------------------------
def test_price_at_horizon_no_lookahead() -> None:
    ts, px = [0, 100, 200, 300], [0.1, 0.2, 0.3, 0.4]
    assert cal.price_at_horizon(ts, px, 400, 150, max_staleness_seconds=None) == 0.3
    assert cal.price_at_horizon(ts, px, 400, 100, max_staleness_seconds=None) == 0.4
    assert cal.price_at_horizon(ts, px, 400, 500, max_staleness_seconds=None) is None
    assert cal.price_at_horizon(ts, px, 400, 150, max_staleness_seconds=10) is None


def test_forecasts_at_horizon_one_row_per_market() -> None:
    hist = pd.DataFrame(
        {
            "venue": ["kalshi"] * 4,
            "market_id": ["A", "A", "B", "B"],
            "category": [None] * 4,
            "close_ts": [1000, 1000, 1000, 1000],
            "resolved_ts": [1000] * 4,
            "outcome": [1, 1, 0, 0],
            "ts": [100, 900, 100, 950],
            "source": ["s"] * 4,
            "price": [0.6, 0.9, 0.4, 0.1],
        }
    )
    f = cal.forecasts_at_horizon(hist, horizon_seconds=500, source="s")
    assert set(f.columns) >= {"venue", "market_id", "p", "y", "close_ts"}
    assert f.set_index("market_id")["p"].to_dict() == {"A": 0.6, "B": 0.4}
