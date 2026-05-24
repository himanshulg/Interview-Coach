"""
db.py — Tiny SQLite layer for interview sessions.

A "session" is one full interview: resume + JD + the live state of questions,
answers, follow-ups, scores, and (eventually) the report.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "sessions.db"


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at   TEXT NOT NULL,
                jd_role      TEXT,
                resume_text  TEXT NOT NULL,
                jd_text      TEXT NOT NULL,
                claims       TEXT NOT NULL,      -- json list
                jd_analysis  TEXT NOT NULL,      -- json
                questions    TEXT NOT NULL,      -- json list
                current_q    INTEGER NOT NULL DEFAULT 0,
                cur_answers  TEXT NOT NULL DEFAULT '[]',   -- json list of strings
                cur_follow   INTEGER NOT NULL DEFAULT 0,
                results      TEXT NOT NULL DEFAULT '[]',   -- json list
                status       TEXT NOT NULL DEFAULT 'active',
                report       TEXT
            )
            """
        )


def _row_to_session(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "jd_role": row["jd_role"],
        "resume_text": row["resume_text"],
        "jd_text": row["jd_text"],
        "claims": json.loads(row["claims"]),
        "jd_analysis": json.loads(row["jd_analysis"]),
        "questions": json.loads(row["questions"]),
        "current_q": row["current_q"],
        "cur_answers": json.loads(row["cur_answers"]),
        "cur_follow": row["cur_follow"],
        "results": json.loads(row["results"]),
        "status": row["status"],
        "report": row["report"],
    }


def create_session(
    resume_text: str,
    jd_text: str,
    claims: list,
    jd_analysis: dict,
    questions: list,
) -> int:
    with _conn() as c:
        cur = c.execute(
            """
            INSERT INTO sessions
              (created_at, jd_role, resume_text, jd_text, claims, jd_analysis, questions)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now().isoformat(timespec="seconds"),
                jd_analysis.get("role_title", "Unknown role"),
                resume_text,
                jd_text,
                json.dumps(claims),
                json.dumps(jd_analysis),
                json.dumps(questions),
            ),
        )
        return cur.lastrowid


def get_session(session_id: int) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_session(row) if row else None


def update_session(session_id: int, **fields) -> None:
    """Update arbitrary fields. JSON fields get auto-encoded."""
    if not fields:
        return
    json_fields = {"cur_answers", "results", "claims", "jd_analysis", "questions"}
    cols, vals = [], []
    for k, v in fields.items():
        cols.append(f"{k} = ?")
        vals.append(json.dumps(v) if k in json_fields and not isinstance(v, str) else v)
    vals.append(session_id)
    with _conn() as c:
        c.execute(f"UPDATE sessions SET {', '.join(cols)} WHERE id = ?", vals)


def list_sessions(limit: int = 50) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            """
            SELECT id, created_at, jd_role, status, current_q, questions
            FROM sessions ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            qs = json.loads(r["questions"])
            out.append(
                {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "jd_role": r["jd_role"] or "Unknown role",
                    "status": r["status"],
                    "progress": f"{r['current_q']}/{len(qs)}",
                }
            )
        return out


def complete_session(session_id: int, report: str) -> None:
    with _conn() as c:
        c.execute(
            "UPDATE sessions SET status = 'completed', report = ? WHERE id = ?",
            (report, session_id),
        )


def delete_session(session_id: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
