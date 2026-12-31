"""names of uploads"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    op.create_table(
        "uploads",
        sa.Column("photo_file_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("content_hash", sa.LargeBinary(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "octet_length(content_hash) = 32", name=op.f("ck_uploads_content_hash_is_sha256")
        ),
        sa.ForeignKeyConstraint(
            ["photo_file_id"],
            ["photo_files.id"],
            name=op.f("fk_uploads_photo_file_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("photo_file_id", name=op.f("pk_uploads")),
        sa.UniqueConstraint("content_hash", name=op.f("uq_uploads_content_hash")),
    )
    # Until now, a file was in a folder named after its content. It stays there.
    op.execute("""
        INSERT INTO uploads (photo_file_id, content_hash, name)
        SELECT f.id,
            CASE WHEN f.path ~ '^[0-9a-f]{64}/' THEN decode(left(f.path, 64), 'hex')
                ELSE p.content_hash END,
            regexp_replace(f.path, '^.*/', '')
        FROM photo_files f
        JOIN sources s ON s.id = f.source_id AND s.kind = 'uploads'
        LEFT JOIN photos p ON p.id = f.photo_id
        ORDER BY f.id
    """)

    op.add_column("unfinished_deletions", sa.Column("path", sa.Text(), nullable=True))
    op.add_column("unfinished_deletions", sa.Column("size", sa.BigInteger(), nullable=True))
    op.add_column("unfinished_deletions", sa.Column("modified_ns", sa.BigInteger(), nullable=True))
    op.add_column(
        "unfinished_deletions", sa.Column("not_before", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("UPDATE unfinished_deletions SET path = encode(content_hash, 'hex')")
    op.alter_column("unfinished_deletions", "path", nullable=False)
    op.drop_constraint(op.f("pk_unfinished_deletions"), "unfinished_deletions", type_="primary")
    op.create_primary_key(op.f("pk_unfinished_deletions"), "unfinished_deletions", ["path"])
