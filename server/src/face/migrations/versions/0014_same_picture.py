"""same picture"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "0014"
down_revision = "0013"


def upgrade() -> None:
    op.create_table(
        "different_pictures",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("photo_id", sa.BigInteger(), nullable=False),
        sa.Column("other_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "said_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "photo_id <> other_id", name=op.f("ck_different_pictures_are_two_photos")
        ),
        sa.ForeignKeyConstraint(
            ["other_id"],
            ["photos.id"],
            name=op.f("fk_different_pictures_other_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["photo_id"],
            ["photos.id"],
            name=op.f("fk_different_pictures_photo_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_different_pictures_user_id"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_different_pictures")),
        sa.UniqueConstraint(
            "photo_id", "other_id", name=op.f("uq_different_pictures_photo_id_other_id")
        ),
    )
    op.create_index(
        op.f("ix_different_pictures_other_id"), "different_pictures", ["other_id"], unique=False
    )
    op.create_table(
        "photo_looks",
        sa.Column("photo_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("look", VECTOR(dim=192), nullable=True),
        sa.Column("compared_with", sa.Text(), nullable=True),
        sa.Column("disagrees", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(
            ["photo_id"], ["photos.id"], name=op.f("fk_photo_looks_photo_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("photo_id", name=op.f("pk_photo_looks")),
    )
    op.add_column("faces", sa.Column("copy_of", sa.BigInteger(), nullable=True))
    op.create_index(
        op.f("ix_faces_copy_of"),
        "faces",
        ["copy_of"],
        unique=False,
        postgresql_where=sa.text("copy_of IS NOT NULL"),
    )
    op.create_foreign_key(
        op.f("fk_faces_copy_of"), "faces", "faces", ["copy_of"], ["id"], ondelete="SET NULL"
    )
    op.add_column("photos", sa.Column("copy_of", sa.BigInteger(), nullable=True))
    op.create_index(
        op.f("ix_photos_copy_of"),
        "photos",
        ["copy_of"],
        unique=False,
        postgresql_where=sa.text("copy_of IS NOT NULL"),
    )
    op.create_foreign_key(
        op.f("fk_photos_copy_of"), "photos", "photos", ["copy_of"], ["id"], ondelete="SET NULL"
    )
    op.create_check_constraint(op.f("ck_photos_is_no_copy_of_itself"), "photos", "copy_of <> id")
