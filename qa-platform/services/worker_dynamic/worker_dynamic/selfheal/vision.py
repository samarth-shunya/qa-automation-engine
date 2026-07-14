"""Gemini Vision LLM fallback for self-healing locator (Phase 2, step 3 — last resort).

Cost control: this is called ONLY after a11y tree and OCR have both failed.
Uses Gemini Flash (cheap) with a tight response format to minimise token spend.
Coordinates are cached by the caller (locator.py) so subsequent runs are free.
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)


def find_element(screenshot_bytes: bytes, target: str) -> tuple[int, int] | None:
    """Ask Gemini to locate `target` in the screenshot.

    Returns (center_x, center_y) or None.
    Requires: GEMINI_API_KEY set (via settings.gemini_api_key).
    Skips silently if the key is missing or the API call fails.
    """
    try:
        from google import genai
        from google.genai import types
        from qa_core.settings import get_settings

        settings = get_settings()
        if not settings.gemini_api_key:
            return None

        client = genai.Client(api_key=settings.gemini_api_key)
        prompt = (
            f"This is an Android app screenshot. Find the UI element labeled '{target}'. "
            "Reply with ONLY a JSON object: {\"x\": <int>, \"y\": <int>} "
            "where x and y are the center pixel coordinates of that element. "
            f"If '{target}' is not visible, reply with {{\"x\": null, \"y\": null}}."
        )

        img_part = types.Part.from_bytes(data=screenshot_bytes, mime_type="image/png")
        content = types.Content(
            parts=[types.Part.from_text(text=prompt), img_part],
            role="user",
        )
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=content,
        )

        return _parse_coords(response.text or "")
    except Exception as exc:
        logger.warning("vision.find_element failed for '%s': %s", target, exc)
        return None


def _parse_coords(text: str) -> tuple[int, int] | None:
    match = re.search(r"\{[^}]+\}", text)
    if not match:
        return None
    try:
        data = json.loads(match.group())
        x, y = data.get("x"), data.get("y")
        if x is not None and y is not None:
            return int(x), int(y)
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return None
