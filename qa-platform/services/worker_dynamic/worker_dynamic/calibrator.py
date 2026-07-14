"""AI Vision calibration task (MASTERPLAN — Phase 3 assertion calibration).

Runs each test case individually on the emulator, takes a screenshot after each,
calls Gemini Vision to infer the assertVisible text, and stores results in Redis
for the human review UI. Nothing is written to the DB here — that happens after
the human approves the assertions via POST /runs/{run_id}/calibration/save.

Setup categories
----------------
normal       : force-stop → launch → run test steps
fresh_login  : pm clear (wipes auth) → launch → navigate to OTP/login screen → test steps
               After: re-login to restore auth for subsequent tests
cart         : launch (logged-in) → add item to cart → run test steps
logout       : launch (logged-in, no force-stop) → run logout steps directly
"""

from __future__ import annotations

import logging
import os
import time
from uuid import UUID

from qa_core.celery_app import TASK_CALIBRATE, celery_app
from qa_core.pubsub import (
    get_calibration_status,
    set_calibration_results,
    set_calibration_status,
)
from qa_db import Run, TestCase, session_scope

from worker_dynamic import adb, step_executor

logger = logging.getLogger(__name__)

_DELAY_BETWEEN_TESTS_S = 1.0
# Phase F step 1: login credentials come from config, not source. A new app sets
# QA_LOGIN_PHONE / QA_LOGIN_OTP (in start-mac-worker.sh) to its own test account.
# Defaults preserve the current Shunya behaviour. (Target: per-run credentials from
# the uploaded file's `test_credentials` — see FLUTTER_ENGINE_PLAN.md Phase F.)
_TEST_PHONE = os.environ.get("QA_LOGIN_PHONE", "9555608522")
_TEST_OTP = os.environ.get("QA_LOGIN_OTP", "1234")

# Phase F step 2: per-run credentials from the uploaded file's app.test_credentials
# override the env/default for a single run. Populated by load_run_credentials() at
# the start of a run/calibration (worker concurrency is 1, so a module-level holder
# is safe — no cross-run interleaving). Empty → fall back to _TEST_PHONE/_TEST_OTP.
_run_credentials: dict[str, str] = {}
_PHONE_KEYS = ("mobile", "phone", "phone_number", "number", "msisdn")
_OTP_KEYS = ("otp", "code", "pin", "passcode")


def load_run_credentials(run_id: str) -> None:
    """Load this run's login credentials (set by the parser from the uploaded
    file) from Redis. Safe for any run_id — leaves creds empty (→ env/default)
    when none are stored or Redis is unreachable."""
    global _run_credentials
    try:
        from qa_core.pubsub import get_run_credentials
        _run_credentials = get_run_credentials(run_id) or {}
        if _run_credentials:
            logger.info("calibrator: using per-run login credentials for run_id=%s (keys=%s)",
                        run_id, sorted(_run_credentials.keys()))
    except Exception as exc:
        logger.warning("calibrator: could not load run credentials for %s: %s", run_id, exc)
        _run_credentials = {}


def _cred(keys: tuple[str, ...], default: str) -> str:
    for key in keys:
        val = _run_credentials.get(key)
        if val:
            return str(val)
    return default


def _login_phone() -> str:
    return _cred(_PHONE_KEYS, _TEST_PHONE)


def _login_otp() -> str:
    return _cred(_OTP_KEYS, _TEST_OTP)

# Fresh-login tests split by which screen they must START on. All require a
# pm clear (logged-out / fresh-install state); they differ in how far the setup
# navigates before handing control to the test steps.

# Must start on the language-selection screen (test taps a language itself).
_LANGUAGE_SCREEN_TITLES = {
    "select english during onboarding",
    "select hindi during onboarding",
}

# Must start on the empty phone-entry screen (test fills the mobile field itself).
_PHONE_ENTRY_TITLES = {
    "submit blank mobile number",
    "mobile number shorter than 10 digits",
    "mobile number longer than 10 digits",
    "mobile number contains spaces or special characters",
    "mobile number contains alphabets",
}

