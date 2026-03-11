"""Gallery routes. Same paths as backend /api/gallery."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from src.services import gallery_store

router = APIRouter()


@router.get("/")
async def list_stories():
    try:
        stories = await gallery_store.get_stories()
        return {"stories": stories}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to load gallery")


@router.post("/")
async def save_story(body: dict):
    try:
        data = body or {}
        title = data.get("title")
        storyboard = data.get("storyboard")
        if not title or not isinstance(storyboard, list) or len(storyboard) == 0:
            raise HTTPException(status_code=400, detail="title and storyboard are required")
        story = {
            "id": data.get("id") or str(uuid.uuid4()),
            "title": title,
            "createdAt": data.get("createdAt") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")[:23] + "Z",
            "shotCount": data.get("shotCount") or len(storyboard),
            "storyboard": storyboard,
            "style": data.get("style"),
            "videos": data.get("videos") or [],
        }
        await gallery_store.save_story(story)
        return {"story": story}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to save story")


@router.delete("/{id}")
async def delete_story(id: str):
    if not id:
        raise HTTPException(status_code=400, detail="id is required")
    try:
        stories = await gallery_store.delete_story(id)
        return {"stories": stories}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to delete story")
