"""Tie API keys to a user row, allow revoking them, and add Telegram link codes.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import silp_db.models

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("api_keys", schema=None) as batch_op:
        batch_op.add_column(sa.Column("user_id", sa.String(length=26), nullable=True))
        batch_op.add_column(sa.Column("revoked_at", silp_db.models.UTCDateTime(), nullable=True))
        batch_op.create_foreign_key("fk_api_keys_user_id", "users", ["user_id"], ["id"])
    op.create_table(
        "link_codes",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("code_hash", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=26), nullable=False),
        sa.Column("expires_at", silp_db.models.UTCDateTime(), nullable=False),
        sa.Column("used_at", silp_db.models.UTCDateTime(), nullable=True),
        sa.Column("created_at", silp_db.models.UTCDateTime(), nullable=False),
        sa.Column("updated_at", silp_db.models.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )


def downgrade() -> None:
    op.drop_table("link_codes")
    with op.batch_alter_table("api_keys", schema=None) as batch_op:
        batch_op.drop_constraint("fk_api_keys_user_id", type_="foreignkey")
        batch_op.drop_column("revoked_at")
        batch_op.drop_column("user_id")
