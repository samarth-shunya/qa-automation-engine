"""Natural language parser — uses Gemini structured output.

Input: blocks of plain English separated by double newlines.
Each block = one test case. Gemini converts it to structured steps.

One Gemini call per file (all blocks in a single prompt). Falls back to a
single best-effort step (tap first line) if Gemini is unavailable.
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a mobile app test-case parser.
Convert the following plain-English test case descriptions into structured JSON.

Output a JSON array. Each element must have:
  "title": string (short name for this test case)
  "suite": one of "smoke" | "functional" | "edge" | "a11y" | "chaos"
  "steps": array of {action, target, value} where action is one of:
     launch, tap, input, swipe, back, wait, assert_visible, scroll
  "priority": integer 1-5 (1=highest)

Only output valid JSON. No prose, no markdown fences."""


def parse_nl(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8", errors="replace").strip()
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if not blocks:
        return [], ["File is empty"]

    # qa_ai.client exposes module-level functions, not a class.
    # generate_json() returns LLMResult(text, prompt_tokens, output_tokens, cost_cents).
    try:
        from qa_ai.client import generate_json
    except Exception as exc:
        logger.warning("nl_parser: Gemini unavailable: %s", exc)
        return _fallback(blocks), [
            "Gemini API unavailable — each paragraph treated as a single tap step"
        ]

    combined = "\n\n---\n\n".join(blocks)
    prompt = f"{_SYSTEM_PROMPT}\n\n{combined}"

    try:
        result = generate_json(prompt)
        parsed = json.loads(result.text)
        if not isinstance(parsed, list):
            raise ValueError("Expected JSON array")
        cases = []
        for item in parsed:
            cases.append({
                "title": str(item.get("title", "Untitled")).strip(),
                "suite": str(item.get("suite", "functional")).strip(),
                "steps": [_norm_step(s) for s in item.get("steps", [])],
                "priority": int(item.get("priority", 3)),
                "rationale": "",
            })
        return cases, []
    except Exception as exc:
        logger.warning("nl_parser: Gemini parse error: %s", exc)
        return _fallback(blocks), [f"AI parse failed ({exc}) — falling back to best-effort"]


def _fallback(blocks: list[str]) -> list[dict]:
    cases = []
    for block in blocks:
        first_line = block.splitlines()[0][:80]
        cases.append({
            "title": first_line,
            "suite": "functional",
            "steps": [{"action": "tap", "target": first_line, "value": None, "oracle": None}],
            "priority": 3,
            "rationale": "",
        })
    return cases


def _norm_step(s: dict) -> dict:
    return {
        "action": str(s.get("action", "tap")).lower(),
        "target": s.get("target") or None,
        "value": str(s["value"]) if s.get("value") is not None else None,
        "oracle": s.get("oracle") or None,
    }
