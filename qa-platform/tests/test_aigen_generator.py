"""Heuristic test-plan generation must satisfy MVP acceptance criteria (§17.3)."""

from __future__ import annotations

from qa_shared.static_report import SdkFingerprint, StaticEndpoint, StaticReport
from worker_aigen.generator import _heuristic_plan


def _report() -> StaticReport:
    return StaticReport(
        package_name="com.example.app",
        launchable_activity="com.example.app.MainActivity",
        activities=["MainActivity", "SettingsActivity", "LoginActivity"],
        ui_strings=["Login", "Sign up", "Forgot password", "Continue"],
        deeplinks=["myapp", "https"],
        endpoints_static=[StaticEndpoint(url_template="https://api.example.com/v1/login",
                                         host="api.example.com")],
        sdk_fingerprint=SdkFingerprint(okhttp=True),
    )


def test_heuristic_plan_meets_acceptance_criteria():
    plan = _heuristic_plan(_report())
    # >= 10 cases across >= 3 suites
    assert len(plan.cases) >= 10
    assert len(plan.suites_covered()) >= 3


def test_heuristic_plan_has_launch_smoke_case():
    plan = _heuristic_plan(_report())
    smoke = [c for c in plan.cases if c.suite.value == "smoke"]
    assert smoke, "must include a smoke case"
    assert any(s.action.value == "launch" for s in smoke[0].steps)


def test_heuristic_plan_is_grounded_in_facts():
    plan = _heuristic_plan(_report())
    titles = " ".join(c.title for c in plan.cases)
    # cases reference real extracted facts: endpoints and deeplinks
    assert any("api.example.com" in c.title for c in plan.cases)
    assert "myapp" in titles or "https" in titles
