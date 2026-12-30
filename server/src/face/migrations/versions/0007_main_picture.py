"""main picture"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.add_column("people", sa.Column("main_face_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_people_main_face_id"),
        "people",
        "faces",
        ["main_face_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_people_main_face_id"), "people", ["main_face_id"], unique=False)
