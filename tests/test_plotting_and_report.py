from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from pmcal import plotting
from pmcal.models import MatchCandidate
from pmcal.report import build_report
from pmcal.store import Store


def _reliability() -> pd.DataFrame:
    # Synthetic table with the column contract core.calibration.reliability_table must meet.
    return pd.DataFrame(
        {
            "bin_lower": [0.0, 0.5],
            "bin_upper": [0.5, 1.0],
            "n": [40, 60],
            "mean_forecast": [0.2, 0.8],
            "observed_freq": [0.15, 0.85],
        }
    )


def _flb() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "bin_lower": [0.0, 0.5],
            "bin_upper": [0.5, 1.0],
            "n": [40, 60],
            "mean_price": [0.1, 0.9],
            "win_rate": [0.07, 0.92],
            "return_per_dollar": [-0.3, 0.022],
        }
    )


def test_reliability_diagram_writes_png(tmp_path: Path) -> None:
    ci = {"kalshi": pd.DataFrame({"mean_forecast": [0.2], "lo": [0.1], "hi": [0.3]})}
    fig = plotting.reliability_diagram(
        {"kalshi": _reliability(), "polymarket": _reliability()}, ci=ci
    )
    out = plotting.save(fig, tmp_path / "figs" / "rel.png")
    assert out.exists() and out.stat().st_size > 1000


def test_reliability_diagram_rejects_wrong_columns() -> None:
    with pytest.raises(ValueError, match="missing columns"):
        plotting.reliability_diagram({"kalshi": pd.DataFrame({"x": [1]})})


def test_flb_and_gap_charts(tmp_path: Path) -> None:
    plotting.save(plotting.favourite_longshot_chart({"kalshi": _flb()}), tmp_path / "flb.png")
    gaps = pd.DataFrame(
        {
            "ts": [1, 2, 3],
            "kalshi_id": ["K"] * 3,
            "polymarket_id": ["P"] * 3,
            "direction": ["a"] * 3,
            "net_edge": [-0.01, 0.0, 0.005],
        }
    )
    plotting.save(plotting.gap_timeseries(gaps), tmp_path / "gaps.png")
    assert (tmp_path / "flb.png").exists() and (tmp_path / "gaps.png").exists()


def test_report_renders_with_placeholder(store: Store, tmp_path: Path) -> None:
    store.upsert_matches([MatchCandidate("K<1>", "P1", 0.9)])
    out = build_report(store, tmp_path / "index.html", now=datetime(2026, 10, 21, tzinfo=UTC))
    text = out.read_text(encoding="utf-8")
    assert "<title>Prediction market calibration</title>" in text
    assert "Waiting on core code" in text
    assert "K&lt;1&gt;" in text  # escaped
    assert "2026-10-21 00:00 UTC" in text


def test_report_includes_calibration_html(store: Store, tmp_path: Path) -> None:
    out = build_report(store, tmp_path / "r.html", calibration_html=lambda: "<p id='calib'>ok</p>")
    assert "<p id='calib'>ok</p>" in out.read_text(encoding="utf-8")
