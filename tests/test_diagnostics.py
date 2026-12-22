"""Follow-up checks: which rows they use, and that they never look past the forecast time."""

from __future__ import annotations

import pandas as pd
import pytest

from pmcal import diagnostics as d

H = 3600
REF = 2000 * H
CUT = REF - 24 * H
SOURCE = "poly"


def _history(rows: list[tuple[str, int, str, float]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["market_id", "ts", "source", "price"])
    return df.assign(venue="polymarket", close_ts=REF, resolved_ts=REF + 3 * 86400)


def test_price_moved_ignores_everything_after_the_cutoff() -> None:
    hist = _history(
        [
            ("moves", CUT - 2 * H, SOURCE, 0.2),
            ("moves", CUT - H, SOURCE, 0.3),
            ("flat", CUT - 2 * H, SOURCE, 0.2),
            ("flat", CUT, SOURCE, 0.2),
            ("flat", CUT + H, SOURCE, 0.9),  # later: must not count
            ("flat", CUT - 13 * H, SOURCE, 0.9),  # outside the window
        ]
    )
    f = pd.DataFrame({"market_id": ["flat", "moves"]})
    assert d.price_moved(f, hist, 24, SOURCE).tolist() == [False, True]


def test_sampled_day_follows_each_venues_listing_rule() -> None:
    hist = _history([("m", CUT, SOURCE, 0.2)])
    poly = d.sampled_day(pd.DataFrame({"venue": ["polymarket"], "market_id": ["m"]}), hist)
    kalshi = d.sampled_day(pd.DataFrame({"venue": ["kalshi"], "market_id": ["m"]}), hist)
    assert int(kalshi[0]) - int(poly[0]) == 3


def test_kalshi_ask_is_taken_from_the_quote_that_was_scored() -> None:
    ask = "kalshi_candle_ask_close"
    hist = _history([("m", CUT - H, ask, 0.04), ("m", CUT, ask, 0.60), ("m", CUT + H, ask, 0.02)])
    mids = hist[hist["ts"] != CUT]  # the quote at the cutoff was too wide to give a mid
    f = pd.DataFrame({"market_id": ["m"]})
    assert d.kalshi_ask(f, mids, hist, 24).tolist() == [0.04]


def test_longshot_row_by_hand() -> None:
    sub = pd.DataFrame({"p": [0.02] * 100, "y": [1] + [0] * 99})
    row = d.longshot_row(sub, sub["p"] + 0.02, "ask")
    assert row["return_after_fees"] == pytest.approx(1 / 4 - 1)
    assert row["expected_wins"] == pytest.approx(2.0)
    assert row["chance_of_so_few"] == pytest.approx(0.98**100 + 100 * 0.02 * 0.98**99)
    assert row["exact_lo"] < row["return_after_fees"] < row["exact_hi"]
