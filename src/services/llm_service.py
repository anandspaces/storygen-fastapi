"""LLM service: storyboard prompts and shot transition analysis. Mirrors backend llmService.js."""
import asyncio
import json
import re

import google.generativeai as genai

from src.config import (
    GEMINI_API_KEY,
    GEMINI_IMAGE_STYLE,
    GEMINI_MODEL,
    GEMINI_TEXT_MODEL,
)
from src.utils.logger import log

PROMPT_GUIDE_CONTENT = ""


def _resize_storyboard(storyboard: list, desired_count: int) -> list:
    if not desired_count or desired_count <= 0:
        return storyboard
    result = []
    for i in range(desired_count):
        template = storyboard[i % len(storyboard)].copy()
        template["shot"] = i + 1
        result.append(template)
    return result


async def _retry(fn, attempts: int = 2, delay_ms: int = 400):
    last_err = None
    for i in range(attempts):
        try:
            return await fn()
        except Exception as err:
            last_err = err
            if i < attempts - 1:
                await asyncio.sleep(delay_ms / 1000.0)
    raise last_err


async def _get_image_part_async(shot, httpx_client) -> dict | None:
    """Fetch image from URL or parse data URI; return inlineData dict for Gemini."""
    url = shot.get("imageUrl") if isinstance(shot, dict) else shot
    if not url:
        return None
    if url.startswith("data:"):
        # data:image/png;base64,...
        m = re.match(r"data:([^;]+);base64,(.+)", url)
        if m:
            return {"inline_data": {"mime_type": m.group(1).strip(), "data": m.group(2)}}
        return None
    if url.startswith("http"):
        resp = await httpx_client.get(url)
        resp.raise_for_status()
        import base64
        data = base64.b64encode(resp.content).decode("ascii")
        mime = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
        return {"inline_data": {"mime_type": mime, "data": data}}
    return None


async def analyze_shot_transition(shot_a: dict, shot_b: dict):
    """Analyze transition between two shots; return { transition_prompt, duration }."""
    if not GEMINI_API_KEY or not GEMINI_API_KEY.strip() or GEMINI_API_KEY.startswith("your_"):
        raise ValueError("No valid GEMINI_API_KEY found for transition analysis.")

    import httpx
    async with httpx.AsyncClient() as client:
        image_part_a = await _get_image_part_async(shot_a, client)
        image_part_b = await _get_image_part_async(shot_b, client)
    if not image_part_a or not image_part_b:
        raise ValueError("Invalid image inputs for transition analysis.")

    shot_a_text = (shot_a.get("shotStory") or "") if isinstance(shot_a, dict) else ""
    shot_b_text = (shot_b.get("shotStory") or "") if isinstance(shot_b, dict) else ""

    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(GEMINI_MODEL)

    # Build parts for generate_content: text + image parts (list of dicts for SDK)
    text_and_parts = [
        {"text": "Role: Expert Film Director and Cinematographer.\n"
         "Context: You are generating prompts for Google's Veo video generation model.\n\n"
         "IMPORTANT SAFETY GUIDELINES:\n" + PROMPT_GUIDE_CONTENT
         + "\nFrame A (previous shot) image:"},
        image_part_a,
        {"text": f"Frame A description: {shot_a_text or 'No narrative provided.'}\nFrame B (next shot) image:"},
        image_part_b,
        {"text": f"Frame B description: {shot_b_text or 'No narrative provided.'}\n\n"
         "Task: Analyze these two sequential storyboard frames (Frame A -> Frame B).\n"
         "1. Using the \"Frame A description\" and \"Frame B description\" as your primary narrative reference (and the images as visual grounding), describe the specific camera movement and visual transition required to bridge these two shots seamlessly.\n"
         "2. Determine the optimal duration for this transition to feel natural (MUST be 4, 6, or 8 seconds).\n\n"
         "Output ONLY a raw JSON object (no markdown):\n"
         '{"transition_prompt": "Detailed cinematic description, strictly following safety guidelines...", "duration": 4}'},
    ]
    parts = []
    for p in text_and_parts:
        if isinstance(p, dict) and "text" in p:
            parts.append(p)
        elif isinstance(p, dict) and "inline_data" in p:
            parts.append(p)
        else:
            parts.append({"text": str(p)})

    def _call():
        return model.generate_content(parts)

    response = await asyncio.to_thread(_call)
    text = (response.text or "").replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(text)
        dur = int(parsed.get("duration", 6))
        if dur not in (4, 6, 8):
            dur = 6
        return {"transition_prompt": parsed.get("transition_prompt", "Cinematic transition"), "duration": dur}
    except (json.JSONDecodeError, TypeError):
        return {"transition_prompt": "Cinematic transition", "duration": 6}


