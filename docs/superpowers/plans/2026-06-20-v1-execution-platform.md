# QA Execution Platform v1.0 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire a user-uploaded test case file (Gherkin/YAML/JSON/CSV/Excel/plain English) through a new `worker_parser` service into the existing `worker_dynamic` execution engine, with live streaming on the site and a pass/fail report at the end.

**Architecture:** Approach A (minimal refactor) — replace only the input layer. The user uploads an APK + a test case file. `worker_parser` parses the file into `TestCase` rows using format-specific parsers, then hands off to the existing `worker_dynamic` which already runs Maestro flows and streams live frames. Status machine: `QUEUED → PARSING → PARSED → RUNNING → DONE`.

**Tech Stack:** FastAPI · Celery + Redis · PostgreSQL + Alembic · PyYAML · openpyxl · stdlib csv/json/re · Gemini Flash (NL only) · Next.js 14 + TypeScript

---

## File Map

**Modify (packages):**
- `packages/shared/qa_shared/enums.py` — add `PARSING`, `PARSED`, `PARSE_FAILED` to RunStatus; add `PARSE_PROGRESS` to EventKind
- `packages/shared/qa_shared/events.py` — add `ParseProgressPayload`; add `parse_progress` field to `RunEvent`
- `packages/shared/qa_shared/testcase.py` — make `rationale` optional (default `""`)
- `packages/shared/qa_shared/api.py` — add `TestCaseUploadResponse`, `ParsePreview`; update `CreateRunRequest`
- `packages/shared/qa_shared/__init__.py` — export new models
- `packages/core/qa_core/celery_app.py` — add `TASK_PARSE`, `QUEUE_PARSE`
- `packages/db/qa_db/models.py` — add `TestCaseUpload` model; add `test_case_upload_id` FK on `Run`; add `source` column on `TestCase`
- `packages/db/qa_db/__init__.py` — export `TestCaseUpload`

**Create (migration):**
- `packages/db/qa_db/migrations/versions/0002_test_case_uploads.py`

**Modify (gateway):**
- `apps/gateway/gateway/routers/uploads.py` — add `POST /uploads/test-cases` and `GET /uploads/test-cases/{id}/preview`
- `apps/gateway/gateway/routers/runs.py` — update `POST /runs` to accept `test_case_upload_id`, enqueue `TASK_PARSE`
- `apps/gateway/gateway/preview.py` (NEW) — lightweight format-specific case counter for the preview endpoint

**Create (worker_parser):**
- `services/worker_parser/pyproject.toml`
- `services/worker_parser/worker_parser/__init__.py`
- `services/worker_parser/worker_parser/celery_entry.py`
- `services/worker_parser/worker_parser/parsers/__init__.py`
- `services/worker_parser/worker_parser/parsers/gherkin.py`
- `services/worker_parser/worker_parser/parsers/yaml_parser.py`
- `services/worker_parser/worker_parser/parsers/json_parser.py`
- `services/worker_parser/worker_parser/parsers/csv_parser.py`
- `services/worker_parser/worker_parser/parsers/excel_parser.py`
- `services/worker_parser/worker_parser/parsers/nl_parser.py`
- `services/worker_parser/worker_parser/tasks.py`

**Modify (worker_dynamic):**
- `services/worker_dynamic/worker_dynamic/tasks.py` — remove 12-case cap, run all test cases up to 100

**Modify (docker-compose):**
- `qa-platform/docker-compose.yml` — add `worker_parser` service, remove `worker_aigen` from default (keep as `profile: legacy`)

**Modify (frontend):**
- `apps/web/lib/api.ts` — add `createTestCaseUpload`, `uploadTestCaseFile`, `getTestCasePreview`, `createRun` signature update
- `apps/web/lib/ws.ts` — add `parse_progress` event type
- `apps/web/app/page.tsx` — add Step 2: test case upload after APK upload, before starting run
- `apps/web/app/runs/[id]/page.tsx` — update `PIPELINE_STAGES` and `STATUS_ORDER` for new status machine

**Create (tests):**
- `tests/test_parsers.py` — unit tests for all 5 structured parsers (NL skipped without Gemini key)

---

## Task 1: Extend shared enums and event payloads

**Files:**
- Modify: `packages/shared/qa_shared/enums.py`
- Modify: `packages/shared/qa_shared/events.py`

- [ ] **Step 1: Add new RunStatus values and PARSE_PROGRESS to EventKind**

Open `packages/shared/qa_shared/enums.py`. Add the new values (keep legacy ones — backward compat with existing run rows):

```python
class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    # ── new execution-platform statuses ───────────────────────────────────────
    PARSING = "PARSING"
    PARSED = "PARSED"
    PARSE_FAILED = "PARSE_FAILED"
    # ── legacy statuses (kept for backward compat with v0.1/v0.2 run rows) ───
    STATIC = "STATIC"
    STATIC_DONE = "STATIC_DONE"
    AIGEN = "AIGEN"
    PLAN_READY = "PLAN_READY"
    # ── execution ─────────────────────────────────────────────────────────────
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class EventKind(StrEnum):
    FRAME = "frame"
    STEP = "step"
    FINDING = "finding"
    STATUS = "status"
    PARSE_PROGRESS = "parse_progress"   # ← new
```

- [ ] **Step 2: Add ParseProgressPayload and update RunEvent**

Open `packages/shared/qa_shared/events.py`. Add at the bottom:

```python
class ParseProgressPayload(BaseModel):
    status: str           # "parsing" | "parsed" | "parse_failed"
    test_case_count: int = 0
    suite_names: list[str] = []     # Pydantic v2 handles mutable defaults safely
    warnings: list[str] = []
    parse_errors: list[str] = []
```

Note: do NOT add `Field` to the `events.py` pydantic import — these plain list defaults are valid in Pydantic v2 and keep the import clean.

Then add `parse_progress: ParseProgressPayload | None = None` to `RunEvent`:

```python
class RunEvent(BaseModel):
    kind: EventKind
    run_id: UUID
    execution_id: UUID | None = None
    frame: FramePayload | None = None
    step: StepPayload | None = None
    finding: FindingPayload | None = None
    status: StatusPayload | None = None
    parse_progress: ParseProgressPayload | None = None   # ← new

    @staticmethod
    def channel(run_id: UUID | str) -> str:
        return f"run:{run_id}"
```

- [ ] **Step 3: Make rationale optional in TestCase**

Open `packages/shared/qa_shared/testcase.py`. Update `TestCase`:

```python
class TestCase(BaseModel):
    suite: Suite
    title: str
    rationale: str = ""          # optional — LLM path fills it; user-upload path leaves blank
    steps: list[TestStep] = Field(default_factory=list)
    priority: int = Field(default=3, ge=1, le=5)
    source: str = "user_uploaded"   # "user_uploaded" | "ai_generated"
```

- [ ] **Step 4: Run existing tests to confirm nothing broke**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run pytest tests/ -q --ignore=tests/integration
```

Expected: all existing tests pass (rationale default "" is backward compatible).

- [ ] **Step 5: Commit**

```bash
git add packages/shared/qa_shared/enums.py packages/shared/qa_shared/events.py packages/shared/qa_shared/testcase.py
git commit -m "feat(shared): add PARSING/PARSED/PARSE_FAILED statuses, PARSE_PROGRESS event, source field"
```

---

## Task 2: New DB models and migration

**Files:**
- Modify: `packages/db/qa_db/models.py`
- Modify: `packages/db/qa_db/__init__.py`
- Create: `packages/db/qa_db/migrations/versions/0002_test_case_uploads.py`

- [ ] **Step 1: Add TestCaseUpload model and update Run + TestCase**

Open `packages/db/qa_db/models.py`. Add after `AppUpload`:

```python
class TestCaseUpload(Base):
    __tablename__ = "test_case_uploads"

    id: Mapped[uuid.UUID] = _uuid_pk()
    upload_key: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)  # gherkin|yaml|json|csv|excel|natural_language
    file_size_bytes: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

In `Run`, add after `mode`:

```python
    test_case_upload_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case_uploads.id"), nullable=True
    )
```

In `TestCase` (the ORM model, not the Pydantic one), add after `generated_by`:

```python
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="user_uploaded")
```

- [ ] **Step 2: Export TestCaseUpload from qa_db**

Open `packages/db/qa_db/__init__.py`. Add `TestCaseUpload` to the import and `__all__`:

```python
from qa_db.models import (
    AppUpload,
    Base,
    Endpoint,
    Execution,
    Finding,
    Run,
    StaticFinding,
    StepEvent,
    TestCase,
    TestCaseUpload,   # ← new
)

__all__ = [
    "Base",
    "AppUpload",
    "TestCaseUpload",   # ← new
    "Run",
    "StaticFinding",
    "Endpoint",
    "TestCase",
    "Execution",
    "Finding",
    "StepEvent",
    "get_engine",
    "get_sessionmaker",
    "session_scope",
]
```

- [ ] **Step 3: Write Alembic migration**

Create `packages/db/qa_db/migrations/versions/0002_test_case_uploads.py`:

