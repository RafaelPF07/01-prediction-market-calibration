"""Calibration metrics (CORE; written by Claude at Rafael's request, see ADR-014).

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

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt
import pandas as pd

from pmcal.core.probability import implied_probability

FloatArray = npt.NDArray[np.float64]

KALSHI_MID = "kalshi_candle_mid"  # derived from the bid and ask candles, never stored
_DEFAULT_STALENESS = 6 * 3600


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
        edges = np.round(np.linspace(0.0, 1.0, n_bins + 1), 10)  # 0.3, not 0.30000000000000004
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


def reliability_under_perfect_calibration(
    p: Sequence[float] | FloatArray, n_bins: int = 10, *, n_sim: int = 2000, seed: int = 0
) -> tuple[float, float]:
    """(mean, 95th percentile) of REL if every price were exactly right.

    REL can never be negative, so luck alone makes it positive. This draws fake outcomes
    y_i ~ Bernoulli(p_i) and measures the REL they give: a measured REL below the 95th
    percentile is what a perfectly calibrated market would show. Outcomes are drawn
    independently, so with correlated markets the true threshold is higher.
    """
    p_arr = _as_float_array(p)
    rng = np.random.default_rng(seed)
    idx = _assign_bins(p_arr, _bin_edges(p_arr, n_bins, "uniform"))
    y_sim = (rng.uniform(size=(n_sim, len(p_arr))) < p_arr).astype(np.float64)
    rel = np.zeros(n_sim)
    for b in np.unique(idx):
        mask = idx == b
        gap = p_arr[mask].mean() - y_sim[:, mask].mean(axis=1)
        rel += mask.sum() * gap**2 / len(p_arr)
    return float(rel.mean()), float(np.quantile(rel, 0.95))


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


def reliability_intervals(
    p: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    groups: Sequence[str],
    n_bins: int = 10,
    *,
    n_boot: int = 2000,
    seed: int = 0,
) -> pd.DataFrame:
    """95% cluster-bootstrap interval for the observed frequency in each uniform bin.

    Columns: mean_forecast, lo, hi (the shape plotting.reliability_diagram expects), one row
    per row of `reliability_table`. Bins whose markets all resolved the same way get a
    zero-width interval: that is a limit of the bootstrap, not certainty.
    """
    p_arr, y_arr, groups_arr = _as_float_array(p), _as_float_array(y), np.asarray(groups)
    idx = _assign_bins(p_arr, _bin_edges(p_arr, n_bins, "uniform"))
    rows = []
    for b in np.unique(idx):
        mask = idx == b
        lo, hi = bootstrap_ci(
            lambda _p, yy: float(np.mean(yy)),
            p_arr[mask],
            y_arr[mask],
            n_boot=n_boot,
            seed=seed,
            groups=groups_arr[mask].tolist(),
        )
        rows.append({"mean_forecast": float(np.mean(p_arr[mask])), "lo": lo, "hi": hi})
    return pd.DataFrame(rows, columns=["mean_forecast", "lo", "hi"])


def paired_brier_difference(
    p_a: Sequence[float] | FloatArray,
    p_b: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    *,
    groups: Sequence[str],
    n_boot: int = 2000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """Brier(A) - Brier(B) on the SAME events, with a 95% cluster-bootstrap interval.

    Negative means A was closer to the truth. Each pair is resampled together, so how hard an
    event was to forecast cancels out: that is why this is sharper than comparing two separate
    intervals.
    """
    a, b, y_arr = _as_float_array(p_a), _as_float_array(p_b), _as_float_array(y)
    if not len(a) == len(b) == len(y_arr):
        raise ValueError("p_a, p_b and y must have the same length")
    loss_gap = (a - y_arr) ** 2 - (b - y_arr) ** 2
    lo, hi = bootstrap_ci(
        lambda d, _y: float(np.mean(d)), loss_gap, y_arr, n_boot=n_boot, seed=seed, groups=groups
    )
    return float(np.mean(loss_gap)), lo, hi


def exact_wins_interval(wins: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact (Garwood) interval for the expected number of wins, given that `wins` were seen.

    With a handful of wins the bootstrap interval is too narrow: it can only redraw the wins it
    has. This asks instead which true averages could plausibly have produced this count, using
    the Poisson distribution (many chances, each unlikely). It assumes independent markets.
    """

    def at_most(k: int, mean: float) -> float:
        return sum(math.exp(-mean + i * math.log(mean) - math.lgamma(i + 1)) for i in range(k + 1))

    def solve(k: int, target: float) -> float:  # at_most falls as the mean rises
        lo, hi = 1e-12, 10.0 * (k + 5)
        for _ in range(100):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if at_most(k, mid) > target else (lo, mid)
        return (lo + hi) / 2

    if wins < 0:
        raise ValueError("wins must not be negative")
    lower = 0.0 if wins == 0 else solve(wins - 1, 1 - alpha / 2)
    return lower, solve(wins, alpha / 2)


