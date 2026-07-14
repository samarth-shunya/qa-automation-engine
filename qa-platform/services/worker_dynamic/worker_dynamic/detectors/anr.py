"""Logcat ANR detector — Application Not Responding parser (MASTERPLAN §11).

Parses "ANR in <process>" lines from logcat. ANRs are HIGH severity because they
block the user but don't crash the process (unlike FATAL EXCEPTION → CRITICAL).
"""

from __future__ import annotations

import re

_ANR_RE = re.compile(r"ANR in (?P<process>[\w.]+)")


def detect(logcat: str) -> list[dict]:
    findings = []
    seen: set[str] = set()
    for m in _ANR_RE.finditer(logcat):
        process = m.group("process")
        if process in seen:
            continue
        seen.add(process)
        findings.append(
            {
                "type": "anr",
                "severity": "HIGH",
                "title": f"ANR in {process}",
                "root_cause": f"Application Not Responding in process '{process}'.",
                "repro_steps": [
                    "Run the app",
                    "Perform the flow that triggered the ANR",
                    "Observe the 'App not responding' dialog",
                ],
                "suggested_fix": (
                    "Profile the main thread. Move any disk I/O, network calls, or heavy "
                    "computation off the UI thread (use coroutines or Executors)."
                ),
            }
        )
    return findings
