"""Attribute model calls to a job (per-job cost budgets) and index task lookups.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_calls", schema=None) as batch_op:
        batch_op.add_column(sa.Column("job_id", sa.String(length=26), nullable=True))
        batch_op.create_index(batch_op.f("ix_model_calls_job_id"), ["job_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_model_calls_task_id"), ["task_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("model_calls", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_model_calls_task_id"))
        batch_op.drop_index(batch_op.f("ix_model_calls_job_id"))
        batch_op.drop_column("job_id")