def chance_of_at_most(p: Sequence[float] | FloatArray, wins: int) -> float:
    """P(this many wins or fewer) if every price were the true probability. Exact.

    Adds the markets one at a time: after each, `dist[k]` is the chance of k wins so far. Assumes
    independent markets.
    """
    dist = np.zeros(wins + 1)
    dist[0] = 1.0
    for price in _as_float_array(p):
        shifted = np.concatenate([[0.0], dist[:-1]])
        dist = dist * (1 - price) + shifted * price
    return float(dist.sum())


# 97.5% points of Student's t for 1 to 10 degrees of freedom
_T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228)


def group_mean_interval(
    values: Sequence[float] | FloatArray, groups: Sequence[str]
) -> tuple[float, float, float]:
    """Mean of the group means, with a 95% t interval that treats each group as ONE observation.

    For a few large groups (2 to 11 sampled days). Whatever moves a whole day moves its mean, so
    this is the honest interval when days, not markets, are the independent draws. A bootstrap over
    six days would be too narrow.
    """
    means = pd.Series(_as_float_array(values)).groupby(np.asarray(groups)).mean().to_numpy()
    if not 2 <= len(means) <= len(_T975) + 1:
        raise ValueError("needs 2 to 11 groups")
    half = _T975[len(means) - 2] * float(np.std(means, ddof=1)) / math.sqrt(len(means))
    centre = float(np.mean(means))
    return centre, centre - half, centre + half


def _logit(p: FloatArray) -> FloatArray:
    clipped = np.clip(p, 0.001, 0.999)
    return np.asarray(np.log(clipped / (1 - clipped)), dtype=np.float64)


def fit_recalibration(
    p: Sequence[float] | FloatArray, y: Sequence[int] | FloatArray
) -> tuple[float, float]:
    """(a, b) of the logistic correction: corrected p = sigmoid(a + b * logit(p)).

    a = 0, b = 1 means the prices need no correction. a < 0 means YES is overpriced; b > 1 means
    prices are too close to 50%. Fitted by Newton's method on the log likelihood, with a very weak
    pull towards (0, 1) so that perfectly separated data still gives a finite answer.
    """
    x = np.column_stack([np.ones(len(p)), _logit(_as_float_array(p))])
    y_arr = _as_float_array(y)
    prior = np.array([0.0, 1.0])
    beta = prior.copy()
    for _ in range(50):
        fitted = 1 / (1 + np.exp(-x @ beta))
        gradient = x.T @ (y_arr - fitted) - 0.01 * (beta - prior)
        hessian = (x * (fitted * (1 - fitted))[:, None]).T @ x + 0.01 * np.eye(2)
        step = np.linalg.solve(hessian, gradient)
        beta = beta + step
        if np.max(np.abs(step)) < 1e-10:
            break
    return float(beta[0]), float(beta[1])


