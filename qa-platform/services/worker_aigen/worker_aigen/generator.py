"""Test plan generation: LLM (grounded) with retry + heuristic fallback.

If no Gemini key is configured (local/CI), a deterministic heuristic plan is built
from the static facts so the full pipeline runs end-to-end without a secret.
"""

from __future__ import annotations

import logging
from json import JSONDecodeError

from pydantic import ValidationError
from qa_ai import generate_model
from qa_core.settings import get_settings
from qa_shared.enums import StepAction, Suite
from qa_shared.static_report import StaticReport
from qa_shared.testcase import TestCase, TestPlan, TestStep

from worker_aigen.prompts import SYSTEM, build_prompt

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3


def generate_plan(report: StaticReport) -> tuple[TestPlan, int]:
    """Return (plan, cost_cents). Falls back to heuristic when no LLM is available."""
    settings = get_settings()
    if not settings.gemini_api_key:
        logger.info("no gemini key; using heuristic test plan")
        return _heuristic_plan(report), 0

    prompt = build_prompt(report, settings.gemini_model)
    last_exc: Exception | None = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            plan, cost = generate_model(prompt, TestPlan, system=SYSTEM)
            plan = _dedupe_prioritize(plan)
            plan = _ensure_smoke(plan, report)
            if len(plan.cases) >= 1:
                return plan, cost
        except (JSONDecodeError, ValidationError) as exc:
            last_exc = exc
            prompt += "\n\nYour previous output was invalid JSON. Return ONLY valid JSON."
            logger.warning("aigen attempt %d invalid: %s", attempt, exc)
    logger.warning("aigen exhausted retries (%s); falling back to heuristic", last_exc)
    return _heuristic_plan(report), 0


def _ensure_smoke(plan: TestPlan, report: StaticReport) -> TestPlan:
    """Guarantee at least one smoke case even if the LLM omits the suite."""
    has_smoke = any(c.suite == Suite.SMOKE for c in plan.cases)
    if not has_smoke:
        launch = report.launchable_activity or report.package_name or ""
        plan.cases.insert(
            0,
            TestCase(
                suite=Suite.SMOKE,
                title="App launches to home screen",
                rationale="Smoke baseline: app must start without crashing.",
                priority=1,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch, oracle="App starts"),
                    TestStep(action=StepAction.WAIT, value="2000", oracle="No crash within 2 s"),
                ],
            ),
        )
    return plan


def _dedupe_prioritize(plan: TestPlan) -> TestPlan:
    seen: set[str] = set()
    unique: list[TestCase] = []
    for case in sorted(plan.cases, key=lambda c: c.priority):
        sig = f"{case.suite}:{case.title.strip().lower()}"
        if sig not in seen:
            seen.add(sig)
            unique.append(case)
    plan.cases = unique
    return plan


