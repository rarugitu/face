"""owner name in iam"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade() -> None:
    op.add_column("users", sa.Column("iam_name", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "shown_name",
            sa.Text(),
            sa.Computed(
                "CASE WHEN lower(iam_name) <> lower(name) THEN iam_name || ' (' || name || ')'"
                " ELSE name END",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_users_only_owner_has_two_names"), "users", "role = 'owner' OR iam_name IS NULL"
    )
