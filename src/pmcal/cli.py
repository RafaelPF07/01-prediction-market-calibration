"""Command line interface (PLUMBING). Run `uv run pmcal --help`.

Commands that depend on CORE code catch NotImplementedError and tell Rafael which function
to write next, instead of crashing with a traceback.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from enum import StrEnum
from fnmatch import fnmatchcase
from pathlib import Path

import typer

from pmcal import collector, sampling
from pmcal.clients.http import JsonHttpClient
from pmcal.clients.kalshi import KalshiClient
from pmcal.clients.polymarket import PolymarketClient
from pmcal.config import Settings
from pmcal.models import MatchCandidate, Venue
from pmcal.report import build_report
from pmcal.store import Store

app = typer.Typer(add_completion=False, help="Read-only prediction-market monitor and study.")
log = logging.getLogger("pmcal")


class VenueOpt(StrEnum):
    kalshi = "kalshi"
    polymarket = "polymarket"
    all = "all"


def _settings() -> Settings:
    return Settings.from_env()


def _store(s: Settings) -> Store:
    store = Store(s.db_path)
    store.init_schema()
    return store


def _kalshi(s: Settings) -> KalshiClient:
    return KalshiClient(
        JsonHttpClient(
            s.kalshi_base_url,
            requests_per_second=s.kalshi_requests_per_second,
            timeout=s.http_timeout_seconds,
            max_retries=s.http_max_retries,
            user_agent=s.user_agent,
        )
    )


def _poly(s: Settings) -> PolymarketClient:
    def mk(url: str) -> JsonHttpClient:
        return JsonHttpClient(
            url,
            requests_per_second=s.poly_requests_per_second,
            timeout=s.http_timeout_seconds,
            max_retries=s.http_max_retries,
            user_agent=s.user_agent,
        )

    return PolymarketClient(mk(s.poly_gamma_url), mk(s.poly_clob_url), mk(s.poly_data_url))


def _core_missing(exc: NotImplementedError) -> None:
    typer.secho(f"Core code not written yet: {exc}", fg=typer.colors.YELLOW)
    raise typer.Exit(code=2)


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.command("init-db")
def init_db() -> None:
    """Create the SQLite database and tables (safe to run twice)."""
    s = _settings()
    with _store(s):
        pass
    typer.echo(f"Database ready at {s.db_path}")


@app.command()
def status() -> None:
    """Show row counts per table."""
    s = _settings()
    with _store(s) as store:
        for table, n in store.table_counts().items():
            typer.echo(f"{table:15s} {n:>10,}")


@app.command()
def snapshot(
    venue: VenueOpt = typer.Option(VenueOpt.all),
    max_pages: int = typer.Option(5, help="Pages of open markets per venue."),
    top_n_books: int = typer.Option(20, help="Full order books for the N busiest markets."),
    kalshi_category: str = typer.Option(
        None,
        help="Kalshi: fetch only series in this category (e.g. Politics), bypassing /markets "
        "pagination that one huge series can dominate.",
    ),
) -> None:
    """Take one snapshot of open markets (live network calls)."""
    s = _settings()
    with _store(s) as store:
        confirmed = store.get_matches("confirmed")
        if venue in (VenueOpt.kalshi, VenueOpt.all):
            kalshi_client = _kalshi(s)
            series_tickers = None
            if kalshi_category:
                series_tickers = [
                    series["ticker"] for series in kalshi_client.list_series(kalshi_category)
                ]
                typer.echo(f"kalshi: {len(series_tickers)} series in category {kalshi_category!r}")
            st = collector.snapshot_kalshi(
                kalshi_client,
                store,
                max_pages=max_pages,
                top_n_books=top_n_books,
                extra_book_ids=[m.kalshi_id for m in confirmed],
                series_tickers=series_tickers,
            )
            typer.echo(f"kalshi: {st}")
        if venue in (VenueOpt.polymarket, VenueOpt.all):
            st = collector.snapshot_polymarket(
                _poly(s),
                store,
                max_pages=max_pages,
                top_n_books=top_n_books,
                extra_book_ids=[m.polymarket_id for m in confirmed],
            )
            typer.echo(f"polymarket: {st}")


@app.command()
def collect(
    every: int = typer.Option(300, help="Seconds between snapshots."),
    iterations: int = typer.Option(0, help="0 = run until Ctrl+C."),
    venue: VenueOpt = typer.Option(VenueOpt.all),
) -> None:
    """Run `snapshot` on a schedule. For unattended runs prefer Windows Task Scheduler."""
    n = collector.run_every(
        lambda: snapshot(venue=venue, max_pages=5, top_n_books=20),
        every,
        iterations or None,
    )
    typer.echo(f"finished {n} runs")


@app.command()
def backfill(
    venue: VenueOpt = typer.Option(VenueOpt.all),
    max_markets: int = typer.Option(300),
    lookback_days: int = typer.Option(14),
    since_days: int = typer.Option(120, help="Kalshi: only markets settled in the last N days."),
    historical: bool = typer.Option(False, help="Kalshi: read the /historical archive."),
) -> None:
    """Download resolved markets, outcomes and price history (live network calls)."""
    s = _settings()
    with _store(s) as store:
        if venue in (VenueOpt.kalshi, VenueOpt.all):
            st = collector.backfill_kalshi_resolved(
                _kalshi(s),
                store,
                min_settled_ts=int(time.time()) - since_days * 86400,
                max_markets=max_markets,
                lookback_days=lookback_days,
                historical=historical,
            )
            typer.echo(f"kalshi: {st}")
        if venue in (VenueOpt.polymarket, VenueOpt.all):
            st = collector.backfill_polymarket_resolved(
                _poly(s), store, max_markets=max_markets, lookback_days=lookback_days
            )
            typer.echo(f"polymarket: {st}")


@app.command("build-sample")
def build_sample(
    days: int = typer.Option(6, help="Random days to list in full."),
    clusters: int = typer.Option(100, help="Events drawn per venue, panel and category."),
    per_cluster: int = typer.Option(2, help="Markets drawn per event."),
    seed: int = typer.Option(20261222),
    start: str = typer.Option("2026-11-01"),
    end: str = typer.Option("2026-12-19"),
) -> None:
    """Draw the random study sample and download its price windows (live, slow, resumable)."""
    s = _settings()
    kc, pc = _kalshi(s), _poly(s)
    chosen = sampling.choose_days(date.fromisoformat(start), date.fromisoformat(end), days, seed)
    typer.echo(f"days: {', '.join(map(str, chosen))}")
    tag = f"{start}_{end}_{days}_{seed}"
    series = kc.list_series()
    categories = {str(x["ticker"]): str(x.get("category")) for x in series}
    multipliers = {str(x["ticker"]): float(x.get("fee_multiplier") or 0) for x in series}
    drawn: list[tuple[str, sampling.SampleRow]] = []
    for venue in ("kalshi", "polymarket"):
        path = s.db_path.parent / "raw" / f"census_{venue}_{tag}.jsonl"
        if not path.exists():
            if venue == "kalshi":
                rows, counts = sampling.census_kalshi(kc, chosen, categories)
            else:
                rows, counts = sampling.census_polymarket(pc, chosen)
            sampling.save_census(path, rows, counts)
        rows, counts = sampling.load_census(path)
        typer.echo(f"{venue} census: {dict(sorted(counts.items()))}")
        for panel in sampling.PANELS_H:
            picked = sampling.draw(
                rows,
                panel=panel,
                clusters_per_category=clusters,
                markets_per_cluster=per_cluster,
                seed=seed,
            )
            typer.echo(f"  {venue} panel {panel}: {len(picked)} markets drawn")
            drawn += [(panel, r) for r in picked]
    with _store(s) as store:
        store.replace_study_sample(
            (p, r.venue, r.market_id, r.category, r.cluster_id, r.ref_ts, r.volume)
            for p, r in drawn
        )
        have = store.markets_with_history()
        todo = {(r.venue, r.market_id): r for _, r in drawn if (r.venue, r.market_id) not in have}
        typer.echo(f"{len(todo)} markets still need prices")
        run_id = store.start_run("both", "build-sample")
        tokens = sampling.store_details(kc, pc, store, list(todo.values()), categories, multipliers)
        n = sampling.fetch_kalshi_windows(
            kc, store, {m: r.ref_ts for (v, m), r in todo.items() if v == "kalshi"}
        )
        typer.echo(f"kalshi: {n} price points")
        n, errors = sampling.fetch_poly_windows(
            pc,
            store,
            {m: r.ref_ts for (v, m), r in todo.items() if v == "polymarket" and m in tokens},
            tokens,
        )
        typer.echo(f"polymarket: {n} price points, {errors} errors")
        store.finish_run(run_id, len(todo), 0, errors)


@app.command("fill-quotes")
def fill_quotes(lookback_days: int = typer.Option(30)) -> None:
    """Kalshi: fetch the standing quote for sampled markets with no recent candle (live)."""
    s = _settings()
    kc = _kalshi(s)
    with _store(s) as store:
        for panel, horizon in sampling.PANELS_H.items():
            rows = store.frame(
                """SELECT market_id, ref_ts FROM study_sample s WHERE panel=? AND venue='kalshi'
                   AND NOT EXISTS (SELECT 1 FROM price_history h WHERE h.venue='kalshi'
                     AND h.market_id=s.market_id AND h.source='kalshi_candle_ask_close'
                     AND h.ts BETWEEN s.ref_ts - ? AND s.ref_ts - ?)""",
                (panel, (horizon + 6) * 3600, horizon * 3600),
            )
            refs = {str(r.market_id): int(r.ref_ts) for r in rows.itertuples()}
            n = sampling.fetch_standing_quotes(
                kc, store, refs, horizon, lookback_days=lookback_days
            )
            typer.echo(f"panel {panel}: {len(refs)} markets without a recent quote, {n} points")


def _utc(day: str) -> int:
    return sampling.day_bounds(date.fromisoformat(day))[0]


@app.command("fetch-markets")
def fetch_markets(
    kalshi_series: str = typer.Option(
        ..., help="Comma-separated series; wildcards ? and * allowed."
    ),
    poly_tags: str = typer.Option(..., help="Comma-separated Polymarket event tag slugs."),
    question: str = typer.Option(".", help="Regex the Polymarket question must match."),
    start: str = typer.Option(..., help="Earliest end date, YYYY-MM-DD."),
    end: str = typer.Option(..., help="Latest end date, YYYY-MM-DD."),
    settled: bool = typer.Option(False, help="Resolved markets instead of open ones."),
) -> None:
    """Store one family of markets from both venues, ready for `pmcal match` (live)."""
    s = _settings()
    kc = _kalshi(s)
    wanted = kalshi_series.split(",")
    if any(set(w) & set("?*") for w in wanted):
        known = [str(x["ticker"]) for x in kc.list_series()]
        wanted = [t for t in known if any(fnmatchcase(t, w) for w in wanted)]
        typer.echo(f"{len(wanted)} Kalshi series match")
    with _store(s) as store:
        st = collector.fetch_market_families(
            kc,
            _poly(s),
            store,
            kalshi_series=wanted,
            poly_tags=poly_tags.split(","),
            question_pattern=question,
            start_ts=_utc(start),
            end_ts=_utc(end) + 86399,
            settled=settled,
        )
    typer.echo(str(st))


@app.command("snapshot-pairs")
def snapshot_pairs() -> None:
    """Order books for both legs of every confirmed, still-open pair (live). Then run `gaps`."""
    s = _settings()
    now = int(time.time())
    with _store(s) as store:
        by_id = {(m.venue, m.market_id): m for m in store.get_markets()}
        pairs = []
        for mt in store.get_matches("confirmed"):
            km = by_id.get((Venue.KALSHI, mt.kalshi_id))
            pmkt = by_id.get((Venue.POLYMARKET, mt.polymarket_id))
            if km is None or pmkt is None or pmkt.yes_token_id is None:
                continue
            if km.status == "active" and pmkt.status == "active" and (km.close_ts or 0) > now:
                pairs.append((mt.kalshi_id, mt.polymarket_id, pmkt.yes_token_id))
        st = collector.snapshot_pairs(_kalshi(s), _poly(s), store, pairs)
    typer.echo(str(st))


@app.command("backfill-pairs")
def backfill_pairs() -> None:
    """Price windows for confirmed pairs where both markets have resolved (live)."""
    s = _settings()
    with _store(s) as store:
        rows = store.frame(
            """SELECT m.kalshi_id, m.polymarket_id, p.close_ts, p.yes_token_id FROM matches m
               JOIN markets p ON p.venue='polymarket' AND p.market_id=m.polymarket_id
               JOIN resolutions a ON a.venue='kalshi' AND a.market_id=m.kalshi_id
               JOIN resolutions b ON b.venue='polymarket' AND b.market_id=m.polymarket_id
               WHERE m.status='confirmed'"""
        )
        have = store.markets_with_history()
        k_refs = {
            r.kalshi_id: int(r.close_ts)
            for r in rows.itertuples()
            if ("kalshi", r.kalshi_id) not in have
        }
        p_refs = {
            r.polymarket_id: int(r.close_ts)
            for r in rows.itertuples()
            if ("polymarket", r.polymarket_id) not in have
        }
        tokens = dict(zip(rows["polymarket_id"], rows["yes_token_id"], strict=True))
        n = sampling.fetch_kalshi_windows(_kalshi(s), store, k_refs)
        m, errors = sampling.fetch_poly_windows(_poly(s), store, p_refs, tokens)
    typer.echo(f"{len(rows)} resolved pairs; {n} kalshi and {m} polymarket points, {errors} errors")


@app.command()
def study(
    out: Path = typer.Option(None, help="Output folder (default reports/final)."),
    n_boot: int = typer.Option(2000),
) -> None:
    """Compute every table and figure in reports/WRITEUP.md from the database."""
    from pmcal.study import run_study

    s = _settings()
    target = out or s.reports_dir / "final"
    with _store(s) as store:
        results = run_study(store, target, n_boot)
    for r in results["scores"]:
        typer.echo(
            f"{r['spec']:26s} {r['venue']:10s} n={r['n']:4d} events={r['events']:4d} "
            f"brier={r['brier']:.4f} [{r['lo']:.4f}, {r['hi']:.4f}] logloss={r['log_loss']:.4f} "
            f"REL={r['reliability']:.4f} (chance 95%: {r['rel_null_q95']:.4f}) "
            f"RES={r['resolution']:.4f} UNC={r['uncertainty']:.4f} "
            f"yes-price={r['yes_minus_price']:+.4f} [{r['bias_lo']:+.4f}, {r['bias_hi']:+.4f}]"
        )
    for name in ("venue_gap", "longshots", "paired"):
        typer.echo(name)
        for r in results[name]:
            typer.echo(
                "  "
                + ", ".join(
                    f"{key}={v:.4f}" if isinstance(v, float) else f"{key}={v}"
                    for key, v in r.items()
                )
            )
    typer.echo(f"Tables and figures written to {target}")


@app.command()
def match(
    min_score: float = typer.Option(0.75),
    settled: bool = typer.Option(False, help="Pair resolved markets instead of open ones."),
    fresh: bool = typer.Option(False, help="First delete candidates nobody has reviewed."),
    close_gap_days: int = typer.Option(3, help="Largest difference in close time to consider."),
) -> None:
    """Propose Kalshi <-> Polymarket pairs using core.matching. Review them by hand after."""
    from pmcal.core import matching

    s = _settings()
    with _store(s) as store:
        now = int(time.time())
        pools = [
            [m for m in store.get_markets(venue, status) if settled or (m.close_ts or now) >= now]
            for venue, status in (
                (Venue.KALSHI, "finalized" if settled else "active"),
                (Venue.POLYMARKET, "closed" if settled else "active"),
            )
        ]
        try:
            cands = matching.candidate_matches(
                *pools,
                min_score=min_score,
                max_close_gap_seconds=close_gap_days * 86400,
            )
        except NotImplementedError as exc:
            _core_missing(exc)
            return
        if fresh:
            typer.echo(f"{store.clear_candidates()} old unreviewed candidates removed")
        store.upsert_matches(cands)
        for c in cands[:50]:
            typer.echo(f"{c.score:.2f}  {c.kalshi_id:30s} {c.polymarket_id:12s} {c.flags}")
        typer.echo(f"{len(cands)} candidates stored. Confirm with `pmcal confirm-match`.")


@app.command("confirm-match")
def confirm_match(kalshi_id: str, polymarket_id: str, notes: str = typer.Option("")) -> None:
    """Mark a candidate pair as the same contract (after reading both rule texts)."""
    s = _settings()
    with _store(s) as store:
        ok = store.set_match_status(kalshi_id, polymarket_id, "confirmed", notes or None)
    typer.echo("confirmed" if ok else "no such candidate")


@app.command("reject-match")
def reject_match(kalshi_id: str, polymarket_id: str, notes: str = typer.Option("")) -> None:
    """Mark a candidate pair as NOT the same contract."""
    s = _settings()
    with _store(s) as store:
        ok = store.set_match_status(kalshi_id, polymarket_id, "rejected", notes or None)
    typer.echo("rejected" if ok else "no such candidate")


@app.command("export-review")
def export_review(out: Path = typer.Option(Path("reports/final/match_review.csv"))) -> None:
    """Write every reviewed pair with its decision and note, for checking by hand."""
    with _store(_settings()) as store:
        df = store.frame(
            """SELECT m.status, m.kalshi_id, k.question AS kalshi_question, k.yes_label,
                      m.polymarket_id, p.question AS polymarket_question,
                      ROUND(m.score, 3) AS score,
                      m.flags, m.notes
               FROM matches m
               JOIN markets k ON k.venue='kalshi' AND k.market_id=m.kalshi_id
               JOIN markets p ON p.venue='polymarket' AND p.market_id=m.polymarket_id
               WHERE m.status IN ('confirmed','rejected') ORDER BY m.kalshi_id, m.polymarket_id"""
        )
    df.to_csv(out, index=False, encoding="utf-8")
    typer.echo(f"{len(df)} reviewed pairs written to {out}")


@app.command("import-review")
def import_review(path: Path = typer.Option(Path("reports/final/match_review.csv"))) -> None:
    """Load reviewed decisions into a fresh database (the CSV that `export-review` writes)."""
    import pandas as pd

    df = pd.read_csv(path, keep_default_na=False, dtype={"polymarket_id": str})
    with _store(_settings()) as store:
        store.upsert_matches(
            MatchCandidate(
                r.kalshi_id,
                r.polymarket_id,
                r.score,
                same_direction="direction_inverted" not in r.flags,
                flags=json.loads(r.flags),
            )
            for r in df.itertuples()
        )
        for r in df.itertuples():
            store.set_match_status(r.kalshi_id, r.polymarket_id, r.status, r.notes)
    typer.echo(f"{len(df)} decisions loaded")


@app.command()
def gaps(
    size: float = typer.Option(100.0, help="Contracts per leg."),
    max_age: int = typer.Option(600, help="Ignore stored books older than this many seconds."),
) -> None:
    """Fee-adjusted gaps on confirmed matches. Run `snapshot-pairs` first: both books must be
    recent and taken within a minute of each other."""
    from pmcal import study as study_mod
    from pmcal.core import arbitrage, probability

    s = _settings()
    with _store(s) as store:
        results = []
        skipped = 0
        oldest = int(time.time()) - max_age
        markets = {(m.venue, m.market_id): m for m in store.get_markets()}
        try:
            for mt in store.get_matches("confirmed"):
                kb = store.latest_book(Venue.KALSHI, mt.kalshi_id)
                pb = store.latest_book(Venue.POLYMARKET, mt.polymarket_id)
                if kb is None or pb is None:
                    continue
                if abs(kb.ts - pb.ts) > 60 or min(kb.ts, pb.ts) < oldest:
                    skipped += 1
                    continue
                infos = [
                    markets[key].fee_info if key in markets else {}
                    for key in ((Venue.KALSHI, mt.kalshi_id), (Venue.POLYMARKET, mt.polymarket_id))
                ]

                def fee(venue: str, info: dict[str, object]) -> arbitrage.FeeFn:
                    return lambda p, n: study_mod.fee_per_contract(venue, p, info, order_size=n) * n

                results += arbitrage.cross_venue_gaps(
                    mt,
                    probability.kalshi_yes_book(kb),
                    probability.polymarket_yes_book(pb),
                    ts=max(kb.ts, pb.ts),
                    size=size,
                    kalshi_fee=fee("kalshi", infos[0]),
                    poly_fee=fee("polymarket", infos[1]),
                )
        except NotImplementedError as exc:
            _core_missing(exc)
            return
        store.insert_gaps(results)
        positive = sum(g.net_edge > 1e-9 for g in results)
        typer.echo(
            f"{len(results)} directions priced, {positive} positive after fees; "
            f"{skipped} pairs skipped (old or unsynchronised books)"
        )
        for g in sorted(results, key=lambda g: -g.net_edge)[:20]:
            typer.echo(f"{g.kalshi_id} / {g.polymarket_id} {g.direction}: net {g.net_edge:+.4f}")


@app.command()
def calibrate(
    horizon_hours: int = typer.Option(24, help="Score the price this many hours before close."),
    bins: int = typer.Option(10),
    kalshi_source: str = typer.Option("kalshi_mid"),
    poly_source: str = typer.Option("poly_data_prices_history"),
) -> None:
    """Quick look at everything stored, sample or not. The results come from `pmcal study`."""
    from pmcal import plotting
    from pmcal.core import calibration as cal

    s = _settings()
    figdir = s.reports_dir / "figures"
    with _store(s) as store:
        hist = store.resolved_with_history()
        try:
            tables, flb = {}, {}
            for venue, source in (("kalshi", kalshi_source), ("polymarket", poly_source)):
                sub = hist[hist["venue"] == venue]
                if sub.empty:
                    continue
                if source == cal.KALSHI_MID:
                    sub = cal.quote_mid_history(sub)
                f = cal.forecasts_at_horizon(sub, horizon_hours * 3600, source)
                if f.empty:
                    continue
                p, y = f["p"].to_numpy(float), f["y"].to_numpy(float)
                m = cal.murphy_decomposition(p, y, bins)
                lo, hi = cal.bootstrap_ci(
                    cal.brier_score, p, y, groups=f["event_id"].astype(str).tolist()
                )
                typer.echo(
                    f"{venue}: n={len(f)} brier={m.brier:.4f} [{lo:.4f}, {hi:.4f}] "
                    f"logloss={cal.log_loss(p, y):.4f} REL={m.reliability:.4f} "
                    f"RES={m.resolution:.4f} UNC={m.uncertainty:.4f}"
                )
                tables[venue] = cal.reliability_table(p, y, bins)
                flb[venue] = cal.favourite_longshot_table(p, y)
        except NotImplementedError as exc:
            _core_missing(exc)
            return
        if not tables:
            typer.echo("No resolved markets with price history yet. Run `pmcal backfill`.")
            return
        plotting.save(plotting.reliability_diagram(tables), figdir / "reliability.png")
        plotting.save(plotting.favourite_longshot_chart(flb), figdir / "favourite_longshot.png")
        for venue, t in tables.items():
            t.to_csv(figdir / f"reliability_{venue}.csv", index=False)
        typer.echo(f"Figures written to {figdir}")


@app.command()
def report(out: Path = typer.Option(None, help="Output HTML path.")) -> None:
    """Build the static HTML dashboard (reports/index.html)."""
    s = _settings()
    final = s.reports_dir / "final"

    def calib_html() -> str:
        import base64

        import pandas as pd

        from pmcal.report import df_to_html

        pngs = sorted(final.glob("*.png"))
        if not pngs:
            raise NotImplementedError("no figures yet: run `pmcal study`")
        keep = ["spec", "venue", "n", "events", "brier", "lo", "hi", "log_loss"]
        keep += ["reliability", "rel_null_q95", "resolution", "uncertainty"]
        table = df_to_html(pd.read_csv(final / "scores.csv")[keep])
        return table + "".join(
            f"<p><img alt='{p.stem}' src='data:image/png;base64,"
            f"{base64.b64encode(p.read_bytes()).decode()}'></p>"
            for p in pngs
        )

    with _store(s) as store:
        path = build_report(store, out or s.reports_dir / "index.html", calibration_html=calib_html)
    typer.echo(f"Wrote {path}")


if __name__ == "__main__":
    app()
