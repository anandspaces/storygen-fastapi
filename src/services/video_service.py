"""Video generation: Vertex AI + ffmpeg stitch. Mirrors backend videoService.js."""
import asyncio
import base64
import re
import shutil
import subprocess
import time
from pathlib import Path

import httpx
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from src.config import (
    API_BASE_URL,
    DATA_DIR,
    GOOGLE_APPLICATION_CREDENTIALS,
    PORT,
    VERTEX_LOCATION,
    VERTEX_PROJECT_ID,
    VERTEX_VEO_MODEL_ID,
    VIDEO_DIR,
)
from src.services import llm_service
from src.services import video_log_store
from src.utils.logger import log


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)


async def _read_image_bytes(image_url: str | None) -> dict | None:
    """Return { bytesBase64Encoded, mimeType } or None."""
    if not image_url:
        return None
    data_uri = re.match(r"^data:([^;]+);base64,(.+)$", image_url)
    if data_uri:
        return {"bytesBase64Encoded": data_uri.group(2), "mimeType": data_uri.group(1).strip() or "image/png"}
    if image_url.startswith("http"):
        async with httpx.AsyncClient() as client:
            resp = await client.get(image_url)
            resp.raise_for_status()
        data = base64.b64encode(resp.content).decode("ascii")
        mime = (resp.headers.get("content-type") or "image/png").split(";")[0].strip()
        return {"bytesBase64Encoded": data, "mimeType": mime}
    path = Path(image_url)
    if path.exists():
        raw = path.read_bytes()
        data = base64.b64encode(raw).decode("ascii")
        ext = path.suffix.lower()
        mime = "image/png"
        if ext in (".jpg", ".jpeg"):
            mime = "image/jpeg"
        elif ext == ".webp":
            mime = "image/webp"
        elif ext == ".gif":
            mime = "image/gif"
        return {"bytesBase64Encoded": data, "mimeType": mime}
    raise ValueError(f"Unsupported image URL/path format: {image_url}")


def _get_vertex_token() -> str:
    credentials = service_account.Credentials.from_service_account_file(
        GOOGLE_APPLICATION_CREDENTIALS,
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    credentials.refresh(Request())
    return credentials.token


def _start_video_job_vertex(
    prompt: str,
    model: str,
    first_frame: dict | None,
    last_frame: dict | None,
    duration_seconds: int,
) -> str:
    if not VERTEX_PROJECT_ID:
        raise ValueError("VERTEX_PROJECT_ID is required for Vertex fallback")
    model_id = model if model.startswith("publishers/") else f"publishers/google/models/{model}"
    url = f"https://{VERTEX_LOCATION}-aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT_ID}/locations/{VERTEX_LOCATION}/{model_id}:predictLongRunning"
    token = _get_vertex_token()
    instance = {"prompt": prompt}
    if first_frame:
        instance["image"] = first_frame
    if last_frame:
        instance["lastFrame"] = last_frame
    body = {
        "instances": [instance],
        "parameters": {
            "aspectRatio": "16:9",
            "durationSeconds": duration_seconds,
            "resolution": "1080p",
            "personGeneration": "allow_all",
            "enhancePrompt": True,
            "generateAudio": True,
        },
    }
    log("vertex_start_request", {"url": url, "modelId": model_id})
    resp = httpx.post(
        url,
        json=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        timeout=60.0,
    )
    if not resp.is_success:
        raise RuntimeError(f"Failed to start vertex video job: {resp.status_code} {resp.text}")
    data = resp.json()
    return data.get("name", "")


def _poll_operation_vertex(operation_name: str, max_attempts: int = 60, delay_ms: int = 40000) -> dict:
    poll_url = f"https://{VERTEX_LOCATION}-aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT_ID}/locations/{VERTEX_LOCATION}/publishers/google/models/{VERTEX_VEO_MODEL_ID}:fetchPredictOperation"
    token = _get_vertex_token()
    log("vertex_poll_auth_success", {"location": VERTEX_LOCATION, "projectId": VERTEX_PROJECT_ID})
    for _ in range(max_attempts):
        resp = httpx.post(
            poll_url,
            json={"operationName": operation_name},
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            timeout=120.0,
        )
        if not resp.is_success:
            log("vertex_poll_error", {"status": resp.status_code, "message": resp.text})
            time.sleep(delay_ms / 1000.0)
            continue
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"Vertex operation error: {data['error'].get('message', data)}")
        if data.get("done"):
            if data.get("response", {}).get("error"):
                raise RuntimeError(f"Video generation failed: {data['response']['error'].get('message', '')}")
            return data
        time.sleep(delay_ms / 1000.0)
    raise RuntimeError("Vertex video generation timed out")


