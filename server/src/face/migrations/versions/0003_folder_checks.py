"""folder checks"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.add_column(
        "sources", sa.Column("check_requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("sources", sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "sources",
        sa.Column(
            "problem",
            sa.Enum(
                "unavailable",
                "empty",
                name="problem",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
    )
