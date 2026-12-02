"""
store.py — leads, chat history, tool calls, bookings and handoffs in SQLite.

LESSON: Log everything the agent does, not just what it says.
When a lead complains ("your bot told me ₹5,000!"), the `tool_calls` table shows
exactly what the agent looked up and what came back. That log is also what the
eval runner and the admin page read. Same "boring database" choice as the
auditor: one file, no server, swap for Postgres later behind these functions.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id      TEXT,
    name          TEXT,
    whatsapp      TEXT UNIQUE,         -- 91XXXXXXXXXX
    business_name TEXT,
    url           TEXT,
    stage         TEXT NOT NULL DEFAULT 'open',   -- open|explain|answer|qualify|close|booked|handoff|closed
    need          TEXT,
    budget        TEXT,
    timeline      TEXT,
    decider       TEXT,
    notes         TEXT,
    paused        INTEGER NOT NULL DEFAULT 0,      -- 1 = a human has taken over
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id    INTEGER NOT NULL,
    role       TEXT NOT NULL,          -- user | assistant
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id    INTEGER NOT NULL,
    name       TEXT NOT NULL,
    arguments  TEXT NOT NULL,
    result     TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id    INTEGER NOT NULL,
    slot_start TEXT NOT NULL UNIQUE,   -- ISO time in Asia/Kolkata; UNIQUE = no double booking
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS handoffs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id    INTEGER NOT NULL,
    reason     TEXT NOT NULL,
    summary    TEXT,
    created_at TEXT NOT NULL
);
"""

LEAD_FIELDS = ("name", "business_name", "url", "stage", "need", "budget",
               "timeline", "decider", "notes")
STAGES = ("open", "explain", "answer", "qualify", "close", "booked", "handoff", "closed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else settings.db_path
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._memory_conn = sqlite3.connect(":memory:") if str(self.db_path) == ":memory:" else None
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = self._memory_conn or sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            if not self._memory_conn:
                conn.close()

    # --- leads ---------------------------------------------------------------
    def upsert_lead(self, whatsapp: str, **fields: Any) -> dict:
        now = _now()
        with self._conn() as c:
            row = c.execute("SELECT id FROM leads WHERE whatsapp = ?", (whatsapp,)).fetchone()
            if row is None:
                c.execute("INSERT INTO leads (whatsapp, created_at, updated_at) VALUES (?, ?, ?)",
                          (whatsapp, now, now))
            sets = {k: v for k, v in fields.items() if k in LEAD_FIELDS + ("audit_id",) and v is not None}
            if sets:
                cols = ", ".join(f"{k} = ?" for k in sets)
                c.execute(f"UPDATE leads SET {cols}, updated_at = ? WHERE whatsapp = ?",
                          (*sets.values(), now, whatsapp))
            return dict(c.execute("SELECT * FROM leads WHERE whatsapp = ?", (whatsapp,)).fetchone())

    def get_lead(self, lead_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return dict(row) if row else None

    def update_lead(self, lead_id: int, **fields: Any) -> dict:
        sets = {k: v for k, v in fields.items() if k in LEAD_FIELDS and v not in (None, "")}
        if "stage" in sets and sets["stage"] not in STAGES:
            raise ValueError(f"stage must be one of {', '.join(STAGES)}")
        if sets:
            cols = ", ".join(f"{k} = ?" for k in sets)
            with self._conn() as c:
                c.execute(f"UPDATE leads SET {cols}, updated_at = ? WHERE id = ?",
                          (*sets.values(), _now(), lead_id))
        lead = self.get_lead(lead_id)
        if lead is None:
            raise KeyError(f"no lead {lead_id}")
        return lead

    def set_paused(self, lead_id: int, paused: bool) -> None:
        with self._conn() as c:
            c.execute("UPDATE leads SET paused = ?, updated_at = ? WHERE id = ?",
                      (1 if paused else 0, _now(), lead_id))

    def list_leads(self, limit: int = 50) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM leads ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # --- conversation --------------------------------------------------------
    def add_message(self, lead_id: int, role: str, content: str) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO messages (lead_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                      (lead_id, role, content, _now()))

    def history(self, lead_id: int, limit: int | None = None) -> list[dict]:
        limit = limit or settings.history_messages
        with self._conn() as c:
            rows = c.execute(
                "SELECT role, content FROM messages WHERE lead_id = ? ORDER BY id DESC LIMIT ?",
                (lead_id, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def log_tool_call(self, lead_id: int, name: str, arguments: dict, result: Any) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO tool_calls (lead_id, name, arguments, result, created_at) VALUES (?, ?, ?, ?, ?)",
                      (lead_id, name, json.dumps(arguments, ensure_ascii=False),
                       json.dumps(result, ensure_ascii=False, default=str), _now()))

    def tool_results_text(self, lead_id: int) -> str:
        """Everything tools have returned to this lead so far (the guardrail checks against it)."""
        with self._conn() as c:
            rows = c.execute("SELECT result FROM tool_calls WHERE lead_id = ?", (lead_id,)).fetchall()
        return "\n".join(r["result"] for r in rows)

    # --- bookings + handoffs -------------------------------------------------
    def booked_slots(self) -> set[str]:
        with self._conn() as c:
            return {r["slot_start"] for r in c.execute("SELECT slot_start FROM bookings")}

    def add_booking(self, lead_id: int, slot_start: str) -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO bookings (lead_id, slot_start, created_at) VALUES (?, ?, ?)",
                            (lead_id, slot_start, _now()))
            return cur.lastrowid

    def add_handoff(self, lead_id: int, reason: str, summary: str | None) -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO handoffs (lead_id, reason, summary, created_at) VALUES (?, ?, ?, ?)",
                            (lead_id, reason, summary, _now()))
            return cur.lastrowid

    def handoffs(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM handoffs ORDER BY id DESC")]
