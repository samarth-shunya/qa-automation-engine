"""Gherkin (.feature) parser — regex-based, no external deps.

Supported keywords:
  Feature: → suite name
  Scenario: / Scenario Outline: → test case title
  Given / When / Then / And / But → step
  # comment lines are skipped

Step → StepAction mapping:
  "tap on X" / "click X"           → tap, target=X
  "enter X in Y" / "type X in Y"   → input, target=Y, value=X
  "see X" / "should see X"         → assert_visible, target=X
  "scroll"                          → scroll
  "press back"                      → back
  "wait N" / "wait N seconds"       → wait, value=N*1000 (ms)
  everything else                   → tap, target=full text (best-effort)
"""

from __future__ import annotations

import re

_STEP_KW = re.compile(r"^\s*(Given|When|Then|And|But)\s+", re.IGNORECASE)
_SCENARIO = re.compile(r"^\s*Scenario(?:\s+Outline)?:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_FEATURE = re.compile(r"^\s*Feature:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_QUOTED = re.compile(r'"([^"]+)"')
# Per-scenario login pre-state via a tag (Phase F3). 'auto' is the default → omit.
_LOGIN_MODES = {"fresh", "current", "recipe"}


def parse_gherkin(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    warnings: list[str] = []

    suite = "functional"
    feature_match = _FEATURE.search(text)
    if feature_match:
        suite = _slugify(feature_match.group(1).strip())

    cases: list[dict] = []
    current: dict | None = None
    pending_setup: dict | None = None   # from @fresh / @current / @recipe tags

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            continue

        # Gherkin tags (e.g. "@fresh @smoke") above a Scenario. @fresh/@current/
        # @recipe (or @login_state:fresh) set the scenario's login pre-state (F3).
        if stripped.startswith("@"):
            for tag in stripped.split():
                if not tag.startswith("@"):
                    continue
                mode = tag[1:].lower()
                if mode.startswith("login_state:"):
                    mode = mode.split(":", 1)[1]
                if mode in _LOGIN_MODES:
                    pending_setup = {"mode": mode}
            continue

        scenario_m = re.match(r"^\s*Scenario(?:\s+Outline)?:\s*(.+)$", line, re.IGNORECASE)
        if scenario_m:
            current = {"title": scenario_m.group(1).strip(), "suite": suite,
                       "steps": [], "priority": 3, "rationale": "", "setup": pending_setup}
            pending_setup = None
            cases.append(current)
            continue

        if current is not None and _STEP_KW.match(line):
            step_text = _STEP_KW.sub("", line).strip()
            step = _map_step(step_text, warnings)
            current["steps"].append(step)

    return cases, warnings


def _map_step(text: str, warnings: list[str]) -> dict:
    # Strip leading "I " so both "tap on X" and "I tap on X" match the same patterns.
    stripped = re.sub(r"^I\s+", "", text, flags=re.IGNORECASE).strip()
    lower = stripped.lower()

    # launch / open app / reopen  ("open the app", "launch app", "start the app"…)
    if re.match(r"(?:launch|open|start|relaunch|re-?open)\s+(?:the\s+)?app\b|open app|reopen|install apk|restart app|restart device", lower):
        return {"action": "launch", "target": None, "value": None, "oracle": None}

    # close / force stop / back
    if re.match(r"close app|force stop|press back|go back|navigate back|press device back", lower):
        return {"action": "back", "target": None, "value": None, "oracle": None}

    # "immediately tap X" / "quickly tap X" — strip adverb then treat as tap
    m = re.match(r"(?:immediately|quickly|directly)\s+(tap|click)\s+(.+)", lower)
    if m:
        target = _extract_target(re.sub(r"(?:immediately|quickly|directly)\s+", "", stripped, count=1, flags=re.IGNORECASE))
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # single-word or known action words that are clearly UI taps
    if lower in {"continue", "confirm", "submit", "save", "cancel", "ok", "done", "next", "back"}:
        return {"action": "tap", "target": stripped, "value": None, "oracle": None}

    # tap / click
    if re.match(r"tap on |click on |tap |click ", lower):
        target = _extract_target(stripped)
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # enter/type with "in" clause: enter "X" in "Y"
    m = re.match(r'(?:enter|type|input)\s+"([^"]+)"\s+in\s+"([^"]+)"', stripped, re.IGNORECASE)
    if m:
        return {"action": "input", "target": m.group(2), "value": m.group(1), "oracle": None}

    # enter/type bare: "Enter mobile number" / "Enter OTP" / "Enter 9 digits"
    m = re.match(r"(?:enter|type|input|paste)\s+(.+)", lower)
    if m:
        target = _extract_target(stripped)
        return {"action": "input", "target": target, "value": None, "oracle": None}

    # open/navigate to a screen: "Open menu", "Open Wallet"
    m = re.match(r"(?:open|navigate to|go to)\s+(.+)", lower)
    if m:
        target = m.group(1).strip()
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # select / choose / grant / deny / allow / attempt / retry
    m = re.match(r"(?:select|choose|grant|deny|allow|attempt|retry|confirm)\s+(.+)", lower)
    if m:
        target = m.group(1).strip()
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # "Leave X blank" → tap the field (best-effort)
    m = re.match(r"leave\s+(.+?)\s+blank", lower)
    if m:
        target = m.group(1).strip()
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # "Fill X" / "Edit X" / "Change X" / "Review X" → tap
    m = re.match(r"(?:fill|edit|change|review)\s+(.+)", lower)
    if m:
        target = m.group(1).strip()
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # "Search X" → input
    m = re.match(r"search\s+(.+)", lower)
    if m:
        target = m.group(1).strip()
        return {"action": "input", "target": target, "value": None, "oracle": None}

    # assert visible ("should see X", "see X", "verify X", "check X")
    if re.match(r"(?:should\s+)?see |verify |assert |check ", lower):
        target = _extract_target(stripped)
        return {"action": "assert_visible", "target": target, "value": None, "oracle": None}

    # scroll
    if lower.startswith("scroll"):
        direction = "DOWN" if "down" in lower else "UP"
        return {"action": "scroll", "target": None, "value": direction, "oracle": None}

    # wait
    m = re.match(r"wait\s+(\d+)", lower)
    if m:
        ms = int(m.group(1)) * 1000
        return {"action": "wait", "target": None, "value": str(ms), "oracle": None}

    # fallback — use original `text` in the warning so the user sees the full step text
    warnings.append(f"Unmapped step '{text[:60]}' — defaulting to tap")
    return {"action": "tap", "target": stripped, "value": None, "oracle": None}


def _extract_target(text: str) -> str:
    quoted = _QUOTED.findall(text)
    if quoted:
        return quoted[-1]
    # strip leading verb
    parts = text.split(None, 1)
    return parts[1] if len(parts) > 1 else text


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "functional"
