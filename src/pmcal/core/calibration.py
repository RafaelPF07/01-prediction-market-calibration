"""Calibration metrics (CORE: Rafael writes these).

Notation: forecasts p_i in [0, 1], outcomes y_i in {0, 1}, N forecasts.

Brier score          BS = (1/N) * sum (p_i - y_i)^2                     lower is better
Log loss             LL = -(1/N) * sum [y_i log p_i + (1 - y_i) log(1 - p_i)]
Reliability table    group forecasts into K bins; per bin k: n_k, mean forecast pbar_k,
                     observed frequency obar_k = mean(y in bin k)
Murphy (1973)        BS = REL - RES + UNC
                     REL = (1/N) sum_k n_k (pbar_k - obar_k)^2          lower is better
                     RES = (1/N) sum_k n_k (obar_k - obar)^2            higher is better
                     UNC = obar (1 - obar)
                     Exact only if every forecast in a bin equals pbar_k. With binned
                     continuous forecasts there is a within-bin remainder; report it.
Favourite-longshot   compare realised win rate to price by bin; the return of buying YES
                     at price p is y/p - 1 per dollar, so mean(y)/p - 1 per bin.

The input DataFrame from `Store.resolved_with_history` has one row per price point.
Choosing ONE forecast per market (at a fixed horizon before close) is your job, and it is
where look-ahead bias sneaks in.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt
import pandas as pd

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class MurphyResult:
    brier: float
    reliability: float
    resolution: float
    uncertainty: float
    within_bin: float  # brier - (reliability - resolution + uncertainty)


def brier_score(p: Sequence[float] | FloatArray, y: Sequence[int] | FloatArray) -> float:
    """Mean squared error between forecasts and 0/1 outcomes.

    Validate: same length, non-empty, p in [0, 1], y in {0, 1}. Raise ValueError otherwise.
    Predict first: what is the Brier score of always forecasting 0.5? Of a perfect forecaster?
    """
    raise NotImplementedError("Rafael: implement BS = mean((p - y)^2) with validation.")


def log_loss(
    p: Sequence[float] | FloatArray, y: Sequence[int] | FloatArray, eps: float = 1e-6
) -> float:
    """Mean negative log likelihood. Clip p into [eps, 1 - eps] first.

    Question: a market priced at 0.999 that resolves NO. What happens to log loss without
    clipping? Why might that be a feature, not a bug, for judging markets?
    """
    raise NotImplementedError("Rafael: clip, then -mean(y log p + (1-y) log(1-p)).")


def reliability_table(
    p: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    n_bins: int = 10,
    strategy: Literal["uniform", "quantile"] = "uniform",
) -> pd.DataFrame:
    """Bin forecasts and return one row per non-empty bin.

    Columns (plotting.py depends on these exact names):
        bin_lower, bin_upper, n, mean_forecast, observed_freq

    Hints:
        - uniform: edges = linspace(0, 1, n_bins + 1). Where does p == 1.0 go? (last bin)
        - quantile: edges from np.quantile; duplicate edges happen when many forecasts share
          a price (e.g. 0.01). Deduplicate.
        - Do not drop empty bins silently in the maths; just omit them from the table.
    """
    raise NotImplementedError("Rafael: implement binning and per-bin aggregates.")


def murphy_decomposition(
    p: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    n_bins: int = 10,
    strategy: Literal["uniform", "quantile"] = "uniform",
) -> MurphyResult:
    """Murphy (1973) decomposition of the Brier score using `reliability_table` bins.

    Test you must pass: if forecasts take only K distinct values and each value has its own
    bin, within_bin == 0 (to 1e-12) and brier == REL - RES + UNC exactly.
    """
    raise NotImplementedError("Rafael: compute REL, RES, UNC and the within-bin remainder.")


def bootstrap_ci(
    metric: Callable[[FloatArray, FloatArray], float],
    p: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
    groups: Sequence[str] | None = None,
) -> tuple[float, float]:
    """Percentile bootstrap confidence interval for `metric(p, y)`.

    If `groups` is given (e.g. event ids), resample GROUPS with replacement, not rows
    (cluster bootstrap). Markets in one event are correlated: 10 brackets of the same CPI
    print are not 10 independent observations.

    Use np.random.default_rng(seed) so results are reproducible.
    """
    raise NotImplementedError("Rafael: resample, recompute, take alpha/2 and 1-alpha/2 quantiles.")


def favourite_longshot_table(
    p: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    edges: Sequence[float] = (0.0, 0.05, 0.10, 0.20, 0.35, 0.50, 0.65, 0.80, 0.90, 0.95, 1.0),
) -> pd.DataFrame:
    """Per price bucket: n, mean_price, win_rate, return_per_dollar (= win_rate/mean_price - 1).

    Columns (plotting.py depends on these): bin_lower, bin_upper, n, mean_price, win_rate,
    return_per_dollar.
    The classic finding (Thaler & Ziemba 1988; Snowberg & Wolfers 2010): longshots
    (low p) lose more per dollar than favourites. Ignore fees here; add them as a
    second column later if you want.
    """
    raise NotImplementedError("Rafael: bucket by price and compute realised returns.")


def price_at_horizon(
    ts: Sequence[int] | npt.NDArray[np.int64],
    price: Sequence[float] | FloatArray,
    close_ts: int,
    horizon_seconds: int,
    *,
    max_staleness_seconds: int | None = 6 * 3600,
) -> float | None:
    """The last observed price at or before close_ts - horizon_seconds.

    No look-ahead: never use a point after the cutoff. If the latest usable point is older
    than max_staleness_seconds before the cutoff, return None (stale).
    Hint: np.searchsorted on a sorted ts array, side="right", then step back one.
    """
    raise NotImplementedError("Rafael: implement the as-of lookup with a staleness limit.")


def forecasts_at_horizon(
    history: pd.DataFrame,
    horizon_seconds: int,
    source: str,
) -> pd.DataFrame:
    """Reduce `Store.resolved_with_history()` to one row per market.

    Output columns: venue, market_id, category, p, y, close_ts.
    Filter rows to `source`, group by (venue, market_id), apply price_at_horizon, drop None.
    """
    raise NotImplementedError("Rafael: group by market and call price_at_horizon.")
