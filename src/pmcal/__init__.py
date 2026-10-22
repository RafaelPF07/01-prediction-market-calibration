"""pmcal: read-only prediction-market monitor and calibration study.

Layout:
    pmcal.core      CORE logic. Rafael writes this. Claude Code must not implement it
                    unless Rafael says "write it for me" in that session.
    pmcal.clients   PLUMBING. HTTP clients for Kalshi and Polymarket (read-only).
    pmcal.store     PLUMBING. SQLite storage.
    pmcal.collector PLUMBING. Snapshot collection loop.
    pmcal.cli       PLUMBING. Typer CLI (`pmcal ...`).
    pmcal.plotting  PLUMBING. Matplotlib charts.
    pmcal.report    PLUMBING. Static HTML dashboard.
"""

__version__ = "0.1.0"
