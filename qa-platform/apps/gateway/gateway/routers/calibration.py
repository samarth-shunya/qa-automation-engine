"""Calibration routes — trigger, poll, save AI Vision assertions."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from qa_core.celery_app import TASK_CALIBRATE, enqueue
from qa_core.pubsub import (
    get_calibration_results,
    get_calibration_status,
)
from qa_core.storage import presign_get
from qa_db import TestCase, session_scope

router = APIRouter(prefix="/runs", tags=["calibration"])


class CalibrationStatusResponse(BaseModel):
    status: str  # "idle" | "running" | "done" | "failed"
    results: list[dict] | None = None


class SaveAssertionItem(BaseModel):
    tc_id: str
    assertion_text: str | None


class SaveAssertionsRequest(BaseModel):
    assertions: list[SaveAssertionItem]


@router.post("/{run_id}/calibrate")
def trigger_calibration(run_id: UUID) -> dict:
    """Enqueue the AI Vision calibration task for this run."""
    status = get_calibration_status(str(run_id))
    if status == "running":
        return {"status": "already_running"}
    enqueue(TASK_CALIBRATE, run_id=str(run_id))
    return {"status": "queued"}


@router.get("/{run_id}/calibration", response_model=CalibrationStatusResponse)
def get_calibration(run_id: UUID) -> CalibrationStatusResponse:
    """Poll calibration status and results.

    Results include presigned screenshot URLs so the review UI can display them.
    """
    status = get_calibration_status(str(run_id)) or "idle"
    raw_results = get_calibration_results(str(run_id))

    if raw_results is None:
        return CalibrationStatusResponse(status=status)

    # Attach presigned screenshot URLs for the browser
    enriched = []
    for r in raw_results:
        item = dict(r)
        key = item.get("screenshot_key")
        if key:
            try:
                item["screenshot_url"] = presign_get(key)
            except Exception:
                item["screenshot_url"] = None
        else:
            item["screenshot_url"] = None
        enriched.append(item)

    return CalibrationStatusResponse(status=status, results=enriched)


@router.post("/{run_id}/calibration/save")
def save_calibration(run_id: UUID, body: SaveAssertionsRequest) -> dict:
    """Persist approved assertions to the DB test_cases table."""
    if not body.assertions:
        raise HTTPException(status_code=422, detail="No assertions provided")

    run_uuid = run_id
    updated = 0
    with session_scope() as session:
        for item in body.assertions:
            try:
                tc_uuid = UUID(item.tc_id)
            except ValueError:
                continue
            tc = session.get(TestCase, tc_uuid)
            if tc is None or tc.run_id != run_uuid:
                continue
            tc.assertion_text = item.assertion_text
            updated += 1

    return {"updated": updated}
