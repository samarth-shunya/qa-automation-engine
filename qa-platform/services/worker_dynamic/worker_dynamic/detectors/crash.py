"""Logcat crash detector — FATAL EXCEPTION parser (MASTERPLAN §11).

Scans logcat for Android's FATAL EXCEPTION tag and extracts the exception class
and message. Each distinct app crash becomes a CRITICAL finding.

Two guards keep emulator/system instability out of the findings:
  • System-death noise (DeadSystemException "the system died", binder
    DeadObjectException) is NOT an app defect — on a resource-constrained
    emulator the system_server can die and take apps down with it. Filtered out.
  • When the app-under-test's package is known, only crashes in that app's
    process are reported; crashes in other apps or system processes are ignored.
"""

from __future__ import annotations

import re

_FATAL_RE = re.compile(
    r"FATAL EXCEPTION[^\n]*\n"
    r"(?:[^\n]*Process:\s*(?P<process>[^\s,]+)[^\n]*\n)?"
    r"[^\n]*?(?P<exception>[A-Za-z][\w.$]*(?:Exception|Error)[^\n]*)",
    re.MULTILINE,
)

# Signatures that mean the emulator/system died, not that the app has a bug.
_SYSTEM_NOISE = re.compile(
    r"DeadSystemException|DeadObjectException|the system died",
    re.IGNORECASE,
)


def detect(logcat: str, package_name: str | None = None) -> list[dict]:
    findings = []
    seen: set[str] = set()
    for m in _FATAL_RE.finditer(logcat):
        exc = m.group("exception").strip()[:200]
        process = (m.group("process") or "").strip()

        # Emulator/system-death noise is not an app defect — skip it.
        if _SYSTEM_NOISE.search(exc):
            continue
        # If we know the app under test, only report crashes in its process.
        if package_name and process and package_name not in process:
            continue
        if exc in seen:
            continue
        seen.add(exc)
        findings.append(
            {
                "type": "crash",
                "severity": "CRITICAL",
                "title": f"Fatal crash: {exc[:80]}",
                "root_cause": exc,
                "repro_steps": ["Run the app", "Trigger the failing flow"],
                "suggested_fix": "Check the full stack trace in logcat to identify the crash site.",
            }
        )
    return findings
