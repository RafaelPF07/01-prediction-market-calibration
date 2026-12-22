"""The study itself: runs every table and figure in the write-up (PLUMBING).

`pmcal study` calls `run_study`, which only combines core functions and writes files. Each
analysis is one `Spec`: which panel, which horizon, which price source, which filter. The
primary specs were fixed in docs/DECISIONS.md before any score was computed; the others are
robustness checks and are all reported, whatever they show.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pmcal import diagnostics, plotting
from pmcal.core import calibration as cal
from pmcal.core import fees
from pmcal.store import Store

HOUR = 3600
VENUES = ("kalshi", "polymarket")
POLY_SOURCE = "poly_data_prices_history"
KALSHI_TRADE = "kalshi_candle_trade_close"
KALSHI_ASK = "kalshi_candle_ask_close"
ORDER_SIZE = 100.0  # contracts per order when turning fees into a per-contract cost
FLB_EDGES = (0.0, 0.05, 0.10, 0.20, 0.35, 0.50, 0.65, 0.80, 0.90, 0.95, 1.0)


@dataclass(frozen=True)
class Spec:
    name: str
    panel: str
    horizon_h: int
    kalshi_source: str = cal.KALSHI_MID
    min_volume: float = 0.0
    one_per_event: bool = False
    max_spread: float = 0.10
    carry_quotes: bool = False  # Kalshi: use the quote still standing, however old
    # Kalshi: "drop" markets whose forecast has no bid or no ask, or skip such quotes and take
    # an "older" two-sided one if there is one within the staleness limit
    two_sided: str | None = None


PRIMARY = Spec("24h", "24h", 24)
SECOND = Spec("168h", "168h", 168)
SPECS = (
    PRIMARY,
    SECOND,
    Spec("168h panel at 24h", "168h", 24),
    Spec("168h panel at 72h", "168h", 72),
    Spec("24h, last trade", "24h", 24, kalshi_source=KALSHI_TRADE),
    Spec("168h, last trade", "168h", 168, kalshi_source=KALSHI_TRADE),
    Spec("24h, volume >= 1000", "24h", 24, min_volume=1000),
    Spec("168h, volume >= 1000", "168h", 168, min_volume=1000),
    Spec("24h, one market per event", "24h", 24, one_per_event=True),
    Spec("168h, one market per event", "168h", 168, one_per_event=True),
    # Added after the first run, to test two explanations of what it showed (see ADR-015).
    Spec("24h, standing quote", "24h", 24, carry_quotes=True),
    Spec("168h, standing quote", "168h", 168, carry_quotes=True),
    Spec("24h, any spread", "24h", 24, max_spread=1.0),
    Spec("168h, any spread", "168h", 168, max_spread=1.0),
    # Added after an outside check of the results (ADR-018).
    Spec("24h, two-sided quote", "24h", 24, two_sided="drop"),
    Spec("168h, two-sided quote", "168h", 168, two_sided="drop"),
    Spec("24h, two-sided or older", "24h", 24, two_sided="older"),
    Spec("168h, two-sided or older", "168h", 168, two_sided="older"),
)


def fee_per_contract(
    venue: str, price: float, fee_info: dict[str, Any], order_size: float = ORDER_SIZE
) -> float:
    """Taker fee per contract for an order of `order_size` contracts (0 at a price of 0 or 1)."""
    if not 0 < price < 1:
        return 0.0
    if venue == "kalshi":
        multiplier = float(fee_info.get("multiplier", 1.0))
        return fees.fee_per_contract("kalshi", price, order_size, multiplier=multiplier)
    if fee_info.get("fees_enabled") is False:
        return 0.0
    return fees.fee_per_contract(
        "polymarket",
        price,
        order_size,
        fee_rate=float(fee_info.get("rate") or 0.0),
        exponent=float(fee_info.get("exponent") or 1.0),
    )


def _with_unquoted(kept: pd.DataFrame, hist: pd.DataFrame) -> pd.DataFrame:
    """Add one empty row for each market that lost all its rows, so it is still counted."""
    rest = hist[~hist["market_id"].isin(kept["market_id"])].drop_duplicates("market_id")
    return pd.concat([kept, rest.assign(source=None, price=np.nan)], ignore_index=True)


def _two_sided_rows(hist: pd.DataFrame) -> pd.DataFrame:
    """Kalshi candles that had both a bid and an ask."""
    empty = ((hist["source"] == "kalshi_candle_bid_close") & (hist["price"] <= 0)) | (
        (hist["source"] == KALSHI_ASK) & (hist["price"] >= 1)
    )
    bad = pd.MultiIndex.from_frame(hist.loc[empty, ["market_id", "ts"]])
    return hist[~pd.MultiIndex.from_frame(hist[["market_id", "ts"]]).isin(bad)]


def scored_markets(
    history: pd.DataFrame, venue: str, spec: Spec
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Forecasts for one venue under one spec, plus the count of every exclusion."""
    hist = history[history["venue"] == venue]
    sampled = hist["market_id"].nunique()
    hist = hist[hist["volume"] >= spec.min_volume]
    source = spec.kalshi_source if venue == "kalshi" else POLY_SOURCE
    staleness: int | None = 6 * HOUR
    if spec.carry_quotes and venue == "kalshi":
        hist = _with_unquoted(cal.quote_in_force(hist, spec.horizon_h * HOUR), hist)
        staleness = None
    if spec.two_sided == "older" and venue == "kalshi":
        hist = _with_unquoted(_two_sided_rows(hist), hist)
    limits = {"max_staleness_seconds": staleness}
    counts = {
        "sampled": sampled,
        "below_volume_filter": sampled - hist["market_id"].nunique(),
        **cal.exclusion_counts(
            hist, spec.horizon_h * HOUR, source, max_spread=spec.max_spread, **limits
        ),
    }
    prices = cal.quote_mid_history(hist, spec.max_spread) if source == cal.KALSHI_MID else hist
    f = cal.forecasts_at_horizon(prices, spec.horizon_h * HOUR, source, **limits)
    if spec.two_sided == "drop" and venue == "kalshi":
        f = f[~f["market_id"].isin(cal.one_sided_at_cutoff(prices, spec.horizon_h * HOUR))]
        counts["one_sided_quote"] = counts["scored"] - len(f)
        counts["scored"] = len(f)
    if spec.one_per_event:  # first by market id: arbitrary but fixed
        f = f.sort_values("market_id").drop_duplicates("event_id")
        counts["dropped_same_event"] = counts["scored"] - len(f)
        counts["scored"] = len(f)
    f = f.sort_values("market_id").reset_index(drop=True)
    info = hist.drop_duplicates("market_id").set_index("market_id")["fee_info"]
    f["fee"] = [
        fee_per_contract(venue, p, json.loads(info[m]))
        for p, m in zip(f["p"], f["market_id"], strict=True)
    ]
    return f, counts


