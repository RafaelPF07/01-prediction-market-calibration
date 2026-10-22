from __future__ import annotations

from pathlib import Path

import pytest

from conftest import load
from pmcal.clients import kalshi as k
from pmcal.clients import polymarket as pm
from pmcal.models import (
    BookSide,
    GapResult,
    Level,
    MatchCandidate,
    PricePoint,
    RawBook,
    Resolution,
    Venue,
)
from pmcal.store import Store


def test_init_schema_is_idempotent(store: Store) -> None:
    store.init_schema()
    assert store.table_counts()["markets"] == 0


def test_file_db_uses_wal(tmp_path: Path) -> None:
    with Store(tmp_path / "x.sqlite") as s:
        s.init_schema()
        mode = s.conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"


def test_upsert_markets_roundtrip_and_update(store: Store) -> None:
    raw = load("polymarket_markets_page1.json")["markets"]
    markets = [pm.parse_market(m) for m in raw]
    assert store.upsert_markets(markets, ts=100) == 2
    markets[0].question = "edited"
    store.upsert_markets(markets, ts=200)
    got = store.get_markets(Venue.POLYMARKET)
    assert len(got) == 2
    assert got[0].question == "edited"
    assert got[0].fee_info["rate"] == 0.04
    row = store.conn.execute("SELECT first_seen_ts, updated_ts FROM markets LIMIT 1").fetchone()
    assert tuple(row) == (100, 200)


def test_upsert_keeps_token_ids_if_later_payload_lacks_them(store: Store) -> None:
    m = pm.parse_market(load("polymarket_markets_page1.json")["markets"][0])
    store.upsert_markets([m])
    m.yes_token_id = None
    store.upsert_markets([m])
    assert store.get_markets(Venue.POLYMARKET)[0].yes_token_id is not None


def test_snapshots_and_books(store: Store) -> None:
    raw = load("kalshi_markets_page1.json")["markets"]
    run = store.start_run("kalshi")
    store.insert_snapshots([k.parse_top_of_book(m, 10) for m in raw], run)
    b1 = RawBook(Venue.KALSHI, "T", 10, ((BookSide.YES_BID, Level(0.4, 5)),))
    b2 = RawBook(Venue.KALSHI, "T", 20, ((BookSide.NO_BID, Level(0.55, 7)),))
    store.insert_book(b1, run)
    store.insert_book(b2, run)
    store.finish_run(run, 2, 2, 0)
    latest = store.latest_book(Venue.KALSHI, "T")
    assert latest is not None and latest.ts == 20
    assert latest.levels == ((BookSide.NO_BID, Level(0.55, 7)),)
    assert store.latest_book(Venue.KALSHI, "missing") is None
    counts = store.table_counts()
    assert counts["snapshots"] == 2 and counts["book_levels"] == 2


def test_resolutions_and_history_join(store: Store) -> None:
    raw = load("kalshi_markets_settled.json")["markets"]
    store.upsert_markets([k.parse_market(m) for m in raw])
    store.upsert_resolutions([r for r in (k.parse_resolution(m) for m in raw) if r])
    pts = k.parse_candlesticks(load("kalshi_candlesticks.json"), "KXHIGHNY-26OCT10-B65")
    store.upsert_price_history(pts)
    store.upsert_price_history(pts)  # idempotent
    df = store.resolved_with_history(Venue.KALSHI)
    assert set(df["market_id"]) == {"KXHIGHNY-26OCT10-B65"}
    assert len(df) == len(pts)
    assert set(df["outcome"]) == {1}


def test_void_outcome_excluded_from_history(store: Store) -> None:
    store.upsert_resolutions([Resolution(Venue.KALSHI, "V", None, 1, "finalized")])
    store.upsert_price_history([PricePoint(Venue.KALSHI, "V", 1, 0.5, "x")])
    assert store.resolved_with_history().empty


def test_matches_preserve_human_decisions(store: Store) -> None:
    store.upsert_matches([MatchCandidate("K1", "P1", 0.9)])
    assert store.set_match_status("K1", "P1", "confirmed", "same CPI print")
    store.upsert_matches([MatchCandidate("K1", "P1", 0.95)])  # re-run of matcher
    got = store.get_matches()
    assert got[0].status == "confirmed" and got[0].score == 0.95
    assert not store.set_match_status("nope", "nope", "rejected")
    with pytest.raises(ValueError, match="bad status"):
        store.set_match_status("K1", "P1", "maybe")


def test_insert_gaps(store: Store) -> None:
    g = GapResult(1, "K1", "P1", "buy_yes_kalshi_buy_no_poly", 100, 0.97, 0.02, 0.01, ["x"])
    assert store.insert_gaps([g]) == 1
    df = store.frame("SELECT * FROM gaps")
    assert df.loc[0, "net_edge"] == pytest.approx(0.01)
