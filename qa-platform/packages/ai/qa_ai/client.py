"""Gemini client with structured-output helper + cost tracking.

Forces JSON conforming to a Pydantic schema (MASTERPLAN §10). Bad JSON is rejected
by the caller and regenerated with a stricter prompt. Token usage maps to cost_cents.
"""

from __future__ import annotations

import json
import logging
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from qa_core.settings import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Gemini 1.5 Flash approximate pricing (USD per 1M tokens). Update as pricing changes.
# Kept conservative; cost_cents is a tracking signal, not billing-grade.
_PROMPT_USD_PER_MTOK = 0.075
_OUTPUT_USD_PER_MTOK = 0.30


class LLMResult(BaseModel):
    text: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    cost_cents: int = 0


def _estimate_cost_cents(prompt_tokens: int, output_tokens: int) -> int:
    usd = (
        prompt_tokens / 1_000_000 * _PROMPT_USD_PER_MTOK
        + output_tokens / 1_000_000 * _OUTPUT_USD_PER_MTOK
    )
    return max(0, round(usd * 100))


def generate_json(prompt: str, *, system: str | None = None) -> LLMResult:
    """Call Gemini in JSON mode. Returns raw text + token accounting."""
    from google import genai
    from google.genai import types

    settings = get_settings()
    client = genai.Client(api_key=settings.gemini_api_key)

    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        system_instruction=system,
    )
    resp = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=config,
    )

    usage = getattr(resp, "usage_metadata", None)
    p_tok = getattr(usage, "prompt_token_count", 0) if usage else 0
    o_tok = getattr(usage, "candidates_token_count", 0) if usage else 0
    return LLMResult(
        text=resp.text or "",
        prompt_tokens=p_tok,
        output_tokens=o_tok,
        cost_cents=_estimate_cost_cents(p_tok, o_tok),
    )


def generate_model(prompt: str, schema: type[T], *, system: str | None = None) -> tuple[T, int]:
    """Generate and validate against a Pydantic schema. Returns (model, cost_cents).

    Raises ValidationError / json.JSONDecodeError so the caller can retry stricter.
    """
    result = generate_json(prompt, system=system)
    try:
        data = json.loads(result.text)
        return schema.model_validate(data), result.cost_cents
    except (json.JSONDecodeError, ValidationError):
        logger.warning("LLM returned non-conforming JSON for %s", schema.__name__)
        raise