# Must start on the OTP-verification screen (setup enters phone + sends OTP).
_OTP_SCREEN_TITLES = {
    "incorrect otp",
    "blank otp",
    "otp shorter than required length",
    "otp longer than required length",
    "resend otp",
    "repeated invalid otp attempts",
    "resend otp before timer expires",
    "edit mobile number from otp screen",
}

# Union: every test that needs a logged-OUT / fresh-install state.
_FRESH_LOGIN_TITLES = (
    _LANGUAGE_SCREEN_TITLES | _PHONE_ENTRY_TITLES | _OTP_SCREEN_TITLES
)

# Tests that need at least one item in the cart before running
_CART_TITLES = {
    "add in-stock product to cart",
    "open cart with products",
    "increase item quantity",
    "decrease item quantity",
    "remove item from cart",
    "apply valid coupon",
    "apply invalid or expired coupon",
    "apply cashback to cart",
    "apply coupon below minimum order",
    "clear all cart items",
    "decrease quantity from 1",
    "cancel item removal",
    "add same product again",
    "cart persists after app restart",
    "cart total calculation",
}

# Tests that must run from a logged-in home screen WITHOUT force-stopping first
_LOGOUT_TITLES = {
    "logout from profile/menu",
    "cancel logout confirmation",
}


def _setup_category(title: str) -> str:
    t = title.strip().lower()
    if t in _FRESH_LOGIN_TITLES:
        return "fresh_login"
    if t in _CART_TITLES:
        return "cart"
    if t in _LOGOUT_TITLES:
        return "logout"
    return "normal"


def _fresh_target(title: str) -> str:
    """Which screen a fresh_login test must START on: language|phone|otp."""
    t = title.strip().lower()
    if t in _LANGUAGE_SCREEN_TITLES:
        return "language"
    if t in _PHONE_ENTRY_TITLES:
        return "phone"
    return "otp"


# ── ADB-based navigation helpers ──────────────────────────────────────────────

def _dismiss_keyboard_and_hint() -> None:
    """Dismiss the soft keyboard and any Google phone-hint bottom-sheet.

    Tapping the upper illustration area (540, 500) dismisses both: it hits the
    scrim above a bottom-sheet (closing it) and unfocuses the field (hiding the
    keyboard). Unlike KEYCODE_BACK, it never navigates the RN app off its
    current screen.
    """
    adb.tap_xy(540, 500)
    time.sleep(1)


def _ui_has(*needles: str) -> bool:
    """True if any needle (case-insensitive) appears in the current UI dump."""
    try:
        xml = adb.dump_ui_xml().lower()
    except Exception:
        return False
    return any(n.lower() in xml for n in needles)


def _dismiss_rate_dialog() -> bool:
    """Close the 'Rate this app' prompt that pops up (e.g. right after Place
    Order) and covers the screen the assertion needs to see. Returns True if a
    prompt was dismissed."""
    if step_executor.ui_has("Rate this app", "take a little bit of your time"):
        for label in ("No thanks", "Maybe later", "Dismiss"):
            if step_executor._find_and_tap(label):
                time.sleep(1)
                return True
    return False


def _dismiss_overlays() -> None:
    """Best-effort close of every transient overlay that can hide the screen a
    test step or assertion needs: system permission dialogs, the Google phone
    hint sheet, and the 'Rate this app' prompt."""
    try:
        adb.dismiss_permission_dialogs()
    except Exception:
        pass
    try:
        _dismiss_phone_hint()
    except Exception:
        pass
    try:
        _dismiss_rate_dialog()
    except Exception:
        pass


