"""Storyboard logs store. Same schema as backend/src/services/storyboardLogStore.js."""
import json
import random
import sqlite3
import string
import time

from src.config import DATA_DIR, DB_PATH


def _ensure_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _get_conn() -> sqlite3.Connection:
    _ensure_dir()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _generate_id() -> str:
    return f"story_{int(time.time() * 1000)}_{''.join(random.choices(string.ascii_lowercase + string.digits, k=9))}"


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS storyboard_logs (
            id TEXT PRIMARY KEY,
            createdAt TEXT NOT NULL,
            status TEXT NOT NULL,
            sentence TEXT,
            style TEXT,
            requestedShots INTEGER,
            generatedShots INTEGER,
            model TEXT,
            storyboard TEXT,
            errorMessage TEXT,
            duration INTEGER
        );
    """)
    conn.commit()


def _row_to_log(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "createdAt": row["createdAt"],
        "status": row["status"],
        "sentence": row["sentence"],
        "style": row["style"],
        "requestedShots": row["requestedShots"],
        "generatedShots": row["generatedShots"],
        "model": row["model"],
        "storyboard": json.loads(row["storyboard"] or "[]"),
        "errorMessage": row["errorMessage"],
        "duration": row["duration"],
    }


def create_log(*, sentence: str, requested_shots: int, style: str | None, model: str | None) -> str:
    _ensure_dir()
    conn = _get_conn()
    try:
        _ensure_schema(conn)
        log_id = _generate_id()
        created_at = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        conn.execute(
            """
            INSERT INTO storyboard_logs (id, createdAt, status, sentence, style, requestedShots, model)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (log_id, created_at, "started", sentence, style, requested_shots, model),
        )
        conn.commit()
        return log_id
    finally:
        conn.close()


def update_log(id: str, updates: dict) -> None:
    conn = _get_conn()
    try:
        allowed = ("status", "storyboard", "generatedShots", "errorMessage", "duration")
        set_parts = []
        params = []
        if "status" in updates:
            set_parts.append("status = ?")
            params.append(updates["status"])
        if "storyboard" in updates:
            set_parts.append("storyboard = ?")
            params.append(json.dumps(updates["storyboard"]))
        if "generatedShots" in updates:
            set_parts.append("generatedShots = ?")
            params.append(updates["generatedShots"])
        if "errorMessage" in updates:
            set_parts.append("errorMessage = ?")
            params.append(updates["errorMessage"])
        if "duration" in updates:
            set_parts.append("duration = ?")
            params.append(updates["duration"])
        if set_parts:
            params.append(id)
            conn.execute(
                f"UPDATE storyboard_logs SET {', '.join(set_parts)} WHERE id = ?",
                params,
            )
            conn.commit()
    finally:
        conn.close()


def get_logs() -> list[dict]:
    conn = _get_conn()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT * FROM storyboard_logs ORDER BY datetime(createdAt) DESC LIMIT 100"
        )
        return [_row_to_log(row) for row in cur.fetchall()]
    finally:
        conn.close()


def get_log_by_id(id: str) -> dict | None:
    conn = _get_conn()
    try:
        cur = conn.execute("SELECT * FROM storyboard_logs WHERE id = ?", (id,))
        row = cur.fetchone()
        return _row_to_log(row) if row else None
    finally:
        conn.close()


def delete_log(id: str) -> None:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM storyboard_logs WHERE id = ?", (id,))
        conn.commit()
    finally:
        conn.close()


def clear_logs() -> None:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM storyboard_logs")
        conn.commit()
    finally:
        conn.close()
