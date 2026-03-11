"""Image generation via Gemini. Mirrors backend imageGenService.js."""
import base64
import urllib.parse

import google.generativeai as genai

from src.config import GEMINI_API_KEY, GEMINI_IMAGE_MODEL, GEMINI_IMAGE_STYLE


def generate_image(
    prompt: str,
    previous_style_hint: str = "",
    style_override: str | None = None,
    reference_image_base64: str | None = None,
    hero_subject: str = "",
) -> str:
    """Generate a single storyboard frame image. Returns data URL or placeholder URL."""
    if not GEMINI_API_KEY or not GEMINI_API_KEY.strip() or GEMINI_API_KEY.startswith("your_"):
        encoded = urllib.parse.quote((prompt[:50] + "..."))
        return f"https://placehold.co/600x400/222/FFF?text={encoded}"

    applied_style = (style_override or "").strip() or GEMINI_IMAGE_STYLE
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(GEMINI_IMAGE_MODEL)

    hero_instruction = f"CRITICAL - Main Character Description (MUST match exactly): {hero_subject}." if hero_subject else ""
    style_glue = (
        f'Maintain exact style continuity with previous shot: "{previous_style_hint}".'
        if previous_style_hint
        else "Establish the base look; following shots must keep this style."
    )
    image_prompt = f"""
Role: Cinematic frame artist.
Goal: Render a single storyboard frame that matches the shared style and camera feel.
{hero_instruction}
Style: {applied_style}.
Continuity: {style_glue}
Frame description: {prompt}.
Constraints: no text, no captions, 16:9, high fidelity. The main character MUST look identical to the reference image if provided.
"""

    parts = []
    if reference_image_base64:
        parts.append({
            "inline_data": {"mime_type": "image/png", "data": reference_image_base64},
        })
        parts.append({
            "text": "Reference image above shows the main character. Generate a new image where this SAME character (identical appearance, clothing, colors) performs the action described below:\n\n" + image_prompt,
        })
    else:
        parts.append({"text": image_prompt})

    try:
        response = model.generate_content(
            parts,
            generation_config=genai.GenerationConfig(
                response_mime_type=None,
                response_modalities=["TEXT", "IMAGE"],
            ),
        )
        # Gemini Python SDK may return response with parts
        if response.candidates:
            for part in response.candidates[0].content.parts:
                if hasattr(part, "inline_data") and part.inline_data:
                    mime = part.inline_data.mime_type or "image/png"
                    data_b64 = base64.b64encode(part.inline_data.data).decode("ascii")
                    return f"data:{mime};base64,{data_b64}"
    except Exception as e:
        print("Error generating image with Gemini:", e)
    encoded = urllib.parse.quote((prompt[:50] + "..."))
    return f"https://placehold.co/600x400/222/FFF?text={encoded}"