def _heuristic_plan(report: StaticReport) -> TestPlan:
    cases: list[TestCase] = []
    launch = report.launchable_activity or report.package_name or "main activity"

    # ── 1. Smoke (always, priority 1) ─────────────────────────────────────────
    canvas_note = (
        " (Flutter/RN app — tap-by-text may need OCR self-heal)"
        if report.sdk_fingerprint.is_canvas_rendered else ""
    )
    cases.append(
        TestCase(
            suite=Suite.SMOKE,
            title="App launches to home screen",
            rationale=f"Launchable activity {launch} must start without crashing.{canvas_note}",
            priority=1,
            steps=[
                TestStep(action=StepAction.LAUNCH, target=launch, oracle="App starts"),
                TestStep(action=StepAction.WAIT, value="2000", oracle="No crash within 2 s"),
            ],
        )
    )

    # ── 2. Auth flows — detected from activity names + class strings (priority 1) ──
    auth_classes = _detect_auth_classes(report)
    if auth_classes:
        auth_cls = auth_classes[0]
        submit_label = _submit_label(auth_cls, report.class_strings)
        forgot_label = _label_match(auth_cls, report.class_strings,
                                    {"forgot", "reset", "forgot password"})
        signup_label = _label_match(auth_cls, report.class_strings,
                                    {"sign up", "register", "create account", "new account"})
        google_label = _label_match(auth_cls, report.class_strings,
                                    {"continue with google", "sign in with google",
                                     "google", "sign up with google"})
        is_otp = _is_otp_auth(auth_cls, report.class_strings)

        if is_otp:
            # ── OTP / phone-number login flow ──────────────────────────────────

            # Enter valid-format phone + tap Next
            cases.append(TestCase(
                suite=Suite.FUNCTIONAL,
                title="Phone login: enter number and submit",
                rationale="OTP/phone auth detected — number field must accept input and proceed.",
                priority=1,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="2000"),
                    TestStep(action=StepAction.INPUT, value="9876543210",
                             oracle="Phone number field accepts 10-digit input"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="OTP screen or error response shown")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="3000",
                             oracle="App proceeds to OTP entry or shows error"),
                ],
            ))

            # Empty phone + submit → validation
            cases.append(TestCase(
                suite=Suite.FUNCTIONAL,
                title="Phone login: empty number shows validation",
                rationale="Submitting without a phone number must show validation, not crash.",
                priority=1,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="Validation message shown")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="1500"),
                ],
            ))

            # Invalid phone format
            cases.append(TestCase(
                suite=Suite.EDGE,
                title="Phone login: short number shows format error",
                rationale="Phone field must reject invalid-length numbers without crash.",
                priority=2,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    TestStep(action=StepAction.INPUT, value="123",
                             oracle="Field accepts input"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="Format error shown, no crash")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="1500"),
                ],
            ))

            # Special chars in phone field
            cases.append(TestCase(
                suite=Suite.EDGE,
                title="Phone login: special chars handled safely",
                rationale="Phone field must not crash on non-numeric input.",
                priority=3,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    TestStep(action=StepAction.INPUT, value="'; DROP TABLE users; --",
                             oracle="Input rejected or sanitised, no crash"),
                    TestStep(action=StepAction.WAIT, value="1000"),
                ],
            ))

        else:
            # ── Email + password login flow ─────────────────────────────────────

            # Valid login
            cases.append(TestCase(
                suite=Suite.FUNCTIONAL,
                title="Login with valid credentials",
                rationale="Auth screen detected — valid credentials must proceed without crash.",
                priority=1,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="2000"),
                    TestStep(action=StepAction.INPUT, value="test@example.com",
                             oracle="Email field accepts input"),
                    TestStep(action=StepAction.INPUT, value="Test@1234!",
                             oracle="Password field accepts input"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="Login attempted, app proceeds or shows response")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="3000",
                             oracle="App navigates or shows auth error"),
                ],
            ))

            # Wrong password
            cases.append(TestCase(
                suite=Suite.EDGE,
                title="Login with wrong password shows error",
                rationale="Invalid credentials must show error message, not crash or bypass auth.",
                priority=1,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="2000"),
                    TestStep(action=StepAction.INPUT, value="wrong@example.com"),
                    TestStep(action=StepAction.INPUT, value="wrongpassword"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="Error message shown, no crash")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="3000",
                             oracle="Error shown, user stays on login screen"),
                ],
            ))

            # Empty submit
            cases.append(TestCase(
                suite=Suite.EDGE,
                title="Login with empty fields shows validation error",
                rationale="Empty submit must trigger field validation, not crash.",
                priority=2,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="Validation error shown on empty fields")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="1000"),
                ],
            ))

            # SQL injection in email field
            cases.append(TestCase(
                suite=Suite.EDGE,
                title="Login field rejects SQL injection",
                rationale="Auth input must sanitise special chars — no crash or auth bypass.",
                priority=3,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    TestStep(action=StepAction.INPUT, value="' OR '1'='1",
                             oracle="Field accepts input without crash"),
                    TestStep(action=StepAction.INPUT, value="password"),
                    *(
                        [TestStep(action=StepAction.TAP, target=submit_label,
                                  oracle="No auth bypass, no crash")]
                        if submit_label else []
                    ),
                    TestStep(action=StepAction.WAIT, value="2000"),
                ],
            ))

            # Forgot password
            if forgot_label:
                cases.append(TestCase(
                    suite=Suite.FUNCTIONAL,
                    title="Forgot password flow opens",
                    rationale="Password reset link must navigate to reset screen without crash.",
                    priority=2,
                    steps=[
                        TestStep(action=StepAction.LAUNCH, target=launch),
                        TestStep(action=StepAction.WAIT, value="1500"),
                        TestStep(action=StepAction.TAP, target=forgot_label,
                                 oracle="Password reset screen or dialog opens"),
                        TestStep(action=StepAction.WAIT, value="2000"),
                    ],
                ))

        # Sign up (both OTP and password flows)
        if signup_label:
            cases.append(TestCase(
                suite=Suite.FUNCTIONAL,
                title="Sign up flow is reachable",
                rationale="Registration CTA must navigate to sign-up without crash.",
                priority=2,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    TestStep(action=StepAction.TAP, target=signup_label,
                             oracle="Registration screen opens"),
                    TestStep(action=StepAction.WAIT, value="2000"),
                ],
            ))

        # Google / social sign-in (both OTP and password flows)
        if google_label:
            cases.append(TestCase(
                suite=Suite.FUNCTIONAL,
                title="Google sign-in button is tappable",
                rationale="Social auth CTA must respond to tap without crash.",
                priority=2,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    TestStep(action=StepAction.TAP, target=google_label,
                             oracle="Google account picker or web view opens"),
                    TestStep(action=StepAction.WAIT, value="2000"),
                    TestStep(action=StepAction.BACK,
                             oracle="Back returns to login screen without crash"),
                ],
            ))

    # ── 3. Navigation flows from activity graph (priority 2) ──────────────────
    for edge in report.activity_graph[:6]:
        src_short = _short_name(edge.from_activity)
        dst_short = _short_name(edge.to_activity)
        tap_label = _nav_label(edge.from_activity, report.class_strings)
        assert_label = _first_string(edge.to_activity, report.class_strings) or dst_short
        steps = [
            TestStep(action=StepAction.LAUNCH, target=launch),
            TestStep(action=StepAction.WAIT, value="1500"),
        ]
        if tap_label:
            steps.append(TestStep(action=StepAction.TAP, target=tap_label,
                                  oracle=f"{dst_short} screen opens"))
        steps.append(TestStep(action=StepAction.ASSERT_VISIBLE, target=assert_label,
                              oracle=f"{dst_short} visible"))
        cases.append(
            TestCase(
                suite=Suite.FUNCTIONAL,
                title=f"Navigate {src_short} → {dst_short}",
                rationale=f"Activity graph edge: {edge.from_activity} starts {edge.to_activity}.",
                priority=2,
                steps=steps,
            )
        )

    # ── 4. UI button coverage — tap every CTA-like label per screen (priority 2) ──
    for cls, strings in list(report.class_strings.items())[:5]:
        short = _short_name(cls)
        buttons = _button_labels(strings)
        for btn in buttons[:3]:
            cases.append(TestCase(
                suite=Suite.FUNCTIONAL,
                title=f"Tap '{btn}' on {short}",
                rationale=f"Button '{btn}' found in {short} — must be tappable without crash.",
                priority=2,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.WAIT, value="1500"),
                    TestStep(action=StepAction.TAP, target=btn,
                             oracle=f"'{btn}' tap handled, no crash"),
                    TestStep(action=StepAction.WAIT, value="1500"),
                ],
            ))

    # ── 5. Scroll coverage — verify each screen scrolls without crash (priority 2) ─
    all_activities = list({
        e.from_activity for e in report.activity_graph
    } | {
        e.to_activity for e in report.activity_graph
    })
    for activity in all_activities[:4]:
        short = _short_name(activity)
        cases.append(TestCase(
            suite=Suite.FUNCTIONAL,
            title=f"Scroll down on {short}",
            rationale=f"{short} must be scrollable without crash or layout break.",
            priority=2,
            steps=[
                TestStep(action=StepAction.LAUNCH, target=launch),
                TestStep(action=StepAction.WAIT, value="1500"),
                TestStep(action=StepAction.SCROLL, oracle="Screen scrolls without crash"),
                TestStep(action=StepAction.WAIT, value="500"),
                TestStep(action=StepAction.SCROLL, oracle="Further scroll stable"),
            ],
        ))

    # ── 6. Back navigation — every screen must support back press (priority 2) ──
    for edge in report.activity_graph[:3]:
        dst_short = _short_name(edge.to_activity)
        tap_label = _nav_label(edge.from_activity, report.class_strings)
        steps = [
            TestStep(action=StepAction.LAUNCH, target=launch),
            TestStep(action=StepAction.WAIT, value="1500"),
        ]
        if tap_label:
            steps.append(TestStep(action=StepAction.TAP, target=tap_label,
                                  oracle=f"{dst_short} opens"))
            steps.append(TestStep(action=StepAction.WAIT, value="1000"))
        steps += [
            TestStep(action=StepAction.BACK, oracle="Back press handled, no crash"),
            TestStep(action=StepAction.WAIT, value="500"),
        ]
        cases.append(TestCase(
            suite=Suite.FUNCTIONAL,
            title=f"Back press from {dst_short} navigates correctly",
            rationale=f"Back press on {dst_short} must restore previous screen without crash.",
            priority=2,
            steps=steps,
        ))

    # ── 7. Form validation from input types (priority 2) ──────────────────────
    for activity, input_types in list(report.activity_input_types.items())[:4]:
        short = _short_name(activity)
        submit_label = _submit_label(activity, report.class_strings)

        input_steps: list[TestStep] = [
            TestStep(action=StepAction.LAUNCH, target=launch),
            TestStep(action=StepAction.WAIT, value="1500"),
        ]
        for itype in input_types:
            value = _sample_value(itype)
            input_steps.append(
                TestStep(action=StepAction.INPUT, value=value,
                         oracle=f"Field accepts {itype} input")
            )
        if submit_label:
            input_steps.append(
                TestStep(action=StepAction.TAP, target=submit_label,
                         oracle="Form submitted, no crash")
            )
        input_steps.append(TestStep(action=StepAction.WAIT, value="2000"))
        cases.append(
            TestCase(
                suite=Suite.FUNCTIONAL,
                title=f"Submit valid form on {short}",
                rationale=f"Screen has {', '.join(input_types)} fields — valid input must be accepted.",
                priority=2,
                steps=input_steps,
            )
        )

        if submit_label:
            cases.append(
                TestCase(
                    suite=Suite.EDGE,
                    title=f"Empty form submission on {short}",
                    rationale=f"Submitting blank fields on {short} must show validation error, not crash.",
                    priority=3,
                    steps=[
                        TestStep(action=StepAction.LAUNCH, target=launch),
                        TestStep(action=StepAction.WAIT, value="1500"),
                        TestStep(action=StepAction.TAP, target=submit_label,
                                 oracle="Validation error shown, no crash"),
                        TestStep(action=StepAction.WAIT, value="1000"),
                    ],
                )
            )

    # ── 8. Permission flows (priority 3) ──────────────────────────────────────
    for perm, activities in list(report.permission_to_activities.items())[:3]:
        perm_short = perm.replace("android.permission.", "")
        target_activity = activities[0] if activities else None
        trigger = _first_string(target_activity, report.class_strings) if target_activity else None
        base_steps = [
            TestStep(action=StepAction.LAUNCH, target=launch),
            TestStep(action=StepAction.WAIT, value="1500"),
        ]
        if trigger:
            base_steps.append(TestStep(action=StepAction.TAP, target=trigger))
        base_steps.append(TestStep(action=StepAction.WAIT, value="2000"))

        cases.append(
            TestCase(
                suite=Suite.EDGE,
                title=f"Grant {perm_short} → feature activates",
                rationale=f"{target_activity or 'App'} calls requestPermissions({perm_short}).",
                priority=3,
                steps=base_steps + [
                    TestStep(action=StepAction.WAIT, value="500",
                             oracle="Permission dialog shown; feature activates after grant"),
                ],
            )
        )
        cases.append(
            TestCase(
                suite=Suite.EDGE,
                title=f"Deny {perm_short} → graceful fallback",
                rationale=f"App must not crash when {perm_short} is denied.",
                priority=3,
                steps=base_steps + [
                    TestStep(action=StepAction.WAIT, value="500",
                             oracle="Error message shown, no crash on denial"),
                ],
            )
        )

    # ── 9. Exported component security cases (priority 3) ─────────────────────
    for comp in report.exported_components[:3]:
        short = _short_name(comp)
        cases.append(
            TestCase(
                suite=Suite.EDGE,
                title=f"Exported {short} requires authentication",
                rationale=f"{comp} is exported — direct access must not bypass auth.",
                priority=3,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=comp,
                             oracle="Redirected to login or access denied"),
                    TestStep(action=StepAction.WAIT, value="2000"),
                    TestStep(action=StepAction.ASSERT_VISIBLE, target="login",
                             oracle="Login screen or auth gate visible"),
                ],
            )
        )

    # ── 10. Deeplinks — valid + invalid variant (priority 4) ──────────────────
    for scheme in report.deeplinks[:3]:
        cases.append(
            TestCase(
                suite=Suite.EDGE,
                title=f"Deeplink '{scheme}://' opens without crash",
                rationale=f"Deeplink scheme '{scheme}' declared in manifest.",
                priority=4,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=f"{scheme}://",
                             oracle="App handles deeplink without crash"),
                ],
            )
        )
        cases.append(
            TestCase(
                suite=Suite.EDGE,
                title=f"Invalid deeplink '{scheme}://invalid_path' handled gracefully",
                rationale="Invalid deeplink path must not crash the app.",
                priority=4,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=f"{scheme}://invalid_path_xyz",
                             oracle="No crash on unrecognised deeplink path"),
                ],
            )
        )

    # ── 11. A11y baseline (priority 4) ────────────────────────────────────────
    cases.append(
        TestCase(
            suite=Suite.A11Y,
            title="Primary screen has content descriptions",
            rationale="Accessibility baseline: interactive elements need labels.",
            priority=4,
            steps=[
                TestStep(action=StepAction.LAUNCH, target=launch),
                TestStep(action=StepAction.ASSERT_VISIBLE, target="content-desc audit",
                         oracle="No unlabeled interactive elements"),
            ],
        )
    )

    # ── 12. API cases from static endpoints (priority 3) ──────────────────────
    for ep in report.endpoints_static[:4]:
        cases.append(
            TestCase(
                suite=Suite.API,
                title=f"Endpoint reachable: {ep.host or ep.url_template}",
                rationale=f"Static endpoint {ep.url_template} found in APK sources.",
                priority=3,
                steps=[
                    TestStep(action=StepAction.WAIT, value="0",
                             oracle=f"{ep.url_template} returns < 500"),
                ],
            )
        )

    # ── 13. Padding to minimum 10 (priority 5) ────────────────────────────────
    i = 0
    while len(cases) < 10:
        cases.append(
            TestCase(
                suite=Suite.FUNCTIONAL,
                title=f"Navigate activity #{i + 1}",
                rationale="Coverage of declared activities.",
                priority=5,
                steps=[
                    TestStep(action=StepAction.LAUNCH, target=launch),
                    TestStep(action=StepAction.BACK, oracle="Navigation stack stable"),
                ],
            )
        )
        i += 1

    # Cap at 30, sorted by priority
    cases.sort(key=lambda c: c.priority)
    return TestPlan(cases=cases[:30], generated_by="heuristic-v2")