```python
"""add test_case_uploads table, runs.test_case_upload_id, test_cases.source

Revision ID: 0002_test_case_uploads
Revises: 0001_initial
Create Date: 2026-06-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PGUUID  # explicit import — sa.dialects.postgresql.UUID is fragile

revision: str = "0002_test_case_uploads"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "test_case_uploads",
        sa.Column("id", PGUUID(as_uuid=True), primary_key=True),
        sa.Column("upload_key", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.add_column(
        "runs",
        sa.Column(
            "test_case_upload_id",
            PGUUID(as_uuid=True),
            sa.ForeignKey("test_case_uploads.id"),
            nullable=True,
        ),
    )
    op.add_column(
        "test_cases",
        sa.Column("source", sa.Text(), nullable=False, server_default="user_uploaded"),
    )


def downgrade() -> None:
    op.drop_column("test_cases", "source")
    op.drop_column("runs", "test_case_upload_id")
    op.drop_table("test_case_uploads")
```

- [ ] **Step 4: Verify migration runs against local Postgres**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
DATABASE_URL=postgresql+psycopg://qa:qa@localhost:5432/qa \
  uv run alembic -c packages/db/alembic.ini upgrade head
```

Expected output ends with: `Running upgrade 0001_initial -> 0002_test_case_uploads`

- [ ] **Step 5: Commit**

```bash
git add packages/db/
git commit -m "feat(db): add test_case_uploads table, runs FK, test_cases.source column"
```

---

## Task 3: Update shared API models

**Files:**
- Modify: `packages/shared/qa_shared/api.py`
- Modify: `packages/shared/qa_shared/__init__.py`

- [ ] **Step 1: Add new request/response models**

Open `packages/shared/qa_shared/api.py`. Add after the `UploadMeta` class:

```python
# ---- test case uploads ------------------------------------------------------

class TestCaseUploadResponse(BaseModel):
    # Note: no put_url — file is uploaded directly to the gateway (multipart POST),
    # not via presigned PUT. This is unlike the APK flow.
    test_case_upload_id: UUID
    filename: str
    format: str


class ParsePreview(BaseModel):
    test_case_upload_id: UUID
    filename: str
    format: str
    file_size_bytes: int | None
    test_case_count: int
    suite_names: list[str]
    sample_titles: list[str]          # first 3 case titles
    warnings: list[str]
    estimated_runtime_min: int        # test_case_count * avg_steps * ~6s / 60
```

- [ ] **Step 2: Update CreateRunRequest**

Replace the existing `CreateRunRequest`:

```python
class CreateRunRequest(BaseModel):
    upload_id: UUID
    test_case_upload_id: UUID
    ownership_attested: bool = False
```

Note: `mode` is removed — every run is now execution mode. Legacy runs in the DB keep their `mode` column value.

- [ ] **Step 3: Export new models from qa_shared.__init__**

Open `packages/shared/qa_shared/__init__.py`. Add to the `api` imports:

```python
from qa_shared.api import (
    CreateRunRequest,
    CreateRunResponse,
    CreateUploadRequest,
    CreateUploadResponse,
    EndpointView,
    FindingView,
    ParsePreview,
    RunSummary,
    SeverityCounts,
    TestCaseUploadResponse,
    TestCaseView,
    UploadMeta,
)
```

And add to `__all__`:

```python
    "TestCaseUploadResponse",
    "ParsePreview",
```

Also add `ParseProgressPayload` to the events imports and `__all__`:

```python
from qa_shared.events import (
    FindingPayload,
    FramePayload,
    ParseProgressPayload,
    RunEvent,
    StatusPayload,
    StepPayload,
)
```

- [ ] **Step 4: Run tests**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run pytest tests/ -q --ignore=tests/integration
```

Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add packages/shared/
git commit -m "feat(shared): add TestCaseUpload API models, ParsePreview, update CreateRunRequest"
```

---

## Task 4: Update Celery config + add worker_parser to celery_app

**Files:**
- Modify: `packages/core/qa_core/celery_app.py`

- [ ] **Step 1: Add TASK_PARSE and QUEUE_PARSE**

Open `packages/core/qa_core/celery_app.py`. Add:

```python
TASK_PARSE = "qa.parse.parse_test_cases"
QUEUE_PARSE = "q.parse"
```

And add to `_TASK_QUEUE`:

```python
_TASK_QUEUE = {
    TASK_STATIC: QUEUE_STATIC,
    TASK_AIGEN: QUEUE_AIGEN,
    TASK_PARSE: QUEUE_PARSE,    # ← new
    TASK_DYNAMIC: QUEUE_DYNAMIC,
    TASK_REPORT: QUEUE_REPORT,
}
```

- [ ] **Step 2: Commit**

```bash
git add packages/core/qa_core/celery_app.py
git commit -m "feat(core): add TASK_PARSE / QUEUE_PARSE to celery config"
```

---

## Task 5: Gateway — preview helper and test-case upload routes

**Files:**
- Create: `apps/gateway/gateway/preview.py`
- Modify: `apps/gateway/gateway/routers/uploads.py`

- [ ] **Step 1: Write the lightweight preview module**

Create `apps/gateway/gateway/preview.py`:

```python
"""Lightweight test-case file preview — counts cases and extracts titles.

No full step parsing. Just enough to show the user a summary before they commit
to starting a run. The heavy parse (all steps → Maestro YAML) happens in worker_parser.
"""

from __future__ import annotations

import csv
import io
import json
import re


