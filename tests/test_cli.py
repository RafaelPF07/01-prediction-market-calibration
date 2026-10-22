from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from pmcal.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PMCAL_DB_PATH", str(tmp_path / "t.sqlite"))
    monkeypatch.setenv("PMCAL_REPORTS_DIR", str(tmp_path / "reports"))


def test_init_db_and_status() -> None:
    r = runner.invoke(app, ["init-db"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["status"])
    assert r.exit_code == 0
    assert "markets" in r.output


def test_report_command(tmp_path: Path) -> None:
    r = runner.invoke(app, ["report"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "reports" / "index.html").exists()


def test_core_commands_explain_missing_core() -> None:
    r = runner.invoke(app, ["match"])
    # exit 2 = core not implemented yet; exit 0 once Rafael has written core.matching
    assert r.exit_code in (0, 2), r.output


def test_confirm_unknown_match() -> None:
    r = runner.invoke(app, ["confirm-match", "K", "P"])
    assert r.exit_code == 0
    assert "no such candidate" in r.output
