"""SQLite storage (PLUMBING).

Why SQLite: stdlib, one file, and WAL mode lets the collector write while the report reads.
See docs/DECISIONS.md (ADR-002). All timestamps are Unix seconds (INTEGER), all prices REAL in
[0, 1]. Writes are idempotent where it matters (markets, resolutions, price history, matches).
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

from pmcal.models import (
    BookSide,
    GapResult,
    Level,
    Market,
    MatchCandidate,
    PricePoint,
    RawBook,
    Resolution,
    TopOfBook,
    Venue,
)

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS markets (
    venue TEXT NOT NULL,
    market_id TEXT NOT NULL,
    question TEXT NOT NULL,
    event_id TEXT,
    series_id TEXT,
    yes_label TEXT,
    status TEXT,
    open_ts INTEGER,
    close_ts INTEGER,
    category TEXT,
    rules_text TEXT,
    settlement_source TEXT,
    yes_token_id TEXT,
    no_token_id TEXT,
    fee_info TEXT NOT NULL DEFAULT '{}',
    url TEXT,
    first_seen_ts INTEGER NOT NULL,
    updated_ts INTEGER NOT NULL,
    PRIMARY KEY (venue, market_id)
);

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    venue TEXT NOT NULL,
    market_id TEXT NOT NULL,
    ts INTEGER NOT NULL,
    yes_bid REAL,
    yes_ask REAL,
    last_price REAL,
    volume REAL,
    open_interest REAL,
    liquidity REAL
);
CREATE INDEX IF NOT EXISTS ix_snapshots_market_ts ON snapshots (venue, market_id, ts);

CREATE TABLE IF NOT EXISTS book_levels (
    book_id INTEGER NOT NULL,
    side TEXT NOT NULL,
    price REAL NOT NULL,
    size REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_book_levels_book ON book_levels (book_id);

CREATE TABLE IF NOT EXISTS books (
    book_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    venue TEXT NOT NULL,
    market_id TEXT NOT NULL,
    ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_books_market_ts ON books (venue, market_id, ts);

CREATE TABLE IF NOT EXISTS resolutions (
    venue TEXT NOT NULL,
    market_id TEXT NOT NULL,
    outcome INTEGER,
    resolved_ts INTEGER,
    status TEXT NOT NULL,
    recorded_ts INTEGER NOT NULL,
    PRIMARY KEY (venue, market_id)
);

CREATE TABLE IF NOT EXISTS price_history (
    venue TEXT NOT NULL,
    market_id TEXT NOT NULL,
    ts INTEGER NOT NULL,
    source TEXT NOT NULL,
    price REAL NOT NULL,
    PRIMARY KEY (venue, market_id, source, ts)
);

CREATE TABLE IF NOT EXISTS matches (
    kalshi_id TEXT NOT NULL,
    polymarket_id TEXT NOT NULL,
    score REAL NOT NULL,
    same_direction INTEGER NOT NULL DEFAULT 1,
    flags TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'candidate',
    notes TEXT,
    updated_ts INTEGER NOT NULL,
    PRIMARY KEY (kalshi_id, polymarket_id)
);

CREATE TABLE IF NOT EXISTS gaps (
    gap_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    kalshi_id TEXT NOT NULL,
    polymarket_id TEXT NOT NULL,
    direction TEXT NOT NULL,
    size REAL NOT NULL,
    gross_cost REAL NOT NULL,
    fees REAL NOT NULL,
    net_edge REAL NOT NULL,
    flags TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS ix_gaps_pair_ts ON gaps (kalshi_id, polymarket_id, ts);

CREATE TABLE IF NOT EXISTS study_sample (
    panel TEXT NOT NULL,
    venue TEXT NOT NULL,
    market_id TEXT NOT NULL,
    category TEXT NOT NULL,
    cluster_id TEXT NOT NULL,
    ref_ts INTEGER NOT NULL,
    volume REAL NOT NULL,
    PRIMARY KEY (panel, venue, market_id)
);

CREATE TABLE IF NOT EXISTS runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_ts INTEGER NOT NULL,
    finished_ts INTEGER,
    venue TEXT NOT NULL,
    n_markets INTEGER NOT NULL DEFAULT 0,
    n_books INTEGER NOT NULL DEFAULT 0,
    n_errors INTEGER NOT NULL DEFAULT 0,
    note TEXT
);
"""


