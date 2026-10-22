"""Configuration (PLUMBING).

All settings come from environment variables, optionally loaded from a `.env` file in the
project root. No secrets are needed: every endpoint this project uses is public and read-only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Verified October 2026 against docs.kalshi.com/getting_started (recommended host).
# The older host https://api.elections.kalshi.com/trade-api/v2 is documented as still supported.
DEFAULT_KALSHI_BASE_URL = "https://external-api.kalshi.com/trade-api/v2"
# Verified October 2026 against docs.polymarket.com/quickstart/reference/endpoints.
DEFAULT_POLY_GAMMA_URL = "https://gamma-api.polymarket.com"
DEFAULT_POLY_CLOB_URL = "https://clob.polymarket.com"
DEFAULT_POLY_DATA_URL = "https://data-api.polymarket.com"


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Build with `Settings.from_env()`."""

    db_path: Path = Path("data/pmcal.sqlite")
    reports_dir: Path = Path("reports")
    kalshi_base_url: str = DEFAULT_KALSHI_BASE_URL
    poly_gamma_url: str = DEFAULT_POLY_GAMMA_URL
    poly_clob_url: str = DEFAULT_POLY_CLOB_URL
    poly_data_url: str = DEFAULT_POLY_DATA_URL
    # Self-imposed request rates. Far below the documented limits on purpose: be a polite client.
    kalshi_requests_per_second: float = 5.0
    poly_requests_per_second: float = 5.0
    http_timeout_seconds: float = 20.0
    http_max_retries: int = 5
    user_agent: str = "pmcal/0.1 (read-only research project)"
    snapshot_interval_seconds: int = 300
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env_file: str | Path | None = ".env") -> Settings:
        if env_file is not None and Path(env_file).exists():
            load_dotenv(env_file, override=False)
        return cls(
            db_path=Path(os.getenv("PMCAL_DB_PATH", "data/pmcal.sqlite")),
            reports_dir=Path(os.getenv("PMCAL_REPORTS_DIR", "reports")),
            kalshi_base_url=os.getenv("PMCAL_KALSHI_BASE_URL", DEFAULT_KALSHI_BASE_URL),
            poly_gamma_url=os.getenv("PMCAL_POLY_GAMMA_URL", DEFAULT_POLY_GAMMA_URL),
            poly_clob_url=os.getenv("PMCAL_POLY_CLOB_URL", DEFAULT_POLY_CLOB_URL),
            poly_data_url=os.getenv("PMCAL_POLY_DATA_URL", DEFAULT_POLY_DATA_URL),
            kalshi_requests_per_second=_env_float("PMCAL_KALSHI_RPS", 5.0),
            poly_requests_per_second=_env_float("PMCAL_POLY_RPS", 5.0),
            http_timeout_seconds=_env_float("PMCAL_HTTP_TIMEOUT", 20.0),
            http_max_retries=_env_int("PMCAL_HTTP_MAX_RETRIES", 5),
            user_agent=os.getenv("PMCAL_USER_AGENT", "pmcal/0.1 (read-only research project)"),
            snapshot_interval_seconds=_env_int("PMCAL_SNAPSHOT_INTERVAL", 300),
        )