def preview_bytes(filename: str, data: bytes) -> dict:
    """Return {test_case_count, suite_names, sample_titles, warnings}."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if ext == "feature":
            return _preview_gherkin(data)
        if ext in ("yaml", "yml"):
            return _preview_yaml(data)
        if ext == "json":
            return _preview_json(data)
        if ext == "csv":
            return _preview_csv(data)
        if ext in ("xlsx", "xls"):
            return _preview_excel(data)
        if ext in ("txt", "md"):
            return _preview_nl(data)
    except Exception as exc:
        return {"test_case_count": 0, "suite_names": [], "sample_titles": [],
                "warnings": [f"Could not preview file: {exc}"]}
    return {"test_case_count": 0, "suite_names": [], "sample_titles": [],
            "warnings": [f"Unknown format '.{ext}' — supported: .feature .yaml .json .csv .xlsx .txt .md"]}


def _preview_gherkin(data: bytes) -> dict:
    text = data.decode("utf-8", errors="replace")
    scenarios = re.findall(r"^\s*Scenario(?:\s+Outline)?:\s*(.+)$", text, re.MULTILINE)
    suites = re.findall(r"^\s*Feature:\s*(.+)$", text, re.MULTILINE)
    return {
        "test_case_count": len(scenarios),
        "suite_names": [s.strip() for s in suites],
        "sample_titles": [s.strip() for s in scenarios[:3]],
        "warnings": [],
    }


def _preview_yaml(data: bytes) -> dict:
    import yaml  # PyYAML — available in gateway env
    obj = yaml.safe_load(data.decode("utf-8", errors="replace"))
    cases = obj.get("test_cases", obj if isinstance(obj, list) else [])
    titles = [c.get("title", "") for c in cases[:3] if isinstance(c, dict)]
    suites = list({c.get("suite", "") for c in cases if isinstance(c, dict) and c.get("suite")})
    return {"test_case_count": len(cases), "suite_names": suites,
            "sample_titles": titles, "warnings": []}


def _preview_json(data: bytes) -> dict:
    obj = json.loads(data.decode("utf-8", errors="replace"))
    cases = obj.get("test_cases", obj if isinstance(obj, list) else [])
    titles = [c.get("title", "") for c in cases[:3] if isinstance(c, dict)]
    suites = list({c.get("suite", "") for c in cases if isinstance(c, dict) and c.get("suite")})
    return {"test_case_count": len(cases), "suite_names": suites,
            "sample_titles": titles, "warnings": []}


def _preview_csv(data: bytes) -> dict:
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    # Group by title — each unique title = one test case
    titles_seen: list[str] = []
    for row in rows:
        t = row.get("title", "").strip()
        if t and t not in titles_seen:
            titles_seen.append(t)
    suites = list({row.get("suite", "").strip() for row in rows if row.get("suite", "").strip()})
    return {"test_case_count": len(titles_seen), "suite_names": suites,
            "sample_titles": titles_seen[:3], "warnings": []}


def _preview_excel(data: bytes) -> dict:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return {"test_case_count": 0, "suite_names": [], "sample_titles": [], "warnings": []}
        header = [str(h).lower().strip() if h else "" for h in rows[0]]
        title_col = next((i for i, h in enumerate(header) if "title" in h), None)
        suite_col = next((i for i, h in enumerate(header) if "suite" in h), None)
        titles_seen: list[str] = []
        suites: set[str] = set()
        for row in rows[1:]:
            if title_col is not None and row[title_col]:
                t = str(row[title_col]).strip()
                if t not in titles_seen:
                    titles_seen.append(t)
            if suite_col is not None and row[suite_col]:
                suites.add(str(row[suite_col]).strip())
        return {"test_case_count": len(titles_seen), "suite_names": list(suites),
                "sample_titles": titles_seen[:3], "warnings": []}
    except ImportError:
        return {"test_case_count": 0, "suite_names": [], "sample_titles": [],
                "warnings": ["openpyxl not installed — Excel preview unavailable"]}


def _preview_nl(data: bytes) -> dict:
    text = data.decode("utf-8", errors="replace").strip()
    # Each double-newline separated block = one test case
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    titles = []
    for block in blocks[:3]:
        first_line = block.splitlines()[0].strip()
        titles.append(first_line[:80])
    return {"test_case_count": len(blocks), "suite_names": [],
            "sample_titles": titles,
            "warnings": ["Plain English files use AI parsing — Gemini API key required"]}
```

- [ ] **Step 2: Add test-case upload routes to uploads.py**

Open `apps/gateway/gateway/routers/uploads.py`. Add imports at the top of the file:

```python
import io
import os
import tempfile
from fastapi import File, UploadFile
from qa_core.storage import download_to, upload_bytes
from qa_db import TestCaseUpload
from qa_shared import ParsePreview, TestCaseUploadResponse
from gateway.preview import preview_bytes
```

Note: `CreateTestCaseUploadRequest` is NOT imported — this route takes a raw `UploadFile`, not a JSON body.

Add these two new routes after the existing `get_upload_meta` route:

```python
_TC_ACCEPTED_EXTENSIONS = {".feature", ".yaml", ".yml", ".json", ".csv", ".xlsx", ".xls", ".txt", ".md"}
_TC_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


@router.post("/test-cases", response_model=TestCaseUploadResponse)
async def create_test_case_upload(file: UploadFile = File(...)) -> TestCaseUploadResponse:
    filename = file.filename or "upload"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _TC_ACCEPTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Accepted: {', '.join(sorted(_TC_ACCEPTED_EXTENSIONS))}",
        )

    raw = await file.read()
    if len(raw) > _TC_MAX_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 10 MB limit")

    fmt = _ext_to_format(ext)
    upload_id = uuid4()
    key = f"test-case-uploads/{upload_id}{ext}"

    upload_bytes(raw, key, file.content_type or "application/octet-stream")

    with session_scope() as session:
        session.add(
            TestCaseUpload(
                id=upload_id,
                upload_key=key,
                filename=filename,
                format=fmt,
                file_size_bytes=len(raw),
            )
        )

    return TestCaseUploadResponse(
        test_case_upload_id=upload_id,
        filename=filename,
        format=fmt,
    )


@router.get("/test-cases/{upload_id}/preview", response_model=ParsePreview)
def get_test_case_preview(upload_id: UUID) -> ParsePreview:
    with session_scope() as session:
        tc_upload = session.get(TestCaseUpload, upload_id)
        if tc_upload is None:
            raise HTTPException(status_code=404, detail="Test case upload not found")
        key = tc_upload.upload_key
        filename = tc_upload.filename
        fmt = tc_upload.format
        file_size = tc_upload.file_size_bytes

    # Download from object storage (≤10 MB, synchronous is fine)
    with tempfile.NamedTemporaryFile(delete=False) as f:
        tmp_path = f.name
    try:
        download_to(key, tmp_path)
        with open(tmp_path, "rb") as f:
            raw = f.read()
    finally:
        os.unlink(tmp_path)  # os imported at module top

    info = preview_bytes(filename, raw)
    count = info["test_case_count"]
    est_min = max(1, round(count * 8 * 6 / 60))   # avg 8 steps × 6s per step

    return ParsePreview(
        test_case_upload_id=upload_id,
        filename=filename,
        format=fmt,
        file_size_bytes=file_size,
        test_case_count=count,
        suite_names=info["suite_names"],
        sample_titles=info["sample_titles"],
        warnings=info["warnings"],
        estimated_runtime_min=est_min,
    )


def _ext_to_format(ext: str) -> str:
    return {
        ".feature": "gherkin",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".json": "json",
        ".csv": "csv",
        ".xlsx": "excel",
        ".xls": "excel",
        ".txt": "natural_language",
        ".md": "natural_language",
    }.get(ext, "unknown")
```

Also add `uuid4` and `UUID` to the imports at the top of `uploads.py` if not already there:
```python
from uuid import UUID, uuid4
```

- [ ] **Step 3: Verify the gateway starts without import errors**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run python -c "from gateway.routers.uploads import router; print('OK')"
```

Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add apps/gateway/
git commit -m "feat(gateway): add /uploads/test-cases and /uploads/test-cases/{id}/preview routes"
```

---

## Task 6: Gateway — update POST /runs

**Files:**
- Modify: `apps/gateway/gateway/routers/runs.py`

- [ ] **Step 1: Update create_run to use test_case_upload_id and enqueue TASK_PARSE**

Open `apps/gateway/gateway/routers/runs.py`. Replace the celery import line — change `TASK_STATIC` to `TASK_PARSE` (do NOT keep both; `TASK_STATIC` becomes unused and ruff will flag it):

```python
# BEFORE:
from qa_core.celery_app import TASK_STATIC, enqueue
# AFTER:
from qa_core.celery_app import TASK_PARSE, enqueue
```

Also add `TestCaseUpload` to the `qa_db` imports:

```python
from qa_db import AppUpload, Endpoint, Execution, Finding, Run, TestCase, TestCaseUpload, session_scope
```

Replace the `create_run` function:

```python
@router.post("", response_model=CreateRunResponse, status_code=202)
def create_run(body: CreateRunRequest) -> CreateRunResponse:
    with session_scope() as session:
        upload = session.get(AppUpload, body.upload_id)
        if upload is None:
            raise HTTPException(status_code=404, detail="APK upload not found")

        tc_upload = session.get(TestCaseUpload, body.test_case_upload_id)
        if tc_upload is None:
            raise HTTPException(status_code=404, detail="Test case upload not found")

        if not (body.ownership_attested or upload.ownership_attested):
            raise HTTPException(
                status_code=403,
                detail="Ownership attestation required — check the box confirming you own or are authorized to test this app",
            )
        if body.ownership_attested:
            upload.ownership_attested = True

        run = Run(
            upload_id=upload.id,
            test_case_upload_id=tc_upload.id,
            status=RunStatus.QUEUED.value,
            mode="FULL",
        )
        session.add(run)
        session.flush()
        run_id = run.id

    enqueue(TASK_PARSE, run_id=str(run_id))
    return CreateRunResponse(run_id=run_id, status=RunStatus.QUEUED)
```

- [ ] **Step 2: Verify import works**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run python -c "from gateway.routers.runs import router; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add apps/gateway/gateway/routers/runs.py
git commit -m "feat(gateway): POST /runs now accepts test_case_upload_id and enqueues TASK_PARSE"
```

---

## Task 7: Create worker_parser service scaffold

**Files:**
- Create: `services/worker_parser/pyproject.toml`
- Create: `services/worker_parser/worker_parser/__init__.py`
- Create: `services/worker_parser/worker_parser/celery_entry.py`

- [ ] **Step 1: Write pyproject.toml**

Create `services/worker_parser/pyproject.toml`:

```toml
[project]
name = "worker-parser"
version = "0.1.0"
description = "Test case file parser worker — converts uploaded files to Maestro flows"
requires-python = ">=3.11"
dependencies = [
    "celery>=5.4.0",
    "pyyaml>=6.0",
    "openpyxl>=3.1",
    "qa-shared",
    "qa-core",
    "qa-db",
    "qa-ai",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["worker_parser"]
```

- [ ] **Step 2: Create __init__.py**

Create `services/worker_parser/worker_parser/__init__.py`:

```python
"""worker_parser — parses user-uploaded test case files into Maestro flows."""
```

- [ ] **Step 3: Create celery_entry.py**

Create `services/worker_parser/worker_parser/celery_entry.py`:

```python
"""Celery worker entry point — import all tasks to register them."""

from qa_core.celery_app import celery_app  # noqa: F401
import worker_parser.tasks  # noqa: F401 — registers qa.parse.parse_test_cases
```

- [ ] **Step 4: Install worker_parser into the uv workspace**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv sync --all-packages
```

Expected: resolves without error; `worker-parser` appears in the workspace.

- [ ] **Step 5: Commit**

```bash
git add services/worker_parser/
git commit -m "feat(worker_parser): scaffold — pyproject.toml, __init__, celery_entry"
```

---

## Task 8: Implement format parsers

**Files:**
- Create: `services/worker_parser/worker_parser/parsers/__init__.py`
- Create: `services/worker_parser/worker_parser/parsers/gherkin.py`
- Create: `services/worker_parser/worker_parser/parsers/yaml_parser.py`
- Create: `services/worker_parser/worker_parser/parsers/json_parser.py`
- Create: `services/worker_parser/worker_parser/parsers/csv_parser.py`
- Create: `services/worker_parser/worker_parser/parsers/excel_parser.py`
- Create: `services/worker_parser/worker_parser/parsers/nl_parser.py`

The normalized output of every parser is:
```python
list[dict]   # each dict = {title, suite, steps: [{action, target, value, oracle}], priority, rationale}
```

All step `action` values must be valid `StepAction` enum members. Unknown actions default to `StepAction.TAP` with `optional=True` and emit a warning.

- [ ] **Step 1: Write the dispatch __init__.py**

Create `services/worker_parser/worker_parser/parsers/__init__.py`:

```python
"""Format dispatcher — route file bytes to the correct parser by extension."""

from __future__ import annotations


def parse_file(filename: str, data: bytes) -> tuple[list[dict], list[str]]:
    """Parse a test case file. Returns (cases, warnings).

    Each case dict has keys: title, suite, steps, priority, rationale.
    Each step dict has keys: action, target, value, oracle.
    All action values are valid StepAction strings.
    Raises ValueError for unrecognised formats.
    """
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "feature":
        from worker_parser.parsers.gherkin import parse_gherkin
        return parse_gherkin(data)
    if ext in ("yaml", "yml"):
        from worker_parser.parsers.yaml_parser import parse_yaml
        return parse_yaml(data)
    if ext == "json":
        from worker_parser.parsers.json_parser import parse_json
        return parse_json(data)
    if ext == "csv":
        from worker_parser.parsers.csv_parser import parse_csv
        return parse_csv(data)
    if ext in ("xlsx", "xls"):
        from worker_parser.parsers.excel_parser import parse_excel
        return parse_excel(data)
    if ext in ("txt", "md"):
        from worker_parser.parsers.nl_parser import parse_nl
        return parse_nl(data)
    raise ValueError(
        f"Unsupported format '.{ext}'. Accepted: .feature .yaml .yml .json .csv .xlsx .xls .txt .md"
    )
```

- [ ] **Step 2: Write the Gherkin parser**

Create `services/worker_parser/worker_parser/parsers/gherkin.py`:

```python
"""Gherkin (.feature) parser — regex-based, no external deps.

