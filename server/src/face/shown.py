"""What lists of photos and movies show: one of each picture (A13), with the number of its hidden
copies."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Row, func, select
from sqlalchemy.orm import Session

from face.tables import Photo, PhotoKind

IS_SHOWN = Photo.copy_of.is_(None)
IS_MOVIE = Photo.kind == PhotoKind.MOVIE

# What `listed_photos` needs of each photo.
LISTED = (Photo.id, Photo.taken_at, Photo.kind, Photo.length_ms)


@dataclass(frozen=True)
class ListedPhoto:
    """A photo or movie, in the same form in every list."""

    id: int
    taken_at: datetime | None
    kind: PhotoKind
    length_ms: int | None  # only of a movie
    copies: int  # that are hidden, because they are the same picture


def listed_photos(
    session: Session, rows: Sequence[Row[int, datetime | None, PhotoKind, int | None]]
) -> list[ListedPhoto]:
    """From the `LISTED` columns of a page."""
    copies = count_copies(session, [row[0] for row in rows])
    return [
        ListedPhoto(number, taken_at, kind, length_ms, copies.get(number, 0))
        for number, taken_at, kind, length_ms in rows
    ]


def count_copies(session: Session, photo_ids: Collection[int]) -> dict[int, int]:
    """How many copies of each photo are hidden. Leaves out those without any."""
    rows = session.execute(
        select(Photo.copy_of, func.count().label("copies"))
        .where(Photo.copy_of.in_(photo_ids))
        .group_by(Photo.copy_of)
    )
    return {row.copy_of: row.copies for row in rows}
