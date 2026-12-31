"""family accounts"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    op.alter_column("users", "password_hash", nullable=True)
    op.add_column("users", sa.Column("iam_id", sa.Text(), nullable=True))
    op.create_unique_constraint(op.f("uq_users_iam_id"), "users", ["iam_id"])
    op.create_check_constraint(
        op.f("ck_users_way_to_log_in"),
        "users",
        "(role = 'owner') = (password_hash IS NOT NULL) AND (role = 'family') = (iam_id IS NOT NULL)",
    )
    op.add_column("sessions", sa.Column("iam_token", sa.Text(), nullable=True))
    op.create_table(
        "visitor_access",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_visitor_access_only_one")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_visitor_access")),
    )
    op.create_table(
        "uploaders",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("photo_file_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(
            ["photo_file_id"],
            ["photo_files.id"],
            name=op.f("fk_uploaders_photo_file_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_uploaders_user_id"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploaders")),
        sa.UniqueConstraint(
            "photo_file_id", "user_id", name=op.f("uq_uploaders_photo_file_id_user_id")
        ),
    )
    # Until now, the owner was the only one with an account.
    op.execute("""
        INSERT INTO uploaders (photo_file_id, user_id)
        SELECT f.id, u.id FROM photo_files f
        JOIN sources s ON s.id = f.source_id AND s.kind = 'uploads'
        JOIN users u ON u.role = 'owner'
        ORDER BY f.id
    """)
