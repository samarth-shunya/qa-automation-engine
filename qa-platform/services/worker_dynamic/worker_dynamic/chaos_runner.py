"""Edge and chaos test scenarios (MASTERPLAN Phase 2).

Runs hardware-level destructive scenarios against an already-installed and
launched app. Each scenario applies a stressor via ADB, waits briefly for the
app to react, then dumps logcat for crash / ANR detection.

Called from tasks.py after the smoke suite completes, so the app is already
running. All scenarios are best-effort — a failure in the ADB command does not
fail the run, it is logged and skipped.
"""

from __future__ import annotations

import logging
import time

from worker_dynamic import adb
from worker_dynamic.detectors import anr as anr_detector
from worker_dynamic.detectors import crash as crash_detector

logger = logging.getLogger(__name__)


def _detect(logcat: str) -> list[dict]:
    return crash_detector.detect(logcat) + anr_detector.detect(logcat)


def run_airplane_mode(package: str) -> list[dict]:
    """Toggle airplane mode on → off. Checks for crash/ANR after enabling."""
    try:
        adb.clear_logcat()
        adb.set_airplane_mode(True)
        time.sleep(2)
        logcat = adb.logcat_dump()
        findings = _detect(logcat)
        adb.set_airplane_mode(False)
        time.sleep(1)
        return _tag(findings, "chaos:airplane_mode")
    except Exception as exc:
        logger.warning("chaos: airplane_mode failed: %s", exc)
        return []


def run_rotation(package: str) -> list[dict]:
    """Rotate to landscape and back. Checks for crash/ANR on orientation change."""
    try:
        adb.clear_logcat()
        adb.disable_auto_rotate()
        adb.set_orientation(1)   # landscape
        time.sleep(2)
        logcat = adb.logcat_dump()
        findings = _detect(logcat)
        adb.set_orientation(0)   # portrait
        time.sleep(1)
        return _tag(findings, "chaos:rotation")
    except Exception as exc:
        logger.warning("chaos: rotation failed: %s", exc)
        return []


def run_background_foreground(package: str, activity: str) -> list[dict]:
    """Send app to background (HOME) then bring it back. Checks for crash/ANR."""
    try:
        adb.clear_logcat()
        adb.press_home()
        time.sleep(3)
        adb.launch(package, activity)
        time.sleep(2)
        logcat = adb.logcat_dump()
        return _tag(_detect(logcat), "chaos:bg_fg")
    except Exception as exc:
        logger.warning("chaos: bg/fg failed: %s", exc)
        return []


def run_low_memory(package: str) -> list[dict]:
    """Send TRIM_MEMORY_RUNNING_CRITICAL. Checks for crash/ANR."""
    try:
        adb.clear_logcat()
        adb.trim_memory(package)
        time.sleep(2)
        logcat = adb.logcat_dump()
        return _tag(_detect(logcat), "chaos:low_memory")
    except Exception as exc:
        logger.warning("chaos: low_memory failed: %s", exc)
        return []


def run_all(package: str, launchable: str) -> list[dict]:
    """Run all four chaos scenarios and return the combined findings list."""
    results: list[dict] = []
    results += run_airplane_mode(package)
    results += run_rotation(package)
    results += run_background_foreground(package, launchable)
    results += run_low_memory(package)
    return results


def _tag(findings: list[dict], scenario: str) -> list[dict]:
    """Annotate findings with the scenario that produced them."""
    for f in findings:
        title = f.get("title", "")
        f["title"] = f"[{scenario}] {title}"
        steps: list[str] = f.get("repro_steps", [])
        f["repro_steps"] = [f"Scenario: {scenario}"] + steps
    return findings