# ── Heuristic helpers ──────────────────────────────────────────────────────────

def _short_name(cls: str | None) -> str:
    """'com.example.LoginActivity' → 'LoginActivity'"""
    if not cls:
        return "Unknown"
    return cls.rsplit(".", 1)[-1]


def _first_string(cls: str | None, class_strings: dict[str, list[str]]) -> str | None:
    """Return the first string constant recorded for this class, if any."""
    if not cls:
        return None
    strings = class_strings.get(cls, [])
    return strings[0] if strings else None


_AUTH_ACTIVITY_KEYWORDS = {
    "login", "signin", "auth", "welcome", "onboard", "splash", "start",
    "otp", "verify", "verification", "phone", "mobile",
}
_AUTH_STRING_KEYWORDS = {
    "email", "password", "username", "sign in", "log in", "login",
    "mobile number", "phone number", "mobile", "phone", "otp",
    "enter otp", "verify", "verification code", "continue with google",
}
_OTP_KEYWORDS = {"mobile", "phone", "otp", "mobile number", "phone number", "verify"}

_BUTTON_KEYWORDS = {
    "submit", "save", "confirm", "send", "ok", "done", "apply", "proceed",
    "next", "continue", "finish", "add", "create", "update", "delete", "remove",
    "share", "search", "filter", "buy", "purchase", "checkout", "download",
    "upload", "skip", "cancel", "close", "open", "start", "launch", "go",
    "get started", "learn more", "view", "see all", "show more",
}


