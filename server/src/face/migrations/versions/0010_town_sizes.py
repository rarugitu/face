"""sizes of towns"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    # The list of towns is loaded right after this, and fills it.
    op.add_column(
        "places",
        sa.Column("population", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
    )
    op.create_index(op.f("ix_places_population"), "places", ["population"], unique=False)
