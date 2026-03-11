"""Gallery stories store. Same schema as backend/src/services/galleryStore.js."""
import json
import sqlite3
from pathlib import Path

from src.config import DATA_DIR, DB_PATH


def _ensure_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _get_conn() -> sqlite3.Connection:
    _ensure_dir()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS stories (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            createdAt TEXT NOT NULL,
            shotCount INTEGER NOT NULL,
            storyboard TEXT NOT NULL
        );
    """)
    cur = conn.execute("PRAGMA table_info(stories)")
    names = [row[1] for row in cur.fetchall()]
    if "style" not in names:
        conn.execute("ALTER TABLE stories ADD COLUMN style TEXT")
    if "videos" not in names:
        conn.execute("ALTER TABLE stories ADD COLUMN videos TEXT")
    conn.commit()


def _row_to_story(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "createdAt": row["createdAt"],
        "shotCount": row["shotCount"],
        "storyboard": json.loads(row["storyboard"] or "[]"),
        "style": row["style"],
        "videos": json.loads(row["videos"] or "[]"),
    }


async def get_stories() -> list[dict]:
    _ensure_dir()
    conn = _get_conn()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT * FROM stories ORDER BY datetime(createdAt) DESC"
        )
        return [_row_to_story(row) for row in cur.fetchall()]
    finally:
        conn.close()


async def save_story(story: dict) -> dict:
    _ensure_dir()
    conn = _get_conn()
    try:
        _ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO stories (id, title, createdAt, shotCount, storyboard, style, videos)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                createdAt=excluded.createdAt,
                shotCount=excluded.shotCount,
                storyboard=excluded.storyboard,
                style=excluded.style,
                videos=excluded.videos
            """,
            (
                story["id"],
                story["title"],
                story["createdAt"],
                story["shotCount"],
                json.dumps(story.get("storyboard") or []),
                story.get("style"),
                json.dumps(story.get("videos") or []),
            ),
        )
        conn.commit()
        return story
    finally:
        conn.close()


async def delete_story(id: str) -> list[dict]:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM stories WHERE id = ?", (id,))
        conn.commit()
        cur = conn.execute(
            "SELECT * FROM stories ORDER BY datetime(createdAt) DESC"
        )
        return [_row_to_story(row) for row in cur.fetchall()]
    finally:
        conn.close()