def _arrays(f: pd.DataFrame) -> tuple[cal.FloatArray, cal.FloatArray, list[str]]:
    return (
        f["p"].to_numpy(dtype=np.float64),
        f["y"].to_numpy(dtype=np.float64),
        f["event_id"].astype(str).tolist(),
    )


def score_row(f: pd.DataFrame, n_boot: int) -> dict[str, Any]:
    """Every headline number for one set of forecasts."""
    p, y, groups = _arrays(f)
    m = cal.murphy_decomposition(p, y, 10)
    lo, hi = cal.bootstrap_ci(cal.brier_score, p, y, groups=groups, n_boot=n_boot)
    row_lo, row_hi = cal.bootstrap_ci(cal.brier_score, p, y, n_boot=n_boot)
    days = (f["category"].astype(str) + (f["close_ts"] // 86400).astype(str)).tolist()
    day_lo, day_hi = cal.bootstrap_ci(cal.brier_score, p, y, groups=days, n_boot=n_boot)
    bias_lo, bias_hi = cal.bootstrap_ci(
        lambda pp, yy: float(np.mean(yy) - np.mean(pp)), p, y, groups=groups, n_boot=n_boot
    )
    null_mean, null_q95 = cal.reliability_under_perfect_calibration(p, 10)
    return {
        "n": len(f),
        "events": len(set(groups)),
        "brier": m.brier,
        "lo": lo,
        "hi": hi,
        "log_loss": cal.log_loss(p, y),
        "reliability": m.reliability,
        "rel_null_mean": null_mean,
        "rel_null_q95": null_q95,
        "resolution": m.resolution,
        "uncertainty": m.uncertainty,
        "within_bin": m.within_bin,
        "skill": 1 - m.brier / m.uncertainty if m.uncertainty > 0 else float("nan"),
        "yes_rate": float(np.mean(y)),
        "mean_price": float(np.mean(p)),
        "yes_minus_price": float(np.mean(y) - np.mean(p)),
        "bias_lo": bias_lo,
        "bias_hi": bias_hi,
        "ci_width_ratio": (hi - lo) / (row_hi - row_lo),
        "day_cluster_lo": day_lo,
        "day_cluster_hi": day_hi,
    }


def _return_ci(
    cost: cal.FloatArray, y: cal.FloatArray, groups: list[str], n_boot: int
) -> tuple[float, float]:
    return cal.bootstrap_ci(
        lambda c, yy: float(np.mean(yy) / np.mean(c) - 1), cost, y, groups=groups, n_boot=n_boot
    )


def flb_with_intervals(f: pd.DataFrame, n_boot: int, edges: Sequence[float]) -> pd.DataFrame:
    """Favourite-longshot table plus a cluster-bootstrap interval for the after-fee return."""
    p, y, groups = _arrays(f)
    fee = f["fee"].to_numpy(dtype=np.float64)
    table = cal.favourite_longshot_table(p, y, edges=edges, fee_per_contract=fee)
    bins = np.clip(np.searchsorted(np.asarray(edges), p, side="right") - 1, 0, len(edges) - 2)
    names = np.asarray(groups)
    intervals = []
    for lower in table["bin_lower"]:
        mask = bins == list(edges).index(lower)
        intervals.append(_return_ci((p + fee)[mask], y[mask], names[mask].tolist(), n_boot))
    table["after_fees_lo"] = [lo for lo, _ in intervals]
    table["after_fees_hi"] = [hi for _, hi in intervals]
    return table


def longshot_summary(f: pd.DataFrame, n_boot: int) -> list[dict[str, Any]]:
    """Return from buying YES below 10 cents, and above 90 cents, pooled."""
    out = []
    for label, mask in (("YES < 0.10", f["p"] < 0.10), ("YES > 0.90", f["p"] > 0.90)):
        sub = f[mask]
        if sub.empty:
            continue
        p, y, groups = _arrays(sub)
        cost = p + sub["fee"].to_numpy(dtype=np.float64)
        lo, hi = _return_ci(p, y, groups, n_boot)
        fee_lo, fee_hi = _return_ci(cost, y, groups, n_boot)
        out.append(
            {
                "bucket": label,
                "n": len(sub),
                "events": len(set(groups)),
                "yes_wins": int(y.sum()),
                "mean_price": float(p.mean()),
                "win_rate": float(y.mean()),
                "return": float(y.mean() / p.mean() - 1),
                "lo": lo,
                "hi": hi,
                "return_after_fees": float(y.mean() / cost.mean() - 1),
                "fee_lo": fee_lo,
                "fee_hi": fee_hi,
            }
        )
    return out


def venue_gap(
    a: pd.DataFrame, b: pd.DataFrame, n_boot: int, seed: int = 0
) -> tuple[float, float, float]:
    """Brier(Kalshi) - Brier(Polymarket) on DIFFERENT markets, category by category.

    Averages the gap over the categories both venues have, so the category mix cancels. Events
    are resampled within each venue and category. This still compares different questions: only
    the matched pairs compare like with like.
    """
    rng = np.random.default_rng(seed)
    shared = sorted(set(a["category"]) & set(b["category"]))
    point = 0.0
    boots = np.zeros(n_boot)
    for f, sign in ((a, 1.0), (b, -1.0)):
        for category in shared:
            sub = f[f["category"] == category]
            loss = ((sub["p"] - sub["y"].astype(float)) ** 2).groupby(sub["event_id"])
            totals, sizes = loss.sum().to_numpy(), loss.size().to_numpy()
            point += sign * totals.sum() / sizes.sum() / len(shared)
            idx = rng.integers(0, len(totals), size=(n_boot, len(totals)))
            boots += sign * totals[idx].sum(axis=1) / sizes[idx].sum(axis=1) / len(shared)
    lo, hi = np.quantile(boots, [0.025, 0.975])
    return point, float(lo), float(hi)


def paired_table(
    store: Store, horizon_h: int, n_boot: int
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Same event on both venues, both prices read at the same moment.

    Uses confirmed matches where both markets have resolved. The reference time is Polymarket's
    scheduled end (kick-off, or election day). Kalshi's is no use here: its election markets are
    formally scheduled to end when the winner is sworn in, months later.

    Returns one row per pair and two summaries: all pairs, and only those whose Kalshi quote had
    both a bid and an ask (Polymarket does not publish that).
    """
    rows = []
    sql = """
        SELECT m.kalshi_id, m.polymarket_id, m.same_direction, p.close_ts AS ref_ts,
               k.event_id AS kalshi_event, rk.outcome AS yk, rp.outcome AS yp,
               MIN(rk.resolved_ts, k.close_ts) AS k_done, rp.resolved_ts AS p_done
        FROM matches m
        JOIN markets k ON k.venue = 'kalshi' AND k.market_id = m.kalshi_id
        JOIN markets p ON p.venue = 'polymarket' AND p.market_id = m.polymarket_id
        JOIN resolutions rk ON rk.venue = 'kalshi' AND rk.market_id = m.kalshi_id
        JOIN resolutions rp ON rp.venue = 'polymarket' AND rp.market_id = m.polymarket_id
        WHERE m.status = 'confirmed' AND rk.outcome IS NOT NULL AND rp.outcome IS NOT NULL
        ORDER BY m.kalshi_id, m.score DESC
    """
    # A few Kalshi markets match two Polymarket ones; keep the closest so none counts twice.
    confirmed = store.frame(sql)
    pairs = confirmed.drop_duplicates("kalshi_id")
    dropped = {"second_match": len(confirmed) - len(pairs), "resolved_early": 0, "no_price": 0}
    for _, r in pairs.iterrows():
        cutoff = int(r["ref_ts"]) - horizon_h * HOUR
        if min(r["k_done"], r["p_done"]) <= cutoff:
            dropped["resolved_early"] += 1
            continue
        hist = store.frame(
            "SELECT venue, market_id, ts, source, price FROM price_history WHERE "
            "(venue='kalshi' AND market_id=?) OR (venue='polymarket' AND market_id=?) ORDER BY ts",
            (r["kalshi_id"], r["polymarket_id"]),
        )
        mids = cal.quote_mid_history(hist)
        poly = hist[hist["source"] == POLY_SOURCE]
        pk = cal.price_at_horizon(mids["ts"], mids["price"].to_numpy(), cutoff, 0)
        pp = cal.price_at_horizon(poly["ts"], poly["price"].to_numpy(), cutoff, 0)
        if pk is None or pp is None:
            dropped["no_price"] += 1
            continue
        if not r["same_direction"]:
            pp, r["yp"] = 1 - pp, 1 - r["yp"]
        rows.append(
            {
                "kalshi_id": r["kalshi_id"],
                "polymarket_id": r["polymarket_id"],
                "event": r["kalshi_event"],
                "p_kalshi": pk,
                "p_polymarket": pp,
                "one_sided": bool(
                    cal.price_at_horizon(mids["ts"], mids["one_sided"].to_numpy(float), cutoff, 0)
                ),
                "y_kalshi": int(r["yk"]),
                "y_polymarket": int(r["yp"]),
            }
        )
    table = pd.DataFrame(rows)
    if table.empty:
        return table, []
    excluded = {"confirmed_and_resolved": len(confirmed), **dropped}
    two_sided = table[~table["one_sided"]]
    summaries = [{"quotes": "all", **_paired_summary(table, horizon_h, excluded, n_boot)}]
    if len(two_sided):
        excluded["one_sided_quote"] = len(table) - len(two_sided)
        summaries.append(
            {"quotes": "two-sided", **_paired_summary(two_sided, horizon_h, excluded, n_boot)}
        )
    return table, summaries


def _paired_summary(
    table: pd.DataFrame, horizon_h: int, excluded: dict[str, int], n_boot: int
) -> dict[str, Any]:
    same = table[table["y_kalshi"] == table["y_polymarket"]]
    pk_arr, pp_arr = same["p_kalshi"].to_numpy(float), same["p_polymarket"].to_numpy(float)
    y = same["y_kalshi"].to_numpy(float)
    diff, lo, hi = cal.paired_brier_difference(
        pk_arr, pp_arr, y, groups=same["event"].astype(str).tolist(), n_boot=n_boot
    )
    return {
        "horizon_h": horizon_h,
        **excluded,
        "pairs": len(same),
        "events": same["event"].nunique(),
        "outcome_disagreements": len(table) - len(same),
        "brier_kalshi": cal.brier_score(pk_arr, y),
        "brier_polymarket": cal.brier_score(pp_arr, y),
        "difference": diff,
        "lo": lo,
        "hi": hi,
        "mean_abs_price_gap": float(np.mean(np.abs(pk_arr - pp_arr))),
    }


def run_study(store: Store, out: Path, n_boot: int = 2000) -> dict[str, Any]:
    """Compute everything and write CSV tables, PNG figures and results.json to `out`."""
    out.mkdir(parents=True, exist_ok=True)
    panels = {p: store.study_history(p) for p in ("24h", "168h")}
    scores: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    by_category: list[dict[str, Any]] = []
    longshots: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    primary: dict[int, dict[str, pd.DataFrame]] = {}
    for spec in SPECS:
        kept: dict[str, pd.DataFrame] = {}
        for venue in VENUES:
            f, counts = scored_markets(panels[spec.panel], venue, spec)
            exclusions.append({"spec": spec.name, "venue": venue, **counts})
            if f.empty:
                continue
            kept[venue] = f
            scores.append({"spec": spec.name, "venue": venue, **score_row(f, n_boot)})
            if spec in (PRIMARY, SECOND):
                for category, sub in f.groupby("category"):
                    p, y, groups = _arrays(sub)
                    lo, hi = cal.bootstrap_ci(cal.brier_score, p, y, groups=groups, n_boot=n_boot)
                    by_category.append(
                        {
                            "spec": spec.name,
                            "venue": venue,
                            "category": category,
                            "n": len(sub),
                            "events": len(set(groups)),
                            "brier": cal.brier_score(p, y),
                            "lo": lo,
                            "hi": hi,
                            "yes_rate": float(y.mean()),
                            "mean_price": float(p.mean()),
                        }
                    )
            longshots += [
                {"spec": spec.name, "venue": venue, **r} for r in longshot_summary(f, n_boot)
            ]
        if len(kept) == 2:
            d, lo, hi = venue_gap(kept["kalshi"], kept["polymarket"], n_boot)
            gaps.append({"spec": spec.name, "kalshi_minus_polymarket": d, "lo": lo, "hi": hi})
        if spec in (PRIMARY, SECOND):
            _figures(kept, spec, out, n_boot)
            primary[spec.horizon_h] = kept
    paired, pair_tables = [], {}
    for h in (24, 168):
        table, summaries = paired_table(store, h, n_boot)
        pair_tables[h] = table
        if summaries:
            table.to_csv(out / f"paired_{h}h.csv", index=False)
            paired += summaries
    tables = {
        "scores": scores,
        "exclusions": exclusions,
        "by_category": by_category,
        "longshots": longshots,
        "venue_gap": gaps,
        "paired": paired,
        **_follow_up(primary, panels, pair_tables, out, n_boot),
    }
    for name, rows in tables.items():
        pd.DataFrame(rows).to_csv(out / f"{name}.csv", index=False)
    results = {"n_boot": n_boot, **tables}
    (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return results


def _follow_up(
    primary: dict[int, dict[str, pd.DataFrame]],
    panels: dict[str, pd.DataFrame],
    pair_tables: dict[int, pd.DataFrame],
    out: Path,
    n_boot: int,
) -> dict[str, list[dict[str, Any]]]:
    """The post-hoc checks of ADR-019, and the overview figure drawn from them."""
    bias: list[dict[str, Any]] = []
    longshots: list[dict[str, Any]] = []
    recalibration: list[dict[str, Any]] = []
    for h, kept in primary.items():
        history = panels[f"{h}h"]
        bias += diagnostics.bias_rows(kept, history, pair_tables[h], h, POLY_SOURCE, n_boot)
        recalibration += diagnostics.recalibration_rows(kept, history, h, n_boot)
        for venue, f in kept.items():
            cheap = f[f["p"] < 0.10]
            if cheap.empty:
                continue
            key = {"horizon_h": h, "venue": venue}
            longshots.append(
                key | diagnostics.longshot_row(cheap, cheap["p"] + cheap["fee"], "mid")
            )
            if venue == "kalshi":
                hist = history[history["venue"] == venue]
                ask = diagnostics.kalshi_ask(cheap, cal.quote_mid_history(hist), hist, h)
                info = hist.drop_duplicates("market_id").set_index("market_id")["fee_info"]
                cost = ask + [
                    fee_per_contract(venue, a, json.loads(info[m]))
                    for a, m in zip(ask, cheap["market_id"], strict=True)
                ]
                longshots.append(key | diagnostics.longshot_row(cheap, cost, "ask"))
    pairs = pair_tables[24]
    if len(pairs):
        tables, ci = {}, {}
        for venue in VENUES:
            p, y = pairs[f"p_{venue}"].to_numpy(float), pairs[f"y_{venue}"].to_numpy(float)
            events = pairs["event"].astype(str).tolist()
            tables[venue] = cal.reliability_table(p, y, 10)
            ci[venue] = cal.reliability_intervals(p, y, events, 10, n_boot=n_boot)
        rows = pd.DataFrame([r for r in bias if r["horizon_h"] == 24])
        plotting.save(plotting.overview(tables, ci, rows), out / "overview.png")
    return {"bias": bias, "longshots_exact": longshots, "recalibration": recalibration}


def _figures(kept: dict[str, pd.DataFrame], spec: Spec, out: Path, n_boot: int) -> None:
    rel, ci, flb = {}, {}, {}
    for venue, f in kept.items():
        p, y, groups = _arrays(f)
        rel[venue] = cal.reliability_table(p, y, 10)
        ci[venue] = cal.reliability_intervals(p, y, groups, 10, n_boot=n_boot)
        flb[venue] = flb_with_intervals(f, n_boot, FLB_EDGES)
        merged = pd.concat([rel[venue], ci[venue][["lo", "hi"]]], axis=1)
        merged.to_csv(out / f"reliability_{spec.name}_{venue}.csv", index=False)
        flb[venue].to_csv(out / f"flb_{spec.name}_{venue}.csv", index=False)
    title = f"Prices {spec.name} before the scheduled end vs what happened"
    plotting.save(
        plotting.reliability_diagram(rel, ci=ci, title=title), out / f"reliability_{spec.name}.png"
    )
    plotting.save(
        plotting.favourite_longshot_before_after(flb, horizon=spec.name),
        out / f"favourite_longshot_{spec.name}.png",
    )
