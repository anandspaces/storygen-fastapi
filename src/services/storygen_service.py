"""Educational video generation with cache. Mirrors backend storygenService.js."""
import asyncio
import base64
import hashlib
import json
import sqlite3
import time
from pathlib import Path

import google.generativeai as genai
import httpx
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from src.config import (
    API_BASE_URL,
    DATA_DIR,
    DB_PATH,
    GOOGLE_APPLICATION_CREDENTIALS,
    GEMINI_API_KEY,
    GEMINI_IMAGE_MODEL,
    GEMINI_TEXT_MODEL,
    VERTEX_LOCATION,
    VERTEX_PROJECT_ID,
    VERTEX_VEO_MODEL_ID,
    VIDEO_DIR,
)
from src.utils.logger import log

EDUCATIONAL_STYLE = "Educational style, clear and engaging visuals, professional lighting, warm colors, 16:9 composition, informative and approachable, suitable for students"

_generation_locks: dict[str, dict] = {}


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)


def _get_conn() -> sqlite3.Connection:
    _ensure_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS storygen_cache (
            id TEXT PRIMARY KEY,
            chapter_id INTEGER NOT NULL,
            topic_id INTEGER NOT NULL,
            subject_id INTEGER NOT NULL,
            level INTEGER NOT NULL,
            chapter TEXT,
            topic TEXT,
            subject TEXT,
            video_url TEXT NOT NULL,
            status TEXT DEFAULT 'completed',
            created_at TEXT NOT NULL,
            last_accessed TEXT NOT NULL,
            access_count INTEGER DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_storygen_lookup ON storygen_cache(chapter_id, topic_id, subject_id, level);
    """)
    conn.commit()


def _generate_cache_key(chapter_id: int, topic_id: int, subject_id: int, level: int) -> str:
    return hashlib.md5(f"{chapter_id}-{topic_id}-{subject_id}-{level}".encode()).hexdigest()


def check_cache_exists(chapter_id: int, topic_id: int, subject_id: int, level: int) -> dict:
    conn = _get_conn()
    try:
        _ensure_schema(conn)
        cur = conn.execute(
            "SELECT * FROM storygen_cache WHERE chapter_id = ? AND topic_id = ? AND subject_id = ? AND level = ?",
            (chapter_id, topic_id, subject_id, level),
        )
        row = cur.fetchone()
        if row:
            return {
                "exists": True,
                "status": row["status"] or "completed",
                "id": row["id"],
                "chapterId": row["chapter_id"],
                "topicId": row["topic_id"],
                "subjectId": row["subject_id"],
                "level": row["level"],
                "chapter": row["chapter"],
                "topic": row["topic"],
                "subject": row["subject"],
                "videoUrl": row["video_url"],
                "createdAt": row["created_at"],
                "lastAccessed": row["last_accessed"],
                "accessCount": row["access_count"],
            }
        key = _generate_cache_key(chapter_id, topic_id, subject_id, level)
        if key in _generation_locks:
            return {"exists": False, "status": "processing", "message": "Video generation in progress"}
        return {"exists": False, "status": "not_found"}
    finally:
        conn.close()


def get_cached_video(chapter_id: int, topic_id: int, subject_id: int, level: int) -> dict | None:
    conn = _get_conn()
    try:
        cur = conn.execute(
            "SELECT * FROM storygen_cache WHERE chapter_id = ? AND topic_id = ? AND subject_id = ? AND level = ?",
            (chapter_id, topic_id, subject_id, level),
        )
        row = cur.fetchone()
        if row:
            now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
            conn.execute(
                "UPDATE storygen_cache SET last_accessed = ?, access_count = access_count + 1 WHERE id = ?",
                (now, row["id"]),
            )
            conn.commit()
            return {
                "id": row["id"],
                "chapterId": row["chapter_id"],
                "topicId": row["topic_id"],
                "subjectId": row["subject_id"],
                "level": row["level"],
                "chapter": row["chapter"],
                "topic": row["topic"],
                "subject": row["subject"],
                "videoUrl": row["video_url"],
                "createdAt": row["created_at"],
                "lastAccessed": now,
                "accessCount": row["access_count"] + 1,
            }
        return None
    finally:
        conn.close()


def is_generation_in_progress(chapter_id: int, topic_id: int, subject_id: int, level: int) -> bool:
    key = _generate_cache_key(chapter_id, topic_id, subject_id, level)
    return key in _generation_locks


def save_cached_video(
    chapter_id: int,
    topic_id: int,
    subject_id: int,
    level: int,
    chapter: str,
    topic: str,
    subject: str,
    video_url: str,
) -> dict:
    cid = _generate_cache_key(chapter_id, topic_id, subject_id, level)
    _generation_locks.pop(cid, None)
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    conn = _get_conn()
    try:
        conn.execute(
            """INSERT INTO storygen_cache (id, chapter_id, topic_id, subject_id, level, chapter, topic, subject, video_url, status, created_at, last_accessed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?)""",
            (cid, chapter_id, topic_id, subject_id, level, chapter, topic, subject, video_url, now, now),
        )
        conn.commit()
        return {
            "id": cid,
            "chapterId": chapter_id,
            "topicId": topic_id,
            "subjectId": subject_id,
            "level": level,
            "chapter": chapter,
            "topic": topic,
            "subject": subject,
            "videoUrl": video_url,
            "createdAt": now,
            "lastAccessed": now,
            "accessCount": 1,
        }
    finally:
        conn.close()


def get_all_cached_videos() -> list[dict]:
    conn = _get_conn()
    try:
        cur = conn.execute(
            "SELECT * FROM storygen_cache ORDER BY datetime(created_at) DESC LIMIT 100"
        )
        return [
            {
                "id": row["id"],
                "chapterId": row["chapter_id"],
                "topicId": row["topic_id"],
                "subjectId": row["subject_id"],
                "level": row["level"],
                "chapter": row["chapter"],
                "topic": row["topic"],
                "subject": row["subject"],
                "videoUrl": row["video_url"],
                "status": row["status"] or "completed",
                "createdAt": row["created_at"],
                "lastAccessed": row["last_accessed"],
                "accessCount": row["access_count"],
            }
            for row in cur.fetchall()
        ]
    finally:
        conn.close()


def delete_cached_video(id: str) -> None:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM storygen_cache WHERE id = ?", (id,))
        conn.commit()
    finally:
        conn.close()


def clear_cache() -> None:
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM storygen_cache")
        conn.commit()
    finally:
        conn.close()
    _generation_locks.clear()


async def _generate_educational_storyboard(chapter: str, topic: str, subject: str, level: int) -> list[dict]:
    if not GEMINI_API_KEY or not GEMINI_API_KEY.strip() or GEMINI_API_KEY.startswith("your_"):
        raise ValueError("No valid GEMINI_API_KEY found for educational video generation.")
    shot_count = 5
    log("educational_storyboard_start", {"model": GEMINI_TEXT_MODEL, "topic": topic, "chapter": chapter, "subject": subject, "level": level})
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(GEMINI_TEXT_MODEL)
    prompt = f"""
Role: You are a professional educational content creator and storyboard artist.

Task: Create a {shot_count}-shot educational video storyboard explaining "{topic}" from the chapter "{chapter}" in {subject} for Class {level} students.

Requirements:
1. Educational Focus: Each shot must clearly explain a concept or demonstrate a principle related to the topic.
2. Progressive Learning: Shots should build upon each other, starting from basic concepts and moving to more complex ideas.
3. Visual Clarity: Use clear, simple visuals that enhance understanding.
4. Student-Friendly: Language and visuals appropriate for Class {level} students (ages {level + 5}-{level + 6}).
5. Engagement: Include real-world examples, analogies, or applications where relevant.

SAFETY GUIDELINES:
- All content must be educational and age-appropriate for Class {level} students
- No violent, sexual, or inappropriate content
- Use fictional characters or generic descriptions (e.g., "a student", "the teacher")
- No real person names or identifiable individuals
- Focus on clear, positive, educational messaging

Output format: ONLY a raw JSON array (no markdown, no code fences, no extra text).
Each element must be a JSON object with:
- shot: integer (1..{shot_count})
- prompt: Detailed ENGLISH visual description for the shot. Include camera angle, lighting, what's shown. Must be educational and appropriate for Class {level} students.
- duration: integer, MUST be exactly 4, 6, or 8 (seconds)
- description: A concise English summary (1 sentence) of what's happening on screen
- shotStory: 2-3 sentences in English explaining this shot's educational purpose. Use connecting words like "first", "next", "then", "subsequently", "finally".
- heroSubject: ONLY in shot 1. A detailed description of the main visual subject (e.g., "A clean whiteboard with colorful markers, or a simple animated diagram showing the process step by step")

Visual Style: {EDUCATIONAL_STYLE}

Remember: Focus on educational clarity, step-by-step explanation, and visual learning aids suitable for Class {level} students.
"""
    response = await asyncio.to_thread(model.generate_content, prompt)
    text = (response.text or "").replace("```json", "").replace("```", "").strip()
    storyboard = json.loads(text)
    log("educational_storyboard_success", {"shots": len(storyboard)})
    return storyboard


async def _generate_educational_images(storyboard: list[dict]) -> list[dict]:
    if not GEMINI_API_KEY or not GEMINI_API_KEY.strip() or GEMINI_API_KEY.startswith("your_"):
        raise ValueError("No valid GEMINI_API_KEY found for image generation.")
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(GEMINI_IMAGE_MODEL)
    result = []
    reference_b64 = None
    hero_subject = (storyboard[0].get("heroSubject") or "") if storyboard else ""
    for i, shot in enumerate(storyboard):
        hero_instruction = f"Main subject consistency: {hero_subject}" if hero_subject else ""
        image_prompt = f"""
Role: Educational visual artist
Style: {EDUCATIONAL_STYLE}
{hero_instruction}
Shot description: {shot.get('prompt', '')}
Requirements: Educational, clear, professional, 16:9 format, no text overlays, appropriate for students
"""
        parts = []
        if reference_b64 and i > 0:
            parts.append({"inline_data": {"mime_type": "image/png", "data": reference_b64}})
            parts.append({"text": "Reference image above for visual consistency. Generate new educational image:\n\n" + image_prompt})
        else:
            parts.append({"text": image_prompt})
        try:
            resp = await asyncio.to_thread(model.generate_content, parts)
            image_url = None
            if resp.candidates:
                for part in resp.candidates[0].content.parts:
                    if hasattr(part, "inline_data") and part.inline_data:
                        mime = part.inline_data.mime_type or "image/png"
                        data_b64 = base64.b64encode(part.inline_data.data).decode("ascii")
                        image_url = f"data:{mime};base64,{data_b64}"
                        if i == 0:
                            reference_b64 = data_b64
                        break
            if not image_url:
                image_url = f"https://placehold.co/800x450/333/FFF?text=Shot+{i + 1}"
            result.append({**shot, "imageUrl": image_url})
            log("educational_image_generated", {"shot": i + 1})
        except Exception as e:
            log("educational_image_error", {"shot": i + 1, "error": str(e)})
            result.append({**shot, "imageUrl": f"https://placehold.co/800x450/333/FFF?text=Shot+{i + 1}"})
    return result


async def _read_image_bytes_storygen(image_url: str) -> dict | None:
    if not image_url:
        return None
    if image_url.startswith("data:"):
        import re
        m = re.match(r"^data:([^;]+);base64,(.+)$", image_url)
        if m:
            return {"bytesBase64Encoded": m.group(2), "mimeType": (m.group(1) or "image/png").strip()}
    if image_url.startswith("http"):
        async with httpx.AsyncClient() as client:
            resp = await client.get(image_url)
            resp.raise_for_status()
        data = base64.b64encode(resp.content).decode("ascii")
        mime = (resp.headers.get("content-type") or "image/png").split(";")[0].strip()
        return {"bytesBase64Encoded": data, "mimeType": mime}
    raise ValueError(f"Unsupported image format: {image_url}")


async def _generate_video_with_vertex(storyboard_with_images: list[dict]) -> str:
    if not VERTEX_PROJECT_ID:
        raise ValueError("VERTEX_PROJECT_ID is required for video generation")
    model_id = VERTEX_VEO_MODEL_ID or "veo-3.1-generate-preview"
    credentials = service_account.Credentials.from_service_account_file(
        GOOGLE_APPLICATION_CREDENTIALS,
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    credentials.refresh(Request())
    token = credentials.token
    url_start = f"https://{VERTEX_LOCATION}-aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT_ID}/locations/{VERTEX_LOCATION}/publishers/google/models/{model_id}:predictLongRunning"
    poll_url = f"https://{VERTEX_LOCATION}-aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT_ID}/locations/{VERTEX_LOCATION}/publishers/google/models/{model_id}:fetchPredictOperation"
    log("vertex_video_generation_start", {"shots": len(storyboard_with_images)})
    video_clips = []
    for i, shot in enumerate(storyboard_with_images):
        video_prompt = f"{shot.get('prompt', '')}. {shot.get('description', '')}"
        duration = int(shot.get("duration", 6)) if isinstance(shot.get("duration"), (int, str)) else 6
        first_frame = await _read_image_bytes_storygen(shot.get("imageUrl") or "")
        last_frame = await _read_image_bytes_storygen(
            storyboard_with_images[i + 1].get("imageUrl") or ""
        ) if i < len(storyboard_with_images) - 1 else first_frame
        body = {
            "instances": [{"prompt": video_prompt, "image": first_frame, "lastFrame": last_frame}],
            "parameters": {
                "aspectRatio": "16:9",
                "durationSeconds": duration,
                "resolution": "1080p",
                "personGeneration": "allow_all",
                "enhancePrompt": True,
                "generateAudio": True,
            },
        }
        resp = httpx.post(
            url_start,
            json=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            timeout=60.0,
        )
        if not resp.is_success:
            raise RuntimeError(f"Video generation failed for shot {i + 1}: {resp.status_code} {resp.text}")
        op_name = resp.json().get("name")
        log("vertex_clip_started", {"operation": op_name, "shot": i + 1, "totalShots": len(storyboard_with_images)})
        for _ in range(60):
            await asyncio.sleep(10)
            poll_resp = httpx.post(
                poll_url,
                json={"operationName": op_name},
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                timeout=120.0,
            )
            if not poll_resp.is_success:
                continue
            poll_data = poll_resp.json()
            if poll_data.get("error"):
                raise RuntimeError(f"Video generation failed for clip {i + 1}: {poll_data.get('error', {}).get('message', '')}")
            if not poll_data.get("done"):
                continue
            resp_json = poll_data.get("response") or {}
            video_b64 = None
            samples = resp_json.get("generateVideoResponse", {}).get("generatedSamples") or []
            if samples and samples[0].get("video", {}).get("bytesBase64Encoded"):
                video_b64 = samples[0]["video"]["bytesBase64Encoded"]
            if not video_b64 and resp_json.get("predictions"):
                pred = resp_json["predictions"][0]
                video_b64 = pred.get("bytesBase64Encoded")
            if not video_b64 and resp_json.get("video", {}).get("bytesBase64Encoded"):
                video_b64 = resp_json["video"]["bytesBase64Encoded"]
            if not video_b64 and resp_json.get("videos"):
                video_b64 = resp_json["videos"][0].get("bytesBase64Encoded")
            if video_b64:
                clip_path = VIDEO_DIR / f"educational_clip_{int(time.time() * 1000)}_{i}.mp4"
                clip_path.write_bytes(base64.b64decode(video_b64))
                video_clips.append(str(clip_path))
                log("vertex_clip_completed", {"clip": clip_path.name, "shot": i + 1, "totalShots": len(storyboard_with_images)})
                break
            raise RuntimeError(f"No video data in response for clip {i + 1}")
        else:
            raise RuntimeError(f"Video generation timed out for clip {i + 1}")

    if not video_clips:
        raise RuntimeError("No video clips were generated successfully")
    # Stitch with ffmpeg
    import subprocess
    import shutil
    concat_path = VIDEO_DIR / f"concat_edu_{int(time.time() * 1000)}.txt"
    concat_path.write_text(
        "\n".join(f"file '{Path(c).resolve()}'" for c in video_clips),
        encoding="utf-8",
    )
    output_path = VIDEO_DIR / f"educational_{int(time.time() * 1000)}.mp4"
    ffmpeg_cmd = shutil.which("ffmpeg")
    if not ffmpeg_cmd:
        raise RuntimeError("ffmpeg not found")
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_cmd, "-f", "concat", "-safe", "0", "-i", str(concat_path), "-c", "copy", "-y", str(output_path),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg stitch failed: {stderr.decode()}")
    video_url = f"{API_BASE_URL.rstrip('/')}/videos/{output_path.name}"
    log("educational_video_complete", {"videoUrl": video_url})
    return video_url


async def generate_educational_video(
    chapter: str,
    topic: str,
    subject: str,
    level: int,
    chapter_id: int,
    topic_id: int,
    subject_id: int,
) -> str:
    key = _generate_cache_key(chapter_id, topic_id, subject_id, level)
    if key in _generation_locks:
        raise RuntimeError("Video generation already in progress for this topic. Please wait or try again later.")
    _generation_locks[key] = {"startTime": time.time(), "chapter": chapter, "topic": topic, "subject": subject, "level": level}
    log("generation_lock_acquired", {"cacheKey": key, "chapterId": chapter_id, "topicId": topic_id})
    try:
        log("educational_video_generation_start", {"chapter": chapter, "topic": topic, "subject": subject, "level": level})
        storyboard = await _generate_educational_storyboard(chapter, topic, subject, level)
        storyboard_with_images = await _generate_educational_images(storyboard)
        video_url = await _generate_video_with_vertex(storyboard_with_images)
        log("educational_video_generation_complete", {"videoUrl": video_url})
        return video_url
    except Exception as e:
        _generation_locks.pop(key, None)
        log("generation_lock_released_error", {"cacheKey": key, "error": str(e)})
        raise