def _extract_video_uri_vertex(op: dict):
    samples = op.get("response", {}).get("generateVideoResponse", {}).get("generatedSamples") or []
    if samples and samples[0].get("video", {}).get("uri"):
        return samples[0]["video"]["uri"]
    videos = op.get("response", {}).get("videos") or []
    if videos and videos[0].get("bytesBase64Encoded"):
        return {"base64": videos[0]["bytesBase64Encoded"]}
    return None


async def _generate_clip_directly(
    prompt: str,
    duration_seconds: int,
    first_frame_url: str | None,
    last_frame_url: str | None,
) -> dict:
    first_frame = await _read_image_bytes(first_frame_url)
    last_frame = await _read_image_bytes(last_frame_url) if last_frame_url else None
    model = VERTEX_VEO_MODEL_ID or "veo-3.1-generate-preview"
    op_name = _start_video_job_vertex(
        prompt=prompt,
        model=model,
        first_frame=first_frame,
        last_frame=last_frame,
        duration_seconds=duration_seconds,
    )
    log("vertex_clip_job_started", {"opName": op_name})
    op_result = await asyncio.to_thread(_poll_operation_vertex, op_name)
    video_data = _extract_video_uri_vertex(op_result)
    if not video_data:
        raise RuntimeError("No video data found in Vertex response")
    if isinstance(video_data, dict) and "base64" in video_data:
        out_path = VIDEO_DIR / f"clip_vertex_{int(time.time() * 1000)}.mp4"
        out_path.write_bytes(base64.b64decode(video_data["base64"]))
        return {"video_path": str(out_path), "provider": "vertex"}
    if isinstance(video_data, str) and video_data.startswith("gs://"):
        log("received_gcs_uri", {"uri": video_data})
        raise RuntimeError("GCS URI returned, direct download not fully supported in current implementation.")
    return {"video_path": None, "provider": "vertex"}


