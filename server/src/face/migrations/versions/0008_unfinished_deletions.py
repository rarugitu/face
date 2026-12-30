"""unfinished deletions"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.create_table(
        "unfinished_deletions",
        sa.Column("content_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "asked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "octet_length(content_hash) = 32",
            name=op.f("ck_unfinished_deletions_content_hash_is_sha256"),
        ),
        sa.PrimaryKeyConstraint("content_hash", name=op.f("pk_unfinished_deletions")),
    )
