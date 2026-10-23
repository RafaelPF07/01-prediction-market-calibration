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


def _as_float_array(x: Sequence[float] | FloatArray) -> FloatArray:
    return np.asarray(x, dtype=np.float64)


def brier_score(p: Sequence[float] | FloatArray, y: Sequence[int] | FloatArray) -> float:
    """Mean squared error between forecasts and 0/1 outcomes.

    Validate: same length, non-empty, p in [0, 1], y in {0, 1}. Raise ValueError otherwise.
    Predict first: what is the Brier score of always forecasting 0.5? Of a perfect forecaster?
    """
    p_arr = _as_float_array(p)
    y_arr = _as_float_array(y)
    if len(p_arr) != len(y_arr) or len(p_arr) == 0:
        raise ValueError("p and y must be the same non-empty length")
    if np.any((p_arr < 0) | (p_arr > 1)):
        raise ValueError("p must be in [0, 1]")
    if np.any((y_arr != 0) & (y_arr != 1)):
        raise ValueError("y must be 0 or 1")
    return float(np.mean((p_arr - y_arr) ** 2))


def log_loss(
    p: Sequence[float] | FloatArray, y: Sequence[int] | FloatArray, eps: float = 1e-6
) -> float:
    """Mean negative log likelihood. Clip p into [eps, 1 - eps] first.

    Question: a market priced at 0.999 that resolves NO. What happens to log loss without
    clipping? Why might that be a feature, not a bug, for judging markets?
    """
    p_arr = np.clip(_as_float_array(p), eps, 1 - eps)
    y_arr = _as_float_array(y)
    return float(-np.mean(y_arr * np.log(p_arr) + (1 - y_arr) * np.log(1 - p_arr)))


def _bin_edges(p_arr: FloatArray, n_bins: int, strategy: str) -> FloatArray:
    if strategy == "uniform":
        edges = np.linspace(0.0, 1.0, n_bins + 1)
    else:
        edges = np.quantile(p_arr, np.linspace(0.0, 1.0, n_bins + 1))
    return np.unique(edges)


def _assign_bins(p_arr: FloatArray, edges: FloatArray) -> npt.NDArray[np.intp]:
    idx = np.searchsorted(edges, p_arr, side="right") - 1
    return np.clip(idx, 0, len(edges) - 2)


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
    p_arr = _as_float_array(p)
    y_arr = _as_float_array(y)
    edges = _bin_edges(p_arr, n_bins, strategy)
    idx = _assign_bins(p_arr, edges)

    df = pd.DataFrame({"p": p_arr, "y": y_arr, "bin": idx})
    grouped = df.groupby("bin").agg(
        n=("p", "size"), mean_forecast=("p", "mean"), observed_freq=("y", "mean")
    )
    grouped["bin_lower"] = edges[grouped.index]
    grouped["bin_upper"] = edges[grouped.index + 1]
    return grouped.reset_index(drop=True)[
        ["bin_lower", "bin_upper", "n", "mean_forecast", "observed_freq"]
    ]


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
    p_arr = _as_float_array(p)
    y_arr = _as_float_array(y)
    n = len(p_arr)
    obar = float(np.mean(y_arr))

    table = reliability_table(p_arr, y_arr, n_bins=n_bins, strategy=strategy)
    n_k = table["n"].to_numpy(dtype=np.float64)
    pbar_k = table["mean_forecast"].to_numpy(dtype=np.float64)
    obar_k = table["observed_freq"].to_numpy(dtype=np.float64)

    reliability = float(np.sum(n_k * (pbar_k - obar_k) ** 2) / n)
    resolution = float(np.sum(n_k * (obar_k - obar) ** 2) / n)
    uncertainty = obar * (1 - obar)
    bs = brier_score(p_arr, y_arr)
    within_bin = bs - (reliability - resolution + uncertainty)

    return MurphyResult(
        brier=bs,
        reliability=reliability,
        resolution=resolution,
        uncertainty=uncertainty,
        within_bin=within_bin,
    )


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
    p_arr = _as_float_array(p)
    y_arr = _as_float_array(y)
    rng = np.random.default_rng(seed)
    n = len(p_arr)
    stats = np.empty(n_boot, dtype=np.float64)

    if groups is None:
        for i in range(n_boot):
            idx = rng.integers(0, n, size=n)
            stats[i] = metric(p_arr[idx], y_arr[idx])
    else:
        groups_arr = np.asarray(groups)
        unique_groups = np.unique(groups_arr)
        group_indices = {g: np.flatnonzero(groups_arr == g) for g in unique_groups}
        for i in range(n_boot):
            drawn = rng.choice(unique_groups, size=len(unique_groups), replace=True)
            idx = np.concatenate([group_indices[g] for g in drawn])
            stats[i] = metric(p_arr[idx], y_arr[idx])

    lo, hi = np.quantile(stats, [alpha / 2, 1 - alpha / 2])
    return float(lo), float(hi)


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
    p_arr = _as_float_array(p)
    y_arr = _as_float_array(y)
    edge_arr = np.asarray(edges, dtype=np.float64)
    idx = _assign_bins(p_arr, edge_arr)

    df = pd.DataFrame({"p": p_arr, "y": y_arr, "bin": idx})
    grouped = df.groupby("bin").agg(
        n=("p", "size"), mean_price=("p", "mean"), win_rate=("y", "mean")
    )
    grouped["bin_lower"] = edge_arr[grouped.index]
    grouped["bin_upper"] = edge_arr[grouped.index + 1]
    grouped["return_per_dollar"] = grouped["win_rate"] / grouped["mean_price"] - 1
    return grouped.reset_index(drop=True)[
        ["bin_lower", "bin_upper", "n", "mean_price", "win_rate", "return_per_dollar"]
    ]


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
    ts_arr = np.asarray(ts, dtype=np.int64)
    cutoff = close_ts - horizon_seconds
    idx = int(np.searchsorted(ts_arr, cutoff, side="right")) - 1
    if idx < 0:
        return None
    if max_staleness_seconds is not None and (cutoff - ts_arr[idx]) > max_staleness_seconds:
        return None
    return float(price[idx])


def forecasts_at_horizon(
    history: pd.DataFrame,
    horizon_seconds: int,
    source: str,
) -> pd.DataFrame:
    """Reduce `Store.resolved_with_history()` to one row per market.

    Output columns: venue, market_id, category, p, y, close_ts.
    Filter rows to `source`, group by (venue, market_id), apply price_at_horizon, drop None.
    """
    rows: list[dict[str, object]] = []
    subset = history[history["source"] == source]
    for (venue, market_id), group in subset.groupby(["venue", "market_id"]):
        group = group.sort_values("ts")
        close_ts = int(group["close_ts"].iloc[0])
        p = price_at_horizon(
            group["ts"].to_numpy(),
            group["price"].to_numpy(),
            close_ts,
            horizon_seconds,
        )
        if p is None:
            continue
        rows.append(
            {
                "venue": venue,
                "market_id": market_id,
                "category": group["category"].iloc[0],
                "p": p,
                "y": group["outcome"].iloc[0],
                "close_ts": close_ts,
            }
        )
    return pd.DataFrame(rows, columns=["venue", "market_id", "category", "p", "y", "close_ts"])
