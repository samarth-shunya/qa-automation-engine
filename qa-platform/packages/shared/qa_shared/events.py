"""WS / Redis pub-sub event payloads streamed to the live view (MASTERPLAN §6).

Gateway subscribes to channel ``run:{run_id}`` and relays these JSON payloads to
the browser over the WebSocket at /runs/{id}/stream.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from qa_shared.enums import EventKind, ExecutionStatus, RunStatus


class FramePayload(BaseModel):
    """A throttled JPEG frame (~2fps) for the live emulator view."""

    image_key: str | None = None  # object-storage key
    image_b64: str | None = None  # inline tiny preview (optional)
    ts_ms: int


class StepPayload(BaseModel):
    index: int
    action: str
    target: str | None = None
    status: ExecutionStatus | Literal["running"] = "running"
    detail: str | None = None
    healed: bool = False  # set when the self-heal locator chain recovered the element


class FindingPayload(BaseModel):
    finding_type: str
    severity: str
    title: str


class StatusPayload(BaseModel):
    status: RunStatus
    queue_position: int | None = None  # backpressure signal for q.dynamic


class ParseProgressPayload(BaseModel):
    status: Literal["parsing", "parsed", "parse_failed"]
    test_case_count: int = 0
    suite_names: list[str] = []
    warnings: list[str] = []
    parse_errors: list[str] = []


class RunEvent(BaseModel):
    """Envelope published to Redis and forwarded over the WS."""

    kind: EventKind
    run_id: UUID
    execution_id: UUID | None = None
    frame: FramePayload | None = None
    step: StepPayload | None = None
    finding: FindingPayload | None = None
    status: StatusPayload | None = None
    parse_progress: ParseProgressPayload | None = None

    @staticmethod
    def channel(run_id: UUID | str) -> str:
        return f"run:{run_id}"
