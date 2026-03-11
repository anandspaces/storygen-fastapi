"""StoryGenApp FastAPI backend. Entry point: main.py."""
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.config import DATA_DIR, PORT, VIDEO_DIR
from src.routes import gallery, storyboard, storyboard_logs, storygen, video_logs

load_dotenv()

app = FastAPI(title="StoryGenApp Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files for generated videos (same as Express /videos)
video_dir = Path(VIDEO_DIR)
video_dir.mkdir(parents=True, exist_ok=True)
app.mount("/videos", StaticFiles(directory=str(video_dir)), name="videos")

# API routes (same path prefixes as backend)
app.include_router(storyboard.router, prefix="/api/storyboard", tags=["storyboard"])
app.include_router(gallery.router, prefix="/api/gallery", tags=["gallery"])
app.include_router(video_logs.router, prefix="/api/video-logs", tags=["video-logs"])
app.include_router(storyboard_logs.router, prefix="/api/storyboard-logs", tags=["storyboard-logs"])
app.include_router(storygen.router, prefix="/api/storygen", tags=["storygen"])


@app.get("/")
def root():
    return "StoryGenApp Backend is running!"


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", PORT))
    print(f"StoryGenApp Backend listening at http://localhost:{port}")
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=port,
        reload=False,
    )
