"""Celery task: build_report. Uploads JSON + PDF, marks run DONE."""

from __future__ import annotations

import json
import logging
import os
import tempfile

from qa_core.celery_app import TASK_REPORT, celery_app
from qa_core.storage import upload_bytes, upload_file
from qa_db import Run, session_scope
from qa_shared.enums import RunStatus
from sqlalchemy import func

from worker_report.builder import build_json, render_pdf

logger = logging.getLogger(__name__)


@celery_app.task(name=TASK_REPORT, bind=True, max_retries=2)
def build_report(self, run_id: str) -> None:
    logger.info("report start run_id=%s", run_id)

    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None or run.status == RunStatus.CANCELLED.value:
            return
        report = build_json(session, run)

    # JSON report (canonical) — always
    json_bytes = json.dumps(report, indent=2, default=str).encode("utf-8")
    json_key = f"reports/{run_id}/report.json"
    upload_bytes(json_bytes, json_key, content_type="application/json")

    # PDF — best effort
    pdf_key: str | None = None
    pdf_path = os.path.join(tempfile.gettempdir(), f"{run_id}.pdf")
    if render_pdf(report, pdf_path):
        pdf_key = f"reports/{run_id}/report.pdf"
        upload_file(pdf_path, pdf_key, content_type="application/pdf")
        try:
            os.remove(pdf_path)
        except OSError:
            pass
    else:
        logger.warning("PDF unavailable for run_id=%s; JSON-only", run_id)

    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            logger.warning("report: run %s not found for final status update", run_id)
            return
        run.status = RunStatus.DONE.value
        run.finished_at = func.now()

    logger.info("report done run_id=%s pdf=%s", run_id, bool(pdf_key))
