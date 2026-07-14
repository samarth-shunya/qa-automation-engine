"""add test_cases.assertion_text for AI Vision calibration

Revision ID: 0003_assertion_text
Revises: 0002_test_case_uploads
Create Date: 2026-06-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_assertion_text"
down_revision: str | None = "0002_test_case_uploads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotent: 0001's create_all() already adds this column on fresh DBs.
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tc_cols = {c["name"] for c in insp.get_columns("test_cases")}
    if "assertion_text" not in tc_cols:
        op.add_column(
            "test_cases",
            sa.Column("assertion_text", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("test_cases", "assertion_text")
