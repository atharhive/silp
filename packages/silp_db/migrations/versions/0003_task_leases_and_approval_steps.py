"""Task leases and approval steps.

Adds lease columns to tasks (crash recovery, FR-06) and job_id/step_index/amount_limited
to approvals (ordered multi-step approvals, FR-21). Nothing wrote to approvals before this
revision, so the new NOT NULL columns need no backfill.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import silp_db.models

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("approvals", schema=None) as batch_op:
        batch_op.add_column(sa.Column("job_id", sa.String(length=26), nullable=False))
        batch_op.add_column(sa.Column("step_index", sa.Integer(), nullable=False))
        batch_op.add_column(sa.Column("amount_limited", sa.Boolean(), nullable=False))
        batch_op.create_index(batch_op.f("ix_approvals_job_id"), ["job_id"], unique=False)
        batch_op.create_foreign_key("fk_approvals_job_id_jobs", "jobs", ["job_id"], ["id"])

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("lease_owner", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("lease_expires_at", silp_db.models.UTCDateTime(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_column("lease_expires_at")
        batch_op.drop_column("lease_owner")

    with op.batch_alter_table("approvals", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_approvals_job_id"))
        batch_op.drop_column("amount_limited")
        batch_op.drop_column("step_index")
        batch_op.drop_column("job_id")  # SQLite batch mode rebuilds the table without its FK
