"""Gemini Vision — infer assertVisible targets from emulator screenshots.

Called once per test case during AI Vision calibration. Sends the screenshot +
test metadata to Gemini Flash and asks it to identify the text string that would
confirm the test succeeded. Returns None when the screen is ambiguous.
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel

from qa_core.settings import get_settings

logger = logging.getLogger(__name__)

_SYSTEM = (
    "You are a mobile QA automation expert. "
    "You receive screenshots of an Android app and identify UI assertions."
)

_PROMPT_TMPL = """\
A test case was just executed on an Android emulator. Here is what the test was trying to do:

Test title: {title}

Steps that were executed:
{steps}

The image attached is a screenshot taken immediately after the test completed.

Your task: identify the SINGLE text string that is visible on the screenshot that best confirms this test SUCCEEDED.

Rules:
- The text must be LITERALLY visible in the screenshot — do not guess
- Prefer short strings (1–5 words) over long sentences
- If the success state is ambiguous (e.g. the screen didn't visibly change), set assertion_text to null
- Do not include punctuation or special characters

Respond with valid JSON only:
{{
  "assertion_text": "<text visible on screen>" or null,
  "confidence": "high" | "medium" | "low",
  "reasoning": "<one sentence explaining your choice>"
}}
"""


class VisionResult(BaseModel):
    assertion_text: str | None
    confidence: str = "medium"
    reasoning: str = ""


def infer_assertion(image_bytes: bytes, title: str, steps: list[str]) -> VisionResult:
    """Call Gemini Vision and return the inferred assertion for one test case.

    Returns VisionResult with assertion_text=None when no clear assertion can be inferred.
    Never raises — on any error it returns a low-confidence null result.
    """
    from google import genai
    from google.genai import types

    settings = get_settings()
    if not settings.gemini_api_key:
        logger.warning("vision: GEMINI_API_KEY not set — returning null assertion")
        return VisionResult(assertion_text=None, confidence="low", reasoning="API key not configured")

    steps_text = "\n".join(f"  {i + 1}. {s}" for i, s in enumerate(steps))
    prompt = _PROMPT_TMPL.format(title=title, steps=steps_text or "  (no steps recorded)")

    client = genai.Client(api_key=settings.gemini_api_key)

    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=[
                    types.Content(
                        parts=[
                            types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                            types.Part.from_text(text=prompt),
                        ]
                    )
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    system_instruction=_SYSTEM,
                ),
            )
            data = json.loads(resp.text or "{}")
            return VisionResult(
                assertion_text=data.get("assertion_text"),
                confidence=data.get("confidence", "medium"),
                reasoning=data.get("reasoning", ""),
            )
        except Exception as exc:
            err_str = str(exc)
            if "429" in err_str or "503" in err_str or "RESOURCE_EXHAUSTED" in err_str or "UNAVAILABLE" in err_str:
                wait = 60 * (attempt + 1)
                logger.warning("vision: rate limited for '%s', waiting %ds (attempt %d/3)", title, wait, attempt + 1)
                import time as _time
                _time.sleep(wait)
                continue
            logger.warning("vision: inference failed for '%s': %s", title, exc)
            return VisionResult(assertion_text=None, confidence="low", reasoning=f"inference error: {exc}")

    return VisionResult(assertion_text=None, confidence="low", reasoning="rate limited after 3 retries")
