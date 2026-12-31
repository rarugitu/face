"""nightly backups"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    op.create_table(
        "nightly_backup",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("tried_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "problem",
            sa.Enum(
                "folder",
                "no space",
                "damaged",
                "failed",
                name="problem",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column("good_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("good_size", sa.BigInteger(), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_nightly_backup_only_one")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nightly_backup")),
    )
    op.create_table(
        "preview_space",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_preview_space_only_one")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_preview_space")),
    )