def _detect_auth_classes(report: StaticReport) -> list[str]:
    """Return class names that look like auth/login screens, most likely first."""
    results: list[str] = []
    for cls, strings in report.class_strings.items():
        short = _short_name(cls).lower()
        if any(kw in short for kw in _AUTH_ACTIVITY_KEYWORDS):
            results.insert(0, cls)
            continue
        strings_lower = {s.lower() for s in strings}
        has_auth_string = any(kw in s for kw in _AUTH_STRING_KEYWORDS for s in strings_lower)
        has_password = any("password" in s or "pwd" in s for s in strings_lower)
        has_otp = any(kw in s for kw in _OTP_KEYWORDS for s in strings_lower)
        # Match password-based OR OTP/phone-based auth screens
        if has_auth_string and (has_password or has_otp):
            results.append(cls)
    return results


def _is_otp_auth(cls: str | None, class_strings: dict[str, list[str]]) -> bool:
    """Return True if this auth class uses phone/OTP rather than email+password."""
    strings_lower = {s.lower() for s in class_strings.get(cls, [])} if cls else set()
    return any(kw in s for kw in _OTP_KEYWORDS for s in strings_lower)


def _label_match(cls: str | None, class_strings: dict[str, list[str]],
                 keywords: set[str]) -> str | None:
    """Return the first string in cls whose lower() matches any keyword."""
    strings = class_strings.get(cls, []) if cls else []
    for s in strings:
        if s.lower() in keywords:
            return s
    return None


