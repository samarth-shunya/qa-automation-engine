"""Data-driven login for any app (FLUTTER_ENGINE_PLAN.md Phase F3).

A login recipe = {"steps": [...], "success_markers": [...]} authored per app and
carried on the run (Redis run:{id}:login_recipe, set by the parser). This module
runs it generically through step_executor. When no recipe exists, ensure_logged_in
delegates to the legacy Shunya path in calibrator, so existing uploads are
unchanged.
"""

from __future__ import annotations

import logging
import time

from worker_dynamic import adb, calibrator, step_executor

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3          # whole-recipe retries
# Settle time after each step. Slow (JIT) debug builds need a beat to navigate to
# the next screen before the following step fires — too short and a tap/input
# lands on the previous screen or an OS overlay (dialer/launcher). ~3s matched a
# clean Shunya login in testing.
_STEP_PAUSE_S = 3.0
_SUCCESS_POLLS = 6         # after the steps, poll this many times for the terminal screen
_SUCCESS_POLL_S = 2.0      # ...waiting this long between polls (covers a slow OTP→home load)


def load_login_recipe(run_id: str) -> dict | None:
    """Load this run's login recipe from Redis (set by the parser). None when
    absent or Redis is unreachable → the caller falls back to the legacy path."""
    try:
        from qa_core.pubsub import get_run_login_recipe
        return get_run_login_recipe(run_id)
    except Exception as exc:
        logger.warning("login: could not load recipe for %s: %s", run_id, exc)
        return None


def _logged_in(success_markers: list[str]) -> bool:
    return bool(success_markers) and step_executor.ui_has(*success_markers)


def run_login_recipe(package: str, recipe: dict) -> bool:
    """Drive the app to a logged-in state using the recipe.

    Idempotent: returns immediately if already logged in. Each attempt force-stops
    and relaunches FRESH, so a failed attempt never re-types into a mid-flow screen
    (which is what mixes up the phone/OTP fields — a retry typing the number into
    the OTP box, etc.). The persisted session survives force-stop, so an
    already-logged-in app short-circuits without ever running a step.
    """
    steps = recipe.get("steps") or []
    success = recipe.get("success_markers") or []
    # On-screen text from the recipe's own steps — lets us tell "we're on a login
    # screen (logged out)" apart from "home is just slow to render (logged in)".
    recipe_targets = [s["target"] for s in steps if s.get("target")]

    for _ in range(_MAX_ATTEMPTS):
        adb.dismiss_anr_dialog()
        adb.force_stop(package)
        # Pre-grant common runtime permissions so a first-launch permission dialog
        # can't sit over the app and derail the steps (pm-clear revokes them).
        adb.grant_runtime_permissions(package)
        adb.launch_main_activity(package)
        time.sleep(6)

        # Confirm login state BEFORE touching any field. Poll for a slow-rendering
        # logged-in home, but break the instant a login/recipe screen appears so a
        # logged-out app signs in without waiting the whole window.
        on_login_screen = not recipe_targets  # if undetectable, just proceed
        for _ in range(_SUCCESS_POLLS):
            calibrator._dismiss_overlays()
            if _logged_in(success):
                return True
            if recipe_targets and step_executor.ui_has(*recipe_targets):
                on_login_screen = True
                break
            time.sleep(_SUCCESS_POLL_S)
        if not on_login_screen:
            continue  # not logged in and no login screen seen → fresh relaunch

        # Run the login steps from the fresh login screen.
        for step in steps:
            calibrator._dismiss_overlays()
            target = step.get("target") or ""
            if step.get("optional") and target and not step_executor.ui_has(target):
                continue  # optional step whose target isn't on screen → skip
            try:
                step_executor.execute_steps([step])
            except Exception as exc:
                logger.warning("login: step %s failed: %s", step, exc)
            time.sleep(_STEP_PAUSE_S)

        # The last transition (e.g. OTP auto-submit → home) can take several seconds;
        # poll for the terminal screen before giving up on this attempt.
        for _ in range(_SUCCESS_POLLS):
            calibrator._dismiss_overlays()
            if _logged_in(success):
                return True
            time.sleep(_SUCCESS_POLL_S)

    logger.warning("login: recipe did not reach success_markers for %s", package)
    return False


def ensure_logged_in(package: str, recipe: dict | None) -> bool:
    """Recipe present → run it (idempotent). Recipe None → legacy Shunya path."""
    if recipe is None:
        return calibrator.ensure_logged_in(package)
    return run_login_recipe(package, recipe)


def prepare_fresh(package: str) -> None:
    """Put the app in a logged-out fresh-install state (for login-screen tests).
    App-agnostic: pm clear + launch; the test's own steps take over from the
    first screen."""
    adb.dismiss_anr_dialog()
    try:
        adb._run("shell", "pm", "clear", package)
    except Exception as exc:
        logger.warning("login: pm clear failed for %s: %s", package, exc)
    time.sleep(1)
    try:
        adb.grant_runtime_permissions(package)
    except Exception:
        pass
    adb.launch_main_activity(package)
    time.sleep(5)
    calibrator._dismiss_overlays()
