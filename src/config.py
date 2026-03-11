"""Load env and expose config. Mirrors backend .env / process.env."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Paths (relative to fastapi-backend root when running from there)
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
VIDEO_DIR = DATA_DIR / "videos"
DB_PATH = DATA_DIR / "gallery.db"

# Server
PORT = int(os.getenv("PORT", "3005"))

# Gemini
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-3-pro-preview")
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3-pro-image-preview")
GEMINI_IMAGE_STYLE = os.getenv(
    "GEMINI_IMAGE_STYLE",
    "Cinematic neon-noir, teal-magenta palette, volumetric rain and fog, soft bloom, anamorphic lens, shallow depth of field, subtle film grain, 16:9 composition",
)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# Vertex
VERTEX_PROJECT_ID = os.getenv("VERTEX_PROJECT_ID", "")
VERTEX_LOCATION = os.getenv("VERTEX_LOCATION", "us-central1")
VERTEX_VEO_MODEL_ID = os.getenv("VERTEX_VEO_MODEL_ID", "veo-3.1-generate-preview")

# Google auth (service account for Vertex)
GOOGLE_APPLICATION_CREDENTIALS = os.getenv(
    "GOOGLE_APPLICATION_CREDENTIALS",
    str(BASE_DIR / "key.json"),
)

# API base URL for generated video URLs
API_BASE_URL = os.getenv("API_BASE_URL", f"http://localhost:{PORT}")

# Proxy (optional) - httpx can use HTTPX_PROXY / HTTPS_PROXY env automatically
HTTPS_PROXY = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")
HTTP_PROXY = os.getenv("HTTP_PROXY") or os.getenv("http_proxy")
