"""add test_case_uploads table, runs.test_case_upload_id, test_cases.source

Revision ID: 0002_test_case_uploads
Revises: 0001_initial
Create Date: 2026-06-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import (
    UUID as PGUUID,  # explicit import — sa.dialects.postgresql.UUID is fragile
)

revision: str = "0002_test_case_uploads"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotent: the greenfield 0001 migration runs Base.metadata.create_all(),
    # which on a fresh DB already creates these objects from the current models.
    # Guard each op so `alembic upgrade head` succeeds on both fresh installs
    # (objects exist -> skip, just stamp) and incrementally-built DBs.
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("test_case_uploads"):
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

    runs_cols = {c["name"] for c in insp.get_columns("runs")}
    if "test_case_upload_id" not in runs_cols:
        op.add_column(
            "runs",
            sa.Column(
                "test_case_upload_id",
                PGUUID(as_uuid=True),
                sa.ForeignKey("test_case_uploads.id"),
                nullable=True,
            ),
        )

    tc_cols = {c["name"] for c in insp.get_columns("test_cases")}
    if "source" not in tc_cols:
        op.add_column(
            "test_cases",
            sa.Column(
                "source", sa.Text(), nullable=False, server_default="user_uploaded"
            ),
        )


def downgrade() -> None:
    op.drop_column("test_cases", "source")
    op.drop_column("runs", "test_case_upload_id")
    op.drop_table("test_case_uploads")