async def generate_prompts(sentence: str, shot_count: int = 6, style_override: str | None = None) -> list[dict]:
    """Generate storyboard prompts (JSON array) for the given sentence."""
    applied_style = (style_override or "").strip() or GEMINI_IMAGE_STYLE
    if not GEMINI_API_KEY or not GEMINI_API_KEY.strip() or GEMINI_API_KEY.startswith("your_"):
        log("storyboard_llm_fallback_no_key", {"requestedShots": shot_count})
        raise ValueError("No valid GEMINI_API_KEY")

    log("storyboard_llm_start", {"model": GEMINI_TEXT_MODEL, "requestedShots": shot_count})

    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(GEMINI_TEXT_MODEL)

    prompt_text = f"""
Role: You are a professional film storyboard artist.
Context: You are creating shot-level prompts for Google's Veo video generation model.

Your job:
- Take the user's story and style as inspiration.
- BUT you must ALWAYS follow the safety guidelines and adjust the story if needed.

IMPORTANT SAFETY OVERRIDES:
- If any part of the story ("{sentence}") or the visual style ("{applied_style}") suggests
  sexual content, graphic violence, self-harm, glorified death, hate, or illegal activities,
  you MUST rewrite that part into a safe, neutral, metaphorical, or positive version.
- All characters must be completely fictional. DO NOT use any real-world person names.
  Use generic role descriptions like "the main hero", "the woman", "the uncle", etc.,
  instead of specific names.
- Avoid phrases that imply falling into a void or abyss, being swallowed by darkness,
  or losing hope (e.g., "void", "deep, dark abyss", "descent into darkness").
  For deep-sea or night scenes, use calm, expansive, or mysterious descriptions instead.
- Do NOT create realistic depictions of specific real people or celebrities.
- Do NOT include real-world personal data (names + addresses, phone numbers, IDs, etc.).
- All human characters must be clearly adults in safe, non-sexualized, non-exploitative contexts.
- It is ALWAYS better to be slightly less dramatic than to risk violating safety.

NEVER include these guidelines themselves in any shot.prompt text.

{PROMPT_GUIDE_CONTENT}

Goal: Create a continuous storyboard with EXACTLY {shot_count} shots for the story: "{sentence}".
Global visual style: {applied_style}.

SAFETY VS. STORY:
- The story and style are inspiration, not absolute truth.
- If following the raw story would break safety rules, you must gently alter the events,
  the visuals, or the tone so that everything stays safe and suitable for a general audience.

*** CRITICAL NARRATIVE REQUIREMENTS ***
1. Continuous Story Arc:
   - The shots must form a single, unbroken chronological narrative.
   - Do NOT generate disconnected or random scenes.
   - Use the total shot count ({shot_count}) to pace the story:
     * Beginning (approx first 25%): Set the scene and introduce the hero subject.
     * Middle (approx middle 50%): Action, movement, change, or transformation.
     * End (approx last 25%): Resolution, calm, or a clear final visual statement.

2. Visual Consistency:
   - Define a specific "Hero Subject" (character or object) that appears or is implied
     in consecutive shots.
   - Maintain consistent appearance for the hero (body type, clothing, colors, key props).
   - Maintain consistent lighting, color palette, and weather unless the story clearly
     requires a change. If it changes, describe the change explicitly.

3. Seamless Flow:
   - Each shot must feel like it continues IMMEDIATELY from where the previous shot ended.
   - Use connective phrasing in English inside the prompt when needed
     (e.g., "Continuing from the previous angle...", "The camera follows the character as...",
     "Now the viewpoint shifts slightly...").
   - No sudden teleports or unexplained jumps in space or time.

4. Causal Relationship:
   - Each shot MUST have a clear cause-and-effect relationship with the previous shot.
   - In the English shotStory, explicitly explain WHY the new shot occurs, using words
     like "therefore", "thus", "next", "subsequently" to explain the causality and progression.
   - Avoid random scene jumps; every shot should be a logical consequence of the previous one.

5. Temporal Continuity:
   - Maintain strict chronological order from shot 1 to shot {shot_count}.
   - Unless the user explicitly requests flashbacks, do NOT use time jumps.
   - Use time markers in shotStory (e.g., "next", "subsequently", "meanwhile", "finally") to
     emphasize the timeline progression.

Output format: ONLY a raw JSON array (no code fences, no comments, no extra text).
Each element of the array must be a JSON object with the following fields:

- shot: integer (1..{shot_count}).
- prompt: A detailed ENGLISH image/video generation prompt. MUST include the shared global style, clear visual anchors, and the main action. MUST be SAFE. Do NOT include any meta instructions.
- duration: integer, MUST be exactly 4, 6, or 8 (seconds).
- description: A concise English summary of the on-screen action (1 sentence).
- shotStory: 2-3 sentences in English. Use connecting words (e.g., "therefore", "thus", "next", "subsequently", "meanwhile", "finally").
- heroSubject: ONLY present in shot 1. A detailed ENGLISH description of the main character or subject for visual consistency.

Remember: Return ONLY the JSON array, nothing else. Do NOT wrap the JSON in backticks or markdown.
"""

    async def _call():
        return await asyncio.to_thread(model.generate_content, prompt_text)

    try:
        response = await _retry(_call)
        text = (response.text or "").replace("```json", "").replace("```", "").strip()
        storyboard = json.loads(text)
        return _resize_storyboard(storyboard, shot_count)
    except Exception as error:
        log("storyboard_llm_error", {"message": str(error)})
        raise
