"""The committed review file can rebuild the decisions in an empty database."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from pmcal.cli import app
from pmcal.models import Market, MatchCandidate, Venue
from pmcal.store import Store


def test_export_then_import_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    csv = tmp_path / "review.csv"
    for name in ("a", "b"):
        with Store(tmp_path / f"{name}.sqlite") as store:
            store.init_schema()
            store.upsert_markets(
                [Market(Venue.KALSHI, "K", "q"), Market(Venue.POLYMARKET, "7", "q")]
            )
    with Store(tmp_path / "a.sqlite") as store:
        flags = ["close_gap>24h", "direction_inverted"]
        store.upsert_matches([MatchCandidate("K", "7", 0.9, same_direction=False, flags=flags)])
        store.set_match_status("K", "7", "confirmed", "same bet")
    for name, command in (("a", "export-review"), ("b", "import-review")):
        monkeypatch.setenv("PMCAL_DB_PATH", str(tmp_path / f"{name}.sqlite"))
        flag = "--out" if name == "a" else "--path"
        result = CliRunner().invoke(app, [command, flag, str(csv)])
        assert result.exit_code == 0, result.output
    with Store(tmp_path / "b.sqlite") as store:
        (match,) = store.get_matches("confirmed")
        assert store.frame("SELECT notes FROM matches")["notes"].tolist() == ["same bet"]
    assert (match.kalshi_id, match.polymarket_id) == ("K", "7")
    assert match.flags == flags
    assert match.same_direction is False
