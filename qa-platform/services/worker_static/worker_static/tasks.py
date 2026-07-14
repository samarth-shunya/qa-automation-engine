"""Celery task: run_static_analysis. Persists StaticReport, enqueues aigen."""

from __future__ import annotations

import logging
import os
import tempfile

from qa_core.celery_app import TASK_DYNAMIC, TASK_REPORT, TASK_STATIC, celery_app, enqueue
from qa_core.pubsub import try_claim_dynamic_enqueue
from qa_core.storage import download_to
from qa_db import AppUpload, Endpoint, Run, StaticFinding, session_scope
from qa_shared.enums import RunStatus

from worker_static.analyzer import analyze

logger = logging.getLogger(__name__)


@celery_app.task(name=TASK_STATIC, bind=True, max_retries=2)
def run_static_analysis(self, run_id: str) -> None:
    logger.info("static analysis start run_id=%s", run_id)

    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None or run.status == RunStatus.CANCELLED.value:
            return
        upload = session.get(AppUpload, run.upload_id)
        apk_key = upload.apk_key
        new_flow = run.test_case_upload_id is not None
        if not new_flow:
            run.status = RunStatus.STATIC.value

    tmp_dir = tempfile.mkdtemp(prefix="apk_")
    apk_path = os.path.join(tmp_dir, "app.apk")
    try:
        download_to(apk_key, apk_path)
        # Persist package_name EARLY — before the slow androguard bytecode
        # analysis (which can take minutes). androguard's APK parser is instant
        # and arm64-safe (unlike the x86_64 aapt2 binary), so a manually-launched
        # dynamic run finds the package name immediately instead of timing out.
        try:
            from androguard.core.apk import APK

            _apk = APK(apk_path)
            _pkg = _apk.get_package()
            if _pkg:
                with session_scope() as session:
                    _run = session.get(Run, run_id)
                    _upload = session.get(AppUpload, _run.upload_id) if _run else None
                    if _upload and not _upload.package_name:
                        _upload.package_name = _pkg
                logger.info("static: early package_name=%s for run_id=%s", _pkg, run_id)
        except Exception as exc:
            logger.warning("static: early package_name extract failed: %s", exc)
        report = analyze(apk_path)
    except Exception as exc:
        logger.exception("static analysis failed run_id=%s", run_id)
        with session_scope() as session:
            run = session.get(Run, run_id)
            if not new_flow:
                run.status = RunStatus.FAILED.value
                run.error_detail = f"static: {exc}"
        return
    finally:
        try:
            os.remove(apk_path)
            os.rmdir(tmp_dir)
        except OSError:
            pass

    with session_scope() as session:
        run = session.get(Run, run_id)
        upload = session.get(AppUpload, run.upload_id)
        # backfill upload metadata for the UI
        upload.package_name = report.package_name
        upload.version_name = report.version_name
        upload.version_code = report.version_code

        run.static_report = report.model_dump(mode="json")
        run.risk_score = report.risk_static
        if not new_flow:
            run.status = RunStatus.STATIC_DONE.value

        for f in report.findings:
            session.add(
                StaticFinding(
                    run_id=run.id,
                    category=f.category.value,
                    severity=f.severity.value,
                    detail=f.detail,
                )
            )
        for ep in report.endpoints_static:
            session.add(
                Endpoint(
                    run_id=run.id,
                    source="STATIC",
                    method=ep.method,
                    url_template=ep.url_template,
                    host=ep.host,
                    auth_type=ep.auth_type,
                )
            )

    if not new_flow:
        # Legacy AI test-generation (worker_aigen) has been removed. A run created
        # without an uploaded test file now gets a static-only report; upload test
        # cases to run dynamic execution on the device.
        enqueue(TASK_REPORT, run_id=run_id)
    elif os.environ.get("QA_AUTORUN_DYNAMIC", "0") != "1":
        # Default: pause at "Tests Ready" for user test selection on the run page.
        logger.info("static: run_id=%s ready — awaiting user test selection", run_id)
    else:
        # QA_AUTORUN_DYNAMIC=1: enqueue TASK_DYNAMIC only if parsing is already done.
        # If parsing is still running, worker_parser will enqueue TASK_DYNAMIC when it finishes.
        with session_scope() as session:
            run = session.get(Run, run_id)
            parse_done = run is not None and run.status == RunStatus.PARSED.value
        if parse_done and try_claim_dynamic_enqueue(run_id):
            enqueue(TASK_DYNAMIC, run_id=run_id)
        elif not parse_done:
            logger.info("static: parsing not done yet for run_id=%s — TASK_DYNAMIC will be enqueued by parser", run_id)
    logger.info("static analysis done run_id=%s new_flow=%s", run_id, new_flow)
