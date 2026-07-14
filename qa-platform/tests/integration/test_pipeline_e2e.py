"""End-to-end pipeline smoke (no emulator): static → report.

Runs the real Celery task chain in eager mode against a live Postgres + MinIO.
Requires env: DATABASE_URL, S3_ENDPOINT_URL, REDIS_URL (broker unused in eager).
Skipped automatically if those services aren't reachable.

A run created without an uploaded test file gets a static-only report (the legacy
AI test-generation path was removed). This asserts such a run reaches a terminal
state with a JSON report, without any device.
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
def test_static_only_run_reaches_done_with_report():
    # Register all tasks + force eager execution before importing task modules.
    from qa_core.celery_app import celery_app

    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    import worker_report.tasks  # noqa: F401
    from qa_core.storage import ensure_bucket, upload_bytes
    from qa_db import AppUpload, Run, session_scope
    from qa_shared.enums import RunStatus
    from worker_static.tasks import run_static_analysis

    ensure_bucket()

    # Upload a dummy "APK" — the analyzer degrades without aapt2/apktool but still
    # produces a StaticReport. With no test file uploaded, static routes straight
    # to the report worker.
    upload_id = uuid.uuid4()
    apk_key = f"apks/{upload_id}.apk"
    upload_bytes(b"PK\x03\x04 not-a-real-apk", apk_key, "application/octet-stream")

    with session_scope() as s:
        s.add(AppUpload(id=upload_id, apk_key=apk_key))
        run = Run(upload_id=upload_id, status=RunStatus.QUEUED.value, mode="STATIC_ONLY")
        s.add(run)
        s.flush()
        run_id = str(run.id)

    # Kick the chain; eager mode runs the report worker inline via send_task.
    run_static_analysis.run(run_id=run_id)

    with session_scope() as s:
        run = s.get(Run, uuid.UUID(run_id))
        assert run.status == RunStatus.DONE.value

    # report.json must exist in object storage
    from qa_core.storage import _client, get_settings

    settings = get_settings()
    obj = _client().get_object(Bucket=settings.s3_bucket, Key=f"reports/{run_id}/report.json")
    assert obj["ContentLength"] > 0
