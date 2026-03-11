"""Storyboard routes. Same paths as backend /api/storyboard."""
import asyncio
import time

from fastapi import APIRouter, HTTPException

from src.config import GEMINI_TEXT_MODEL
from src.services import image_gen_service
from src.services import llm_service
from src.services import storyboard_log_store
from src.services import video_service
from src.utils.logger import log

router = APIRouter()


@router.post("/generate")
async def generate_storyboard(body: dict):
    sentence = body.get("sentence")
    if not sentence:
        raise HTTPException(status_code=400, detail="Sentence is required")
    shot_count = body.get("shotCount")
    normalized = int(shot_count) if isinstance(shot_count, int) or (isinstance(shot_count, str) and shot_count.isdigit()) else None
    if normalized is not None:
        normalized = max(2, min(12, normalized))
    requested_shots = normalized if normalized is not None else 6
    style = body.get("style")

    start_time = time.time()
    log_id = storyboard_log_store.create_log(
        sentence=sentence,
        requested_shots=requested_shots,
        style=style,
        model=GEMINI_TEXT_MODEL or "gemini-3-pro-preview",
    )
    try:
        log("storyboard_generate_start", {"sentencePreview": sentence[:80], "requestedShots": shot_count, "style": style, "storyboardLogId": log_id})
        storyboard_prompts = await llm_service.generate_prompts(sentence, requested_shots, style)
        storyboard_with_images = []
        previous_style_hint = ""
        reference_image_base64 = None
        hero_subject = (storyboard_prompts[0].get("heroSubject") or "") if storyboard_prompts else ""
        for i, shot in enumerate(storyboard_prompts):
            image_url = shot.get("imageUrl")
            if not image_url:
                image_url = await asyncio.to_thread(
                    image_gen_service.generate_image,
                    shot.get("prompt", ""),
                    previous_style_hint,
                    style or "",
                    reference_image_base64,
                    hero_subject,
                )
                if i == 0 and image_url and image_url.startswith("data:"):
                    reference_image_base64 = image_url.split(",", 1)[1] if "," in image_url else None
            storyboard_with_images.append({**shot, "imageUrl": image_url})
            previous_style_hint = shot.get("prompt", "")
        duration = int((time.time() - start_time) * 1000)
        storyboard_log_store.update_log(
            log_id,
            {"status": "completed", "storyboard": storyboard_with_images, "generatedShots": len(storyboard_with_images), "duration": duration},
        )
        log("storyboard_generate_success", {"shots": len(storyboard_with_images), "style": style, "requestedShots": shot_count, "storyboardLogId": log_id})
        return {"storyboard": storyboard_with_images}
    except Exception as e:
        duration = int((time.time() - start_time) * 1000)
        storyboard_log_store.update_log(log_id, {"status": "error", "errorMessage": str(e), "duration": duration})
        log("storyboard_generate_error", {"message": str(e), "storyboardLogId": log_id})
        raise HTTPException(status_code=500, detail="Failed to generate storyboard")


@router.post("/generate-video")
async def generate_video_from_storyboard(body: dict):
    storyboard = body.get("storyboard")
    if not storyboard or not isinstance(storyboard, list) or len(storyboard) == 0:
        raise HTTPException(status_code=400, detail="Valid storyboard is required")
    try:
        log("generate_video_from_storyboard_start", {"shots": len(storyboard)})
        video_url = await video_service.generate_full_video_from_shots(storyboard)
        log("generate_video_from_storyboard_success", {"shots": len(storyboard), "videoUrl": video_url})
        return {"videoUrl": video_url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e) or "Failed to generate video")


@router.post("/regenerate-shot")
async def regenerate_shot_image(body: dict):
    shot = body.get("shot")
    if not shot or not shot.get("prompt"):
        raise HTTPException(status_code=400, detail="Shot with prompt is required")
    style = body.get("style") or ""
    reference_image_base64 = body.get("referenceImageBase64")
    hero_subject = body.get("heroSubject") or ""
    previous_style_hint = body.get("previousStyleHint") or ""
    try:
        image_url = await asyncio.to_thread(
            image_gen_service.generate_image,
            shot.get("prompt", ""),
            previous_style_hint,
            style,
            reference_image_base64,
            hero_subject,
        )
        return {"imageUrl": image_url}
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to regenerate image")


@router.post("/chunk-plan")
async def plan_chunks():
    raise HTTPException(status_code=410, detail="Endpoint deprecated. Auto-planning is now internal.")


@router.post("/generate-videos")
async def generate_videos_for_segments():
    raise HTTPException(status_code=410, detail="Endpoint deprecated. Use generateVideoFromStoryboard.")


@router.post("/stitch")
async def stitch_videos_route(body: dict):
    video_urls = body.get("videoUrls")
    if not isinstance(video_urls, list) or len(video_urls) == 0:
        raise HTTPException(status_code=400, detail="videoUrls array is required")
    try:
        stitched_url = await video_service.stitch_videos(video_urls)
        log("stitch_request", {"parts": len(video_urls), "stitchedUrl": stitched_url})
        return {"stitchedUrl": stitched_url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e) or "Failed to stitch videos")
