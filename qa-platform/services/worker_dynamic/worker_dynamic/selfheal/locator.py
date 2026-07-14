"""Self-healing locator chain (MASTERPLAN §10, Phase 2).

Chain: Redis cache → UIAutomator a11y tree → Tesseract OCR → Gemini Vision LLM.

Each step is more expensive than the last. A successful hit at any level is
written back to the Redis cache (7-day TTL) so the NEXT run is free.

Usage:
    from worker_dynamic.selfheal.locator import heal_tap
    healed, coords = heal_tap("Login", package="com.example.app")
    if healed and coords:
        adb.tap_xy(*coords)
"""

from __future__ import annotations

import logging

import redis
from qa_core.settings import get_settings

from worker_dynamic import adb
from worker_dynamic.selfheal import a11y, ocr, vision

logger = logging.getLogger(__name__)

_CACHE_TTL_S = 86_400 * 7  # 7 days


def _redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True)


def _cache_key(package: str, target: str) -> str:
    slug = target.lower().replace(" ", "_")
    return f"heal:{package}:{slug}"


def _get_cached(package: str, target: str) -> tuple[int, int] | None:
    try:
        raw = _redis().get(_cache_key(package, target))
        if raw:
            val = raw if isinstance(raw, str) else raw.decode()
            x_str, y_str = val.split(",", 1)
            return int(x_str), int(y_str)
    except Exception:
        pass
    return None


def _set_cached(package: str, target: str, x: int, y: int) -> None:
    try:
        _redis().setex(_cache_key(package, target), _CACHE_TTL_S, f"{x},{y}")
    except Exception:
        pass


def heal_tap(
    target: str,
    package: str,
    serial: str | None = None,
) -> tuple[bool, tuple[int, int] | None]:
    """Try to locate `target` element and return its center coordinates.

    Returns (healed, (x, y)) — healed=False means all strategies failed.
    The caller should:
      1. Call adb.tap_xy(*coords) if healed is True.
      2. Report the step as healed in the StepPayload (healed=True).
    """
    # ── 1. Cache ─────────────────────────────────────────────────────────────
    cached = _get_cached(package, target)
    if cached:
        logger.info("selfheal: cache hit '%s' → %s", target, cached)
        return True, cached

    # ── 2. UIAutomator a11y tree ──────────────────────────────────────────────
    try:
        xml_str = adb.dump_ui_xml()
        coords = a11y.find_element(xml_str, target)
        if coords:
            logger.info("selfheal: a11y matched '%s' → %s", target, coords)
            _set_cached(package, target, *coords)
            return True, coords
    except Exception as exc:
        logger.warning("selfheal: a11y failed: %s", exc)

    # ── 3. OCR ────────────────────────────────────────────────────────────────
    try:
        screenshot_bytes = adb.screenshot()
        coords = ocr.find_text(screenshot_bytes, target)
        if coords:
            logger.info("selfheal: OCR matched '%s' → %s", target, coords)
            _set_cached(package, target, *coords)
            return True, coords
    except Exception as exc:
        logger.warning("selfheal: OCR failed: %s", exc)
        screenshot_bytes = None  # avoid a second screenshot call below

    # ── 4. Vision LLM (last resort) ───────────────────────────────────────────
    try:
        if screenshot_bytes is None:
            screenshot_bytes = adb.screenshot()
        coords = vision.find_element(screenshot_bytes, target)
        if coords:
            logger.info("selfheal: vision matched '%s' → %s", target, coords)
            _set_cached(package, target, *coords)
            return True, coords
    except Exception as exc:
        logger.warning("selfheal: vision failed: %s", exc)

    logger.warning("selfheal: all strategies exhausted for '%s'", target)
    return False, None
