"""End-to-end pipeline smoke (no emulator): static → aigen → report.

Runs the real Celery task chain in eager mode against a live Postgres + MinIO.
Requires env: DATABASE_URL, S3_ENDPOINT_URL, REDIS_URL (broker unused in eager).
Skipped automatically if those services aren't reachable.

This mirrors the CI E2E smoke in MASTERPLAN §18: assert a run reaches a terminal
state with a test plan and a JSON report, without any device.
"""

from __future__ import annotations

import os
import uuid

import pytest

pytestmark = pytest.mark.integration

_DB = os.environ.get("DATABASE_URL")
_S3 = os.environ.get("S3_ENDPOINT_URL")

requires_services = pytest.mark.skipif(
    not (_DB and _S3),
    reason="integration services (DATABASE_URL + S3_ENDPOINT_URL) not configured",
)


@requires_services
def test_full_pipeline_reaches_done_with_plan_and_report():
    # Register all tasks + force eager execution before importing task modules.
    from qa_core.celery_app import celery_app

    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    import worker_aigen.tasks  # noqa: F401
    import worker_report.tasks  # noqa: F401
    from qa_core.storage import ensure_bucket, upload_bytes
    from qa_db import AppUpload, Run, TestCase, session_scope
    from qa_shared.enums import RunStatus
    from worker_static.tasks import run_static_analysis

    ensure_bucket()

    # Upload a dummy "APK" (analyzer degrades w/o aapt2/apktool but still produces
    # a StaticReport; aigen heuristic yields a valid plan).
    upload_id = uuid.uuid4()
    apk_key = f"apks/{upload_id}.apk"
    upload_bytes(b"PK\x03\x04 not-a-real-apk", apk_key, "application/octet-stream")

    with session_scope() as s:
        s.add(AppUpload(id=upload_id, apk_key=apk_key))
        run = Run(upload_id=upload_id, status=RunStatus.QUEUED.value, mode="STATIC_ONLY")
        s.add(run)
        s.flush()
        run_id = str(run.id)

    # Kick the chain; eager mode runs aigen + report inline via send_task.
    run_static_analysis.run(run_id=run_id)

    with session_scope() as s:
        run = s.get(Run, uuid.UUID(run_id))
        cases = s.query(TestCase).filter(TestCase.run_id == run.id).all()
        assert run.status == RunStatus.DONE.value
        assert len(cases) >= 10
        assert len({c.suite for c in cases}) >= 3

    # report.json must exist in object storage
    from qa_core.storage import _client, get_settings

    settings = get_settings()
    obj = _client().get_object(Bucket=settings.s3_bucket, Key=f"reports/{run_id}/report.json")
    assert obj["ContentLength"] > 0
