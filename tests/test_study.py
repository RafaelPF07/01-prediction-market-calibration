"""The study runner on a small synthetic database: counts add up and every file is written."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pmcal import study
from pmcal.core import calibration as cal
from pmcal.models import Market, MatchCandidate, PricePoint, Resolution, Venue
from pmcal.store import Store

H = 3600
REF = 2000 * H


def _fill(store: Store, n: int = 60) -> None:
    """n markets per venue, calibrated by construction, two per event, prices at 24h and 168h."""
    rng = np.random.default_rng(0)
    markets, resolutions, points, sample = [], [], [], []
    for venue in Venue:
        for i in range(n):
            mid = f"{venue.value[0].upper()}{i:03d}"
            p = float(rng.uniform(0.03, 0.97))
            y = int(rng.uniform() < p)
            markets.append(
                Market(
                    venue, mid, "q", event_id=f"e{i // 2}", close_ts=REF, fee_info={"rate": 0.05}
                )
            )
            resolutions.append(Resolution(venue, mid, y, REF, "finalized"))
            for h in (24, 72, 168):
                ts = REF - h * H
                if venue is Venue.KALSHI:
                    for name, price in (("bid", p - 0.01), ("ask", p + 0.01), ("trade", p)):
                        points.append(
                            PricePoint(venue, mid, ts, price, f"kalshi_candle_{name}_close")
                        )
                else:
                    points.append(PricePoint(venue, mid, ts, p, study.POLY_SOURCE))
            for panel in ("24h", "168h"):
                sample.append(
                    (
                        panel,
                        venue.value,
                        mid,
                        "sports" if i % 4 < 2 else "weather",
                        f"e{i // 2}",
                        REF,
                        10.0 if i % 3 else 5000.0,
                    )
                )
    store.upsert_markets(markets)
    store.upsert_resolutions(resolutions)
    store.upsert_price_history(points)
    store.replace_study_sample(sample)


def test_run_study_writes_everything(store: Store, tmp_path: Path) -> None:
    _fill(store)
    store.upsert_matches([MatchCandidate("K000", "P000", 0.9), MatchCandidate("K001", "P001", 0.9)])
    store.upsert_resolutions(
        [
            Resolution(Venue.POLYMARKET, "P000", 1, REF, "x"),
            Resolution(Venue.KALSHI, "K000", 1, REF, "x"),
        ]
    )
    store.set_match_status("K000", "P000", "confirmed")
    results = study.run_study(store, tmp_path, n_boot=50)
    names = {p.name for p in tmp_path.iterdir()}
    assert {
        "results.json",
        "scores.csv",
        "exclusions.csv",
        "reliability_24h.png",
        "favourite_longshot_24h.png",
        "paired_24h.csv",
        "overview.png",
        "bias.csv",
        "longshots_exact.csv",
        "recalibration.csv",
    } <= names
    assert json.loads((tmp_path / "results.json").read_text())["n_boot"] == 50
    for row in results["exclusions"]:
        excluded = sum(v for k, v in row.items() if k not in {"spec", "venue", "sampled"})
        assert excluded == row["sampled"]  # every sampled market is accounted for
    primary = [r for r in results["scores"] if r["spec"] == "24h"]
    assert [r["n"] for r in primary] == [60, 60]
    assert all(r["lo"] <= r["brier"] <= r["hi"] for r in primary)
    assert results["paired"][0]["pairs"] == 1  # the unconfirmed match is ignored


def test_volume_filter_and_one_per_event(store: Store) -> None:
    _fill(store)
    hist = store.study_history("24h")
    f, counts = study.scored_markets(hist, "kalshi", study.Spec("v", "24h", 24, min_volume=1000))
    assert len(f) == 20 and counts["below_volume_filter"] == 40
    f, counts = study.scored_markets(hist, "kalshi", study.Spec("o", "24h", 24, one_per_event=True))
    assert len(f) == 30 and counts["dropped_same_event"] == 30


def test_two_sided_specs(store: Store) -> None:
    """K000 has no bid at the cutoff but had one an hour earlier; K001 never had one."""
    _fill(store)
    cut = REF - 24 * H
    points = []
    for market, ts, bid, ask in [
        ("K000", cut - H, 0.03, 0.05),
        ("K000", cut, 0.0, 0.02),
        ("K001", cut, 0.0, 0.02),
    ]:
        for side, price in (("bid", bid), ("ask", ask)):
            points.append(
                PricePoint(Venue.KALSHI, market, ts, price, f"kalshi_candle_{side}_close")
            )
    store.upsert_price_history(points)
    hist = store.study_history("24h")
    f, counts = study.scored_markets(hist, "kalshi", study.Spec("d", "24h", 24, two_sided="drop"))
    assert len(f) == 58 and counts["one_sided_quote"] == 2
    f, counts = study.scored_markets(hist, "kalshi", study.Spec("o", "24h", 24, two_sided="older"))
    assert counts["scored"] == len(f) == 59 and counts["stale_price"] == 1
    assert f.set_index("market_id")["p"]["K000"] == 0.04  # the older quote


def test_fee_per_contract() -> None:
    assert study.fee_per_contract("kalshi", 0.5, {"multiplier": 1.0}) == pytest.approx(0.0175)
    assert study.fee_per_contract("kalshi", 0.5, {"multiplier": 0.0}) == 0.0
    assert study.fee_per_contract("polymarket", 0.5, {"rate": 0.04}) == pytest.approx(0.01)
    assert study.fee_per_contract("polymarket", 0.5, {"rate": 0.04, "fees_enabled": False}) == 0.0
    assert study.fee_per_contract("polymarket", 1.0, {"rate": 0.04}) == 0.0


def test_reliability_null_is_near_zero_for_large_samples() -> None:
    p = np.random.default_rng(1).uniform(size=5000)
    mean, q95 = cal.reliability_under_perfect_calibration(p, n_sim=300)
    assert 0 < mean < q95 < 0.003
    small_mean, _ = cal.reliability_under_perfect_calibration(p[:100], n_sim=300)
    assert small_mean > 10 * mean  # REL is biased upwards in small samples