def _stitch_ffmpeg(video_paths: list[str], output_path: Path) -> None:
    if not video_paths:
        raise ValueError("No video files to stitch.")
    concat_path = VIDEO_DIR / f"concat_list_{int(time.time() * 1000)}.txt"
    # Use absolute paths in concat list
    lines = [f"file '{Path(p).resolve()}'" for p in video_paths if p]
    concat_path.write_text("\n".join(lines), encoding="utf-8")
    ffmpeg_cmd = shutil.which("ffmpeg")
    if not ffmpeg_cmd:
        raise RuntimeError("ffmpeg not found on PATH")
    proc = subprocess.run(
        [
            ffmpeg_cmd,
            "-f", "concat", "-safe", "0",
            "-i", str(concat_path),
            "-c", "copy",
            "-y", str(output_path),
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        log("ffmpeg_stitch_error", {"error": proc.stderr or proc.stdout})
        raise RuntimeError(f"ffmpeg failed: {proc.stderr or proc.stdout}")
    log("ffmpeg_stitch_complete", {"outputPath": str(output_path)})


async def generate_full_video_from_shots(storyboard: list[dict]) -> str:
    """Interpolation chain: analyze transitions -> generate clips -> stitch."""
    _ensure_dirs()
    start_time = time.time()
    log_id = video_log_store.create_log(storyboard)
    log("video_generation_start", {"shot_count": len(storyboard), "logId": log_id})

    if not storyboard or len(storyboard) < 2:
        err = "Need at least 2 shots to generate a video sequence."
        video_log_store.update_log(log_id, {"status": "error", "errorMessage": err})
        raise ValueError(err)

    try:
        # Phase 1: plan transitions
        transition_plans = []
        for i in range(len(storyboard) - 1):
            shot_a, shot_b = storyboard[i], storyboard[i + 1]
            log("analyzing_transition", {"from": shot_a.get("shot"), "to": shot_b.get("shot")})
            try:
                analysis = await llm_service.analyze_shot_transition(shot_a, shot_b)
                transition_plans.append({
                    "index": i,
                    "shotA": {"shot": shot_a.get("shot"), "description": shot_a.get("description"), "imageUrl": shot_a.get("imageUrl")},
                    "shotB": {"shot": shot_b.get("shot"), "description": shot_b.get("description"), "imageUrl": shot_b.get("imageUrl")},
                    "prompt": analysis["transition_prompt"],
                    "duration": analysis["duration"],
                })
            except Exception as e:
                log("analyzing_transition_error", {"error": str(e)})
                transition_plans.append({
                    "index": i,
                    "shotA": {"shot": shot_a.get("shot"), "description": shot_a.get("description"), "imageUrl": shot_a.get("imageUrl")},
                    "shotB": {"shot": shot_b.get("shot"), "description": shot_b.get("description"), "imageUrl": shot_b.get("imageUrl")},
                    "prompt": "Cinematic transition, smooth camera movement.",
                    "duration": 6,
                })

        closing_shot = storyboard[-1]
        closing_duration = closing_shot.get("duration", 6)
        if isinstance(closing_duration, str):
            closing_duration = int(closing_duration) if str(closing_duration).isdigit() else 6
        if closing_duration not in (4, 6, 8):
            closing_duration = 6
        closing_prompt = f"{closing_shot.get('prompt') or closing_shot.get('description') or 'Final lingering shot.'} Hold on the final frame with a gentle cinematic finish."
        transition_plans.append({
            "index": len(transition_plans),
            "shotA": {"shot": closing_shot.get("shot"), "description": closing_shot.get("description"), "imageUrl": closing_shot.get("imageUrl")},
            "shotB": None,
            "prompt": closing_prompt,
            "duration": closing_duration,
            "isClosing": True,
        })

        log("transition_plans_ready", {"count": len(transition_plans)})
        video_log_store.update_log(log_id, {"status": "generating", "transitionPlans": transition_plans})

        # Phase 2: generate clips in parallel
        async def gen_one(plan):
            shot_a = plan["shotA"]
            shot_b = plan.get("shotB")
            result = await _generate_clip_directly(
                prompt=plan["prompt"],
                duration_seconds=plan["duration"],
                first_frame_url=shot_a.get("imageUrl") if shot_a else None,
                last_frame_url=shot_b.get("imageUrl") if shot_b else None,
            )
            return {
                "index": plan["index"],
                "videoPath": result.get("video_path"),
                "prompt": plan["prompt"],
                "duration": plan["duration"],
                "provider": result.get("provider", "vertex"),
            }

        clip_results = await asyncio.gather(*[gen_one(p) for p in transition_plans])
        clip_results.sort(key=lambda r: r["index"])
        video_files = [r["videoPath"] for r in clip_results if r.get("videoPath")]
        video_log_store.update_log(log_id, {"status": "stitching", "clipResults": clip_results})

        # Phase 3: stitch
        log("stitching_videos", {"files": video_files})
        output_name = f"full_story_{int(time.time() * 1000)}.mp4"
        output_path = VIDEO_DIR / output_name
        _stitch_ffmpeg(video_files, output_path)

        port = PORT
        final_video_url = f"{API_BASE_URL.rstrip('/')}/videos/{output_name}"
        if "localhost" in API_BASE_URL and ":" not in API_BASE_URL.split("//")[-1].split("/")[0]:
            final_video_url = f"http://localhost:{port}/videos/{output_name}"
        duration_ms = int((time.time() - start_time) * 1000)
        video_log_store.update_log(log_id, {"status": "completed", "finalVideoUrl": final_video_url, "duration": duration_ms})
        log("full_video_complete", {"output": str(output_path), "logId": log_id, "duration": duration_ms})
        return final_video_url

    except Exception as err:
        duration_ms = int((time.time() - start_time) * 1000)
        video_log_store.update_log(log_id, {"status": "error", "errorMessage": str(err), "duration": duration_ms})
        raise


async def stitch_videos(video_urls: list[str]) -> str:
    """Stitch multiple video URLs (local paths or URLs) into one. Returns URL of stitched file."""
    if not video_urls:
        raise ValueError("videoUrls array is required")
    _ensure_dirs()
    # If they are HTTP URLs to our own /videos/ we need to download first; if they are local paths, use them.
    local_paths = []
    for u in video_urls:
        if u.startswith("http"):
            # Download to temp file
            async with httpx.AsyncClient() as client:
                resp = await client.get(u)
                resp.raise_for_status()
                p = VIDEO_DIR / f"stitch_dl_{int(time.time() * 1000)}_{len(local_paths)}.mp4"
                p.write_bytes(resp.content)
            local_paths.append(str(p))
        else:
            local_paths.append(u)
    output_name = f"stitched_{int(time.time() * 1000)}.mp4"
    output_path = VIDEO_DIR / output_name
    _stitch_ffmpeg(local_paths, output_path)
    port = PORT
    stitched_url = f"http://localhost:{port}/videos/{output_name}"
    log("stitch_request", {"parts": len(video_urls), "stitchedUrl": stitched_url})
    return stitched_url
