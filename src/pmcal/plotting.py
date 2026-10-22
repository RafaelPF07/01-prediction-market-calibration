"""Charts (PLUMBING). Every function takes a DataFrame with documented columns and returns a
matplotlib Figure. They do not compute statistics: that is CORE work in pmcal.core.

Colour choice: two venues need two colours that stay distinct for colour-blind readers.
Kalshi = blue (#1f77b4), Polymarket = orange (#ff7f0e). Blue vs orange is the safest
two-colour pair for the common forms of colour blindness; markers carry labels as well.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: safe on CI and when called from the CLI

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.figure import Figure

VENUE_COLOURS = {"kalshi": "#1f77b4", "polymarket": "#ff7f0e"}

RELIABILITY_COLUMNS = {"bin_lower", "bin_upper", "n", "mean_forecast", "observed_freq"}
FLB_COLUMNS = {"bin_lower", "bin_upper", "n", "mean_price", "win_rate", "return_per_dollar"}


def _check(df: pd.DataFrame, cols: set[str], name: str) -> None:
    missing = cols - set(df.columns)
    if missing:
        raise ValueError(f"{name} is missing columns: {sorted(missing)}")


def reliability_diagram(
    tables: dict[str, pd.DataFrame],
    *,
    title: str = "Reliability diagram",
    ci: dict[str, pd.DataFrame] | None = None,
) -> Figure:
    """One line per venue: observed frequency vs mean forecast, marker size ~ bin count.

    tables: {venue_name: reliability_table output}.
    ci: optional {venue_name: DataFrame with columns mean_forecast, lo, hi} for error bars.
    """
    fig, (ax, ax_hist) = plt.subplots(
        2, 1, figsize=(6, 7), height_ratios=[3, 1], sharex=True, constrained_layout=True
    )
    ax.plot([0, 1], [0, 1], linestyle="--", color="grey", linewidth=1, label="perfect")
    for venue, df in tables.items():
        _check(df, RELIABILITY_COLUMNS, f"tables[{venue!r}]")
        colour = VENUE_COLOURS.get(venue)
        sizes = 20 + 180 * (df["n"] / max(1, df["n"].max()))
        ax.plot(df["mean_forecast"], df["observed_freq"], color=colour, linewidth=1.5)
        ax.scatter(
            df["mean_forecast"],
            df["observed_freq"],
            s=sizes,
            color=colour,
            label=f"{venue} (n={int(df['n'].sum())})",
            zorder=3,
        )
        if ci and venue in ci:
            c = ci[venue]
            ax.vlines(c["mean_forecast"], c["lo"], c["hi"], color=colour, alpha=0.6)
        widths = df["bin_upper"] - df["bin_lower"]
        ax_hist.bar(
            df["bin_lower"],
            df["n"],
            width=widths,
            align="edge",
            alpha=0.5,
            color=colour,
            label=venue,
        )
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_ylabel("Observed frequency of YES")
    ax.set_title(title)
    ax.legend(loc="upper left", frameon=False)
    ax.grid(alpha=0.3)
    ax_hist.set_xlabel("Forecast probability (market price)")
    ax_hist.set_ylabel("Count")
    ax_hist.grid(alpha=0.3)
    return fig


def favourite_longshot_chart(
    tables: dict[str, pd.DataFrame], *, title: str | None = None
) -> Figure:
    """Return per dollar of buying YES, by price bucket, one bar group per venue."""
    fig, ax = plt.subplots(figsize=(7, 4), constrained_layout=True)
    n_venues = max(1, len(tables))
    for i, (venue, df) in enumerate(tables.items()):
        _check(df, FLB_COLUMNS, f"tables[{venue!r}]")
        width = (df["bin_upper"] - df["bin_lower"]) / (n_venues + 0.5)
        x = df["bin_lower"] + width * (i + 0.25)
        ax.bar(
            x,
            df["return_per_dollar"],
            width=width,
            align="edge",
            color=VENUE_COLOURS.get(venue),
            label=venue,
        )
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_xlabel("YES price bucket")
    ax.set_ylabel("Realised return per $1 staked")
    ax.set_title(title or "Favourite-longshot bias: return by price bucket")
    ax.legend(frameon=False)
    ax.grid(alpha=0.3, axis="y")
    return fig


def gap_timeseries(gaps: pd.DataFrame, *, title: str = "Cross-venue net edge") -> Figure:
    """gaps: columns ts, kalshi_id, polymarket_id, direction, net_edge (from the gaps table)."""
    _check(gaps, {"ts", "kalshi_id", "polymarket_id", "direction", "net_edge"}, "gaps")
    fig, ax = plt.subplots(figsize=(8, 4), constrained_layout=True)
    df = gaps.copy()
    df["time"] = pd.to_datetime(df["ts"], unit="s", utc=True)
    for (kid, pid, direction), grp in df.groupby(["kalshi_id", "polymarket_id", "direction"]):
        ax.plot(grp["time"], grp["net_edge"], linewidth=1, label=f"{kid} / {pid} [{direction}]")
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_ylabel("Net edge per $1 pair (after fees)")
    ax.set_title(title)
    if df.groupby(["kalshi_id", "polymarket_id", "direction"]).ngroups <= 8:
        ax.legend(fontsize=7, frameon=False)
    ax.grid(alpha=0.3)
    return fig


def save(fig: Figure, path: str | Path, dpi: int = 150) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    return out
