"""place lookup"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.add_column("places", sa.Column("city_id", sa.BigInteger(), nullable=True))
    op.create_index(op.f("ix_places_city_id"), "places", ["city_id"], unique=False)
    op.create_index(op.f("ix_places_latitude"), "places", ["latitude"], unique=False)
    op.create_foreign_key(op.f("fk_places_city_id"), "places", "places", ["city_id"], ["id"])
