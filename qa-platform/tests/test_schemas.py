"""Contract sanity: shared schemas round-trip and framework detection works."""

from __future__ import annotations

from qa_shared.enums import StepAction, Suite
from qa_shared.events import RunEvent
from qa_shared.static_report import SdkFingerprint
from qa_shared.testcase import TestCase, TestPlan, TestStep


def test_canvas_rendered_detection():
    assert SdkFingerprint(flutter=True).is_canvas_rendered
    assert SdkFingerprint(react_native=True).is_canvas_rendered
    assert not SdkFingerprint(okhttp=True).is_canvas_rendered


def test_testplan_roundtrip():
    plan = TestPlan(
        cases=[
            TestCase(
                suite=Suite.SMOKE,
                title="launch",
                rationale="x",
                steps=[TestStep(action=StepAction.LAUNCH, target="Main")],
            )
        ],
        generated_by="heuristic-v0",
    )
    data = plan.model_dump_json()
    restored = TestPlan.model_validate_json(data)
    assert restored.cases[0].steps[0].action == StepAction.LAUNCH


def test_run_event_channel():
    import uuid

    rid = uuid.uuid4()
    assert RunEvent.channel(rid) == f"run:{rid}"
