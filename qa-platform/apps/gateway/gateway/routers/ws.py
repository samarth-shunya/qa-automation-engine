"""Live-view WebSocket — relays Redis pub/sub events for a run to the browser."""

from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from qa_core.pubsub import get_latest_frame, subscribe_events
from qa_db import Execution, Run, TestCase, session_scope
from qa_shared.enums import EventKind, RunStatus
from qa_shared.events import FramePayload, RunEvent, StatusPayload, StepPayload

router = APIRouter(tags=["ws"])


async def _hydrate(ws: WebSocket, run_id: UUID) -> None:
    """Send current run state to a newly connected client.

    Clients that connect after events have already been published miss everything
    because Redis pubsub is fire-and-forget. This reads the DB and sends synthetic
    events so the UI is immediately up-to-date regardless of when the client connects.
    """
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None:
            return

        # Current pipeline status
        status_event = RunEvent(
            kind=EventKind.STATUS,
            run_id=run_id,
            status=StatusPayload(status=RunStatus(run.status)),
        )
        await ws.send_text(status_event.model_dump_json())

        # All execution rows that already exist (published in Phase A of batch mode)
        exec_rows = (
            session.query(Execution)
            .filter(Execution.run_id == run_id, Execution.test_case_id.isnot(None))
            .all()
        )
        tc_titles = {
            tc.id: tc.title
            for tc in session.query(TestCase).filter(TestCase.run_id == run_id).all()
        }

        for idx, ex in enumerate(exec_rows):
            title = tc_titles.get(ex.test_case_id, "")
            status = ex.status if ex.status else "running"
            step_event = RunEvent(
                kind=EventKind.STEP,
                run_id=run_id,
                execution_id=ex.id,
                step=StepPayload(index=idx, action=title, status=status),
            )
            await ws.send_text(step_event.model_dump_json())

    # Latest emulator frame (if any screenshot has been published)
    frame_key = get_latest_frame(str(run_id))
    if frame_key:
        frame_event = RunEvent(
            kind=EventKind.FRAME,
            run_id=run_id,
            frame=FramePayload(image_key=frame_key, ts_ms=0),
        )
        await ws.send_text(frame_event.model_dump_json())


@router.websocket("/runs/{run_id}/stream")
async def stream(ws: WebSocket, run_id: UUID) -> None:
    await ws.accept()
    try:
        # Catch up the client with whatever has already happened before subscribing
        # to the live stream. Without this, clients connecting mid-run (or after
        # Phase A in batch mode) see "Waiting for first step..." forever.
        await _hydrate(ws, run_id)

        async for message in subscribe_events(str(run_id)):
            await ws.send_text(message)
    except WebSocketDisconnect:
        return
