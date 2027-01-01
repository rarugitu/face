"""movies"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade() -> None:
    op.add_column(
        "photos",
        sa.Column(
            "kind",
            sa.Enum(
                "photo", "movie", name="kind", native_enum=False, create_constraint=False, length=20
            ),
            server_default="photo",
            nullable=False,
        ),
    )
    op.create_check_constraint(op.f("ck_photos_kind"), "photos", "kind IN ('photo', 'movie')")
    op.add_column("photos", sa.Column("length_ms", sa.BigInteger(), nullable=True))
    op.add_column("photos", sa.Column("preview_at_ms", sa.BigInteger(), nullable=True))
    op.create_check_constraint(
        op.f("ck_photos_only_movies_have_a_length"),
        "photos",
        "(kind = 'movie') = (length_ms IS NOT NULL)"
        " AND (kind = 'movie') = (preview_at_ms IS NOT NULL)"
        " AND length_ms >= 0 AND preview_at_ms >= 0",
    )
    for name in ("seen_from_ms", "seen_at_ms", "seen_to_ms"):
        op.add_column("faces", sa.Column(name, sa.BigInteger(), nullable=True))
    op.create_check_constraint(
        op.f("ck_faces_moment_is_valid"),
        "faces",
        "num_nulls(seen_from_ms, seen_at_ms, seen_to_ms) IN (0, 3)"
        " AND 0 <= seen_from_ms AND seen_from_ms <= seen_at_ms AND seen_at_ms <= seen_to_ms",
    )
    # Movies were unsupported until now. A folder check leaves unchanged files alone, so they
    # would never be looked at. The movie halves of Live Photos were never on this list. A name that
    # is not proper text was stored with a sign in place of what was wrong, so its file cannot be
    # opened, and would wait for ever.
    op.execute(
        "UPDATE scan_jobs SET state = 'waiting', reason = NULL, attempts = 0"
        " FROM photo_files WHERE photo_files.id = scan_jobs.photo_file_id"
        " AND scan_jobs.state = 'skipped' AND scan_jobs.reason = 'unsupported'"
        " AND lower(photo_files.path) ~ '\\.(mov|mp4|m4v)$'"
        " AND strpos(photo_files.path, U&'\\FFFD') = 0"
    )
