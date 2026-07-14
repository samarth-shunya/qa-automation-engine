"""Unit tests for the Androguard-enriched heuristic plan generator.

Each test targets one specific case type the new heuristic generates.
All tests use in-memory StaticReport objects — no APK or device needed.
"""

from __future__ import annotations

from qa_shared.enums import StepAction, Suite
from qa_shared.static_report import (
    ActivityEdge,
    SdkFingerprint,
    StaticEndpoint,
    StaticReport,
)
from worker_aigen.generator import _heuristic_plan


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _base_report(**kwargs) -> StaticReport:
    return StaticReport(
        package_name="com.example.app",
        launchable_activity="com.example.app.MainActivity",
        **kwargs,
    )


# ── 1. Smoke always present ────────────────────────────────────────────────────

def test_smoke_always_present():
    plan = _heuristic_plan(_base_report())
    smoke = [c for c in plan.cases if c.suite == Suite.SMOKE]
    assert len(smoke) >= 1
    assert any(s.action == StepAction.LAUNCH for s in smoke[0].steps)


def test_smoke_canvas_note_for_flutter():
    report = _base_report(sdk_fingerprint=SdkFingerprint(flutter=True))
    plan = _heuristic_plan(report)
    smoke = [c for c in plan.cases if c.suite == Suite.SMOKE][0]
    assert "Flutter" in smoke.rationale or "OCR" in smoke.rationale


# ── 2. Navigation flows from activity_graph ────────────────────────────────────

def test_nav_flow_from_activity_graph():
    report = _base_report(
        activity_graph=[
            ActivityEdge(from_activity="com.example.app.SplashActivity",
                         to_activity="com.example.app.LoginActivity"),
            ActivityEdge(from_activity="com.example.app.LoginActivity",
                         to_activity="com.example.app.HomeActivity"),
        ]
    )
    plan = _heuristic_plan(report)
    nav = [c for c in plan.cases if "Navigate" in c.title and "→" in c.title]
    assert len(nav) == 2


def test_nav_flow_uses_class_strings_for_tap():
    report = _base_report(
        activity_graph=[
            ActivityEdge(from_activity="com.example.app.LoginActivity",
                         to_activity="com.example.app.HomeActivity"),
        ],
        class_strings={
            "com.example.app.LoginActivity": ["Sign In", "Forgot Password"],
            "com.example.app.HomeActivity": ["Welcome", "Dashboard"],
        },
    )
    plan = _heuristic_plan(report)
    nav = [c for c in plan.cases if "Navigate" in c.title and "→" in c.title][0]
    tap_steps = [s for s in nav.steps if s.action == StepAction.TAP]
    assert tap_steps, "nav flow must include a tap step derived from class_strings"
    assert tap_steps[0].target in ("Sign In", "Forgot Password")


# ── 3. Form validation from activity_input_types ──────────────────────────────

def test_form_valid_case_generated():
    report = _base_report(
        activity_input_types={
            "com.example.app.LoginActivity": ["textEmailAddress", "textPassword"]
        }
    )
    plan = _heuristic_plan(report)
    valid = [c for c in plan.cases if "valid form" in c.title.lower()]
    assert len(valid) == 1


def test_form_valid_case_has_correct_sample_values():
    report = _base_report(
        activity_input_types={
            "com.example.app.LoginActivity": ["textEmailAddress", "textPassword"]
        }
    )
    plan = _heuristic_plan(report)
    valid = [c for c in plan.cases if "valid form" in c.title.lower()][0]
    input_steps = [s for s in valid.steps if s.action == StepAction.INPUT]
    values = {s.value for s in input_steps}
    assert "test@example.com" in values
    assert "Test@1234" in values


def test_empty_submission_case_generated_when_submit_label_found():
    report = _base_report(
        activity_input_types={
            "com.example.app.LoginActivity": ["textEmailAddress", "textPassword"]
        },
        class_strings={
            "com.example.app.LoginActivity": ["Sign In", "Forgot Password"]
        },
    )
    plan = _heuristic_plan(report)
    empty = [c for c in plan.cases if "empty form" in c.title.lower()]
    assert len(empty) == 1
    tap = [s for s in empty[0].steps if s.action == StepAction.TAP]
    assert tap[0].target == "Sign In"


def test_no_empty_submission_without_submit_label():
    report = _base_report(
        activity_input_types={
            "com.example.app.LoginActivity": ["textEmailAddress"]
        },
        # no class_strings → no submit label found
    )
    plan = _heuristic_plan(report)
    empty = [c for c in plan.cases if "empty form" in c.title.lower()]
    assert len(empty) == 0


