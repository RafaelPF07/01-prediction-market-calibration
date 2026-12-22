"""Follow-up checks on the main findings (PLUMBING).

All of them were added after the results were known (docs/DECISIONS.md, ADR-019), so they test how
far the findings can be trusted; they do not replace the headline numbers. `pmcal study` runs them.

- `bias_rows`: is YES overpriced, and does that survive treating a whole day as one observation?
- `longshot_rows`: exact interval for the few wins, and Kalshi's return at the ask actually payable.
- `recalibration_rows`: does correcting the bias help on days the correction never saw?
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from pmcal.core import calibration as cal

HOUR = 3600
WINDOW = 12 * HOUR  # stored price window before each cutoff
Row = dict[str, Any]


def sampled_day(f: pd.DataFrame, history: pd.DataFrame) -> list[str]:
    """The random day that brought each market into the sample.

    Kalshi markets were listed by settlement day, Polymarket markets by scheduled end (ADR-010).
    """
    first = history.drop_duplicates("market_id").set_index("market_id")
    column = "resolved_ts" if f["venue"].iloc[0] == "kalshi" else "close_ts"
    ts = first[column].reindex(f["market_id"]).astype("int64").to_numpy()
    return [str(d) for d in ts // 86400]


def price_moved(f: pd.DataFrame, history: pd.DataFrame, horizon_h: int, source: str) -> pd.Series:
    """True where the price changed at all in the 12 hours before the forecast.

    A sign of life that uses nothing after the forecast time, unlike lifetime volume.
    """
    age = history["close_ts"] - horizon_h * HOUR - history["ts"]
    window = history[(history["source"] == source) & (age >= 0) & (age <= WINDOW)]
    spread = window.groupby("market_id")["price"].agg(lambda x: x.max() - x.min())
    return f["market_id"].map(spread).fillna(0.0) > 1e-9


def _bias(p: pd.Series, y: pd.Series, events: pd.Series, n_boot: int) -> Row:
    p_arr, y_arr = p.to_numpy(float), y.to_numpy(float)
    lo, hi = cal.bootstrap_ci(
        lambda pp, yy: float(np.mean(yy) - np.mean(pp)),
        p_arr,
        y_arr,
        groups=events.astype(str).tolist(),
        n_boot=n_boot,
    )
    return {
        "n": len(p_arr),
        "mean_price": float(p_arr.mean()),
        "yes_rate": float(y_arr.mean()),
        "yes_minus_price": float(y_arr.mean() - p_arr.mean()),
        "event_lo": lo,
        "event_hi": hi,
    }


def bias_rows(
    kept: dict[str, pd.DataFrame],
    history: pd.DataFrame,
    pairs: pd.DataFrame,
    horizon_h: int,
    poly_source: str,
    n_boot: int,
) -> list[Row]:
    """YES rate minus price for each sample, for live and flat Polymarket prices, and for pairs."""
    rows: list[Row] = []
    for venue, f in kept.items():
        row = {"horizon_h": horizon_h, "venue": venue, "markets": "random sample"}
        row |= _bias(f["p"], f["y"], f["event_id"], n_boot)
        days = sampled_day(f, history[history["venue"] == venue])
        if 2 <= len(set(days)) <= 11:
            centre, lo, hi = cal.group_mean_interval((f["y"].astype(float) - f["p"]), days)
            row |= {"days": len(set(days)), "day_mean": centre, "day_lo": lo, "day_hi": hi}
        rows.append(row)
    if "polymarket" in kept:
        f = kept["polymarket"]
        moved = price_moved(f, history, horizon_h, poly_source)
        for label, sub in (("price moved", f[moved]), ("price flat", f[~moved])):
            if len(sub):
                row = {"horizon_h": horizon_h, "venue": "polymarket", "markets": label}
                rows.append(row | _bias(sub["p"], sub["y"], sub["event_id"], n_boot))
    if len(pairs):
        for venue in ("kalshi", "polymarket"):
            row = {"horizon_h": horizon_h, "venue": venue, "markets": "matched pairs"}
            p, y = pairs[f"p_{venue}"], pairs[f"y_{venue}"]
            rows.append(row | _bias(p, y, pairs["event"], n_boot))
    return rows


def kalshi_ask(f: pd.DataFrame, mids: pd.DataFrame, history: pd.DataFrame, horizon_h: int) -> Any:
    """The ask of the very quote each Kalshi forecast was made from."""
    usable = mids[mids["ts"] <= mids["close_ts"] - horizon_h * HOUR].sort_values("ts")
    used = usable.drop_duplicates("market_id", keep="last")[["market_id", "ts"]]
    asks = history[history["source"] == "kalshi_candle_ask_close"][["market_id", "ts", "price"]]
    return f["market_id"].map(used.merge(asks).set_index("market_id")["price"])


def longshot_row(sub: pd.DataFrame, cost: pd.Series, bought_at: str) -> Row:
    """Return of buying every contract in `sub` at `cost` (fees included), with exact interval."""
    wins, paid = int(sub["y"].sum()), float(cost.sum())
    lo, hi = cal.exact_wins_interval(wins)
    return {
        "bought_at": bought_at,
        "n": len(sub),
        "wins": wins,
        "expected_wins": float(sub["p"].sum()),
        "chance_of_so_few": cal.chance_of_at_most(sub["p"], wins),
        "return_after_fees": wins / paid - 1,
        "exact_lo": lo / paid - 1,
        "exact_hi": hi / paid - 1,
    }


def recalibration_rows(
    kept: dict[str, pd.DataFrame], history: pd.DataFrame, horizon_h: int, n_boot: int
) -> list[Row]:
    """Brier score before and after a correction fitted on the other sampled days."""
    rows = []
    for venue, f in kept.items():
        days = sampled_day(f, history[history["venue"] == venue])
        if len(set(days)) < 2:
            continue
        p, y = f["p"].to_numpy(float), f["y"].to_numpy(float)
        fixed = cal.recalibrate_out_of_sample(p, y, days)
        change, lo, hi = cal.paired_brier_difference(
            fixed, p, y, groups=f["event_id"].astype(str).tolist(), n_boot=n_boot
        )
        gain = pd.Series((fixed - y) ** 2 - (p - y) ** 2).groupby(days).mean()
        a, b = cal.fit_recalibration(p, y)
        rows.append(
            {
                "horizon_h": horizon_h,
                "venue": venue,
                "n": len(f),
                "a_all_days": a,
                "b_all_days": b,
                "brier_raw": cal.brier_score(p, y),
                "brier_corrected": cal.brier_score(fixed, y),
                "change": change,
                "lo": lo,
                "hi": hi,
                "days_improved": int((gain < 0).sum()),
                "days": len(gain),
            }
        )
    return rows
