"""Report download routes — 302 redirect to short-TTL signed storage URLs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import RedirectResponse
from qa_core.storage import presign_get

router = APIRouter(prefix="/runs", tags=["reports"])


@router.get("/{run_id}/report.json")
def report_json(run_id: UUID) -> RedirectResponse:
    return RedirectResponse(url=presign_get(f"reports/{run_id}/report.json"))


@router.get("/{run_id}/report.pdf")
def report_pdf(run_id: UUID) -> RedirectResponse:
    return RedirectResponse(url=presign_get(f"reports/{run_id}/report.pdf"))
