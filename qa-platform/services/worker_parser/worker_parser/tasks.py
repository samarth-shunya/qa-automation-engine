"""Celery task: parse_test_cases (qa.parse.parse_test_cases).

Flow:
  1. Load run + test_case_upload from DB.
  2. Download the test case file from object storage.
  3. Dispatch to the correct format parser → list[dict] test cases.
  4. Apply 100-case cap (warn if truncated).
  5. Write TestCase rows to DB.
  6. Mark run PARSED; emit parse_progress WS event.
  7. Enqueue TASK_DYNAMIC.

On any error → mark PARSE_FAILED + emit parse_progress with errors.
"""

from __future__ import annotations

import logging
import os
import tempfile
from uuid import UUID

from qa_core import storage
from qa_core.celery_app import TASK_DYNAMIC, TASK_PARSE, celery_app, enqueue
from qa_core.pubsub import (
    publish_event,
    set_run_credentials,
    set_run_login_recipe,
    try_claim_dynamic_enqueue,
)
from qa_db import Run, TestCase, TestCaseUpload, session_scope
from qa_shared.enums import EventKind, RunStatus, Suite
from qa_shared.events import ParseProgressPayload, RunEvent, StatusPayload

from worker_parser.parsers import (
    extract_credentials,
    extract_login_recipe,
    parse_file,
    split_login_case,
)

logger = logging.getLogger(__name__)

MAX_CASES = 300  # real QA suites run large (e.g. 166) — keep them whole; users pick a subset to run
MAX_STEPS = 30


