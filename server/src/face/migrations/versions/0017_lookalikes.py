"""lookalikes"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "0017"
down_revision = "0016"


def upgrade() -> None:
    op.create_table(
        "lookalikes",
        sa.Column("photo_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("look", VECTOR(192), nullable=True),
        sa.Column("compared_with", sa.Text(), nullable=True),
        sa.Column("group_id", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(
            ["photo_id"],
            ["photos.id"],
            name=op.f("fk_lookalikes_photo_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("photo_id", name=op.f("pk_lookalikes")),
    )
    op.create_index(op.f("ix_lookalikes_group_id"), "lookalikes", ["group_id"])
    op.create_table(
        "lookalike_choices",
        sa.Column("photo_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column(
            "choice",
            sa.Enum(
                "favourite",
                "other",
                "kept",
                name="choice",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("photo_file_id", sa.BigInteger(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "chosen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "choice = 'favourite' OR photo_file_id IS NULL",
            name=op.f("ck_lookalike_choices_only_one_is_ticked"),
        ),
        sa.ForeignKeyConstraint(
            ["photo_file_id"],
            ["photo_files.id"],
            name=op.f("fk_lookalike_choices_photo_file_id"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["photo_id"],
            ["photos.id"],
            name=op.f("fk_lookalike_choices_photo_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_lookalike_choices_user_id"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("photo_id", name=op.f("pk_lookalike_choices")),
    )
    op.create_index(
        op.f("ix_lookalike_choices_photo_file_id"), "lookalike_choices", ["photo_file_id"]
    )