Supported keywords:
  Feature: → suite name
  Scenario: / Scenario Outline: → test case title
  Given / When / Then / And / But → step
  # comment lines are skipped

Step → StepAction mapping:
  "tap on X" / "click X"           → tap, target=X
  "enter X in Y" / "type X in Y"   → input, target=Y, value=X
  "see X" / "should see X"         → assert_visible, target=X
  "scroll"                          → scroll
  "press back"                      → back
  "wait N" / "wait N seconds"       → wait, value=N*1000 (ms)
  everything else                   → tap, target=full text (best-effort)
"""

from __future__ import annotations

import re


_STEP_KW = re.compile(r"^\s*(Given|When|Then|And|But)\s+", re.IGNORECASE)
_SCENARIO = re.compile(r"^\s*Scenario(?:\s+Outline)?:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_FEATURE = re.compile(r"^\s*Feature:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_QUOTED = re.compile(r'"([^"]+)"')


def parse_gherkin(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    warnings: list[str] = []

    suite = "functional"
    feature_match = _FEATURE.search(text)
    if feature_match:
        suite = _slugify(feature_match.group(1).strip())

    cases: list[dict] = []
    current: dict | None = None

    for line in lines:
        if line.strip().startswith("#"):
            continue

        scenario_m = re.match(r"^\s*Scenario(?:\s+Outline)?:\s*(.+)$", line, re.IGNORECASE)
        if scenario_m:
            current = {"title": scenario_m.group(1).strip(), "suite": suite,
                       "steps": [], "priority": 3, "rationale": ""}
            cases.append(current)
            continue

        if current is not None and _STEP_KW.match(line):
            step_text = _STEP_KW.sub("", line).strip()
            step = _map_step(step_text, warnings)
            current["steps"].append(step)

    return cases, warnings


def _map_step(text: str, warnings: list[str]) -> dict:
    # Strip leading "I " so both "tap on X" and "I tap on X" match the same patterns.
    # re.match anchors to start of string, so without this strip "I tap on X" would
    # fall through to the fallback handler and never match the tap pattern.
    stripped = re.sub(r"^I\s+", "", text, flags=re.IGNORECASE).strip()
    lower = stripped.lower()

    # tap / click
    if re.match(r"tap on |click on |tap |click ", lower):
        target = _extract_target(stripped)
        return {"action": "tap", "target": target, "value": None, "oracle": None}

    # enter / type
    m = re.match(r'(?:enter|type|input)\s+"([^"]+)"\s+in\s+"([^"]+)"', stripped, re.IGNORECASE)
    if m:
        return {"action": "input", "target": m.group(2), "value": m.group(1), "oracle": None}

    # assert visible ("should see X", "see X", "verify X")
    if re.match(r"(?:should\s+)?see |verify |assert ", lower):
        target = _extract_target(stripped)
        return {"action": "assert_visible", "target": target, "value": None, "oracle": None}

    # scroll
    if lower.startswith("scroll"):
        direction = "DOWN" if "down" in lower else "UP"
        return {"action": "scroll", "target": None, "value": direction, "oracle": None}

    # back
    if re.match(r"press back|go back|navigate back", lower):
        return {"action": "back", "target": None, "value": None, "oracle": None}

    # wait
    m = re.match(r"wait\s+(\d+)", lower)
    if m:
        ms = int(m.group(1)) * 1000
        return {"action": "wait", "target": None, "value": str(ms), "oracle": None}

    # fallback — use original `text` in the warning so the user sees the full step text
    warnings.append(f"Unmapped step '{text[:60]}' — defaulting to tap")
    return {"action": "tap", "target": stripped, "value": None, "oracle": None}


def _extract_target(text: str) -> str:
    quoted = _QUOTED.findall(text)
    if quoted:
        return quoted[-1]
    # strip leading verb
    parts = text.split(None, 1)
    return parts[1] if len(parts) > 1 else text


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "functional"
```

- [ ] **Step 3: Write YAML parser**

Create `services/worker_parser/worker_parser/parsers/yaml_parser.py`:

```python
"""YAML test case parser.

Expected schema:
  test_cases:
    - title: Login with valid credentials
      suite: smoke         # optional, defaults to "functional"
      priority: 1          # optional, 1-5
      steps:
        - action: tap
          target: Login button
        - action: input
          target: Email field
          value: test@example.com
        - action: assert_visible
          target: Home screen

Top-level list also accepted (no "test_cases" wrapper).
"""

from __future__ import annotations

import yaml


def parse_yaml(data: bytes) -> tuple[list[dict], list[str]]:
    obj = yaml.safe_load(data.decode("utf-8", errors="replace"))
    warnings: list[str] = []

    if isinstance(obj, list):
        raw_cases = obj
    elif isinstance(obj, dict):
        raw_cases = obj.get("test_cases", [])
    else:
        return [], ["YAML root must be a list or a dict with a 'test_cases' key"]

    cases = []
    for i, raw in enumerate(raw_cases):
        if not isinstance(raw, dict):
            warnings.append(f"Skipping non-dict item at index {i}")
            continue
        title = str(raw.get("title", f"Test case {i + 1}")).strip()
        suite = str(raw.get("suite", "functional")).strip()
        priority = int(raw.get("priority", 3))
        steps = _parse_steps(raw.get("steps", []), title, warnings)
        cases.append({"title": title, "suite": suite, "steps": steps,
                      "priority": priority, "rationale": ""})

    return cases, warnings


def _parse_steps(raw_steps: list, title: str, warnings: list[str]) -> list[dict]:
    steps = []
    for s in (raw_steps or []):
        if not isinstance(s, dict):
            continue
        action = str(s.get("action", "tap")).lower().strip()
        if action not in _VALID_ACTIONS:
            warnings.append(f"[{title}] Unknown action '{action}' — using 'tap'")
            action = "tap"
        steps.append({
            "action": action,
            "target": s.get("target"),
            "value": str(s["value"]) if s.get("value") is not None else None,
            "oracle": s.get("oracle"),
        })
    return steps


_VALID_ACTIONS = {"launch", "tap", "input", "swipe", "back", "wait",
                  "assert_visible", "scroll"}
```

- [ ] **Step 4: Write JSON parser**

Create `services/worker_parser/worker_parser/parsers/json_parser.py`:

```python
"""JSON test case parser — same schema as YAML parser."""

from __future__ import annotations

import json
from worker_parser.parsers.yaml_parser import _parse_steps


def parse_json(data: bytes) -> tuple[list[dict], list[str]]:
    obj = json.loads(data.decode("utf-8", errors="replace"))
    warnings: list[str] = []

    if isinstance(obj, list):
        raw_cases = obj
    elif isinstance(obj, dict):
        raw_cases = obj.get("test_cases", [])
    else:
        return [], ["JSON root must be an array or an object with a 'test_cases' key"]

    cases = []
    for i, raw in enumerate(raw_cases):
        if not isinstance(raw, dict):
            warnings.append(f"Skipping non-object item at index {i}")
            continue
        title = str(raw.get("title", f"Test case {i + 1}")).strip()
        suite = str(raw.get("suite", "functional")).strip()
        priority = int(raw.get("priority", 3))
        steps = _parse_steps(raw.get("steps", []), title, warnings)
        cases.append({"title": title, "suite": suite, "steps": steps,
                      "priority": priority, "rationale": ""})

    return cases, warnings
```

- [ ] **Step 5: Write CSV parser**

Create `services/worker_parser/worker_parser/parsers/csv_parser.py`:

```python
"""CSV test case parser.

Expected columns (case-insensitive): title, suite, step_action, step_target, step_value
Multiple rows with the same title are grouped into one test case.

