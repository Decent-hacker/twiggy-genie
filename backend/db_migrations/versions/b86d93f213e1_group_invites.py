"""Allow one revocable invite per basket."""

import sqlalchemy as sa
from alembic import op

revision = "b86d93f213e1"
down_revision = "a25c3d1fe972"


def upgrade():
    op.add_column("carts", sa.Column("invite_digest", sa.String(), nullable=True))
    op.add_column("carts", sa.Column("invite_until", sa.Float(), nullable=True))
    op.create_unique_constraint("uq_carts_invite_digest", "carts", ["invite_digest"])


def downgrade():
    op.drop_constraint("uq_carts_invite_digest", "carts", type_="unique")
    op.drop_column("carts", "invite_until")
    op.drop_column("carts", "invite_digest")
