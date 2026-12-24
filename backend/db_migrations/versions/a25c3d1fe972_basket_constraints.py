"""Persist conversational limits on the shared cart."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "a25c3d1fe972"
down_revision = "85382c4f7773"


def upgrade():
    op.add_column(
        "carts", sa.Column("limits", JSONB, nullable=False, server_default="{}")
    )


def downgrade():
    op.drop_column("carts", "limits")
