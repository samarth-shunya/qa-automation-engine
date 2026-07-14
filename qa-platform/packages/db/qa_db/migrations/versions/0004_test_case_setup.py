"""add test_cases.setup for data-driven login (Phase F3)

Revision ID: 0004_test_case_setup
Revises: 0003_assertion_text
Create Date: 2026-07-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_test_case_setup"
down_revision: str | None = "0003_assertion_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Idempotent: 0001's create_all() already adds this column on fresh DBs.
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tc_cols = {c["name"] for c in insp.get_columns("test_cases")}
    if "setup" not in tc_cols:
        op.add_column(
            "test_cases",
            sa.Column("setup", postgresql.JSONB(), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("test_cases", "setup")
