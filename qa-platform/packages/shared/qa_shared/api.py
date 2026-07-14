"""Gateway HTTP request/response models (MASTERPLAN §5 API surface)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from qa_shared.enums import RunMode, RunStatus, Severity, Suite


# ---- uploads ----------------------------------------------------------------
class CreateUploadRequest(BaseModel):
    filename: str
    content_type: str = "application/vnd.android.package-archive"


class CreateUploadResponse(BaseModel):
    upload_id: UUID
    put_url: str


class UploadMeta(BaseModel):
    upload_id: UUID
    package_name: str | None = None
    version_name: str | None = None
    version_code: int | None = None


# ---- test case uploads ------------------------------------------------------

class TestCaseUploadResponse(BaseModel):
    # No put_url — file is uploaded directly to the gateway (multipart POST),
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


# ---- runs -------------------------------------------------------------------
class CreateRunRequest(BaseModel):
    upload_id: UUID
    test_case_upload_id: UUID
    ownership_attested: bool = False


class CreateRunResponse(BaseModel):
    run_id: UUID
    status: RunStatus


class SeverityCounts(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0


class RunSummary(BaseModel):
    run_id: UUID
    status: RunStatus
    mode: RunMode
    risk_score: int | None = None
    cost_cents: int = 0
    created_at: datetime
    finished_at: datetime | None = None
    finding_counts: SeverityCounts = Field(default_factory=SeverityCounts)
    had_execution: bool = False  # True when worker_dynamic created an Execution row
    error_detail: str | None = None  # set on FAILED runs; e.g. install error message
    runtime_endpoint_count: int = 0  # RUNTIME endpoints discovered via mitmproxy


class FindingView(BaseModel):
    id: UUID
    execution_id: UUID | None = None  # None = static finding; set = device finding
    type: str
    severity: Severity
    title: str
    root_cause: str | None = None
    repro_steps: list[str] = Field(default_factory=list)
    suggested_fix: str | None = None
    screenshot_url: str | None = None  # signed, short-TTL


class EndpointView(BaseModel):
    id: UUID
    source: str  # STATIC | RUNTIME
    method: str | None = None
    url_template: str | None = None
    host: str | None = None
    auth_type: str | None = None
    observed_status: int | None = None
    latency_ms: int | None = None


class TestCaseView(BaseModel):
    id: UUID
    suite: Suite
    title: str
    rationale: str
    priority: int
    steps: list[dict] = Field(default_factory=list)
    result: str | None = None  # PASS | FAIL | None (not yet run)
    assertion_text: str | None = None  # calibrated assertVisible anchor (oracle)
    module: str | None = None  # functional module/category, for run-selection
