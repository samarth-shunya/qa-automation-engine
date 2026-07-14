"""Celery task: run_dynamic_execution (MASTERPLAN §11 — v0.2 heavy plane).

Phase 2 additions (MASTERPLAN Phase 2):
  - Step-by-step executor with self-healing fallback when Maestro fails on a step.
  - Chaos suite: airplane mode, rotation, bg/fg, low-memory run after smoke.
  - mitmproxy API interception (Week 10): captures HTTPS traffic → HAR → RUNTIME
    endpoints in DB + lightweight fuzz probes (invalid token, empty body).

Flow:
  1. Acquire device lease (Redis semaphore, backpressure for q.dynamic).
  2. Install APK → smoke suite via Maestro + self-heal fallback (inside MitmContext).
  3. Chaos suite: four ADB-level destructive scenarios.
  4. Publish FRAME / STEP / FINDING events to Redis pubsub (gateway WS forwards).
  5. Save HAR → MinIO; parse RUNTIME endpoints → DB; run fuzz → save findings.
  6. Release lease → enqueue report worker.

If no device is available the run is marked FAILED but still forwarded to the
report worker so static + aigen findings are included in the output.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
import threading
import time
import uuid
from uuid import UUID

from qa_core import storage
from qa_core.celery_app import TASK_DYNAMIC, TASK_REPORT, celery_app, enqueue
from qa_core.pubsub import (
    publish_event,
    refresh_device,
    release_device,
    set_latest_frame,
    signal_emulator_start,
    wait_for_device,
)
from qa_db import Endpoint, Execution, Finding, Run, session_scope
from qa_shared.enums import EndpointSource, EventKind, ExecutionStatus, RunStatus, StepAction
from qa_shared.events import FindingPayload, FramePayload, RunEvent, StatusPayload, StepPayload

from worker_dynamic import adb, calibrator, chaos_runner, login, maestro_runner, step_executor
from worker_dynamic.detectors import anr as anr_detector
from worker_dynamic.detectors import crash as crash_detector
from worker_dynamic.intercept import mitm as intercept
from worker_dynamic.selfheal import locator as selfheal

logger = logging.getLogger(__name__)


@celery_app.task(name=TASK_DYNAMIC, bind=True, max_retries=0)
def run_dynamic_execution(self, run_id: str) -> None:
    logger.info("dynamic start run_id=%s", run_id)
    run_uuid = UUID(run_id)  # convert once; all session.get() calls use run_uuid

    # ── 1. Load run metadata ──────────────────────────────────────────────────
    with session_scope() as session:
        run = session.get(Run, run_uuid)
        if run is None or run.status == RunStatus.CANCELLED.value:
            return
        apk_key = run.upload.apk_key
        package_name = (run.static_report or {}).get("package_name") or run.upload.package_name or ""
        launchable = (run.static_report or {}).get("launchable_activity") or ""

    # Static analysis (which extracts package_name via aapt2) runs in parallel
    # with parsing. When a run is launched manually right after "Tests Ready"
    # (Run selected / Run all), static may not have finished yet — so wait for it
    # to populate package_name instead of failing on the race.
    if not package_name:
        logger.info("dynamic: package_name not ready for run_id=%s — waiting for static analysis", run_id)
        for _ in range(40):  # up to ~120s
            time.sleep(3)
            with session_scope() as session:
                run = session.get(Run, run_uuid)
                if run is None or run.status == RunStatus.CANCELLED.value:
                    return
                package_name = (run.static_report or {}).get("package_name") or (
                    run.upload.package_name if run.upload else ""
                ) or ""
                launchable = launchable or (run.static_report or {}).get("launchable_activity") or ""
            if package_name:
                logger.info("dynamic: package_name ready for run_id=%s: %s", run_id, package_name)
                break

    if not package_name:
        logger.error("dynamic: package_name missing for run_id=%s — cannot launch app", run_id)
        _mark_failed(run_id, "Package name not found in static analysis — re-upload the APK or check aapt2 output")
        enqueue(TASK_REPORT, run_id=run_id)
        return

    with session_scope() as session:
        run = session.get(Run, run_uuid)
        if run is None:
            return
        # Load all user-uploaded test cases (parser already capped at 100).
        _all_tc = list(run.test_cases)
        smoke_cases = [
            {
                "id": str(tc.id),
                "title": tc.title,
                "steps": tc.steps or [],
                "suite": tc.suite,
                "assertion": tc.assertion_text,
                # Phase E (auto-assertions): the test's OWN expected outcome, used
                # as the pass/fail oracle when no calibrated assertion_text exists.
                "expected": _expected_from_steps(tc.steps),
                "setup": tc.setup,   # Phase F3 per-test login_state ({"mode": ...} or None)
            }
            for tc in _all_tc
        ]

    # Execution order: login / OTP / onboarding tests run FIRST, then normal,
    # then cart, and logout LAST (it tears down the session). Stable sort keeps
    # priority order within each group.
    def _exec_order(tc: dict) -> int:
        title = (tc["title"] or "").lower()
        category = calibrator._setup_category(tc["title"] or "")
        if category == "fresh_login" or "login" in title or "otp" in title:
            return 0  # auth: login / OTP / onboarding — first
        if category == "logout":
            return 3  # logout tears down the session — last
        if category == "cart":
            return 2
        return 1  # normal

    smoke_cases.sort(key=_exec_order)

    # Optional single-test filter for isolated, observable runs: set QA_ONLY_TITLE
    # to a substring of the test title and only matching cases run (login still
    # happens first via ensure_logged_in). Streams to the live view like any run.
    # Per-run test selection set by the UI's "Run selected modules" action: a
    # Redis list of test-case ids. When present, only those cases run.
    _selected_applied = False
    try:
        from qa_core.pubsub import _sync_client

        _raw = _sync_client().get(f"run:{run_id}:only_test_ids")
        if _raw:
            _ids = set(json.loads(_raw))
            _filtered = [tc for tc in smoke_cases if tc["id"] in _ids]
            if _filtered:
                smoke_cases = _filtered
                _selected_applied = True
                logger.info(
                    "dynamic: run-selected → %d case(s): %s",
                    len(smoke_cases), [tc["title"] for tc in smoke_cases],
                )
    except Exception as exc:
        logger.warning("dynamic: run-selected filter failed: %s", exc)

    # Fallback CLI filter: QA_ONLY_TITLE = comma-separated title substrings.
    if not _selected_applied:
        _only = os.environ.get("QA_ONLY_TITLE", "").strip().lower()
        if _only:
            _wanted = [t.strip() for t in _only.split(",") if t.strip()]
            _filtered = [
                tc for tc in smoke_cases
                if any(w in (tc["title"] or "").lower() for w in _wanted)
            ]
            if _filtered:
                smoke_cases = _filtered
                logger.info(
                    "dynamic: QA_ONLY_TITLE=%r → running %d case(s): %s",
                    _only, len(smoke_cases), [tc["title"] for tc in smoke_cases],
                )

    # ── 2. Connect to device (with optional wait for dev machines) ───────────
    adb_host = os.environ.get("ADB_HOST", "")
    adb_port = int(os.environ.get("ADB_PORT", "5555"))
    wait_secs = int(os.environ.get("WAIT_FOR_DEVICE_SECS", "0"))

    def _try_connect() -> bool:
        # Robustly (re)attach the host emulator, resetting a half-open link so a
        # rebooted emulator doesn't hang the run. Self-healing wiring.
        if adb_host:
            return adb.ensure_connected(adb_host, adb_port)
        return adb.is_device_available()

    if not _try_connect():
        if wait_secs > 0:
            logger.info("dynamic: no device yet — signalling emulator agent, waiting up to %ds for run_id=%s", wait_secs, run_id)
            signal_emulator_start(run_id)
            publish_event(RunEvent(
                run_id=run_uuid,
                kind=EventKind.STATUS,
                status=StatusPayload(status=RunStatus.PARSED),
            ))
            deadline = time.time() + wait_secs
            while time.time() < deadline:
                time.sleep(5)
                if _try_connect():
                    logger.info("dynamic: device found after wait for run_id=%s", run_id)
                    break
            else:
                logger.warning("dynamic: no device after %ds for run_id=%s — skipping", wait_secs, run_id)

    if not adb.is_device_available():
        logger.warning("dynamic: no device for run_id=%s — skipping to report", run_id)
        _mark_failed(run_id, "No Android device or emulator available")
        enqueue(TASK_REPORT, run_id=run_id)
        return

    # ── 3. Acquire device lease ───────────────────────────────────────────────
    lease_token = str(uuid.uuid4())
    if not wait_for_device(lease_token, timeout_s=600):
        logger.warning("dynamic: lease timeout run_id=%s", run_id)
        _mark_failed(run_id, "Device lease timeout (>10min queue)")
        enqueue(TASK_REPORT, run_id=run_id)
        return

    try:
        _execute(run_id, run_uuid, apk_key, package_name, launchable, smoke_cases, lease_token)
    except Exception as exc:
        logger.exception("dynamic: unhandled error run_id=%s: %s", run_id, exc)
        _mark_failed(run_id, str(exc))
    finally:
        release_device(lease_token)

    enqueue(TASK_REPORT, run_id=run_id)
    logger.info("dynamic done run_id=%s", run_id)


def _execute(
    run_id: str,
    run_uuid: UUID,
    apk_key: str,
    package_name: str,
    launchable: str,
    smoke_cases: list[dict],
    lease_token: str,
) -> None:
    # ── Set status → RUNNING ──────────────────────────────────────────────────
    with session_scope() as session:
        run = session.get(Run, run_uuid)
        if run:
            run.status = RunStatus.RUNNING.value

    publish_event(
        RunEvent(
            kind=EventKind.STATUS,
            run_id=run_uuid,
            status=StatusPayload(status=RunStatus.RUNNING),
        )
    )

    # Background thread: refresh the device lease every 60s so long test suites
    # don't cause the 5-min TTL to expire and allow another task to steal the device.
    _stop_refresh = threading.Event()

    def _refresh_loop() -> None:
        while not _stop_refresh.wait(60):
            refresh_device(lease_token)

    _refresh_thread = threading.Thread(target=_refresh_loop, daemon=True, name="lease-refresh")
    _refresh_thread.start()

    try:
        _run_execution_body(run_id, run_uuid, apk_key, package_name, launchable, smoke_cases, lease_token)
    finally:
        _stop_refresh.set()


def _run_execution_body(
    run_id: str,
    run_uuid: UUID,
    apk_key: str,
    package_name: str,
    launchable: str,
    smoke_cases: list[dict],
    lease_token: str,
) -> None:
    # ── Download + install APK (outside proxy — no need to capture install) ───
    with tempfile.NamedTemporaryFile(suffix=".apk", delete=False) as f:
        apk_path = f.name
    try:
        adb.clear_logcat()
        # Skip the APK reinstall when the app is already present. `adb install -r`
        # over the ADB-TCP bridge can hang for the full timeout, and for repeated
        # runs of the same build the reinstall is unnecessary. Only download +
        # install when the package is actually missing from the device.
        if package_name and adb.is_installed(package_name):
            logger.info(
                "dynamic: %s already installed — skipping APK reinstall", package_name
            )
        else:
            storage.download_to(apk_key, apk_path)
            adb.install(apk_path)
            if package_name and not adb.is_installed(package_name):
                raise RuntimeError(
                    f"APK installed without error but package '{package_name}' not found "
                    "on device — possible ABI mismatch or signature conflict"
                )
    finally:
        if os.path.exists(apk_path):
            os.unlink(apk_path)

    # Disable system animations so UI transitions don't slow down Maestro steps.
    for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        try:
            adb._run("shell", "settings", "put", "global", setting, "0")
        except Exception:
            pass

    if not smoke_cases:
        logger.info("dynamic: no smoke cases for run_id=%s", run_id)
        return

    device_id = os.environ.get("ANDROID_SERIAL", "emulator-5554")

    # session_exec_uuid: used for chaos/HAR artifacts that aren't tied to a specific test case
    session_exec_row = Execution(run_id=run_uuid, device_id=device_id)
    with session_scope() as session:
        session.add(session_exec_row)
        session.flush()
        session_exec_uuid = session_exec_row.id

    exec_uuid = session_exec_uuid  # default for chaos/HAR

    # ── Start mitmproxy → run smoke via Maestro (handles launch) + chaos ────────
    with intercept.MitmContext(package_name) as mitm_session:
        # ── Phase A: create all Execution rows and mark every test "running" ──
        # All rows are created upfront so the UI shows the full test list immediately.
        exec_rows: dict[str, UUID] = {}
        for idx, tc in enumerate(smoke_cases):
            tc_uuid = UUID(tc["id"])
            case_exec_row = Execution(
                run_id=run_uuid,
                test_case_id=tc_uuid,
                device_id=device_id,
            )
            with session_scope() as session:
                session.add(case_exec_row)
                session.flush()
                exec_rows[tc["id"]] = case_exec_row.id

            publish_event(
                RunEvent(
                    kind=EventKind.STEP,
                    run_id=run_uuid,
                    execution_id=exec_rows[tc["id"]],
                    step=StepPayload(index=idx, action=tc["title"], status="running"),
                )
            )

        # ── Phase B+C: run each test case via ADB + UIAutomator ───────────────
        # Maestro cannot see this app's React-Native elements (its accessibility
        # tree exposes labels via content-desc that tapOn:text can't match), so
        # every navigation step is silently skipped and tests never leave the
        # home screen. We drive each step directly through the live UI hierarchy
        # (worker_dynamic.step_executor) — the same approach used by calibration.
        logger.info("dynamic: running %d cases via ADB executor for run_id=%s", len(smoke_cases), run_id)

        # Take a screenshot every 5 s so the Live Emulator panel shows progress.
        # Started BEFORE login so the ~1-2 min authentication flow is observable
        # in the UI instead of showing a blank/stale frame.
        _stop_frames = threading.Event()
        _frame_idx = [0]

        def _frame_loop() -> None:
            while not _stop_frames.wait(5):
                try:
                    frame_bytes = adb.screenshot()
                    ts_ms = int(time.time() * 1000)
                    frame_key = f"screenshots/{run_id}/batch/{_frame_idx[0]}.png"
                    storage.upload_bytes(frame_bytes, frame_key, "image/png")
                    set_latest_frame(run_id, frame_key)
                    _frame_idx[0] += 1
                    publish_event(RunEvent(
                        kind=EventKind.FRAME,
                        run_id=run_uuid,
                        execution_id=session_exec_uuid,
                        frame=FramePayload(
                            image_key=frame_key,
                            image_b64=base64.b64encode(frame_bytes).decode(),
                            ts_ms=ts_ms,
                        ),
                    ))
                except Exception:
                    pass

        _frame_thread = threading.Thread(target=_frame_loop, daemon=True, name="batch-frames")
        _frame_thread.start()

        # One-time device prep: suppress system ANR/crash dialogs (Play Services
        # on the emulator is flaky) and pre-grant common runtime permissions so
        # location/notification dialogs don't pollute the test screens.
        try:
            adb._run("shell", "settings", "put", "global", "hide_error_dialogs", "1")
        except Exception:
            pass
        try:
            adb.grant_runtime_permissions(package_name)
        except Exception:
            pass
        # Phase F2: load this run's uploaded login credentials (if any) so the
        # login below uses the app's own test account instead of the deployment
        # default. No-op when the uploaded file declared none.
        try:
            calibrator.load_run_credentials(run_id)
        except Exception as exc:
            logger.warning("dynamic: load_run_credentials: %s", exc)
        # Log in FIRST so every downstream test runs in an authenticated state.
        # The prior run's login/OTP tests pm-clear the app, so it commonly starts
        # on the language → onboarding-carousel → phone → OTP flow; ensure_logged_in
        # is a state machine that drives whichever screen appears through to home.
        # Phase F3: load this run's app.login recipe (None ⇒ legacy Shunya path).
        login_recipe = login.load_login_recipe(run_id)
        try:
            if not login.ensure_logged_in(package_name, login_recipe):
                logger.warning("dynamic: could not confirm login for run_id=%s", run_id)
        except Exception as exc:
            logger.warning("dynamic: ensure_logged_in: %s", exc)
        # Then select an orderable delivery address so commerce flows work.
        try:
            calibrator._ensure_serviceable_address(package_name)
        except Exception as exc:
            logger.warning("dynamic: ensure_serviceable_address: %s", exc)

        prev_category = "normal"
        try:
            for idx, tc in enumerate(smoke_cases):
                tc_id = tc["id"]
                exec_uuid = exec_rows[tc_id]

                # Per-category setup so each test starts on the screen it expects
                # (reuses the calibration setup logic):
                #   normal  → force-stop + launch (logged-in home)
                #   cart    → launch + pre-add an item to the cart
                #   logout  → ensure running, do NOT force-stop
                #   fresh_login → pm-clear → navigate to language/phone/OTP screen
                # If the previous test wiped auth (fresh_login), log back in first.
                # Per-test setup. Phase F3: when a login recipe is present, use the
                # test's login_state (auto/fresh/current); otherwise keep the legacy
                # Shunya category behaviour byte-for-byte.
                category = calibrator._setup_category(tc["title"] or "")  # legacy + ordering
                setup = tc.get("setup") or {}
                mode = setup.get("mode")
                try:
                    if login_recipe is not None:
                        if mode == "fresh":
                            login.prepare_fresh(package_name)
                        elif mode == "current":
                            pass  # run as-is (e.g. logout tests)
                        else:  # auto (default): ensure the session (idempotent)
                            login.ensure_logged_in(package_name, login_recipe)
                    else:
                        if prev_category == "fresh_login" and category != "fresh_login":
                            calibrator._restore_login_after_fresh(package_name)
                        if category == "fresh_login":
                            calibrator._setup_fresh_login(package_name, tc["title"] or "")
                        elif category == "cart":
                            calibrator._setup_cart(package_name)
                        elif category == "logout":
                            calibrator._setup_logout(package_name)
                        else:
                            calibrator._setup_normal(package_name)
                except Exception as exc:
                    logger.warning("dynamic: setup failed for %s: %s", tc_id, exc)
                prev_category = category

                # Close any transient overlay (permission dialog, Google phone
                # hint, 'Rate this app') so the first step can't tap into it.
                try:
                    calibrator._dismiss_overlays()
                except Exception:
                    pass

                # Drive the test steps through the UI hierarchy.
                try:
                    steps_ok = step_executor.execute_steps(tc.get("steps", []))
                except Exception as exc:
                    logger.warning("dynamic: step execution failed for %s: %s", tc_id, exc)
                    steps_ok = False

                # Clear any late overlay before the assertion check / screenshot:
                # permission dialogs, the Google phone hint (hides phone/OTP-screen
                # assertions like the Hindi welcome), and the 'Rate this app'
                # prompt (pops up over the Order Placed screen).
                try:
                    calibrator._dismiss_overlays()
                except Exception:
                    adb.dismiss_permission_dialogs()
                # The Google "Choose a phone number" autofill sheet can cover a login
                # screen right when the oracle runs, hiding the expected text and
                # causing a spurious FAIL. Dismiss it so the assertion sees real UI.
                try:
                    step_executor._dismiss_phone_hint()
                except Exception:
                    pass

                # Pass/fail oracle: prefer a calibrated assertion; otherwise use the
                # test case's OWN expected outcome (Phase E — auto-assertions), so an
                # uploaded test needs no separate calibration. Only if neither exists
                # do we fall back to "all steps applied".
                assertion = (tc.get("assertion") or tc.get("expected") or "").strip()
                if assertion:
                    passed = step_executor.ui_has(assertion)
                else:
                    passed = steps_ok

                _capture_screenshot(run_id, run_uuid, exec_uuid, idx)
                _capture_findings(run_id, run_uuid, exec_uuid, idx, package_name)

                step_status = ExecutionStatus.PASS if passed else ExecutionStatus.FAIL
                publish_event(
                    RunEvent(
                        kind=EventKind.STEP,
                        run_id=run_uuid,
                        execution_id=exec_uuid,
                        step=StepPayload(
                            index=idx,
                            action=tc["title"],
                            status=step_status,
                            healed=False,
                        ),
                    )
                )

                with session_scope() as session:
                    er = session.get(Execution, exec_uuid)
                    if er:
                        er.status = step_status.value
        finally:
            _stop_frames.set()

        # Phase 2: chaos suite (linked to session exec, not a specific test case)
        if launchable:
            logger.info("dynamic: running chaos suite for run_id=%s", run_id)
            chaos_findings = chaos_runner.run_all(package_name, launchable)
            for fd in chaos_findings:
                _save_finding(run_uuid, session_exec_uuid, fd)

    # ── Phase 2 Week 10: process HAR (proxy stopped above) ───────────────────
    _process_har(mitm_session.har_entries, run_uuid, session_exec_uuid, run_id)


def _process_har(
    har_entries: list[dict],
    run_uuid: UUID,
    exec_uuid: UUID,
    run_id: str,
) -> None:
    """Upload HAR to storage, persist RUNTIME endpoints, run fuzz probes."""
    if not har_entries:
        return

    # 1. Upload HAR to MinIO / GCS
    try:
        har_blob = json.dumps(
            {"log": {"version": "1.2", "entries": har_entries}},
            ensure_ascii=False,
        ).encode()
        har_key = f"artifacts/{run_id}/{exec_uuid}/traffic.har"
        storage.upload_bytes(har_blob, har_key, "application/json")
        with session_scope() as session:
            exec_row = session.get(Execution, exec_uuid)
            if exec_row:
                exec_row.har_key = har_key
        logger.info("dynamic: HAR saved → %s (%d bytes)", har_key, len(har_blob))
    except Exception as exc:
        logger.warning("dynamic: HAR upload failed: %s", exc)

    # 2. Persist RUNTIME endpoint rows
    try:
        endpoints = intercept.parse_endpoints(har_entries)
        with session_scope() as session:
            for ep in endpoints:
                session.add(
                    Endpoint(
                        run_id=run_uuid,
                        source=EndpointSource.RUNTIME.value,
                        method=ep["method"],
                        url_template=ep["url_template"],
                        host=ep["host"],
                        auth_type=ep["auth_type"],
                        observed_status=ep["observed_status"],
                        latency_ms=ep["latency_ms"],
                    )
                )
        logger.info("dynamic: saved %d RUNTIME endpoints", len(endpoints))
    except Exception as exc:
        logger.warning("dynamic: endpoint save failed: %s", exc)

    # 3. Fuzz probes
    try:
        from worker_dynamic.intercept.replayer import fuzz

        fuzz_findings = fuzz(har_entries)
        for fd in fuzz_findings:
            _save_finding(run_uuid, exec_uuid, fd)
        if fuzz_findings:
            logger.info("dynamic: fuzz produced %d findings", len(fuzz_findings))
    except Exception as exc:
        logger.warning("dynamic: fuzz failed: %s", exc)


def _run_case_with_selfheal(
    tc: dict,
    package_name: str,
    run_uuid: UUID,
    exec_uuid: UUID,
) -> tuple[bool, bool]:
    """Run a test case. Returns (passed, any_step_healed).

    Strategy:
      1. Try the full Maestro flow (fast path — covers most cases).
      2. On failure, save a finding with the Maestro output so the user can see
         WHY it failed, then retry step-by-step with the self-heal locator chain.
    """
    steps = tc.get("steps", [])
    flow_yaml = maestro_runner.generate_flow(package_name, steps)
    passed, output = maestro_runner.run_flow(flow_yaml)
    if passed:
        return True, False

    # Persist Maestro's error output so it shows up in the findings panel.
    # Wrapped in try/except: a DB error here must NOT abort the smoke loop or
    # the step-complete event would never be published, leaving the UI spinning.
    error_snippet = (output or "").strip()[-3000:]
    if error_snippet:
        try:
            _save_finding(
                run_uuid,
                exec_uuid,
                {
                    "type": "flow_error",
                    "severity": "HIGH",
                    "title": f"Test flow failed: {tc['title']}",
                    "root_cause": error_snippet,
                    "repro_steps": [
                        f"Run: maestro test <flow.yaml> for package {package_name}",
                        "Check that the app launches without crashing",
                        "Verify the package name matches the installed APK",
                    ],
                    "suggested_fix": "Check the Maestro output above for the exact failure reason (crash, missing element, timeout, etc.)",
                },
            )
        except Exception as exc:
            logger.warning("maestro error finding save failed: %s", exc)

    # Fast path failed — try step by step with self-heal
    logger.info("maestro flow failed for '%s', entering self-heal mode", tc["title"])
    any_healed = False
    all_passed = True

    for step in steps:
        step_ok, step_healed = _run_step_with_selfheal(step, package_name)
        if step_healed:
            any_healed = True
        if not step_ok:
            all_passed = False

    return all_passed, any_healed


def _run_step_with_selfheal(step: dict, package_name: str) -> tuple[bool, bool]:
    """Run a single step. Returns (passed, healed).

    For TAP / ASSERT_VISIBLE actions: fall back to the self-heal locator chain
    if Maestro can't find the element.
    """
    action = step.get("action", "")
    target = step.get("target") or ""

    # Single-step Maestro flow — don't reset state; the app is already open
    flow_yaml = maestro_runner.generate_flow(package_name, [step], reset_state=False)
    passed, _ = maestro_runner.run_flow(flow_yaml)
    if passed:
        return True, False

    # LAUNCH: fall back to ADB when Maestro can't launch (not installed, driver down)
    if action == StepAction.LAUNCH:
        launched = False
        if target and "." in target and target != package_name:
            try:
                adb.launch(package_name, target)
                launched = True
            except Exception:
                pass
        if not launched:
            try:
                adb.launch_default(package_name)
                launched = True
            except Exception as exc:
                logger.warning("selfheal: adb launch_default failed: %s", exc)
        if launched:
            time.sleep(2)
            logger.info("selfheal: adb launched '%s' (maestro fallback)", package_name)
            return True, True
        return False, False

    # WAIT: fall back to a plain sleep — delay can never logically fail
    if action == StepAction.WAIT:
        value = step.get("value") or "1000"
        try:
            time.sleep(int(value) / 1000 if value.isdigit() else 1.0)
        except Exception:
            pass
        return True, True

    if action in (StepAction.TAP, StepAction.ASSERT_VISIBLE) and target:
        healed, coords = selfheal.heal_tap(target, package=package_name)
        if healed and coords and action == StepAction.TAP:
            try:
                adb.tap_xy(*coords)
                logger.info("selfheal: tapped '%s' at %s", target, coords)
                return True, True
            except Exception as exc:
                logger.warning("selfheal: tap_xy failed: %s", exc)

    return False, False


def _capture_screenshot(
    run_id: str, run_uuid: UUID, exec_uuid: UUID, idx: int
) -> None:
    try:
        screenshot_bytes = adb.screenshot()
        ts_ms = int(time.time() * 1000)
        screenshot_key = f"screenshots/{run_id}/{exec_uuid}/{idx}.png"
        storage.upload_bytes(screenshot_bytes, screenshot_key, "image/png")
        set_latest_frame(run_id, screenshot_key)
        screenshot_b64 = base64.b64encode(screenshot_bytes).decode()
        publish_event(
            RunEvent(
                kind=EventKind.FRAME,
                run_id=run_uuid,
                execution_id=exec_uuid,
                frame=FramePayload(
                    image_key=screenshot_key,
                    image_b64=screenshot_b64,
                    ts_ms=ts_ms,
                ),
            )
        )
    except Exception as exc:
        logger.warning("dynamic: screenshot failed step=%d: %s", idx, exc)


def _expected_from_steps(steps) -> str | None:
    """The test's own expected outcome, used as the pass/fail oracle when there is
    no calibrated assertion_text (Phase E — auto-assertions). Parsers turn an
    Expected column / "See X" / Then-clause into an `assert_visible` step, so the
    expected outcome is the last such step's target."""
    visibles = [
        s.get("target")
        for s in (steps or [])
        if isinstance(s, dict) and s.get("action") == "assert_visible" and s.get("target")
    ]
    return visibles[-1] if visibles else None