def recalibrate_out_of_sample(
    p: Sequence[float] | FloatArray, y: Sequence[int] | FloatArray, folds: Sequence[str]
) -> FloatArray:
    """Correct each fold's prices with a curve fitted on the OTHER folds only.

    If a bias is real and stable, this lowers the Brier score. If it was a fluke of some days, the
    correction learned elsewhere does not help.
    """
    p_arr, y_arr, fold_arr = _as_float_array(p), _as_float_array(y), np.asarray(folds)
    out = np.empty(len(p_arr))
    for fold in np.unique(fold_arr):
        test = fold_arr == fold
        a, b = fit_recalibration(p_arr[~test], y_arr[~test])
        out[test] = 1 / (1 + np.exp(-(a + b * _logit(p_arr[test]))))
    return out


def favourite_longshot_table(
    p: Sequence[float] | FloatArray,
    y: Sequence[int] | FloatArray,
    edges: Sequence[float] = (0.0, 0.05, 0.10, 0.20, 0.35, 0.50, 0.65, 0.80, 0.90, 0.95, 1.0),
    fee_per_contract: Sequence[float] | FloatArray | None = None,
) -> pd.DataFrame:
    """Per price bucket: n, mean_price, win_rate, return_per_dollar (= win_rate/mean_price - 1).

    Columns (plotting.py depends on these): bin_lower, bin_upper, n, mean_price, win_rate,
    return_per_dollar.
    The classic finding (Thaler & Ziemba 1988; Snowberg & Wolfers 2010): longshots
    (low p) lose more per dollar than favourites.

    With `fee_per_contract` (one number per market) the table also has `return_after_fees` =
    win_rate / (mean_price + mean_fee) - 1: the fee is extra money paid for the same payout.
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
    columns = ["bin_lower", "bin_upper", "n", "mean_price", "win_rate", "return_per_dollar"]
    if fee_per_contract is not None:
        fee = df.assign(fee=_as_float_array(fee_per_contract)).groupby("bin")["fee"].mean()
        grouped["mean_fee"] = fee
        grouped["return_after_fees"] = grouped["win_rate"] / (grouped["mean_price"] + fee) - 1
        columns += ["mean_fee", "return_after_fees"]
    return grouped.reset_index(drop=True)[columns]


def price_at_horizon(
    ts: Sequence[int] | npt.NDArray[np.int64],
    price: Sequence[float] | FloatArray,
    close_ts: int,
    horizon_seconds: int,
    *,
    max_staleness_seconds: int | None = _DEFAULT_STALENESS,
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


def quote_mid_history(history: pd.DataFrame, max_spread: float = 0.10) -> pd.DataFrame:
    """Turn Kalshi bid and ask candle rows into one mid-price row per candle.

    The rule is probability.implied_probability(method="mid"): no mid when a side is missing or
    the spread is wider than `max_spread`. An empty Kalshi book reads bid 0 / ask 1; its "mid"
    of 0.50 would be an invented coin-flip forecast. Rows keep every other column and gain
    `one_sided`: True when nobody was bidding (bid 0) or nobody was selling (ask 1).
    """
    keys = ["venue", "market_id", "ts"]
    bids = history[history["source"] == "kalshi_candle_bid_close"]
    asks = history[history["source"] == "kalshi_candle_ask_close"]
    merged = bids.merge(asks[[*keys, "price"]], on=keys, suffixes=("", "_ask"))
    mids = [
        implied_probability(bid, ask, None, method="mid", max_spread=max_spread)
        for bid, ask in zip(merged["price"], merged["price_ask"], strict=True)
    ]
    one_sided = (merged["price"] <= 0) | (merged["price_ask"] >= 1)
    merged["price"] = pd.Series(mids, index=merged.index, dtype=float)
    merged["source"] = KALSHI_MID
    merged["one_sided"] = one_sided
    columns = [*history.columns, "one_sided"]
    return merged.dropna(subset=["price"])[columns].reset_index(drop=True)


def one_sided_at_cutoff(mids: pd.DataFrame, horizon_seconds: int) -> set[str]:
    """Markets whose forecast (their last mid at the cutoff) comes from a one-sided quote."""
    usable = mids[mids["ts"] <= mids["close_ts"] - horizon_seconds].sort_values("ts")
    last = usable.drop_duplicates("market_id", keep="last")
    return set(last.loc[last["one_sided"], "market_id"])


def quote_in_force(history: pd.DataFrame, horizon_seconds: int) -> pd.DataFrame:
    """Keep only each market's last bid and ask row at or before the cutoff.

    Kalshi writes a candle only for hours in which something changed, so the newest candle is
    the quote still standing, however old it is. Use this before quote_mid_history (with no
    staleness limit) so that a wide newest quote excludes the market instead of an older,
    tighter one being used in its place.
    """
    quotes = history[history["source"].isin(["kalshi_candle_bid_close", "kalshi_candle_ask_close"])]
    quotes = quotes[quotes["ts"] <= quotes["close_ts"] - horizon_seconds]
    newest = quotes.groupby(["venue", "market_id"])["ts"].transform("max")
    return quotes[quotes["ts"] == newest]


def _forecast_or_reason(
    group: pd.DataFrame, horizon_seconds: int, max_staleness_seconds: int | None
) -> float | str:
    """One market's forecast at the horizon, or the name of the rule that excludes it."""
    close_ts = int(group["close_ts"].iloc[0])
    resolved = group["resolved_ts"].iloc[0]
    if pd.notna(resolved) and resolved <= close_ts - horizon_seconds:
        return "resolved_before_cutoff"
    group = group.dropna(subset=["price"]).sort_values("ts")
    ts, price = group["ts"].to_numpy(dtype=np.int64), group["price"].to_numpy(dtype=np.float64)
    if price_at_horizon(ts, price, close_ts, horizon_seconds, max_staleness_seconds=None) is None:
        return "no_price"
    p = price_at_horizon(
        ts, price, close_ts, horizon_seconds, max_staleness_seconds=max_staleness_seconds
    )
    return "stale_price" if p is None else p


