"""Tests for core.calibration."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pmcal.core import calibration as cal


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


def test_bootstrap_contains_estimate_and_is_reproducible() -> None:
    p, y = _sample()
    lo, hi = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500, seed=7)
    assert lo <= cal.brier_score(p, y) <= hi
    assert (lo, hi) == cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500, seed=7)


def test_cluster_bootstrap_is_wider_for_correlated_rows() -> None:
    base_p, base_y = _sample(100, seed=3)
    p, y = np.repeat(base_p, 10), np.repeat(base_y, 10)  # 10 identical copies per event
    groups = [str(i) for i in np.repeat(np.arange(100), 10)]
    lo_r, hi_r = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500)
    lo_c, hi_c = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=500, groups=groups)
    assert (hi_c - lo_c) > 1.5 * (hi_r - lo_r)


# ---- Favourite-longshot ------------------------------------------------------------------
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


# ----- study helpers: mid prices, exclusions, fees in the FLB table, paired bootstrap -------


def _quotes(rows: list[tuple[int, float, float]], **over: object) -> pd.DataFrame:
    """Kalshi-style history: one bid row and one ask row per (ts, bid, ask)."""
    out = []
    for ts, bid, ask in rows:
        for source, price in (("kalshi_candle_bid_close", bid), ("kalshi_candle_ask_close", ask)):
            out.append(
                {
                    "venue": "kalshi",
                    "market_id": "A",
                    "category": "sports",
                    "event_id": "E",
                    "close_ts": 100_000,
                    "resolved_ts": 100_000,
                    "outcome": 1,
                    "ts": ts,
                    "source": source,
                    "price": price,
                    **over,
                }
            )
    return pd.DataFrame(out)


def test_quote_mid_history_averages_and_drops_wide_quotes() -> None:
    hist = _quotes([(10, 0.40, 0.44), (20, 0.0, 1.0), (30, 0.50, 0.52)])
    mid = cal.quote_mid_history(hist, max_spread=0.10)
    assert mid["ts"].tolist() == [10, 30]  # the empty book at ts=20 says nothing
    assert mid["price"].tolist() == pytest.approx([0.42, 0.51])
    assert set(mid["source"]) == {cal.KALSHI_MID}


def test_forecasts_drop_markets_already_resolved_at_the_cutoff() -> None:
    """A market that resolved early must not be scored: its price is the answer."""
    hist = _quotes([(49_000, 0.98, 1.0)], resolved_ts=40_000)
    mid = cal.quote_mid_history(hist)
    assert cal.forecasts_at_horizon(mid, 50_000, cal.KALSHI_MID).empty
    assert cal.exclusion_counts(hist, 50_000, cal.KALSHI_MID) == {
        "scored": 0,
        "resolved_before_cutoff": 1,
        "no_price": 0,
        "stale_price": 0,
    }


def test_exclusion_counts_cover_every_market_once() -> None:
    good = _quotes([(49_000, 0.40, 0.44)])
    stale = _quotes([(1_000, 0.40, 0.44)], market_id="B")
    wide = _quotes([(49_000, 0.0, 1.0)], market_id="C")
    late = _quotes([(60_000, 0.40, 0.44)], market_id="D")  # only a price AFTER the cutoff
    hist = pd.concat([good, stale, wide, late], ignore_index=True)
    counts = cal.exclusion_counts(hist, 50_000, cal.KALSHI_MID)
    assert counts == {"scored": 1, "resolved_before_cutoff": 0, "no_price": 2, "stale_price": 1}
    mid = cal.quote_mid_history(hist)
    f = cal.forecasts_at_horizon(mid, 50_000, cal.KALSHI_MID)
    assert f["market_id"].tolist() == ["A"]
    assert f["event_id"].tolist() == ["E"]


def test_flb_table_after_fees() -> None:
    p, y = [0.10] * 10, [1] + [0] * 9
    t = cal.favourite_longshot_table(p, y, edges=(0.0, 0.5, 1.0), fee_per_contract=[0.01] * 10)
    assert t["return_per_dollar"].iloc[0] == pytest.approx(0.0)
    # pay 0.11 for something that wins 10% of the time: 0.10 / 0.11 - 1
    assert t["return_after_fees"].iloc[0] == pytest.approx(0.10 / 0.11 - 1)


def test_paired_brier_difference() -> None:
    d, lo, hi = cal.paired_brier_difference(
        [0.9, 0.2, 0.7], [0.8, 0.3, 0.7], [1, 0, 1], groups=["a", "b", "c"], n_boot=200
    )
    assert d == pytest.approx(((0.01 - 0.04) + (0.04 - 0.09) + 0.0) / 3)
    assert lo <= d <= hi
    same = cal.paired_brier_difference([0.5, 0.6], [0.5, 0.6], [1, 0], groups=["a", "b"])
    assert same == (0.0, 0.0, 0.0)


def test_bin_intervals_line_up_with_reliability_table() -> None:
    p, y = _sample(400)
    groups = [str(i // 2) for i in range(400)]
    t = cal.reliability_table(p, y, 10)
    ci = cal.reliability_intervals(p, y, groups, 10, n_boot=300)
    assert ci["mean_forecast"].tolist() == pytest.approx(t["mean_forecast"].tolist())
    assert (ci["lo"] <= t["observed_freq"] + 1e-9).all()
    assert (ci["hi"] >= t["observed_freq"] - 1e-9).all()


def test_quote_in_force_does_not_reach_past_a_wide_quote() -> None:
    hist = _quotes([(10_000, 0.40, 0.44), (20_000, 0.0, 0.90), (60_000, 0.50, 0.52)])
    newest = cal.quote_in_force(hist, 50_000)
    assert newest["ts"].unique().tolist() == [20_000]
    assert cal.quote_mid_history(newest).empty  # 90 cents wide: no forecast, no older quote


def test_a_price_on_a_bin_edge_goes_into_the_bin_above() -> None:
    """linspace gives 0.30000000000000004 as an edge, which used to push 0.3 one bin down."""
    for k in range(10):
        table = cal.reliability_table([k / 10], [1], 10)
        assert table["bin_lower"].iloc[0] == k / 10


def test_exact_wins_interval_matches_published_table() -> None:
    # Garwood (1936) limits, as printed in standard Poisson tables
    assert cal.exact_wins_interval(0) == pytest.approx((0.0, 3.689), abs=1e-3)
    assert cal.exact_wins_interval(5) == pytest.approx((1.623, 11.668), abs=1e-3)


def test_chance_of_at_most_is_binomial_for_equal_prices() -> None:
    # 3 coins: P(0 or 1 heads) = 4/8
    assert cal.chance_of_at_most([0.5] * 3, 1) == pytest.approx(0.5)
    assert cal.chance_of_at_most([0.1, 0.2], 0) == pytest.approx(0.72)
    assert cal.chance_of_at_most([0.1, 0.2], 2) == pytest.approx(1.0)


def test_group_mean_interval_counts_groups_not_rows() -> None:
    values = [0.1] * 500 + [0.3] * 500
    centre, lo, hi = cal.group_mean_interval(values, ["mon"] * 500 + ["tue"] * 500)
    assert centre == pytest.approx(0.2)
    assert hi - lo == pytest.approx(2 * 12.706 * 0.1)  # sd 0.1414 / sqrt(2), 1 degree of freedom
    with pytest.raises(ValueError, match="groups"):
        cal.group_mean_interval([0.1, 0.2], ["mon", "mon"])


def test_fit_recalibration_recovers_a_known_distortion() -> None:
    rng = np.random.default_rng(0)
    p = rng.uniform(0.02, 0.98, 40_000)
    truth = 1 / (1 + np.exp(-(-0.4 + 1.3 * np.log(p / (1 - p)))))
    a, b = cal.fit_recalibration(p, (rng.uniform(size=len(p)) < truth).astype(float))
    assert (a, b) == pytest.approx((-0.4, 1.3), abs=0.05)
    assert all(np.isfinite(cal.fit_recalibration([0.2, 0.8], [0, 1])))  # separable


def test_recalibration_never_sees_the_fold_it_corrects() -> None:
    rng = np.random.default_rng(1)
    p, y = rng.uniform(0.1, 0.9, 200), rng.integers(0, 2, 200).astype(float)
    folds = ["a"] * 100 + ["b"] * 100
    before = cal.recalibrate_out_of_sample(p, y, folds)
    y[:100] = 1 - y[:100]  # change only fold a's outcomes
    after = cal.recalibrate_out_of_sample(p, y, folds)
    np.testing.assert_allclose(before[:100], after[:100])
    assert not np.allclose(before[100:], after[100:])
