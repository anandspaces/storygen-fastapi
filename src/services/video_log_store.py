"""Video logs store. Same schema as backend/src/services/videoLogStore.js."""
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
    return f"log_{int(time.time() * 1000)}_{''.join(random.choices(string.ascii_lowercase + string.digits, k=9))}"


def _sanitize_storyboard(storyboard: list) -> list:
    return [
        {
            "shot": s.get("shot"),
            "description": s.get("description"),
            "prompt": s.get("prompt"),
            "duration": s.get("duration"),
            "heroSubject": s.get("heroSubject"),
            "shotStory": s.get("shotStory"),
        }
        for s in (storyboard or [])
    ]


def _sanitize_transition_plans(plans: list) -> list:
    return [
        {
            "index": p.get("index"),
            "shotA": p.get("shotA"),
            "shotB": p.get("shotB"),
            "prompt": p.get("prompt"),
            "duration": p.get("duration"),
            "isClosing": p.get("isClosing", False),
        }
        for p in (plans or [])
    ]


def _sanitize_clip_results(clips: list) -> list:
    return [
        {
            "index": c.get("index"),
            "duration": c.get("duration"),
            "prompt": c.get("prompt"),
            "videoPath": c.get("videoPath"),
            "provider": c.get("provider"),
        }
        for c in (clips or [])
    ]


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS video_logs (
            id TEXT PRIMARY KEY,
            createdAt TEXT NOT NULL,
            status TEXT NOT NULL,
            storyboard TEXT,
            transitionPlans TEXT,
            clipResults TEXT,
            finalVideoUrl TEXT,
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
        "storyboard": _sanitize_storyboard(json.loads(row["storyboard"] or "[]")),
        "transitionPlans": _sanitize_transition_plans(json.loads(row["transitionPlans"] or "[]")),
        "clipResults": _sanitize_clip_results(json.loads(row["clipResults"] or "[]")),
        "finalVideoUrl": row["finalVideoUrl"],
        "errorMessage": row["errorMessage"],
        "duration": row["duration"],
    }


def create_log(storyboard: list) -> str:
    _ensure_dir()
    conn = _get_conn()
    try:
        _ensure_schema(conn)
        log_id = _generate_id()
        created_at = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        conn.execute(
            """
            INSERT INTO video_logs (id, createdAt, status, storyboard)
            VALUES (?, ?, ?, ?)
            """,
            (log_id, created_at, "started", json.dumps(storyboard)),
        )
        conn.commit()
        return log_id
    finally:
        conn.close()


def update_log(id: str, updates: dict) -> None:
    conn = _get_conn()
    try:
        set_parts = []
        params = []
        if "status" in updates:
            set_parts.append("status = ?")
            params.append(updates["status"])
        if "transitionPlans" in updates:
            set_parts.append("transitionPlans = ?")
            params.append(json.dumps(updates["transitionPlans"]))
        if "clipResults" in updates:
            set_parts.append("clipResults = ?")
            params.append(json.dumps(updates["clipResults"]))
        if "finalVideoUrl" in updates:
            set_parts.append("finalVideoUrl = ?")
            params.append(updates["finalVideoUrl"])
        if "errorMessage" in updates:
            set_parts.append("errorMessage = ?")
            params.append(updates["errorMessage"])
        if "duration" in updates:
            set_parts.append("duration = ?")
            params.append(updates["duration"])
        if set_parts:
            params.append(id)
            conn.execute(
                f"UPDATE video_logs SET {', '.join(set_parts)} WHERE id = ?",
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
            "SELECT * FROM video_logs ORDER BY datetime(createdAt) DESC LIMIT 100"
        )
        return [_row_to_log(row) for row in cur.fetchall()]
    finally:
        conn.close()


def get_log_by_id(id: str) -> dict | None:
    conn = _get_conn()
    try:
        cur = conn.execute("SELECT * FROM video_logs WHERE id = ?", (id,))
        row = cur.fetchone()
        return _row_to_log(row) if row else None
    finally:
        conn.close()


def delete_log(id: str) -> None:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM video_logs WHERE id = ?", (id,))
        conn.commit()
    finally:
        conn.close()


def clear_logs() -> None:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM video_logs")
        conn.commit()
    finally:
        conn.close()