def forecasts_at_horizon(
    history: pd.DataFrame,
    horizon_seconds: int,
    source: str,
    *,
    max_staleness_seconds: int | None = _DEFAULT_STALENESS,
) -> pd.DataFrame:
    """Reduce a price history to one row per market.

    Output columns: venue, market_id, category, event_id, p, y, close_ts.
    Keeps rows from `source`, groups by market and applies price_at_horizon. Markets already
    resolved at the cutoff are dropped: their price is the answer, not a forecast.
    """
    columns = ["venue", "market_id", "category", "event_id", "p", "y", "close_ts"]
    rows: list[dict[str, object]] = []
    subset = history[history["source"] == source]
    for (venue, market_id), group in subset.groupby(["venue", "market_id"]):
        p = _forecast_or_reason(group, horizon_seconds, max_staleness_seconds)
        if isinstance(p, str):
            continue
        first = group.iloc[0]
        rows.append(
            {
                "venue": venue,
                "market_id": market_id,
                "category": first["category"],
                "event_id": first["event_id"] if "event_id" in group else market_id,
                "p": p,
                "y": first["outcome"],
                "close_ts": int(first["close_ts"]),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def exclusion_counts(
    history: pd.DataFrame,
    horizon_seconds: int,
    source: str,
    *,
    max_staleness_seconds: int | None = _DEFAULT_STALENESS,
    max_spread: float = 0.10,
) -> dict[str, int]:
    """How many markets were scored and why the others were not. Sums to the market count.

    `history` is the raw history (for KALSHI_MID the bid and ask rows), so markets with no
    usable price at all are still counted.
    """
    counts = {"scored": 0, "resolved_before_cutoff": 0, "no_price": 0, "stale_price": 0}
    usable = quote_mid_history(history, max_spread) if source == KALSHI_MID else history
    usable = usable[usable["source"] == source]
    by_market = dict(iter(usable.groupby(["venue", "market_id"])))
    for key, raw in history.groupby(["venue", "market_id"]):
        group = by_market.get(key)
        if group is None:
            group = raw.assign(price=np.nan)
        result = _forecast_or_reason(group, horizon_seconds, max_staleness_seconds)
        counts[result if isinstance(result, str) else "scored"] += 1
    return counts
