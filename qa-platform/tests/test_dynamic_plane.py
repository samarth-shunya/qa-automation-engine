"""Unit tests for the v0.2 dynamic plane (no device required).

Covers:
- crash detector: FATAL EXCEPTION extraction, deduplication
- ANR detector: ANR line parsing, deduplication
- maestro_runner: flow YAML generation from TestStep dicts
"""

from __future__ import annotations

import yaml
from qa_shared.enums import StepAction
from worker_dynamic import maestro_runner
from worker_dynamic.detectors import anr as anr_detector
from worker_dynamic.detectors import crash as crash_detector

# ── Crash detector ────────────────────────────────────────────────────────────

LOGCAT_ONE_CRASH = """\
E AndroidRuntime: FATAL EXCEPTION: main
E AndroidRuntime: Process: com.example.app, PID: 12345
E AndroidRuntime: java.lang.RuntimeException: Unable to start activity
E AndroidRuntime: java.lang.NullPointerException: null
"""

LOGCAT_TWO_CRASHES = """\
E AndroidRuntime: FATAL EXCEPTION: main
E AndroidRuntime: Process: com.example.app, PID: 1
E AndroidRuntime: java.lang.NullPointerException: bad ref

E AndroidRuntime: FATAL EXCEPTION: thread-pool-1
E AndroidRuntime: Process: com.example.app, PID: 1
E AndroidRuntime: java.lang.IllegalStateException: closed
"""

LOGCAT_DUPLICATE_CRASH = """\
E AndroidRuntime: FATAL EXCEPTION: main
E AndroidRuntime: java.lang.NullPointerException: x

E AndroidRuntime: FATAL EXCEPTION: main
E AndroidRuntime: java.lang.NullPointerException: x
"""


def test_crash_detector_single():
    findings = crash_detector.detect(LOGCAT_ONE_CRASH)
    assert len(findings) == 1
    f = findings[0]
    assert f["severity"] == "CRITICAL"
    assert f["type"] == "crash"
    assert "NullPointerException" in f["title"] or "RuntimeException" in f["title"]


def test_crash_detector_two_distinct():
    findings = crash_detector.detect(LOGCAT_TWO_CRASHES)
    assert len(findings) == 2
    types = {f["title"] for f in findings}
    assert any("NullPointerException" in t for t in types)
    assert any("IllegalStateException" in t for t in types)


def test_crash_detector_deduplication():
    findings = crash_detector.detect(LOGCAT_DUPLICATE_CRASH)
    assert len(findings) == 1


def test_crash_detector_clean_log():
    findings = crash_detector.detect("I tag: everything is fine\nD tag: ok\n")
    assert findings == []


# ── ANR detector ─────────────────────────────────────────────────────────────

LOGCAT_ANR = """\
E ActivityManager: ANR in com.example.app
E ActivityManager: Reason: Input dispatching timed out
"""

LOGCAT_TWO_ANRS = """\
E ActivityManager: ANR in com.example.app
E ActivityManager: ANR in com.other.service
"""

LOGCAT_DUPLICATE_ANR = """\
E ActivityManager: ANR in com.example.app
E ActivityManager: ANR in com.example.app
"""


def test_anr_detector_single():
    findings = anr_detector.detect(LOGCAT_ANR)
    assert len(findings) == 1
    f = findings[0]
    assert f["severity"] == "HIGH"
    assert f["type"] == "anr"
    assert "com.example.app" in f["title"]


def test_anr_detector_two_distinct():
    findings = anr_detector.detect(LOGCAT_TWO_ANRS)
    assert len(findings) == 2


def test_anr_detector_deduplication():
    findings = anr_detector.detect(LOGCAT_DUPLICATE_ANR)
    assert len(findings) == 1


def test_anr_detector_clean_log():
    findings = anr_detector.detect("D am: started\n")
    assert findings == []


# ── Maestro flow generation ───────────────────────────────────────────────────

def _parse(yaml_str: str) -> list[dict]:
    """Strip the header line and parse the YAML body."""
    lines = yaml_str.split("\n")
    body = "\n".join(ln for ln in lines if not ln.startswith("appId:") and ln != "---")
    return yaml.safe_load(body) or []


def test_maestro_launch_step():
    steps = [{"action": StepAction.LAUNCH, "target": "com.example.app", "value": ""}]
    flow = maestro_runner.generate_flow("com.example.app", steps)
    assert "appId: com.example.app" in flow
    cmds = _parse(flow)
    assert any("launchApp" in cmd for cmd in cmds)


def test_maestro_tap_step():
    steps = [{"action": StepAction.TAP, "target": "Login", "value": ""}]
    flow = maestro_runner.generate_flow("com.example.app", steps)
    cmds = _parse(flow)
    assert any("tapOn" in cmd for cmd in cmds)
    tap_cmd = next(c for c in cmds if "tapOn" in c)
    assert tap_cmd["tapOn"]["text"] == "Login"


def test_maestro_input_step():
    steps = [{"action": StepAction.INPUT, "target": "", "value": "hello@test.com"}]
    flow = maestro_runner.generate_flow("com.example.app", steps)
    cmds = _parse(flow)
    assert any("inputText" in cmd for cmd in cmds)


def test_maestro_back_step():
    steps = [{"action": StepAction.BACK, "target": "", "value": ""}]
    flow = maestro_runner.generate_flow("com.example.app", steps)
    cmds = _parse(flow)
    assert any("pressKey" in cmd for cmd in cmds)


def test_maestro_wait_step():
    # A WAIT >= 500ms becomes a waitForAnimationToEnd; shorter waits are skipped
    # (handled by time.sleep() in the self-heal fallback). reset_state prepends
    # stopApp + launchApp.
    steps = [{"action": StepAction.WAIT, "target": "", "value": "2000"}]
    flow = maestro_runner.generate_flow("com.example.app", steps)
    cmds = _parse(flow)
    assert any("waitForAnimationToEnd" in c for c in cmds)
    assert any("launchApp" in c for c in cmds)


def test_maestro_empty_steps_fallback():
    """Empty step list → single launchApp fallback so the flow is never empty."""
    flow = maestro_runner.generate_flow("com.example.app", [])
    cmds = _parse(flow)
    assert len(cmds) >= 1
    assert any("launchApp" in cmd for cmd in cmds)


def test_maestro_multi_step_ordering():
    steps = [
        {"action": StepAction.LAUNCH, "target": "com.example.app", "value": ""},
        {"action": StepAction.TAP, "target": "Sign In", "value": ""},
        {"action": StepAction.INPUT, "target": "", "value": "user@example.com"},
        {"action": StepAction.TAP, "target": "Submit", "value": ""},
    ]
    flow = maestro_runner.generate_flow("com.example.app", steps)
    cmds = _parse(flow)
    # reset_state=True prepends stopApp + launchApp; the explicit LAUNCH step is
    # skipped (already covered by the prepended launchApp).
    assert len(cmds) == 5
    assert "stopApp" in cmds[0]
    assert "launchApp" in cmds[1]
    assert "tapOn" in cmds[2]
    assert "inputText" in cmds[3]
    assert "tapOn" in cmds[4]
