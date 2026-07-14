"""SQLAlchemy ORM models — system of record (MASTERPLAN §7).

Rules enforced here:
- Artifact-by-reference: heavy bytes live in object storage; we store *_key columns.
- runs.cost_cents populated every run — unit economics from day one.
- findings.dedupe_hash collapses duplicate bugs.
- step_events is append-only and the replayable run timeline.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class AppUpload(Base):
    __tablename__ = "app_uploads"

    id: Mapped[uuid.UUID] = _uuid_pk()
    apk_key: Mapped[str] = mapped_column(Text, nullable=False)  # object-storage key
    sha256: Mapped[str | None] = mapped_column(Text)
    package_name: Mapped[str | None] = mapped_column(Text)
    version_name: Mapped[str | None] = mapped_column(Text)
    version_code: Mapped[int | None] = mapped_column(Integer)
    ownership_attested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    runs: Mapped[list[Run]] = relationship(back_populates="upload")


class TestCaseUpload(Base):
    __tablename__ = "test_case_uploads"

    id: Mapped[uuid.UUID] = _uuid_pk()
    upload_key: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    # gherkin|yaml|json|csv|excel|natural_language
    format: Mapped[str] = mapped_column(Text, nullable=False)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    upload_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_uploads.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="FULL")
    test_case_upload_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_case_uploads.id"), nullable=True
    )
    risk_score: Mapped[int | None] = mapped_column(Integer)
    cost_cents: Mapped[int] = mapped_column(Integer, default=0)
    error_detail: Mapped[str | None] = mapped_column(Text)
    static_report: Mapped[dict | None] = mapped_column(JSONB)  # cached StaticReport
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    upload: Mapped[AppUpload] = relationship(back_populates="runs")
    static_findings: Mapped[list[StaticFinding]] = relationship(back_populates="run")
    endpoints: Mapped[list[Endpoint]] = relationship(back_populates="run")
    test_cases: Mapped[list[TestCase]] = relationship(back_populates="run")
    executions: Mapped[list[Execution]] = relationship(back_populates="run")
    findings: Mapped[list[Finding]] = relationship(back_populates="run")


class StaticFinding(Base):
    __tablename__ = "static_findings"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"))
    category: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(String(10))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)

    run: Mapped[Run] = relationship(back_populates="static_findings")


class Endpoint(Base):
    __tablename__ = "endpoints"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"), index=True)
    source: Mapped[str | None] = mapped_column(String(10))  # STATIC | RUNTIME
    method: Mapped[str | None] = mapped_column(String(10))
    url_template: Mapped[str | None] = mapped_column(Text)
    host: Mapped[str | None] = mapped_column(Text, index=True)
    auth_type: Mapped[str | None] = mapped_column(Text)
    observed_status: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)

    run: Mapped[Run] = relationship(back_populates="endpoints")


class TestCase(Base):
    __tablename__ = "test_cases"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"))
    suite: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    steps: Mapped[list] = mapped_column(JSONB, default=list)
    priority: Mapped[int] = mapped_column(Integer, default=3)
    generated_by: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="user_uploaded")
    assertion_text: Mapped[str | None] = mapped_column(Text)
    # Functional module/category (e.g. "Login & OTP", "Cart") for run-selection.
    module: Mapped[str | None] = mapped_column(Text)
    # Per-test setup declaration for data-driven login (Phase F3): {"mode":
    # "fresh"|"current"}. NULL ⇒ "auto" (establish/ensure the session first).
    setup: Mapped[dict | None] = mapped_column(JSONB)

    run: Mapped[Run] = relationship(back_populates="test_cases")
    executions: Mapped[list[Execution]] = relationship(back_populates="test_case")


class Execution(Base):
    __tablename__ = "executions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"))
    test_case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_cases.id")
    )
    status: Mapped[str | None] = mapped_column(String(10))  # PASS|FAIL|BLOCKED|FLAKY
    device_id: Mapped[str | None] = mapped_column(Text)
    video_key: Mapped[str | None] = mapped_column(Text)
    logcat_key: Mapped[str | None] = mapped_column(Text)
    har_key: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    run: Mapped[Run] = relationship(back_populates="executions")
    test_case: Mapped[TestCase] = relationship(back_populates="executions")


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"))
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("executions.id")
    )
    type: Mapped[str | None] = mapped_column(String(20))
    severity: Mapped[str | None] = mapped_column(String(10))
    title: Mapped[str | None] = mapped_column(Text)
    root_cause: Mapped[str | None] = mapped_column(Text)
    repro_steps: Mapped[list] = mapped_column(JSONB, default=list)
    suggested_fix: Mapped[str | None] = mapped_column(Text)
    screenshot_key: Mapped[str | None] = mapped_column(Text)
    dedupe_hash: Mapped[str | None] = mapped_column(String(32), index=True)

    run: Mapped[Run] = relationship(back_populates="findings")


class StepEvent(Base):
    """Append-only run timeline. Partition by month in prod (MASTERPLAN §7)."""

    __tablename__ = "step_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str | None] = mapped_column(String(16))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
