"""Simple file + console logger. Mirrors backend/src/utils/logger.js."""
import json
from datetime import datetime
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parent.parent.parent / "backend.log"


def log(event: str, payload: dict | None = None) -> None:
    payload = payload or {}
    ts = datetime.utcnow().isoformat() + "Z"
    line = f"[{ts}] {event} {json.dumps(payload)}\n"
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError as err:
        print("Logger write failed", err, flush=True)
    print(f"[{ts}][{event}]", payload, flush=True)
