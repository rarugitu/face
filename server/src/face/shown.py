"""Which photos lists show: one of each picture (A13), with the number of its hidden copies."""

from collections.abc import Collection

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from face.tables import Photo

IS_SHOWN = Photo.copy_of.is_(None)


def count_copies(session: Session, photo_ids: Collection[int]) -> dict[int, int]:
    """How many copies of each photo are hidden. Leaves out those without any."""
    rows = session.execute(
        select(Photo.copy_of, func.count().label("copies"))
        .where(Photo.copy_of.in_(photo_ids))
        .group_by(Photo.copy_of)
    )
    return {row.copy_of: row.copies for row in rows}
