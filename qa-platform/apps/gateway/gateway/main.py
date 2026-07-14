"""FastAPI application entrypoint (MASTERPLAN §5).

Stateless control plane: issues presigned uploads, submits runs, serves run/report
data, and relays the live-view WS. It never proxies APK bytes and holds no run state.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from gateway.routers import calibration, reports, runs, uploads, ws

logging.basicConfig(
    level=logging.INFO,
    format='{"level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)

app = FastAPI(title="QA Automation Platform — Gateway", version="0.1.0")

# MVP: permissive CORS for local web dev. Lock down before any external exposure.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(uploads.router)
app.include_router(runs.router)
app.include_router(reports.router)
app.include_router(ws.router)
app.include_router(calibration.router)


@app.on_event("startup")
def _ensure_bucket() -> None:
    """Create the bucket and set CORS policy so browsers can PUT presigned URLs."""
    log = logging.getLogger(__name__)
    try:
        from qa_core.storage import ensure_bucket

        ensure_bucket()
    except Exception as exc:
        log.warning("bucket init skipped: %s", exc)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