Example:
  title,suite,step_action,step_target,step_value
  Login test,smoke,tap,Login button,
  Login test,smoke,input,Email field,test@example.com
  Login test,smoke,assert_visible,Home screen,
"""

from __future__ import annotations

import csv
import io
from worker_parser.parsers.yaml_parser import _VALID_ACTIONS


def parse_csv(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    warnings: list[str] = []

    # Normalise header keys to lowercase stripped
    cases_map: dict[str, dict] = {}
    order: list[str] = []

    for row_num, row in enumerate(reader, start=2):
        norm = {k.lower().strip(): (v.strip() if v else "") for k, v in row.items()}
        title = norm.get("title", "").strip()
        if not title:
            warnings.append(f"Row {row_num}: missing 'title' — skipped")
            continue

        if title not in cases_map:
            cases_map[title] = {
                "title": title,
                "suite": norm.get("suite", "functional") or "functional",
                "priority": int(norm.get("priority", "3") or "3"),
                "steps": [],
                "rationale": "",
            }
            order.append(title)

        action = (norm.get("step_action") or norm.get("action") or "tap").lower()
        if action not in _VALID_ACTIONS:
            warnings.append(f"Row {row_num}: unknown action '{action}' — using 'tap'")
            action = "tap"

        target = norm.get("step_target") or norm.get("target") or None
        value = norm.get("step_value") or norm.get("value") or None
        oracle = norm.get("oracle") or None

        cases_map[title]["steps"].append(
            {"action": action, "target": target, "value": value, "oracle": oracle}
        )

    return [cases_map[t] for t in order], warnings
```

- [ ] **Step 6: Write Excel parser**

Create `services/worker_parser/worker_parser/parsers/excel_parser.py`:

```python
"""Excel (.xlsx/.xls) test case parser — same column schema as CSV parser."""

from __future__ import annotations

import csv
import io

import openpyxl
from worker_parser.parsers.csv_parser import parse_csv


def parse_excel(data: bytes) -> tuple[list[dict], list[str]]:
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], ["Excel file is empty"]

    # Convert to CSV bytes and reuse parse_csv
    out = io.StringIO()
    writer = csv.writer(out)
    for row in rows:
        writer.writerow([("" if v is None else str(v)) for v in row])

    return parse_csv(out.getvalue().encode("utf-8"))
```

- [ ] **Step 7: Write NL (plain English) parser**

Create `services/worker_parser/worker_parser/parsers/nl_parser.py`:

```python
"""Natural language parser — uses Gemini structured output.

Input: blocks of plain English separated by double newlines.
Each block = one test case. Gemini converts it to structured steps.

One Gemini call per file (all blocks in a single prompt). Falls back to a
single best-effort step (tap first line) if Gemini is unavailable.
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a mobile app test-case parser.
Convert the following plain-English test case descriptions into structured JSON.

Output a JSON array. Each element must have:
  "title": string (short name for this test case)
  "suite": one of "smoke" | "functional" | "edge" | "a11y" | "chaos"
  "steps": array of {action, target, value} where action is one of:
     launch, tap, input, swipe, back, wait, assert_visible, scroll
  "priority": integer 1-5 (1=highest)

Only output valid JSON. No prose, no markdown fences."""


def parse_nl(data: bytes) -> tuple[list[dict], list[str]]:
    text = data.decode("utf-8", errors="replace").strip()
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if not blocks:
        return [], ["File is empty"]

    # qa_ai.client exposes module-level functions, not a class.
    # generate_json() returns LLMResult(text, prompt_tokens, output_tokens, cost_cents).
    try:
        from qa_ai.client import generate_json
    except Exception as exc:
        logger.warning("nl_parser: Gemini unavailable: %s", exc)
        return _fallback(blocks), ["Gemini API unavailable — each paragraph treated as a single tap step"]

    combined = "\n\n---\n\n".join(blocks)
    prompt = f"{_SYSTEM_PROMPT}\n\n{combined}"

    try:
        result = generate_json(prompt)
        parsed = json.loads(result.text)
        if not isinstance(parsed, list):
            raise ValueError("Expected JSON array")
        cases = []
        for item in parsed:
            cases.append({
                "title": str(item.get("title", "Untitled")).strip(),
                "suite": str(item.get("suite", "functional")).strip(),
                "steps": [_norm_step(s) for s in item.get("steps", [])],
                "priority": int(item.get("priority", 3)),
                "rationale": "",
            })
        return cases, []
    except Exception as exc:
        logger.warning("nl_parser: Gemini parse error: %s", exc)
        return _fallback(blocks), [f"AI parse failed ({exc}) — falling back to best-effort"]


def _fallback(blocks: list[str]) -> list[dict]:
    cases = []
    for block in blocks:
        first_line = block.splitlines()[0][:80]
        cases.append({
            "title": first_line,
            "suite": "functional",
            "steps": [{"action": "tap", "target": first_line, "value": None, "oracle": None}],
            "priority": 3,
            "rationale": "",
        })
    return cases


def _norm_step(s: dict) -> dict:
    return {
        "action": str(s.get("action", "tap")).lower(),
        "target": s.get("target") or None,
        "value": str(s["value"]) if s.get("value") is not None else None,
        "oracle": s.get("oracle") or None,
    }
```

- [ ] **Step 8: Verify all parsers import cleanly**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run python -c "
from worker_parser.parsers import parse_file
# quick smoke: parse a YAML string
import yaml
data = yaml.dump({'test_cases': [{'title': 'T1', 'steps': [{'action': 'tap', 'target': 'Login'}]}]}).encode()
cases, warns = parse_file('test.yaml', data)
assert len(cases) == 1
assert cases[0]['steps'][0]['action'] == 'tap'
print('parsers OK', cases)
"
```

Expected: prints `parsers OK [...]`

- [ ] **Step 9: Commit**

```bash
git add services/worker_parser/worker_parser/parsers/
git commit -m "feat(worker_parser): implement 6 format parsers (Gherkin, YAML, JSON, CSV, Excel, NL)"
```

---

## Task 9: Write parser unit tests

**Files:**
- Create: `tests/test_parsers.py`

- [ ] **Step 1: Write failing tests first**

Create `tests/test_parsers.py`:

```python
"""Unit tests for worker_parser format parsers."""

from __future__ import annotations

import json

import pytest
import yaml

from worker_parser.parsers import parse_file


# ─── Gherkin ─────────────────────────────────────────────────────────────────

GHERKIN_FEATURE = b"""
Feature: Login

  Scenario: Login with valid credentials
    Given the app is open
    When I tap on "Login button"
    And I enter "test@example.com" in "Email field"
    Then I should see "Home screen"

  Scenario: Login with wrong password
    Given the app is open
    When I tap on "Login button"
    And I enter "bad" in "Password field"
    Then I should see "Error message"
"""

def test_gherkin_case_count():
    cases, warns = parse_file("suite.feature", GHERKIN_FEATURE)
    assert len(cases) == 2

def test_gherkin_titles():
    cases, _ = parse_file("suite.feature", GHERKIN_FEATURE)
    assert cases[0]["title"] == "Login with valid credentials"
    assert cases[1]["title"] == "Login with wrong password"

def test_gherkin_step_actions():
    cases, _ = parse_file("suite.feature", GHERKIN_FEATURE)
    actions = [s["action"] for s in cases[0]["steps"]]
    assert "tap" in actions
    assert "input" in actions
    assert "assert_visible" in actions


# ─── YAML ────────────────────────────────────────────────────────────────────

YAML_DATA = yaml.dump({"test_cases": [
    {"title": "Check home", "suite": "smoke", "steps": [
        {"action": "launch", "target": None},
        {"action": "assert_visible", "target": "Home"},
    ]},
    {"title": "Tap settings", "suite": "functional", "steps": [
        {"action": "tap", "target": "Settings"},
    ]},
]}).encode()

def test_yaml_case_count():
    cases, warns = parse_file("tests.yaml", YAML_DATA)
    assert len(cases) == 2, warns

def test_yaml_suites():
    cases, _ = parse_file("tests.yaml", YAML_DATA)
    assert cases[0]["suite"] == "smoke"
    assert cases[1]["suite"] == "functional"

def test_yaml_list_root():
    data = yaml.dump([{"title": "T1", "steps": [{"action": "tap", "target": "X"}]}]).encode()
    cases, _ = parse_file("t.yml", data)
    assert len(cases) == 1


# ─── JSON ────────────────────────────────────────────────────────────────────

JSON_DATA = json.dumps({"test_cases": [
    {"title": "Open app", "suite": "smoke", "steps": [{"action": "launch"}]},
]}).encode()

def test_json_case_count():
    cases, warns = parse_file("tests.json", JSON_DATA)
    assert len(cases) == 1, warns

def test_json_array_root():
    data = json.dumps([{"title": "T1", "steps": [{"action": "tap", "target": "X"}]}]).encode()
    cases, _ = parse_file("t.json", data)
    assert len(cases) == 1


# ─── CSV ─────────────────────────────────────────────────────────────────────

CSV_DATA = b"""title,suite,step_action,step_target,step_value
Login test,smoke,tap,Login button,
Login test,smoke,input,Email field,user@test.com
Login test,smoke,assert_visible,Home screen,
Settings test,functional,tap,Settings,
"""

def test_csv_case_count():
    cases, warns = parse_file("cases.csv", CSV_DATA)
    assert len(cases) == 2, warns

def test_csv_step_grouping():
    cases, _ = parse_file("cases.csv", CSV_DATA)
    assert len(cases[0]["steps"]) == 3
    assert cases[0]["steps"][1]["action"] == "input"
    assert cases[0]["steps"][1]["value"] == "user@test.com"


# ─── Unknown format ───────────────────────────────────────────────────────────

def test_unknown_format_raises():
    with pytest.raises(ValueError, match="Unsupported format"):
        parse_file("tests.xml", b"<xml/>")
```

- [ ] **Step 2: Run tests and confirm they fail (TDD — no impl yet in this step)**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run pytest tests/test_parsers.py -v
```

Expected: all tests should already PASS because parsers were written in Task 8.
If any fail, fix the failing parser before proceeding.

- [ ] **Step 3: Commit**

```bash
git add tests/test_parsers.py
git commit -m "test(parsers): unit tests for Gherkin, YAML, JSON, CSV parsers"
```

---

## Task 10: Implement worker_parser tasks.py

**Files:**
- Create: `services/worker_parser/worker_parser/tasks.py`

- [ ] **Step 1: Write the parse task**

Create `services/worker_parser/worker_parser/tasks.py`:

```python
"""Celery task: parse_test_cases (qa.parse.parse_test_cases).