@celery_app.task(name=TASK_PARSE, bind=True, max_retries=0)
def parse_test_cases(self, run_id: str) -> None:
    logger.info("parser start run_id=%s", run_id)
    run_uuid = UUID(run_id)

    # ── 1. Load run metadata ──────────────────────────────────────────────────
    with session_scope() as session:
        run = session.get(Run, run_uuid)
        if run is None or run.status == RunStatus.CANCELLED.value:
            return
        tc_upload = session.get(TestCaseUpload, run.test_case_upload_id)
        if tc_upload is None:
            _mark_parse_failed(run_uuid, run_id, "No test case upload associated with this run")
            return
        upload_key = tc_upload.upload_key
        filename = tc_upload.filename

    # ── 2. Set status → PARSING ───────────────────────────────────────────────
    _set_status(run_id, run_uuid, RunStatus.PARSING)

    # ── 3. Download file ──────────────────────────────────────────────────────
    with tempfile.NamedTemporaryFile(delete=False) as f:
        tmp_path = f.name
    try:
        storage.download_to(upload_key, tmp_path)
        with open(tmp_path, "rb") as f:
            raw = f.read()
    except Exception as exc:
        logger.error("parser: download failed run_id=%s: %s", run_id, exc)
        _mark_parse_failed(run_uuid, run_id, f"Could not download test case file: {exc}")
        return
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

    # ── 4. Parse ─────────────────────────────────────────────────────────────
    try:
        cases, warnings = parse_file(filename, raw)
    except Exception as exc:
        logger.error("parser: parse error run_id=%s: %s", run_id, exc)
        _mark_parse_failed(run_uuid, run_id, str(exc))
        return

    if not cases:
        _mark_parse_failed(run_uuid, run_id, "No test cases found in the uploaded file")
        return

    # ── 4b. Split off the universal login-recipe case (Phase F3) ──────────────
    # Any format may mark ONE case as the login recipe (login_state: recipe, or a
    # case named 'login'); it drives login and is not graded. Native app.login
    # blocks (YAML/JSON) and the xlsx login sheet take precedence over this.
    cases, _universal_recipe = split_login_case(cases)

    # ── 5. Apply caps ─────────────────────────────────────────────────────────
    if len(cases) > MAX_CASES:
        warnings.append(f"File contained {len(cases)} test cases — truncated to {MAX_CASES}")
        cases = cases[:MAX_CASES]

    for case in cases:
        if len(case.get("steps", [])) > MAX_STEPS:
            warnings.append(
                f"'{case['title']}' had {len(case['steps'])} steps — truncated to {MAX_STEPS}"
            )
            case["steps"] = case["steps"][:MAX_STEPS]

    # ── 5b. Store per-run login credentials (Phase F2) ────────────────────────
    # If the uploaded file declares app.test_credentials, surface them to the
    # dynamic worker's login flow (run:{id}:credentials, mirroring only_test_ids)
    # so a new app logs in with its own test account without a worker rebuild.
    # No credentials → the login flow keeps using the deployment env/default.
    try:
        creds = extract_credentials(filename, raw)
        if creds:
            set_run_credentials(run_id, creds)
            logger.info("parser: stored login credentials for run_id=%s (keys=%s)",
                        run_id, sorted(creds.keys()))
    except Exception as exc:
        logger.warning("parser: could not store credentials for run_id=%s: %s", run_id, exc)

    # Phase F3: store the app.login recipe (if any) so the dynamic worker logs in
    # generically instead of via the hardcoded Shunya path.
    try:
        recipe = extract_login_recipe(filename, raw) or _universal_recipe
        if recipe:
            set_run_login_recipe(run_id, recipe)
            logger.info("parser: stored login recipe for run_id=%s (%d steps)",
                        run_id, len(recipe.get("steps", [])))
    except Exception as exc:
        logger.warning("parser: could not store login recipe for run_id=%s: %s", run_id, exc)

    # ── 6. Write TestCase rows ────────────────────────────────────────────────
    suite_names: list[str] = []
    with session_scope() as session:
        for case in cases:
            suite_val = _coerce_suite(case.get("suite", "functional"))
            if suite_val not in suite_names:
                suite_names.append(suite_val)
            session.add(
                TestCase(
                    run_id=run_uuid,
                    suite=suite_val,
                    title=case.get("title", "Untitled"),
                    rationale=case.get("rationale", ""),
                    steps=case.get("steps", []),
                    priority=int(case.get("priority", 3)),
                    generated_by=None,
                    source="user_uploaded",
                    module=case.get("module"),
                    setup=case.get("setup"),
                )
            )

    # ── 7. Mark PARSED + emit event ──────────────────────────────────────────
    _set_status(run_id, run_uuid, RunStatus.PARSED)
    _publish(
        RunEvent(
            kind=EventKind.PARSE_PROGRESS,
            run_id=run_uuid,
            parse_progress=ParseProgressPayload(
                status="parsed",
                test_case_count=len(cases),
                suite_names=suite_names,
                warnings=warnings,
                parse_errors=[],
            ),
        )
    )

    logger.info("parser done run_id=%s cases=%d", run_id, len(cases))

    # By default the run pauses at "Tests Ready" so the user can pick which
    # tests/modules to run from the run page (Run selected / Run all). Set
    # QA_AUTORUN_DYNAMIC=1 to restore auto-running the full suite after parse.
    if os.environ.get("QA_AUTORUN_DYNAMIC", "0") != "1":
        logger.info("parser: run_id=%s ready — awaiting user test selection", run_id)
        return
    # Enqueue TASK_DYNAMIC only if static analysis already populated package_name.
    # If static is still running, it will enqueue TASK_DYNAMIC when it finishes.
    with session_scope() as session:
        run = session.get(Run, run_uuid)
        static_done = run is not None and bool((run.static_report or {}).get("package_name") or (run.upload and run.upload.package_name))
    if static_done and try_claim_dynamic_enqueue(run_id):
        enqueue(TASK_DYNAMIC, run_id=run_id)
    elif not static_done:
        logger.info("parser: static not done yet for run_id=%s — TASK_DYNAMIC will be enqueued by static worker", run_id)


# ─── helpers ─────────────────────────────────────────────────────────────────

def _publish(event: RunEvent) -> None:
    publish_event(event)


def _set_status(run_id: str, run_uuid: UUID, status: RunStatus) -> None:
    with session_scope() as session:
        run = session.get(Run, run_uuid)
        if run:
            run.status = status.value
    _publish(
        RunEvent(
            kind=EventKind.STATUS,
            run_id=run_uuid,
            status=StatusPayload(status=status),
        )
    )


def _mark_parse_failed(run_uuid: UUID, run_id: str, error: str) -> None:
    with session_scope() as session:
        run = session.get(Run, run_uuid)
        if run:
            run.status = RunStatus.PARSE_FAILED.value
            run.error_detail = error
    _publish(
        RunEvent(
            kind=EventKind.PARSE_PROGRESS,
            run_id=run_uuid,
            parse_progress=ParseProgressPayload(
                status="parse_failed",
                parse_errors=[error],
            ),
        )
    )


def _coerce_suite(value: str) -> str:
    """Normalise a suite string to a valid Suite enum value, defaulting to functional."""
    normalised = (value or "").lower().strip()
    for member in Suite:
        if member.value == normalised:
            return member.value
    return Suite.FUNCTIONAL.value