# ── 4. Permission grant + deny pairs ──────────────────────────────────────────

def test_permission_grant_and_deny_cases():
    report = _base_report(
        permission_to_activities={
            "android.permission.CAMERA": ["com.example.app.QRScanActivity"]
        }
    )
    plan = _heuristic_plan(report)
    grant = [c for c in plan.cases if "Grant CAMERA" in c.title]
    deny = [c for c in plan.cases if "Deny CAMERA" in c.title]
    assert len(grant) == 1
    assert len(deny) == 1


def test_permission_capped_at_3():
    perms = {f"android.permission.PERM_{i}": ["com.example.app.Act"] for i in range(10)}
    report = _base_report(permission_to_activities=perms)
    plan = _heuristic_plan(report)
    perm_cases = [c for c in plan.cases if "Grant" in c.title or "Deny" in c.title]
    assert len(perm_cases) <= 6  # 3 perms × 2 cases each


# ── 5. Exported component security cases ──────────────────────────────────────

def test_exported_component_security_case():
    report = _base_report(
        exported_components=["com.example.app.ResetPasswordActivity"]
    )
    plan = _heuristic_plan(report)
    sec = [c for c in plan.cases if "Exported" in c.title]
    assert len(sec) == 1
    assert "ResetPasswordActivity" in sec[0].title


# ── 6. Deeplink valid + invalid variants ──────────────────────────────────────

def test_deeplink_valid_and_invalid_cases():
    report = _base_report(deeplinks=["myapp"])
    plan = _heuristic_plan(report)
    valid = [c for c in plan.cases if "myapp://" in c.title and "invalid" not in c.title.lower()]
    invalid = [c for c in plan.cases if "invalid" in c.title.lower() and "myapp" in c.title]
    assert len(valid) == 1
    assert len(invalid) == 1


# ── 7. A11y baseline ──────────────────────────────────────────────────────────

def test_a11y_case_always_present():
    plan = _heuristic_plan(_base_report())
    a11y = [c for c in plan.cases if c.suite == Suite.A11Y]
    assert len(a11y) == 1


# ── 8. API cases ──────────────────────────────────────────────────────────────

def test_api_cases_from_static_endpoints():
    report = _base_report(
        endpoints_static=[
            StaticEndpoint(url_template="https://api.example.com/v1/login",
                           host="api.example.com"),
        ]
    )
    plan = _heuristic_plan(report)
    api = [c for c in plan.cases if c.suite == Suite.API]
    assert len(api) == 1
    assert "api.example.com" in api[0].title


# ── 9. Totals and caps ────────────────────────────────────────────────────────

def test_minimum_10_cases():
    plan = _heuristic_plan(_base_report())
    assert len(plan.cases) >= 10


def test_capped_at_30_cases():
    report = _base_report(
        activity_graph=[
            ActivityEdge(from_activity=f"com.example.Act{i}",
                         to_activity=f"com.example.Act{i+1}")
            for i in range(20)
        ],
        activity_input_types={f"com.example.Act{i}": ["textEmailAddress"] for i in range(20)},
        permission_to_activities={f"android.permission.PERM_{i}": ["com.example.Act0"]
                                   for i in range(10)},
        deeplinks=[f"scheme{i}" for i in range(10)],
        exported_components=[f"com.example.Comp{i}" for i in range(10)],
    )
    plan = _heuristic_plan(report)
    assert len(plan.cases) <= 30


def test_cases_sorted_by_priority():
    report = _base_report(
        activity_graph=[
            ActivityEdge(from_activity="com.example.app.SplashActivity",
                         to_activity="com.example.app.HomeActivity")
        ],
        deeplinks=["myapp"],
    )
    plan = _heuristic_plan(report)
    priorities = [c.priority for c in plan.cases]
    assert priorities == sorted(priorities)


def test_generated_by_is_heuristic_v1():
    plan = _heuristic_plan(_base_report())
    assert plan.generated_by == "heuristic-v1"


# ── 10. Androguard extractor graceful failure ──────────────────────────────────

def test_androguard_extractor_bad_path_returns_empty():
    from worker_static.pipeline.androguard_extractor import extract
    result = extract("/nonexistent/path/to/fake.apk")
    assert result["activity_graph"] == []
    assert result["permission_to_activities"] == {}
    assert result["activity_input_types"] == {}
    assert result["class_strings"] == {}
    assert "_note" in result
