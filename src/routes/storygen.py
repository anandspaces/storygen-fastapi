"""Storygen educational video routes. Same paths as backend /api/storygen."""
from fastapi import APIRouter, HTTPException

from src.services import storygen_service
from src.utils.logger import log

router = APIRouter()


@router.post("/check")
def check_video_cache(body: dict):
    topic_id = body.get("topic_id")
    chapter_id = body.get("chapter_id")
    subject_id = body.get("subject_id")
    level = body.get("level")
    if topic_id is None or chapter_id is None or subject_id is None or level is None:
        raise HTTPException(
            status_code=400,
            detail="Missing required fields: topic_id, chapter_id, subject_id, and level are all required",
        )
    if not isinstance(topic_id, int) or not isinstance(chapter_id, int) or not isinstance(subject_id, int) or not isinstance(level, int):
        raise HTTPException(
            status_code=400,
            detail="Invalid data types: topic_id, chapter_id, subject_id, and level must be integers",
        )
    try:
        cache_status = storygen_service.check_cache_exists(chapter_id, topic_id, subject_id, level)
        if cache_status.get("exists"):
            return {
                "cached": True,
                "status": cache_status.get("status"),
                "video_url": cache_status.get("videoUrl"),
                "metadata": {
                    "chapter_id": chapter_id,
                    "topic_id": topic_id,
                    "subject_id": subject_id,
                    "level": level,
                    "chapter": cache_status.get("chapter"),
                    "topic": cache_status.get("topic"),
                    "subject": cache_status.get("subject"),
                    "created_at": cache_status.get("createdAt"),
                },
            }
        return {
            "cached": False,
            "status": cache_status.get("status"),
            "message": "Video generation in progress" if cache_status.get("status") == "processing" else "Video not found in cache",
            "metadata": {"chapter_id": chapter_id, "topic_id": topic_id, "subject_id": subject_id, "level": level},
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to check cache")


@router.post("/generate")
async def generate_educational_video_route(body: dict):
    topic_id = body.get("topic_id")
    chapter_id = body.get("chapter_id")
    subject_id = body.get("subject_id")
    level = body.get("level")
    chapter = body.get("chapter")
    topic = body.get("topic")
    subject = body.get("subject")
    if None in (topic_id, chapter_id, subject_id, level, chapter, topic, subject):
        raise HTTPException(
            status_code=400,
            detail="Missing required fields: topic_id, chapter_id, subject_id, level, chapter, topic, and subject are all required",
        )
    if not isinstance(topic_id, int) or not isinstance(chapter_id, int) or not isinstance(subject_id, int) or not isinstance(level, int):
        raise HTTPException(
            status_code=400,
            detail="Invalid data types: topic_id, chapter_id, subject_id, and level must be integers",
        )
    if level < 1 or level > 12:
        raise HTTPException(status_code=400, detail="Invalid level: must be between 1 and 12")
    try:
        log("storygen_request", {"chapterId": chapter_id, "topicId": topic_id, "subjectId": subject_id, "level": level})
        cached = storygen_service.get_cached_video(chapter_id, topic_id, subject_id, level)
        if cached:
            log("storygen_cache_hit", {"chapterId": chapter_id, "topicId": topic_id, "videoUrl": cached.get("videoUrl")})
            return {
                "video_url": cached["videoUrl"],
                "cached": True,
                "metadata": {
                    "chapter_id": chapter_id,
                    "topic_id": topic_id,
                    "subject_id": subject_id,
                    "level": level,
                    "chapter": cached.get("chapter"),
                    "topic": cached.get("topic"),
                    "subject": cached.get("subject"),
                    "created_at": cached.get("createdAt"),
                },
            }
        if storygen_service.is_generation_in_progress(chapter_id, topic_id, subject_id, level):
            log("storygen_generation_in_progress", {"chapterId": chapter_id, "topicId": topic_id})
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=409,
                content={
                    "error": "Video generation already in progress",
                    "message": "Another request is currently generating this video. Please wait and try again in a few minutes.",
                    "cached": False,
                    "status": "processing",
                    "metadata": {
                        "chapter_id": chapter_id,
                        "topic_id": topic_id,
                        "subject_id": subject_id,
                        "level": level,
                        "chapter": chapter,
                        "topic": topic,
                        "subject": subject,
                    },
                },
            )
        log("storygen_cache_miss", {"chapterId": chapter_id, "topicId": topic_id})
        import time
        start_time = time.time()
        video_url = await storygen_service.generate_educational_video(
            chapter=chapter,
            topic=topic,
            subject=subject,
            level=level,
            chapter_id=chapter_id,
            topic_id=topic_id,
            subject_id=subject_id,
        )
        duration = int((time.time() - start_time) * 1000)
        cached_entry = storygen_service.save_cached_video(
            chapter_id=chapter_id,
            topic_id=topic_id,
            subject_id=subject_id,
            level=level,
            chapter=chapter,
            topic=topic,
            subject=subject,
            video_url=video_url,
        )
        log("storygen_saved_to_cache", {"id": cached_entry.get("id")})
        return {
            "video_url": video_url,
            "cached": False,
            "metadata": {
                "chapter_id": chapter_id,
                "topic_id": topic_id,
                "subject_id": subject_id,
                "level": level,
                "chapter": chapter,
                "topic": topic,
                "subject": subject,
                "created_at": cached_entry.get("createdAt"),
                "generation_time_ms": duration,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        log("storygen_error", {"message": str(e), "chapterId": chapter_id, "topicId": topic_id})
        if "already in progress" in str(e).lower():
            raise HTTPException(status_code=409, detail="Video generation already in progress")
        raise HTTPException(status_code=500, detail=str(e) or "Failed to generate educational video")


@router.get("/cache")
def get_cached_videos():
    try:
        videos = storygen_service.get_all_cached_videos()
        return {"videos": videos, "count": len(videos)}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to fetch cached videos")


@router.delete("/cache/{id}")
def delete_cached_video(id: str):
    try:
        storygen_service.delete_cached_video(id)
        return {"success": True, "message": "Cached video deleted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to delete cached video")


@router.delete("/cache")
def clear_cache():
    try:
        storygen_service.clear_cache()
        return {"success": True, "message": "Cache cleared"}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to clear cache")