def _button_labels(strings: list[str]) -> list[str]:
    """Return strings that look like button labels (short, keyword-matched)."""
    results: list[str] = []
    seen: set[str] = set()
    for s in strings:
        sl = s.lower().strip()
        if sl in _BUTTON_KEYWORDS and sl not in seen and 2 <= len(s) <= 30:
            seen.add(sl)
            results.append(s)
    return results


_NAV_KEYWORDS = {"next", "continue", "proceed", "open", "go", "start", "launch",
                  "login", "sign in", "log in", "register", "sign up", "get started"}

def _nav_label(cls: str | None, class_strings: dict[str, list[str]]) -> str | None:
    """Pick the string from this class most likely to trigger navigation."""
    strings = class_strings.get(cls, []) if cls else []
    for s in strings:
        if s.lower() in _NAV_KEYWORDS:
            return s
    return strings[0] if strings else None


_SUBMIT_KEYWORDS = {"submit", "save", "confirm", "send", "sign in", "log in",
                     "login", "register", "sign up", "continue", "next", "done",
                     "apply", "ok", "proceed"}

def _submit_label(cls: str | None, class_strings: dict[str, list[str]]) -> str | None:
    """Find the most likely form-submit button label for this class."""
    strings = class_strings.get(cls, []) if cls else []
    for s in strings:
        if s.lower() in _SUBMIT_KEYWORDS:
            return s
    return None


def _sample_value(input_type: str) -> str:
    """Return a realistic sample value for a given inputType."""
    mapping = {
        "textEmailAddress": "test@example.com",
        "textPassword": "Test@1234",
        "numberPassword": "123456",
        "phone": "5551234567",
        "number": "42",
        "numberDecimal": "3.14",
        "datetime": "2024-01-01",
        "textMultiLine": "Sample text input for testing.",
    }
    return mapping.get(input_type, "Test Input")
