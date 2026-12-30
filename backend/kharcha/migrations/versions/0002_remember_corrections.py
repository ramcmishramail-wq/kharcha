"""remember how each kind of file had to be read"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "imports", sa.Column("layout", sa.String(length=300), nullable=False, server_default="")
    )
    op.add_column("imports", sa.Column("date_order", sa.String(length=5), nullable=True))
    op.add_column(
        "imports", sa.Column("swapped", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    with op.batch_alter_table("imports", schema=None) as batch_op:
        batch_op.drop_column("swapped")
        batch_op.drop_column("date_order")
        batch_op.drop_column("layout")
