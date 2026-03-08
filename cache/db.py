"""SQLite-backed seen-listing cache for deduplication across runs."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path


DB_PATH = Path(__file__).parent.parent / "data" / "listings.db"

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS seen_listings (
    id TEXT PRIMARY KEY,
    first_seen TIMESTAMP NOT NULL,
    last_seen TIMESTAMP NOT NULL,
    score REAL,
    sent_to_telegram BOOLEAN NOT NULL DEFAULT 0
);
"""


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create schema if it doesn't exist."""
    with _connect() as conn:
        conn.execute(_CREATE_TABLE)
        conn.commit()


def is_seen(listing_id: str) -> bool:
    """Return True if this listing_id has been processed before."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT id FROM seen_listings WHERE id = ?", (listing_id,)
        ).fetchone()
    return row is not None


def mark_seen(listing_id: str, score: float | None = None, sent: bool = False) -> None:
    """Insert or update a listing in the cache."""
    now = datetime.utcnow().isoformat()
    with _connect() as conn:
        existing = conn.execute(
            "SELECT id FROM seen_listings WHERE id = ?", (listing_id,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE seen_listings SET last_seen = ?, score = ?, sent_to_telegram = ? WHERE id = ?",
                (now, score, int(sent), listing_id),
            )
        else:
            conn.execute(
                "INSERT INTO seen_listings (id, first_seen, last_seen, score, sent_to_telegram) VALUES (?, ?, ?, ?, ?)",
                (listing_id, now, now, score, int(sent)),
            )
        conn.commit()


def get_stats() -> dict:
    """Return basic cache statistics."""
    with _connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM seen_listings").fetchone()[0]
        sent = conn.execute(
            "SELECT COUNT(*) FROM seen_listings WHERE sent_to_telegram = 1"
        ).fetchone()[0]
    return {"total_seen": total, "sent_to_telegram": sent}