def now_ts() -> int:
    return int(time.time())


class Store:
    """Thin repository over one SQLite file. Use `Store(":memory:")` in tests."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.conn:
            yield self.conn

    # ----- schema -----------------------------------------------------------------------
    def init_schema(self) -> None:
        with self.tx() as c:
            c.executescript(SCHEMA)
            c.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    def table_counts(self) -> dict[str, int]:
        tables = [
            "markets",
            "snapshots",
            "books",
            "book_levels",
            "resolutions",
            "price_history",
            "matches",
            "gaps",
            "study_sample",
            "runs",
        ]
        return {
            t: int(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables
        }

    # ----- runs -------------------------------------------------------------------------
    def start_run(self, venue: str, note: str | None = None) -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO runs(started_ts, venue, note) VALUES (?, ?, ?)",
                (now_ts(), venue, note),
            )
            return int(cur.lastrowid or 0)

    def finish_run(self, run_id: int, n_markets: int, n_books: int, n_errors: int) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE runs SET finished_ts=?, n_markets=?, n_books=?, n_errors=? WHERE run_id=?",
                (now_ts(), n_markets, n_books, n_errors, run_id),
            )

    # ----- markets ----------------------------------------------------------------------
    def upsert_markets(self, markets: Iterable[Market], ts: int | None = None) -> int:
        ts = ts or now_ts()
        rows = [
            (
                m.venue.value,
                m.market_id,
                m.question,
                m.event_id,
                m.series_id,
                m.yes_label,
                m.status,
                m.open_ts,
                m.close_ts,
                m.category,
                m.rules_text,
                m.settlement_source,
                m.yes_token_id,
                m.no_token_id,
                json.dumps(m.fee_info, sort_keys=True),
                m.url,
                ts,
                ts,
            )
            for m in markets
        ]
        with self.tx() as c:
            c.executemany(
                """
                INSERT INTO markets(venue, market_id, question, event_id, series_id, yes_label,
                    status, open_ts, close_ts, category, rules_text, settlement_source,
                    yes_token_id, no_token_id, fee_info, url, first_seen_ts, updated_ts)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(venue, market_id) DO UPDATE SET
                    question=excluded.question, event_id=excluded.event_id,
                    series_id=excluded.series_id, yes_label=excluded.yes_label,
                    status=excluded.status, open_ts=excluded.open_ts, close_ts=excluded.close_ts,
                    category=COALESCE(excluded.category, markets.category),
                    rules_text=COALESCE(excluded.rules_text, markets.rules_text),
                    settlement_source=COALESCE(excluded.settlement_source,
                                               markets.settlement_source),
                    yes_token_id=COALESCE(excluded.yes_token_id, markets.yes_token_id),
                    no_token_id=COALESCE(excluded.no_token_id, markets.no_token_id),
                    fee_info=excluded.fee_info, url=COALESCE(excluded.url, markets.url),
                    updated_ts=excluded.updated_ts
                """,
                rows,
            )
        return len(rows)

    def get_markets(self, venue: Venue | None = None, status: str | None = None) -> list[Market]:
        sql = "SELECT * FROM markets WHERE 1=1"
        args: list[object] = []
        if venue is not None:
            sql += " AND venue=?"
            args.append(venue.value)
        if status is not None:
            sql += " AND status=?"
            args.append(status)
        out = []
        for r in self.conn.execute(sql + " ORDER BY venue, market_id", args):
            out.append(
                Market(
                    venue=Venue(r["venue"]),
                    market_id=r["market_id"],
                    question=r["question"],
                    event_id=r["event_id"],
                    series_id=r["series_id"],
                    yes_label=r["yes_label"],
                    status=r["status"],
                    open_ts=r["open_ts"],
                    close_ts=r["close_ts"],
                    category=r["category"],
                    rules_text=r["rules_text"],
                    settlement_source=r["settlement_source"],
                    yes_token_id=r["yes_token_id"],
                    no_token_id=r["no_token_id"],
                    fee_info=json.loads(r["fee_info"]),
                    url=r["url"],
                )
            )
        return out

    # ----- snapshots and books ----------------------------------------------------------
    def insert_snapshots(self, snaps: Iterable[TopOfBook], run_id: int | None = None) -> int:
        rows = [
            (
                run_id,
                s.venue.value,
                s.market_id,
                s.ts,
                s.yes_bid,
                s.yes_ask,
                s.last_price,
                s.volume,
                s.open_interest,
                s.liquidity,
            )
            for s in snaps
        ]
        with self.tx() as c:
            c.executemany(
                """INSERT INTO snapshots(run_id, venue, market_id, ts, yes_bid, yes_ask,
                   last_price, volume, open_interest, liquidity) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                rows,
            )
        return len(rows)

    def insert_book(self, book: RawBook, run_id: int | None = None) -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO books(run_id, venue, market_id, ts) VALUES (?,?,?,?)",
                (run_id, book.venue.value, book.market_id, book.ts),
            )
            book_id = int(cur.lastrowid or 0)
            c.executemany(
                "INSERT INTO book_levels(book_id, side, price, size) VALUES (?,?,?,?)",
                [(book_id, side.value, lvl.price, lvl.size) for side, lvl in book.levels],
            )
        return book_id

    def latest_book(self, venue: Venue, market_id: str) -> RawBook | None:
        row = self.conn.execute(
            "SELECT book_id, ts FROM books WHERE venue=? AND market_id=? ORDER BY ts DESC, "
            "book_id DESC LIMIT 1",
            (venue.value, market_id),
        ).fetchone()
        if row is None:
            return None
        levels = tuple(
            (BookSide(r["side"]), Level(r["price"], r["size"]))
            for r in self.conn.execute(
                "SELECT side, price, size FROM book_levels WHERE book_id=?", (row["book_id"],)
            )
        )
        return RawBook(venue, market_id, int(row["ts"]), levels)

    # ----- resolutions and history ------------------------------------------------------
    def upsert_resolutions(self, items: Iterable[Resolution]) -> int:
        rows = [
            (r.venue.value, r.market_id, r.outcome, r.resolved_ts, r.status, now_ts())
            for r in items
        ]
        with self.tx() as c:
            c.executemany(
                """INSERT INTO resolutions(venue, market_id, outcome, resolved_ts, status,
                   recorded_ts) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(venue, market_id) DO UPDATE SET outcome=excluded.outcome,
                   resolved_ts=excluded.resolved_ts, status=excluded.status,
                   recorded_ts=excluded.recorded_ts""",
                rows,
            )
        return len(rows)

    def upsert_price_history(self, points: Iterable[PricePoint]) -> int:
        rows = [(p.venue.value, p.market_id, p.ts, p.source, p.price) for p in points]
        with self.tx() as c:
            c.executemany(
                """INSERT INTO price_history(venue, market_id, ts, source, price)
                   VALUES (?,?,?,?,?) ON CONFLICT(venue, market_id, source, ts)
                   DO UPDATE SET price=excluded.price""",
                rows,
            )
        return len(rows)

    # ----- matches and gaps -------------------------------------------------------------
    def upsert_matches(self, items: Iterable[MatchCandidate]) -> int:
        rows = [
            (
                m.kalshi_id,
                m.polymarket_id,
                m.score,
                int(m.same_direction),
                json.dumps(m.flags),
                m.status,
                now_ts(),
            )
            for m in items
        ]
        with self.tx() as c:
            # Never downgrade a human decision (confirmed/rejected) back to candidate.
            c.executemany(
                """INSERT INTO matches(kalshi_id, polymarket_id, score, same_direction, flags,
                   status, updated_ts) VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(kalshi_id, polymarket_id) DO UPDATE SET score=excluded.score,
                   same_direction=excluded.same_direction, flags=excluded.flags,
                   updated_ts=excluded.updated_ts,
                   status=CASE WHEN matches.status='candidate' THEN excluded.status
                               ELSE matches.status END""",
                rows,
            )
        return len(rows)

    def clear_candidates(self) -> int:
        """Forget unreviewed proposals, so a rerun does not leave an older matcher's output."""
        with self.tx() as c:
            return c.execute("DELETE FROM matches WHERE status='candidate'").rowcount

    def set_match_status(
        self, kalshi_id: str, polymarket_id: str, status: str, notes: str | None = None
    ) -> bool:
        if status not in {"candidate", "confirmed", "rejected"}:
            raise ValueError(f"bad status {status!r}")
        with self.tx() as c:
            cur = c.execute(
                "UPDATE matches SET status=?, notes=COALESCE(?, notes), updated_ts=? "
                "WHERE kalshi_id=? AND polymarket_id=?",
                (status, notes, now_ts(), kalshi_id, polymarket_id),
            )
            return cur.rowcount == 1

    def get_matches(self, status: str | None = None) -> list[MatchCandidate]:
        sql, args = "SELECT * FROM matches", []
        if status:
            sql += " WHERE status=?"
            args.append(status)
        return [
            MatchCandidate(
                kalshi_id=r["kalshi_id"],
                polymarket_id=r["polymarket_id"],
                score=r["score"],
                same_direction=bool(r["same_direction"]),
                flags=json.loads(r["flags"]),
                status=r["status"],
            )
            for r in self.conn.execute(sql + " ORDER BY score DESC", args)
        ]

    def insert_gaps(self, gaps: Iterable[GapResult]) -> int:
        rows = [
            (
                g.ts,
                g.kalshi_id,
                g.polymarket_id,
                g.direction,
                g.size,
                g.gross_cost,
                g.fees,
                g.net_edge,
                json.dumps(g.flags),
            )
            for g in gaps
        ]
        with self.tx() as c:
            c.executemany(
                """INSERT INTO gaps(ts, kalshi_id, polymarket_id, direction, size, gross_cost,
                   fees, net_edge, flags) VALUES (?,?,?,?,?,?,?,?,?)""",
                rows,
            )
        return len(rows)

    # ----- study sample -----------------------------------------------------------------
    def replace_study_sample(
        self, rows: Iterable[tuple[str, str, str, str, str, int, float]]
    ) -> int:
        """Rows: (panel, venue, market_id, category, cluster_id, ref_ts, volume)."""
        items = list(rows)
        with self.tx() as c:
            c.execute("DELETE FROM study_sample")
            c.executemany("INSERT INTO study_sample VALUES (?,?,?,?,?,?,?)", items)
        return len(items)

    def markets_with_history(self) -> set[tuple[str, str]]:
        """(venue, market_id) pairs that already have price points: never fetch them twice."""
        rows = self.conn.execute("SELECT DISTINCT venue, market_id FROM price_history")
        return {(r["venue"], r["market_id"]) for r in rows}

    def study_history(self, panel: str) -> pd.DataFrame:
        """One row per price point for the markets of one study panel.

        `close_ts` is the scheduled end (`ref_ts`), not the actual close: see sampling.py.
        `event_id` is the cluster id. Markets without any price point appear once with NULL
        ts/source/price, so they can be counted instead of vanishing.
        """
        return self.frame(
            """
            SELECT s.venue, s.market_id, s.category, s.cluster_id AS event_id, s.volume,
                   s.ref_ts AS close_ts, r.resolved_ts, r.outcome, m.fee_info,
                   h.ts, h.source, h.price
            FROM study_sample s
            JOIN markets m ON m.venue = s.venue AND m.market_id = s.market_id
            JOIN resolutions r ON r.venue = s.venue AND r.market_id = s.market_id
            LEFT JOIN price_history h ON h.venue = s.venue AND h.market_id = s.market_id
            WHERE s.panel = ? AND r.outcome IS NOT NULL
            ORDER BY s.venue, s.market_id, h.source, h.ts
            """,
            (panel,),
        )

    # ----- analysis frames --------------------------------------------------------------
    def frame(self, sql: str, params: tuple[object, ...] = ()) -> pd.DataFrame:
        return pd.read_sql_query(sql, self.conn, params=params)

    def resolved_with_history(self, venue: Venue | None = None) -> pd.DataFrame:
        """One row per (market, price point) for markets with a binary outcome.

        Columns: venue, market_id, close_ts, resolved_ts, outcome, ts, source, price, category.
        Choosing which point to score (horizon, source) is CORE work.
        """
        sql = """
            SELECT m.venue, m.market_id, m.close_ts, r.resolved_ts, r.outcome, m.category,
                   h.ts, h.source, h.price
            FROM resolutions r
            JOIN markets m ON m.venue = r.venue AND m.market_id = r.market_id
            JOIN price_history h ON h.venue = r.venue AND h.market_id = r.market_id
            WHERE r.outcome IS NOT NULL
        """
        params: tuple[object, ...] = ()
        if venue is not None:
            sql += " AND r.venue = ?"
            params = (venue.value,)
        return self.frame(sql + " ORDER BY m.venue, m.market_id, h.source, h.ts", params)