def _capture_findings(
    run_id: str, run_uuid: UUID, exec_uuid: UUID, idx: int, package_name: str = ""
) -> None:
    try:
        logcat = adb.logcat_dump()
        for fd in crash_detector.detect(logcat, package_name) + anr_detector.detect(logcat):
            _save_finding(run_uuid, exec_uuid, fd)
    except Exception as exc:
        logger.warning("dynamic: logcat/detector failed step=%d: %s", idx, exc)


def _save_finding(run_uuid: UUID, exec_uuid: UUID, fd: dict) -> None:
    with session_scope() as session:
        # The execution can be deleted by a concurrent re-run/run-selected while
        # this task is still finishing — skip rather than hit a FK violation.
        if session.get(Execution, exec_uuid) is None:
            return
        finding = Finding(
            run_id=run_uuid,
            execution_id=exec_uuid,
            type=fd["type"],
            severity=fd["severity"],
            title=fd["title"],
            root_cause=fd.get("root_cause"),
            repro_steps=fd.get("repro_steps", []),
            suggested_fix=fd.get("suggested_fix"),
        )
        session.add(finding)
    publish_event(
        RunEvent(
            kind=EventKind.FINDING,
            run_id=run_uuid,
            execution_id=exec_uuid,
            finding=FindingPayload(
                finding_type=fd["type"],
                severity=fd["severity"],
                title=fd["title"],
            ),
        )
    )


def _mark_failed(run_id: str, detail: str) -> None:
    with session_scope() as session:
        run = session.get(Run, UUID(run_id))
        if run:
            run.status = RunStatus.FAILED.value
            run.error_detail = detail
