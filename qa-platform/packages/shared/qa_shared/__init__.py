"""Shared Pydantic schemas — the single contract across gateway and all workers.

Anything that crosses a service boundary (HTTP, Celery task args, WS payloads,
DB JSONB blobs) is defined here. Workers and the gateway import from this package;
the frontend gets generated TypeScript types from these models.
"""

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
from qa_shared.enums import (
    EndpointSource,
    EventKind,
    ExecutionStatus,
    FindingType,
    RunMode,
    RunStatus,
    Severity,
    StaticCategory,
    StepAction,
    Suite,
)
from qa_shared.events import (
    FindingPayload,
    FramePayload,
    ParseProgressPayload,
    RunEvent,
    StatusPayload,
    StepPayload,
)
from qa_shared.finding import Finding
from qa_shared.static_report import (
    SdkFingerprint,
    SecretFinding,
    StaticEndpoint,
    StaticFindingItem,
    StaticReport,
)
from qa_shared.testcase import TestCase, TestPlan, TestStep

__all__ = [
    # enums
    "RunStatus",
    "RunMode",
    "Severity",
    "StaticCategory",
    "Suite",
    "EndpointSource",
    "ExecutionStatus",
    "FindingType",
    "EventKind",
    "StepAction",
    # static report
    "StaticReport",
    "SdkFingerprint",
    "StaticEndpoint",
    "SecretFinding",
    "StaticFindingItem",
    # test plan
    "TestPlan",
    "TestCase",
    "TestStep",
    # findings
    "Finding",
    # events
    "RunEvent",
    "FramePayload",
    "StepPayload",
    "FindingPayload",
    "StatusPayload",
    "ParseProgressPayload",
    # api
    "CreateUploadRequest",
    "CreateUploadResponse",
    "UploadMeta",
    "TestCaseUploadResponse",
    "ParsePreview",
    "CreateRunRequest",
    "CreateRunResponse",
    "RunSummary",
    "SeverityCounts",
    "FindingView",
    "EndpointView",
    "TestCaseView",
]
