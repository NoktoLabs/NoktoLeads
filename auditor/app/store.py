"""
store.py — save and load audits in SQLite.

LESSON: Start with the boring database.
SQLite is a file, ships with Python, needs no server, and handles thousands of
audits easily. We store each audit as one JSON blob (Pydantic serialises it),
plus a few real columns we may want to filter on later (url, state, created_at).
When Nokto needs multiple servers, swap this file for Postgres — nothing else
in the app changes, because everyone goes through save()/get().
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from app.config import settings
from app.models import Audit

SCHEMA = """
CREATE TABLE IF NOT EXISTS audits (
    id          TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    state       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    data        TEXT NOT NULL      -- full Audit as JSON
);
CREATE INDEX IF NOT EXISTS idx_audits_url ON audits(url);
CREATE TABLE IF NOT EXISTS leads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id      TEXT NOT NULL,
    name          TEXT NOT NULL,
    whatsapp      TEXT NOT NULL,     -- normalised: 91XXXXXXXXXX
    business_name TEXT,
    url           TEXT,
    score         INTEGER,
    created_at    TEXT NOT NULL
);
"""


@contextmanager
def _conn():
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with _conn() as c:
        c.executescript(SCHEMA)


def save(audit: Audit) -> None:
    """Insert or update (UPSERT) — same call for 'queued', 'running' and 'done'."""
    with _conn() as c:
        c.execute(
            """INSERT INTO audits (id, url, state, created_at, data) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET state=excluded.state, data=excluded.data""",
            (audit.id, audit.url, audit.state.value, audit.created_at.isoformat(),
             audit.model_dump_json()),
        )


def get(audit_id: str) -> Audit | None:
    with _conn() as c:
        row = c.execute("SELECT data FROM audits WHERE id = ?", (audit_id,)).fetchone()
    return Audit.model_validate_json(row[0]) if row else None


def recent(limit: int = 20) -> list[Audit]:
    with _conn() as c:
        rows = c.execute(
            "SELECT data FROM audits ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [Audit.model_validate_json(r[0]) for r in rows]


def save_lead(audit_id: str, name: str, whatsapp: str, business_name: str | None,
              url: str | None, score: int | None) -> None:
    """One row per unlock. This table IS the sales pipeline: who, which site, what score."""
    from datetime import datetime, timezone

    with _conn() as c:
        c.execute(
            """INSERT INTO leads (audit_id, name, whatsapp, business_name, url, score, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (audit_id, name, whatsapp, business_name, url, score,
             datetime.now(timezone.utc).isoformat()),
        )