def _dismiss_phone_hint() -> bool:
    """Dismiss the Google 'Choose a phone number' hint sheet if it is showing.

    On the phone-entry screen the app requests Play Services' Phone Number Hint,
    which overlays a "Choose a phone number" bottom-sheet (the "(555) 123-4567"
    picker). It steals focus and blocks all phone input, so login and every
    login/OTP test stall behind it. KEYCODE_BACK closes just the sheet without
    navigating the underlying React-Native screen. Returns True if a sheet was
    dismissed. Guarded by a content check so we never send a stray BACK that
    would navigate the app when no sheet is present.
    """
    if step_executor.ui_has(
        "Choose a phone number", "phone number you share", "(555) 123-4567"
    ):
        adb._run("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(1.5)
        return True
    return False


def _select_language_english() -> None:
    """On the language-selection screen, choose English and Save.

    UIAutomator-confirmed coords: English row (540, 561), Save (540, 2249).
    """
    adb.tap_xy(540, 561)    # Select English
    time.sleep(1)
    adb.tap_xy(540, 2249)   # Tap Save
    time.sleep(4)            # Phone-entry screen loads


def _enter_phone_and_send_otp() -> None:
    """On the phone-entry screen, type the test number and tap Send OTP.

    VERIFIED sequence (1080x2400): focus the phone EditText (540, 1588), fully
    clear it (MOVE_END + 12× DEL — the field can retain a partial number from a
    prior attempt), then type the full number. We do NOT tap the illustration
    scrim afterwards: an immediate scrim-tap steals focus and truncates the
    number to "+91 9". The "Send OTP" button is clickable with the keyboard
    still up, so we tap it by content-desc (robust to keyboard height) and only
    fall back to fixed coords if the accessibility lookup fails.
    """
    phone = _login_phone()
    # The Google phone-hint sheet auto-appears on this screen and blocks input —
    # close it BEFORE touching the field.
    _dismiss_phone_hint()
    adb.tap_xy(540, 1588)   # Focus phone EditText
    time.sleep(0.6)
    if _dismiss_phone_hint():   # focusing the field can re-trigger the sheet
        adb.tap_xy(540, 1588)   # re-focus after dismissing it
        time.sleep(0.5)
    adb._run("shell", "input", "keyevent", "KEYCODE_MOVE_END")
    for _ in range(12):     # Clear any leftover digits
        adb._run("shell", "input", "keyevent", "KEYCODE_DEL")
    adb._run("shell", "input", "text", phone)
    time.sleep(1)
    # Verify the number landed (the hint sheet can swallow the first attempt);
    # if it did not, dismiss the sheet and re-type once.
    if not step_executor.ui_has(phone, phone[-4:]):
        _dismiss_phone_hint()
        adb.tap_xy(540, 1588)
        time.sleep(0.5)
        adb._run("shell", "input", "keyevent", "KEYCODE_MOVE_END")
        for _ in range(12):
            adb._run("shell", "input", "keyevent", "KEYCODE_DEL")
        adb._run("shell", "input", "text", phone)
        time.sleep(1)
    # Tap Send OTP by content-desc; do NOT dismiss the keyboard first (that steals
    # focus and truncates the number). Fall back to coords only if lookup fails.
    if not step_executor._find_and_tap("send otp"):
        _dismiss_keyboard_and_hint()
        adb.tap_xy(540, 2142)
    time.sleep(7)            # OTP screen loads


def _enter_otp_and_verify() -> None:
    """Enter the test OTP into the OTP bottom-sheet.

    VERIFIED: the four visible OTP boxes are backed by a SINGLE hidden input.
    Tapping the first box (174, 2022) and typing all four digits fills every box
    and the form AUTO-SUBMITS — no Submit tap is needed. We still guard: if the
    OTP screen is somehow still showing after typing, we tap Submit explicitly.
    """
    adb.tap_xy(174, 2022)   # Focus first OTP box (single field captures all 4)
    time.sleep(0.4)
    adb._run("shell", "input", "keyevent", "KEYCODE_MOVE_END")
    for _ in range(6):      # Clear any leftover digits from a prior OTP test
        adb._run("shell", "input", "keyevent", "KEYCODE_DEL")
    adb._run("shell", "input", "text", _login_otp())
    time.sleep(6)            # 4-digit OTP auto-submits; home screen loads
    # Fallback: if it did NOT auto-submit, an explicit Submit is still on screen.
    try:
        if step_executor.ui_has("OTP Verification", "Resend OTP"):
            if not step_executor._find_and_tap("submit"):
                adb.tap_xy(540, 2249)
            time.sleep(8)
    except Exception:
        pass


# The default saved address (Patiala) is not serviceable — products show
# "Coming soon to your area". The Gurgaon "Global Foyer" address IS serviceable,
# which unblocks every commerce flow. Selected once at calibration start.
_SERVICEABLE_ADDRESS_MATCH = "global foyer"

# Reach the product order screen (serviceable location uses "Order Now", not a cart "+").
_ADD_TO_CART_STEPS = [
    {"action": "tap", "target": "dukaan"},
    {"action": "wait", "value": "2500"},
    {"action": "tap", "target": "order now"},
    {"action": "wait", "value": "2500"},
]


# ── Setup helpers ──────────────────────────────────────────────────────────────

def _ensure_serviceable_address(package: str) -> None:
    """Switch to the Gurgaon (Global Foyer) address so products are orderable.

    The default Patiala address shows "Coming soon to your area" for every
    product, which blocks all cart/checkout/order tests. The delivery address is
    account-level state, so selecting it once persists across the force-stops
    that later test setups perform.
    """
    try:
        adb.launch_main_activity(package)
        time.sleep(6)
        adb.dismiss_permission_dialogs()
        adb.tap_xy(952, 328)   # "Change" on the home header
        time.sleep(2)
        if not step_executor._find_and_tap(_SERVICEABLE_ADDRESS_MATCH):
            logger.warning("calibration: serviceable address not found in list")
        time.sleep(3)
    except Exception as exc:
        logger.warning("calibration: ensure_serviceable_address failed: %s", exc)

def _setup_normal(package: str) -> None:
    adb.dismiss_anr_dialog()
    adb.force_stop(package)
    time.sleep(0.5)
    adb.launch_main_activity(package)
    time.sleep(4)
    adb.dismiss_permission_dialogs()
    time.sleep(2)


def _setup_fresh_login(package: str, title: str) -> None:
    """Wipe auth state and navigate to the screen this test must start on.

    target == "language" : stop on the language-selection screen
    target == "phone"    : select language, stop on the empty phone-entry screen
    target == "otp"      : select language, enter phone, send OTP, stop on OTP screen
    """
    adb.dismiss_anr_dialog()
    # Clear ALL app data — this resets auth token and puts app in fresh-install state
    try:
        adb._run("shell", "pm", "clear", package)
    except Exception as exc:
        logger.warning("pm clear failed: %s", exc)
    time.sleep(1)
    # Re-grant runtime permissions (pm clear revokes them all)
    adb.grant_runtime_permissions(package)
    adb.launch_main_activity(package)
    time.sleep(5)            # allow splash → language screen transition
    adb.dismiss_permission_dialogs()

    target = _fresh_target(title)
    try:
        time.sleep(1)
        if target == "language":
            pass  # already on the language screen; test will pick a language
        elif target == "phone":
            _select_language_english()  # stop on the empty phone-entry screen
        else:  # "otp"
            _select_language_english()
            _enter_phone_and_send_otp()
    except Exception as exc:
        logger.warning("calibration: fresh_login navigation (%s) failed: %s", target, exc)
    time.sleep(1)


def _restore_login_after_fresh(package: str) -> None:
    """Re-login with test credentials so subsequent tests run logged-in.

    State-aware: a fresh_login test can leave the app on the language, phone-entry,
    or OTP screen (or already logged in if the OTP happened to be correct). Relaunch
    cleanly and drive whatever screen appears through to the home screen.
    """
    logger.info("calibration: restoring login after fresh_login test")
    try:
        adb.force_stop(package)
        time.sleep(0.5)
        # Robust state-machine login (handles language → carousel → phone → OTP),
        # then re-select a serviceable delivery address for commerce tests.
        ensure_logged_in(package)
        _ensure_serviceable_address(package)
    except Exception as exc:
        logger.warning("calibration: login restore failed: %s", exc)
    adb.dismiss_permission_dialogs()
    time.sleep(2)


# Account-only sections that appear ONLY on the authenticated home. Guest mode
# (reached by tapping the phone-screen "Skip") also shows the bottom nav
# (Dukaan/Chikitsalaya/Bazaar), so those are NOT reliable login markers — but a
# guest has no subscription, no delivery tracking, and no saved delivery address.
_LOGGED_IN_MARKERS = ("My Subscription", "Delivery Status", "Delivery to:")
# Presence of any of these means we are on a login/verify screen → NOT logged in.
_LOGIN_SCREEN_MARKERS = (
    "Send OTP", "Welcome to Shunya", "Enter Mobile Number", "Enter your mobile",
)
_OTP_SCREEN_MARKERS = ("OTP Verification", "Resend OTP")
_LANGUAGE_MARKERS = ("Select Language", "Choose Language", "भाषा", "Save & Continue")
# Android runtime-permission dialogs shown on first launch (location, then notifs).
_PERMISSION_MARKERS = (
    "access this device", "send you notifications",
    "While using the app", "Only this time",
)


def _xml_has(xml: str, *needles: str) -> bool:
    """True if any needle (case-insensitive) appears in an already-dumped XML."""
    low = xml.lower()
    return any(n.lower() in low for n in needles)


def is_logged_in(xml: str | None = None) -> bool:
    """True only if the AUTHENTICATED home screen is visible.

    Distinguishes the real logged-in home from GUEST mode: an account-only
    section (My Subscription / Delivery Status / a saved "Delivery to:" address)
    must be present, AND no login/OTP screen marker may be present. Pass a
    pre-dumped ``xml`` to avoid a redundant UI dump.
    """
    if xml is None:
        try:
            xml = adb.dump_ui_xml()
        except Exception:
            return False
    if _xml_has(xml, *_LOGIN_SCREEN_MARKERS, *_OTP_SCREEN_MARKERS):
        return False
    return _xml_has(xml, *_LOGGED_IN_MARKERS)


def ensure_logged_in(package: str, max_steps: int = 14) -> bool:
    """Drive the app from any fresh-install / login state to the AUTHENTICATED home.

    A fresh install (after pm clear) walks through: runtime-permission dialogs →
    language picker → (optional onboarding carousel) → phone entry → OTP. This is
    a small state machine that dumps the UI ONCE per iteration and advances
    whichever screen is showing, looping until the authenticated home appears.

    Speed: one dump per iteration (not the 5-6 the old version did). Correctness:
    never taps the phone-screen "Skip" (which drops into guest mode), and only
    returns True on the authenticated home — not the guest home.
    """
    adb.dismiss_anr_dialog()
    adb.launch_main_activity(package)
    time.sleep(6)

    unrecognized = 0   # consecutive iterations on a screen we can't advance
    recovered = False  # whether we've already spent our one pm-clear recovery

    for _ in range(max_steps):
        try:
            xml = adb.dump_ui_xml()
        except Exception:
            time.sleep(2)
            continue

        # Runtime-permission dialogs (location → notifications). Grant and re-loop.
        if _xml_has(xml, *_PERMISSION_MARKERS):
            adb.dismiss_permission_dialogs()
            time.sleep(1)
            continue

        # Google phone-number hint sheet overlays the phone screen and hides its
        # markers from the dump — close it, then re-loop to see the phone screen.
        if _xml_has(xml, "Choose a phone number", "phone number you share", "(555) 123-4567"):
            _dismiss_phone_hint()
            continue

        if is_logged_in(xml):
            return True

        # Language picker
        if _xml_has(xml, *_LANGUAGE_MARKERS):
            _select_language_english()
            unrecognized = 0
            continue

        # OTP screen (check BEFORE phone entry)
        if _xml_has(xml, *_OTP_SCREEN_MARKERS):
            _enter_otp_and_verify()
            unrecognized = 0
            continue

        # Phone entry — type number, send OTP, then enter OTP.
        if _xml_has(xml, *_LOGIN_SCREEN_MARKERS):
            _enter_phone_and_send_otp()
            _enter_otp_and_verify()
            unrecognized = 0
            continue

        # Onboarding carousel — has Skip/Next but no phone field. Skip to phone
        # entry. (Guarded by "not Send OTP" so we never tap the phone-screen Skip.)
        if _xml_has(xml, "Next", "Get Started", "Skip") and not _xml_has(xml, "Send OTP"):
            if not step_executor._find_and_tap("skip"):
                adb.tap_xy(126, 2177)  # bottom-left Skip fallback
            unrecognized = 0
            time.sleep(2)
            continue

        # Unrecognized screen. The app markers above are all English, so a
        # non-English login screen (e.g. after the "Select Hindi" test leaves the
        # app in Hindi) lands here. Once we've been stuck for 2 iterations, spend
        # a one-time pm-clear recovery: wiping app data returns to the language
        # picker, where _select_language_english forces a clean English login.
        unrecognized += 1
        if unrecognized >= 2 and not recovered:
            recovered = True
            unrecognized = 0
            logger.info("ensure_logged_in: unrecognized screen — pm-clear recovery")
            try:
                adb._run("shell", "pm", "clear", package)
                time.sleep(1)
                adb.grant_runtime_permissions(package)
                adb.launch_main_activity(package)
                time.sleep(5)
            except Exception as exc:
                logger.warning("ensure_logged_in: pm-clear recovery failed: %s", exc)
            continue

        time.sleep(2)

    return is_logged_in()


def _setup_cart(package: str) -> None:
    """Launch app, add an item to cart, then leave Maestro ready for test steps."""
    adb.dismiss_anr_dialog()
    adb.force_stop(package)
    time.sleep(0.5)
    adb.launch_main_activity(package)
    time.sleep(4)
    adb.dismiss_permission_dialogs()
    time.sleep(2)
    # Add an item to the cart via ADB navigation so cart tests have content.
    try:
        step_executor.execute_steps(_ADD_TO_CART_STEPS)
    except Exception as exc:
        logger.warning("calibration: add-to-cart setup failed: %s", exc)
    time.sleep(1)


def _setup_logout(package: str) -> None:
    """Ensure app is running and logged in — do NOT force-stop."""
    adb.dismiss_anr_dialog()
    pid = None
    try:
        pid = adb._run("shell", "pidof", package).strip()
    except Exception:
        pass
    if not pid:
        adb.launch_main_activity(package)
        time.sleep(4)
        adb.dismiss_permission_dialogs()
        time.sleep(2)


# ── Main calibration task ──────────────────────────────────────────────────────

@celery_app.task(name=TASK_CALIBRATE, bind=True, max_retries=0)
def run_calibration(self, run_id: str) -> None:
    logger.info("calibration start run_id=%s", run_id)
    run_uuid = UUID(run_id)

    if get_calibration_status(run_id) == "running":
        logger.warning("calibration already running for %s — skipping duplicate", run_id)
        return

    # Phase F2: use this run's uploaded login credentials (if any) for the setup login.
    load_run_credentials(run_id)

    set_calibration_status(run_id, "running")

    try:
        with session_scope() as session:
            run = session.get(Run, run_uuid)
            if run is None:
                set_calibration_status(run_id, "failed")
                return
            package_name = (run.static_report or {}).get("package_name") or run.upload.package_name or ""
            test_cases = (
                session.query(TestCase)
                .filter(TestCase.run_id == run_uuid)
                .order_by(TestCase.priority)
                .all()
            )
            tc_data = [
                {
                    "id": str(tc.id),
                    "title": tc.title or "",
                    "steps": list(tc.steps or []),
                    "existing_assertion": tc.assertion_text,
                }
                for tc in test_cases
            ]

        # Run fresh_login tests LAST. They pm-clear (log the app out), so keeping
        # them at the end prevents their wiped state from cascading into the
        # logged-in tests. Priority order is preserved within each group.
        tc_data.sort(key=lambda t: _setup_category(t["title"]) == "fresh_login")

        if not package_name:
            logger.error("calibration: package_name missing for run_id=%s", run_id)
            set_calibration_status(run_id, "failed")
            return

        if not adb.is_device_available():
            logger.error("calibration: no device for run_id=%s", run_id)
            set_calibration_status(run_id, "failed")
            return

        from qa_ai.vision import infer_assertion

        # Pre-grant runtime permissions so location/notification dialogs never
        # appear and pollute calibration screenshots.
        adb.grant_runtime_permissions(package_name)

        # Switch to a serviceable delivery address so commerce flows are orderable.
        _ensure_serviceable_address(package_name)

        results: list[dict] = []
        prev_category: str = "normal"

        for tc in tc_data:
            tc_id    = tc["id"]
            title    = tc["title"]
            steps    = tc["steps"]
            category = _setup_category(title)

            logger.info("calibration: [%s] '%s' (%s)", category, title, tc_id)

            step_descs = [
                step.get("description") or f"{step.get('action', '')} {step.get('target', '')}".strip()
                for step in steps
                if isinstance(step, dict)
            ]

            # If last test wiped auth, restore login before running a normal test
            if prev_category == "fresh_login" and category not in ("fresh_login",):
                _restore_login_after_fresh(package_name)

            # Set up the correct app state for this test category
            try:
                if category == "fresh_login":
                    _setup_fresh_login(package_name, title)
                elif category == "cart":
                    _setup_cart(package_name)
                elif category == "logout":
                    _setup_logout(package_name)
                else:
                    _setup_normal(package_name)
            except Exception as exc:
                logger.warning("calibration: setup failed for '%s': %s", title, exc)

            # Run the test interaction steps via ADB + UIAutomator. Maestro's
            # text selectors don't work on this RN app (see step_executor), so we
            # drive each step directly by locating elements in the UI dump.
            try:
                passed = step_executor.execute_steps(steps)
            except Exception as exc:
                logger.warning("calibration: step execution failed for %s: %s", tc_id, exc)
                passed = False

            # Safety net: clear any late-appearing permission dialog so it does
            # not end up in the screenshot the vision model analyses.
            adb.dismiss_permission_dialogs()

            try:
                image_bytes = adb.screenshot()
            except Exception as exc:
                logger.warning("calibration: screenshot failed for %s: %s", tc_id, exc)
                results.append({
                    "tc_id": tc_id, "title": title,
                    "assertion_text": None, "confidence": "low",
                    "reasoning": f"screenshot error: {exc}",
                    "screenshot_key": None, "status": "error",
                })
                prev_category = category
                time.sleep(_DELAY_BETWEEN_TESTS_S)
                continue

            screenshot_key = _upload_screenshot(run_id, tc_id, image_bytes)
            vision = infer_assertion(image_bytes, title, step_descs)

            results.append({
                "tc_id": tc_id,
                "title": title,
                "assertion_text": vision.assertion_text,
                "confidence": vision.confidence,
                "reasoning": vision.reasoning,
                "screenshot_key": screenshot_key,
                "test_passed": passed,
                "status": "ok",
            })

            logger.info(
                "calibration: '%s' → assertion=%r confidence=%s",
                title, vision.assertion_text, vision.confidence,
            )

            set_calibration_results(run_id, results)
            prev_category = category
            time.sleep(_DELAY_BETWEEN_TESTS_S)

        set_calibration_results(run_id, results)
        set_calibration_status(run_id, "done")
        logger.info("calibration complete run_id=%s results=%d", run_id, len(results))

    except Exception as exc:
        logger.exception("calibration failed run_id=%s: %s", run_id, exc)
        set_calibration_status(run_id, "failed")


def _upload_screenshot(run_id: str, tc_id: str, image_bytes: bytes) -> str | None:
    try:
        from qa_core import storage
        key = f"calibration/{run_id}/{tc_id}.png"
        storage.upload_bytes(image_bytes, key, content_type="image/png")
        return key
    except Exception as exc:
        logger.warning("calibration: screenshot upload failed: %s", exc)
        return None
