"""Celery task: generate_test_plan. Persists TestCase rows, enqueues report.

v0.1 chain: aigen → report (static + plan report). In v0.2, FULL-mode runs insert
worker_dynamic between aigen and report.
"""

from __future__ import annotations

import logging

from qa_core.celery_app import TASK_AIGEN, TASK_DYNAMIC, TASK_REPORT, celery_app, enqueue
from qa_db import Run, TestCase, session_scope
from qa_shared.enums import RunMode, RunStatus
from qa_shared.static_report import StaticReport

from worker_aigen.generator import generate_plan

logger = logging.getLogger(__name__)


@celery_app.task(name=TASK_AIGEN, bind=True, max_retries=3, default_retry_delay=10)
def generate_test_plan(self, run_id: str) -> None:
    logger.info("aigen start run_id=%s", run_id)

    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None or run.status == RunStatus.CANCELLED.value:
            return
        if not run.static_report:
            logger.error("aigen: no static_report for run_id=%s", run_id)
            run.status = RunStatus.FAILED.value
            run.error_detail = "aigen: missing static report"
            return
        report = StaticReport.model_validate(run.static_report)
        run.status = RunStatus.AIGEN.value

    plan, cost_cents = generate_plan(report)

    with session_scope() as session:
        run = session.get(Run, run_id)
        run.cost_cents = (run.cost_cents or 0) + cost_cents
        for case in plan.cases:
            session.add(
                TestCase(
                    run_id=run.id,
                    suite=case.suite.value,
                    title=case.title,
                    rationale=case.rationale,
                    steps=[s.model_dump(mode="json") for s in case.steps],
                    priority=case.priority,
                    generated_by=plan.generated_by,
                )
            )
        run_mode = run.mode
        run.status = RunStatus.PLAN_READY.value

    if run_mode == RunMode.FULL.value:
        enqueue(TASK_DYNAMIC, run_id=run_id)
    else:
        enqueue(TASK_REPORT, run_id=run_id)
    logger.info("aigen done run_id=%s cases=%d cost_cents=%d", run_id, len(plan.cases), cost_cents)
