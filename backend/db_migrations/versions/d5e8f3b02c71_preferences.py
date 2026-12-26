"""Remember what each user likes, such as less spicy food."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d5e8f3b02c71"
down_revision = "c4d7e2a91b60"


def upgrade():
    # The default lets the version before this one keep adding users.
    op.add_column(
        "users",
        sa.Column("preferences", JSONB(), server_default="{}", nullable=False),
    )


def downgrade():
    op.drop_column("users", "preferences")
