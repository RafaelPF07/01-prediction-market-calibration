"""Static HTML dashboard (PLUMBING).

`pmcal report` writes reports/index.html: one self-contained file (images inlined as base64)
that opens in any browser and can be published as-is. Sections that depend on CORE code show
a placeholder until Rafael implements that code.
"""

from __future__ import annotations

import base64
import html
import io
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from matplotlib.figure import Figure

from pmcal.store import Store

CSS = """
:root { --fg:#1b1f24; --muted:#59636e; --bg:#ffffff; --card:#f6f8fa; --line:#d0d7de; }
@media (prefers-color-scheme: dark) {
  :root { --fg:#e6edf3; --muted:#9198a1; --bg:#0d1117; --card:#161b22; --line:#30363d; }
}
* { box-sizing: border-box; }
body { margin:0; padding:24px 16px; font:15px/1.5 system-ui, sans-serif; color:var(--fg);
       background:var(--bg); }
main { max-width: 980px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 4px; }
h2 { font-size: 1.15rem; margin: 32px 0 8px; border-bottom: 1px solid var(--line); }
p.meta { color: var(--muted); margin: 0 0 16px; }
.cards { display:grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap:12px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px; }
.card b { display:block; font-size:1.4rem; font-variant-numeric: tabular-nums; }
.card span { color: var(--muted); font-size: .85rem; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; display:block; overflow-x:auto; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line);
         white-space: nowrap; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
img { max-width: 100%; height: auto; background: #fff; border-radius: 6px; }
.placeholder { color: var(--muted); font-style: italic; }
"""


def fig_to_data_uri(fig: Figure) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def df_to_html(df: pd.DataFrame, max_rows: int = 50) -> str:
    if df.empty:
        return '<p class="placeholder">No rows yet.</p>'
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    rows = []
    for _, r in df.head(max_rows).iterrows():
        cells = []
        for v in r:
            if isinstance(v, float):
                cells.append(f'<td class="num">{v:.4f}</td>')
            elif isinstance(v, int):
                cells.append(f'<td class="num">{v}</td>')
            else:
                cells.append(f"<td>{html.escape(str(v))}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def _section(title: str, body_fn: Callable[[], str]) -> str:
    try:
        body = body_fn()
    except NotImplementedError as exc:
        body = f'<p class="placeholder">Waiting on core code: {html.escape(str(exc))}</p>'
    return f"<h2>{html.escape(title)}</h2>{body}"


def build_report(
    store: Store,
    out_path: str | Path,
    *,
    calibration_html: Callable[[], str] | None = None,
    now: datetime | None = None,
) -> Path:
    """Write the dashboard. `calibration_html` is a callback the CLI supplies; it calls core
    functions and returns HTML (images + tables). Until core exists it raises
    NotImplementedError and the page shows a placeholder."""
    now = now or datetime.now(UTC)
    counts = store.table_counts()
    cards = "".join(
        f'<div class="card"><b>{counts[k]:,}</b><span>{k.replace("_", " ")}</span></div>'
        for k in ("markets", "snapshots", "books", "resolutions", "price_history", "gaps")
    )
    runs = store.frame(
        "SELECT run_id, venue, note, datetime(started_ts,'unixepoch') AS started_utc, "
        "n_markets, n_books, n_errors FROM runs ORDER BY run_id DESC LIMIT 10"
    )
    matches = store.frame(
        "SELECT kalshi_id, polymarket_id, score, status, flags FROM matches "
        "ORDER BY status='confirmed' DESC, score DESC LIMIT 30"
    )
    gaps = store.frame(
        "SELECT datetime(ts,'unixepoch') AS time_utc, kalshi_id, polymarket_id, direction, "
        "size, gross_cost, fees, net_edge, flags FROM gaps ORDER BY ts DESC LIMIT 30"
    )

    def calib() -> str:
        if calibration_html is None:
            raise NotImplementedError("run `pmcal calibrate` after implementing core.calibration")
        return calibration_html()

    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>Prediction market calibration</title>",
        f"<style>{CSS}</style></head><body><main>",
        "<h1>Prediction market calibration</h1>",
        f"<p class='meta'>Kalshi and Polymarket, read-only public data. Generated "
        f"{now:%Y-%m-%d %H:%M} UTC.</p>",
        f"<div class='cards'>{cards}</div>",
        _section("Calibration", calib),
        _section("Cross-venue matches", lambda: df_to_html(matches)),
        _section("Latest gaps (net of fees)", lambda: df_to_html(gaps)),
        _section("Collector runs", lambda: df_to_html(runs)),
        "</main></body></html>",
    ]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(parts), encoding="utf-8")
    return out