Flow:
  1. Load run + test_case_upload from DB.
  2. Download the test case file from object storage.
  3. Dispatch to the correct format parser → list[dict] test cases.
  4. Apply 100-case cap (warn if truncated).
  5. Write TestCase rows to DB.
  6. Mark run PARSED; emit parse_progress WS event.
  7. Enqueue TASK_DYNAMIC.

On any error → mark PARSE_FAILED + emit parse_progress with errors.
"""

from __future__ import annotations

import logging
import os
import tempfile
from uuid import UUID

from qa_core.celery_app import TASK_DYNAMIC, TASK_PARSE, celery_app, enqueue  # import, don't redefine
from qa_core.pubsub import publish_event
from qa_core import storage
from qa_db import Run, TestCase, TestCaseUpload, session_scope
from qa_shared.enums import EventKind, RunStatus, Suite
from qa_shared.events import ParseProgressPayload, RunEvent, StatusPayload

from worker_parser.parsers import parse_file

logger = logging.getLogger(__name__)

MAX_CASES = 100
MAX_STEPS = 30


@celery_app.task(name=TASK_PARSE, bind=True, max_retries=0)
def parse_test_cases(self, run_id: str) -> None:
    logger.info("parser start run_id=%s", run_id)
    run_uuid = UUID(run_id)

    # ── 1. Load run metadata ──────────────────────────────────────────────────
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run is None or run.status == RunStatus.CANCELLED.value:
            return
        tc_upload = session.get(TestCaseUpload, run.test_case_upload_id)
        if tc_upload is None:
            _mark_parse_failed(run_uuid, run_id, "No test case upload associated with this run")
            return
        upload_key = tc_upload.upload_key
        filename = tc_upload.filename

    # ── 2. Set status → PARSING ───────────────────────────────────────────────
    _set_status(run_id, run_uuid, RunStatus.PARSING)

    # ── 3. Download file ──────────────────────────────────────────────────────
    with tempfile.NamedTemporaryFile(delete=False) as f:
        tmp_path = f.name
    try:
        storage.download_to(upload_key, tmp_path)
        with open(tmp_path, "rb") as f:
            raw = f.read()
    except Exception as exc:
        logger.error("parser: download failed run_id=%s: %s", run_id, exc)
        _mark_parse_failed(run_uuid, run_id, f"Could not download test case file: {exc}")
        return
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

    # ── 4. Parse ─────────────────────────────────────────────────────────────
    try:
        cases, warnings = parse_file(filename, raw)
    except Exception as exc:
        logger.error("parser: parse error run_id=%s: %s", run_id, exc)
        _mark_parse_failed(run_uuid, run_id, str(exc))
        return

    if not cases:
        _mark_parse_failed(run_uuid, run_id, "No test cases found in the uploaded file")
        return

    # ── 5. Apply caps ─────────────────────────────────────────────────────────
    if len(cases) > MAX_CASES:
        warnings.append(f"File contained {len(cases)} test cases — truncated to {MAX_CASES}")
        cases = cases[:MAX_CASES]

    for case in cases:
        if len(case.get("steps", [])) > MAX_STEPS:
            warnings.append(f"'{case['title']}' had {len(case['steps'])} steps — truncated to {MAX_STEPS}")
            case["steps"] = case["steps"][:MAX_STEPS]

    # ── 6. Write TestCase rows ────────────────────────────────────────────────
    suite_names: list[str] = []
    with session_scope() as session:
        for case in cases:
            suite_val = _coerce_suite(case.get("suite", "functional"))
            if suite_val not in suite_names:
                suite_names.append(suite_val)
            session.add(
                TestCase(
                    run_id=run_uuid,
                    suite=suite_val,
                    title=case.get("title", "Untitled"),
                    rationale=case.get("rationale", ""),
                    steps=case.get("steps", []),
                    priority=int(case.get("priority", 3)),
                    generated_by=None,
                    source="user_uploaded",
                )
            )

    # ── 7. Mark PARSED + emit event ──────────────────────────────────────────
    _set_status(run_id, run_uuid, RunStatus.PARSED)
    publish_event(
        RunEvent(
            kind=EventKind.PARSE_PROGRESS,
            run_id=run_uuid,
            parse_progress=ParseProgressPayload(
                status="parsed",
                test_case_count=len(cases),
                suite_names=suite_names,
                warnings=warnings,
                parse_errors=[],
            ),
        )
    )

    logger.info("parser done run_id=%s cases=%d", run_id, len(cases))
    enqueue(TASK_DYNAMIC, run_id=run_id)


# ─── helpers ─────────────────────────────────────────────────────────────────

def _set_status(run_id: str, run_uuid: UUID, status: RunStatus) -> None:
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run:
            run.status = status.value
    publish_event(
        RunEvent(
            kind=EventKind.STATUS,
            run_id=run_uuid,
            status=StatusPayload(status=status),
        )
    )


def _mark_parse_failed(run_uuid: UUID, run_id: str, error: str) -> None:
    with session_scope() as session:
        run = session.get(Run, run_id)
        if run:
            run.status = RunStatus.PARSE_FAILED.value
            run.error_detail = error
    publish_event(
        RunEvent(
            kind=EventKind.PARSE_PROGRESS,
            run_id=run_uuid,
            parse_progress=ParseProgressPayload(
                status="parse_failed",
                parse_errors=[error],
            ),
        )
    )


def _coerce_suite(raw: str) -> str:
    valid = {s.value for s in Suite}
    cleaned = raw.lower().strip()
    return cleaned if cleaned in valid else "functional"
```

- [ ] **Step 2: Verify the task registers**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run python -c "
from qa_core.celery_app import celery_app
import worker_parser.tasks
print('registered:', list(celery_app.tasks.keys()))
"
```

Expected: `qa.parse.parse_test_cases` appears in the list.

- [ ] **Step 3: Commit**

```bash
git add services/worker_parser/worker_parser/tasks.py
git commit -m "feat(worker_parser): implement parse_test_cases Celery task"
```

---

## Task 11: Update worker_dynamic — remove suite filter, raise case cap

**Files:**
- Modify: `services/worker_dynamic/worker_dynamic/tasks.py`

The current code filters test cases to smoke + functional only and caps at 12.
With user-uploaded test cases we run all of them (up to 100 from the parser cap).

- [ ] **Step 1: Replace the test case loading block in run_dynamic_execution**

Open `services/worker_dynamic/worker_dynamic/tasks.py`. First, remove `Suite` from the enums import line — it's only used in the filter we're deleting and ruff will fail on the unused import:

```python
# BEFORE:
from qa_shared.enums import EndpointSource, EventKind, ExecutionStatus, RunStatus, StepAction, Suite
# AFTER:
from qa_shared.enums import EndpointSource, EventKind, ExecutionStatus, RunStatus, StepAction
```

Then find the section inside `run_dynamic_execution` that builds `smoke_cases`:

```python
        # Run smoke first, then functional — cap at 12 total.
        # Build two lists explicitly to avoid sorting issues with None priority values.
        _all_tc = list(run.test_cases)  # load relationship into plain Python list
        smoke_cases = [
            {"id": str(tc.id), "title": tc.title, "steps": tc.steps or [], "suite": tc.suite}
            for tc in _all_tc if tc.suite == Suite.SMOKE.value
        ] + [
            {"id": str(tc.id), "title": tc.title, "steps": tc.steps or [], "suite": tc.suite}
            for tc in _all_tc if tc.suite == Suite.FUNCTIONAL.value
        ]
        smoke_cases = smoke_cases[:12]
```

Replace it with:

```python
        # Load all user-uploaded test cases (parser already capped at 100).
        _all_tc = list(run.test_cases)
        smoke_cases = [
            {"id": str(tc.id), "title": tc.title, "steps": tc.steps or [], "suite": tc.suite}
            for tc in _all_tc
        ]
```

- [ ] **Step 2: Verify worker_dynamic imports still work**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run python -c "from worker_dynamic.tasks import run_dynamic_execution; print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add services/worker_dynamic/worker_dynamic/tasks.py
git commit -m "feat(worker_dynamic): run all user-uploaded test cases (remove suite filter + 12-cap)"
```

---

## Task 12: Add worker_parser to docker-compose.yml

**Files:**
- Modify: `docker-compose.yml`

- [ ] **Step 1: Add worker_parser service, demote worker_aigen**

Open `docker-compose.yml`. 

Add `worker_parser` service after `worker_report`:

```yaml
  worker_parser:
    build: { context: ., dockerfile: infra/docker/Dockerfile.python }
    command: ["celery", "-A", "worker_parser.celery_entry", "worker", "-Q", "q.parse", "-c", "4", "-n", "parser@%h"]
    environment: *svc_env
    depends_on:
      gateway: { condition: service_started }
```

Add `profiles: ["legacy"]` to the `worker_aigen` service so it no longer starts by default:

```yaml
  worker_aigen:
    build: { context: ., dockerfile: infra/docker/Dockerfile.python }
    command: ["celery", "-A", "worker_aigen.celery_entry", "worker", "-Q", "q.aigen", "-c", "8", "-n", "aigen@%h"]
    environment: *svc_env
    depends_on:
      gateway: { condition: service_started }
    profiles: ["legacy"]    # ← add this line
```

- [ ] **Step 2: Verify compose config is valid**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
docker compose config --quiet
```

Expected: exits 0 (no YAML errors).

- [ ] **Step 3: Commit**

```bash
git add docker-compose.yml
git commit -m "feat(infra): add worker_parser service, demote worker_aigen to legacy profile"
```

---

## Task 13: Update frontend API client

**Files:**
- Modify: `apps/web/lib/api.ts`
- Modify: `apps/web/lib/ws.ts`

- [ ] **Step 1: Update RunStatus type and add new functions in api.ts**

Open `apps/web/lib/api.ts`. Replace the `RunStatus` type:

```typescript
export type RunStatus =
  | "QUEUED"
  | "PARSING"
  | "PARSED"
  | "PARSE_FAILED"
  | "RUNNING"
  | "DONE"
  | "FAILED"
  | "CANCELLED"
  // legacy (v0.1/v0.2 run rows only)
  | "STATIC"
  | "STATIC_DONE"
  | "AIGEN"
  | "PLAN_READY";
```

Replace `CreateRunRequest` helper — the new signature accepts `test_case_upload_id` instead of `mode`:

```typescript
export async function createRun(
  uploadId: string,
  testCaseUploadId: string,
  ownershipAttested: boolean
): Promise<{ run_id: string; status: RunStatus }> {
  return post("/runs", {
    upload_id: uploadId,
    test_case_upload_id: testCaseUploadId,
    ownership_attested: ownershipAttested,
  });
}
```

Add new types and functions for test case upload:

```typescript
export interface TestCaseUploadResponse {
  // No put_url — the upload goes through the gateway (multipart POST), not presigned PUT
  test_case_upload_id: string;
  filename: string;
  format: string;
}

export interface ParsePreview {
  test_case_upload_id: string;
  filename: string;
  format: string;
  file_size_bytes: number | null;
  test_case_count: number;
  suite_names: string[];
  sample_titles: string[];
  warnings: string[];
  estimated_runtime_min: number;
}

export async function createTestCaseUpload(
  file: File
): Promise<TestCaseUploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${BASE}/uploads/test-cases`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail);
  }
  return res.json() as Promise<TestCaseUploadResponse>;
}

export async function getTestCasePreview(
  testCaseUploadId: string
): Promise<ParsePreview> {
  return get(`/uploads/test-cases/${testCaseUploadId}/preview`);
}
```

- [ ] **Step 2: Update WsEvent in ws.ts**

Open `apps/web/lib/ws.ts`. The file uses a single flat `WsEvent` interface (not a discriminated union). Make two changes:

**2a** — Add a new payload interface before `WsEvent`:

```typescript
export interface WsParseProgressPayload {
  status: "parsing" | "parsed" | "parse_failed";
  test_case_count: number;
  suite_names: string[];
  warnings: string[];
  parse_errors: string[];
}
```

**2b** — Update `WsEvent` (replace the existing definition):

```typescript
export interface WsEvent {
  kind: "frame" | "step" | "finding" | "status" | "parse_progress";  // ← add "parse_progress"
  run_id: string;
  execution_id: string | null;
  frame: WsFramePayload | null;
  step: WsStepPayload | null;
  finding: WsFindingPayload | null;
  status: WsStatusPayload | null;
  parse_progress: WsParseProgressPayload | null;   // ← new field
}
```

The `Handler` type and `connectRunStream` function need no changes — `Handler = (event: WsEvent) => void` already covers the new event.

- [ ] **Step 3: Run TypeScript type check**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform/apps/web"
npm run type-check
```

Expected: 0 errors. Fix any type errors before proceeding.

- [ ] **Step 4: Commit**

```bash
git add apps/web/lib/
git commit -m "feat(web): update API client for test case upload, new RunStatus values"
```

---

## Task 14: Update home page — add test case upload step

**Files:**
- Modify: `apps/web/app/page.tsx`

The current page.tsx handles APK upload → starts run. We need to add a second step: after APK upload, upload a test case file, show the parse preview, then start run.

- [ ] **Step 1: Extend the Phase type and add step 2 state**

Open `apps/web/app/page.tsx`. Update the `Phase` type to include new states:

```typescript
type Phase =
  | "idle"
  | "uploading"           // APK uploading
  | "uploaded"            // APK ready — show test case upload prompt
  | "tc_uploading"        // test case file uploading
  | "tc_preview"          // preview loaded — show summary + Start button
  | "starting"            // creating run
  | "error";
```

Add state variables after the existing `useState` calls:

```typescript
const [testCaseUploadId, setTestCaseUploadId] = useState<string | null>(null);
const [preview, setPreview] = useState<ParsePreview | null>(null);
const [attested, setAttested] = useState(false);
```

Import `ParsePreview`, `createTestCaseUpload`, `getTestCasePreview` from `@/lib/api`.

- [ ] **Step 2: Add test case file handler**

Add this function inside `UploadPage` after `handleFile`:

```typescript
const handleTestCaseFile = useCallback(async (file: File) => {
  const accepted = [".feature", ".yaml", ".yml", ".json", ".csv", ".xlsx", ".xls", ".txt", ".md"];
  const ext = "." + file.name.split(".").pop()!.toLowerCase();
  if (!accepted.includes(ext)) {
    setError(`Unsupported format '${ext}'. Accepted: ${accepted.join(", ")}`);
    return;
  }
  setError(null);
  setPhase("tc_uploading");
  try {
    const resp = await createTestCaseUpload(file);
    const prev = await getTestCasePreview(resp.test_case_upload_id);
    setTestCaseUploadId(resp.test_case_upload_id);
    setPreview(prev);
    setPhase("tc_preview");
  } catch (err) {
    setError(err instanceof Error ? err.message : "Test case upload failed");
    setPhase("uploaded"); // go back to APK-ready state
  }
}, []);
```

- [ ] **Step 3: Update handleStartRun to pass testCaseUploadId**

```typescript
const handleStartRun = async () => {
  if (!uploadId || !testCaseUploadId) return;
  setPhase("starting");
  try {
    const { run_id } = await createRun(uploadId, testCaseUploadId, attested);
    router.push(`/runs/${run_id}`);
  } catch (err) {
    setError(err instanceof Error ? err.message : "Failed to start run");
    setPhase("tc_preview");
  }
};
```

- [ ] **Step 4: Add Step 2 UI block**

Inside the JSX, after the `{(phase === "uploaded" || ...) && ...}` Card that showed mode picker, replace the mode picker Card with:

```tsx
{phase === "uploaded" && (
  <Card className="space-y-4 p-4">
    <p className="text-sm font-medium text-white">Step 2 — Upload your test cases</p>
    <p className="text-xs text-[#8888aa]">
      Accepted formats: .feature · .yaml · .json · .csv · .xlsx · .txt
    </p>
    <label
      className="block border-2 border-dashed border-[#2a2a38] rounded-lg p-6 text-center cursor-pointer hover:border-indigo-500/60 transition-colors"
    >
      <input
        type="file"
        accept=".feature,.yaml,.yml,.json,.csv,.xlsx,.xls,.txt,.md"
        className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) handleTestCaseFile(f); }}
      />
      <p className="text-sm text-[#8888aa]">Click to select test case file</p>
    </label>
  </Card>
)}

{phase === "tc_uploading" && (
  <Card className="flex items-center gap-3 p-4">
    <Loader2 className="w-5 h-5 text-indigo-400 animate-spin" />
    <span className="text-sm text-white">Uploading and parsing test cases…</span>
  </Card>
)}

{(phase === "tc_preview" || phase === "starting") && preview && (
  <Card className="space-y-4 p-4">
    <div className="flex items-center justify-between">
      <p className="text-sm font-medium text-white">{preview.filename}</p>
      <span className="text-xs text-emerald-400">{preview.test_case_count} test cases</span>
    </div>
    {preview.suite_names.length > 0 && (
      <p className="text-xs text-[#8888aa]">Suites: {preview.suite_names.join(", ")}</p>
    )}
    {preview.sample_titles.length > 0 && (
      <ul className="text-xs text-[#8888aa] list-disc list-inside space-y-0.5">
        {preview.sample_titles.map((t) => <li key={t}>{t}</li>)}
        {preview.test_case_count > preview.sample_titles.length && (
          <li className="italic">…and {preview.test_case_count - preview.sample_titles.length} more</li>
        )}
      </ul>
    )}
    {preview.warnings.map((w) => (
      <p key={w} className="text-xs text-amber-400">⚠ {w}</p>
    ))}
    <p className="text-xs text-[#8888aa]">Estimated runtime: ~{preview.estimated_runtime_min} min</p>
    <label className="flex items-start gap-3 cursor-pointer">
      <input type="checkbox" checked={attested} onChange={(e) => setAttested(e.target.checked)}
             className="mt-0.5 rounded accent-indigo-500" />
      <span className="text-xs text-[#8888aa]">
        I confirm I own or am authorized to test this application.
      </span>
    </label>
    {error && <p className="text-xs text-red-400">{error}</p>}
    <Button
      onClick={handleStartRun}
      disabled={phase === "starting" || !attested || preview.test_case_count === 0}
      className="w-full justify-center"
    >
      {phase === "starting" ? (
        <><Loader2 className="w-4 h-4 animate-spin mr-2" />Starting run…</>
      ) : (
        `Start Execution (${preview.test_case_count} cases)`
      )}
    </Button>
  </Card>
)}
```

- [ ] **Step 5: Type check**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform/apps/web"
npm run type-check
```

Expected: 0 errors.

- [ ] **Step 6: Commit**

```bash
git add apps/web/app/page.tsx
git commit -m "feat(web): two-step upload flow — APK then test case file with parse preview"
```

---

## Task 15: Update live run page — new pipeline stages and PARSE_FAILED state

**Files:**
- Modify: `apps/web/app/runs/[id]/page.tsx`

- [ ] **Step 1: Update PIPELINE_STAGES and STATUS_ORDER**

Open `apps/web/app/runs/[id]/page.tsx`. Replace:

```typescript
const PIPELINE_STAGES: { status: RunStatus; label: string }[] = [
  { status: "QUEUED", label: "Queued" },
  { status: "STATIC", label: "Static Analysis" },
  { status: "STATIC_DONE", label: "Analysis Complete" },
  { status: "AIGEN", label: "AI Test Generation" },
  { status: "PLAN_READY", label: "Test Plan Ready" },
  { status: "RUNNING", label: "Device Execution" },
  { status: "DONE", label: "Report Generated" },
];

const STATUS_ORDER: RunStatus[] = [
  "QUEUED",
  "STATIC",
  "STATIC_DONE",
  "AIGEN",
  "PLAN_READY",
  "RUNNING",
  "DONE",
];
```

With:

```typescript
const PIPELINE_STAGES: { status: RunStatus; label: string }[] = [
  { status: "QUEUED", label: "Queued" },
  { status: "PARSING", label: "Parsing Test Cases" },
  { status: "PARSED", label: "Tests Ready" },
  { status: "RUNNING", label: "Running on Emulator" },
  { status: "DONE", label: "Report Ready" },
];

const STATUS_ORDER: RunStatus[] = [
  "QUEUED",
  "PARSING",
  "PARSED",
  "RUNNING",
  "DONE",
];
```

- [ ] **Step 2: Add PARSE_FAILED to isActive and terminal state handling**

Find the `isActive` function and update it:

```typescript
function isActive(status: RunStatus): boolean {
  return !["DONE", "FAILED", "CANCELLED", "PARSE_FAILED"].includes(status);
}
```

Find the section in the JSX that renders error state when `run.status === "FAILED"` and add:

```tsx
{run.status === "PARSE_FAILED" && (
  <div className="rounded-xl border border-red-500/30 bg-red-500/5 p-4 space-y-2">
    <p className="text-sm font-medium text-red-300">Test case parsing failed</p>
    <p className="text-xs text-[#8888aa]">{run.error_detail || "Check your test case file format and try again."}</p>
    <a href="/" className="text-xs text-indigo-400 underline hover:text-indigo-300">
      ← Re-upload test cases
    </a>
  </div>
)}
```

- [ ] **Step 3: Handle parse_progress WS events to show real-time parsing info**

In the WS event handler (the callback passed to `connectRunStream`), add a case for `parse_progress`:

```typescript
// Inside the WS event handler switch/if block:
if (event.kind === "parse_progress" && event.parse_progress) {
  const pp = event.parse_progress;
  if (pp.test_case_count > 0) {
    // We can show a count in the UI — store it in state
    setParseInfo({
      count: pp.test_case_count,
      suites: pp.suite_names,
      warnings: pp.warnings,
    });
  }
}
```

Add `parseInfo` state near the other `useState` calls:

```typescript
const [parseInfo, setParseInfo] = useState<{
  count: number; suites: string[]; warnings: string[]
} | null>(null);
```

Show the parseInfo in the PARSING stage section of the pipeline — add below the "Parsing Test Cases" label when `run.status === "PARSING"` and `parseInfo` is available:

```tsx
{run.status === "PARSING" && parseInfo && (
  <p className="text-xs text-[#8888aa]">
    Found {parseInfo.count} test cases…
  </p>
)}
```

- [ ] **Step 4: Type check the run page**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform/apps/web"
npm run type-check
```

Expected: 0 errors.

- [ ] **Step 5: Commit**

```bash
git add apps/web/app/runs/[id]/page.tsx
git commit -m "feat(web): update run page for new PARSING/PARSED/PARSE_FAILED status machine"
```

---

## Task 16: End-to-end smoke test

- [ ] **Step 1: Start all services**

```bash
# Terminal 1: emulator
~/android-sdk/emulator/emulator -avd qa_avd -no-audio -no-snapshot-load &
until adb devices | grep -q "emulator.*device"; do sleep 3; done

# Terminal 2: docker services
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
docker compose up -d --build
docker compose --profile dynamic up -d worker_dynamic

# Reconnect ADB
docker exec qa-platform-worker_dynamic-1 adb connect host.docker.internal:5555
```

- [ ] **Step 2: Run the DB migration**

```bash
docker compose run --rm migrate
```

Expected: `Running upgrade 0001_initial -> 0002_test_case_uploads, OK`

- [ ] **Step 3: Start the frontend**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform/apps/web"
npm run dev
```

- [ ] **Step 4: Upload a test APK + a simple YAML test case file**

Create a test file `smoke_test.yaml`:

```yaml
test_cases:
  - title: Open app
    suite: smoke
    steps:
      - action: launch
        target: null
      - action: assert_visible
        target: any text on screen
```

Open `http://localhost:3000`. Upload any debug APK. Then upload `smoke_test.yaml`. Confirm the preview shows "1 test case". Check the attestation box. Click "Start Execution".

- [ ] **Step 5: Verify the live run page**

On the run page:
- Pipeline shows: Queued → Parsing Test Cases → Tests Ready → Running on Emulator → Report Ready
- Live emulator frame appears during RUNNING
- Step log shows "Open app" with PASS/FAIL status
- Report link appears when DONE

- [ ] **Step 6: Final run of all unit tests**

```bash
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
uv run pytest tests/ -q --ignore=tests/integration
```

Expected: all green.

- [ ] **Step 7: Commit**

```bash
git add .
git commit -m "feat: v1.0 MVP complete — test case upload, parse, execute, live stream, report"
```

---

## Appendix: Quick Reference

### Start-up order (after reboot)

```bash
# 1. Start emulator on host
~/android-sdk/emulator/emulator -avd qa_avd -no-audio -no-snapshot-load &
until adb devices | grep -q "emulator.*device"; do sleep 3; done

# 2. Start services (includes worker_parser, worker_dynamic, worker_report)
cd "/Users/samarthchatli/untitled folder/qa-automation-engine-product/qa-platform"
docker compose up -d
docker compose --profile dynamic up -d worker_dynamic

# 3. Reconnect ADB bridge
docker exec qa-platform-worker_dynamic-1 adb connect host.docker.internal:5555

# 4. Frontend
cd apps/web && npm run dev
```

### New status machine

```
QUEUED → PARSING → PARSED → RUNNING → DONE
                 ↘ PARSE_FAILED   ↘ FAILED
(CANCELLED reachable from any active state)
```

### Format quick-reference

| File | Format | Parser | AI? |
|---|---|---|---|
| `.feature` | Gherkin | regex | No |
| `.yaml` / `.yml` | YAML | PyYAML | No |
| `.json` | JSON | stdlib | No |
| `.csv` | CSV | stdlib | No |
| `.xlsx` / `.xls` | Excel | openpyxl | No |
| `.txt` / `.md` | Plain English | Gemini Flash | Yes |
