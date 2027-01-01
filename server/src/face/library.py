"""What is in the library: the files that hold photos, and removing photos for good."""

from collections.abc import Collection, Mapping, Set
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import Engine, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from face import copies, matching
from face.database import wait_for_other_changes
from face.photos import MOVIE_ENDINGS, SkipReason
from face.storage import Storage
from face.tables import Answer, Face, JobState, Photo, PhotoFile, PhotoKind, ScanJob, Source

OTHER = aliased(PhotoFile)

# A condition for files, also for those that nobody has opened yet.
IS_MOVIE_FILE = func.lower(PhotoFile.path).regexp_match(
    rf"\.({'|'.join(sorted(name[1:] for name in MOVIE_ENDINGS))})$"
)

SPEED_FROM = 30  # photos. Fewer would make the number jump with every large or small photo.
LEAST_FOR_SPEED = 4
SPEED_WITHIN = timedelta(minutes=10)  # what came before was probably another scan


@dataclass(frozen=True, slots=True)
class Found:
    size: int
    modified_ns: int
    supported: bool


def save_file(
    session: Session, source_id: int, path: str, found: Found, photo_id: int | None
) -> int:
    return save_files(session, source_id, {path: (found, photo_id)})[path]


def save_files(
    session: Session, source_id: int, files: Mapping[str, tuple[Found, int | None]]
) -> dict[str, int]:
    """Stores what was found, for a few thousand files at most, with the photo if it is known.

    A photo exists only once it has been scanned, so its file needs no job. Gives the id of each.
    """
    rows = insert(PhotoFile).values(
        [
            {
                "source_id": source_id,
                "path": path,
                "photo_id": photo_id,
                "size": found.size,
                "modified_ns": found.modified_ns,
                "missing_since": None,
            }
            for path, (found, photo_id) in files.items()
        ]
    )
    stored = session.execute(
        rows.on_conflict_do_update(
            index_elements=[PhotoFile.source_id, PhotoFile.path],
            set_={
                name: rows.excluded[name]
                for name in ("photo_id", "size", "modified_ns", "missing_since")
            },
        ).returning(PhotoFile.path, PhotoFile.id)
    )
    ids = {row.path: row.id for row in stored}
    jobs = insert(ScanJob).values(
        [  # in this order, so that they are scanned folder by folder
            {"photo_file_id": ids[path], "attempts": 0, "updated_at": func.now(), **job}
            for path, job in ((path, job_for(*file)) for path, file in files.items())
        ]
    )
    columns = ("state", "reason", "attempts", "updated_at")
    session.execute(
        jobs.on_conflict_do_update(
            index_elements=[ScanJob.photo_file_id],
            set_={name: jobs.excluded[name] for name in columns},
        )
    )
    return ids


def job_for(found: Found, photo_id: int | None) -> dict[str, JobState | str | None]:
    if not found.supported:
        return {"state": JobState.SKIPPED, "reason": SkipReason.UNSUPPORTED.value}
    return {"state": JobState.DONE if photo_id else JobState.WAITING, "reason": None}


def count_waiting_movies(session: Session, sources: Collection[str] | None = None) -> int:
    """In these sources, or in all. The scanner takes them after all photos."""
    waiting = (
        select(func.count(ScanJob.id))
        .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
        .where(ScanJob.state == JobState.WAITING, PhotoFile.missing_since.is_(None), IS_MOVIE_FILE)
    )
    if sources is not None:
        waiting = waiting.join(Source, Source.id == PhotoFile.source_id).where(
            Source.name.in_(sources)
        )
    return session.scalar(waiting) or 0


def photos_per_minute(session: Session) -> float | None:
    """How fast the scan is now, from the last photos it finished. None when it is too early.

    Files with a photo that is known already are done all at once, in the same transaction and so
    at the same time. They count as one, because nobody had to scan them. Movies do not count,
    because one can take as long as a thousand photos.
    """
    now = func.clock_timestamp()
    ends = (
        select(ScanJob.updated_at)
        .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
        .where(ScanJob.state != JobState.WAITING, ScanJob.updated_at > now - SPEED_WITHIN)
        .where(~IS_MOVIE_FILE)
        .distinct()
        .order_by(ScanJob.updated_at.desc())
        .limit(SPEED_FROM + 1)
        .subquery()
    )
    # Until now and not until the last photo, so that a scan that is stuck gets slower.
    seconds = func.extract("epoch", now - func.min(ends.c.updated_at))
    count, took = session.execute(select(func.count(), seconds).select_from(ends)).one()
    # The first one only says when the others began.
    return (count - 1) * 60 / float(took) if count > LEAST_FOR_SPEED and took else None


def is_gone():
    """A condition: no file holds this photo any more."""
    return ~(
        select(OTHER.id).where(OTHER.photo_id == Photo.id, OTHER.missing_since.is_(None)).exists()
    )


def remove_gone_photos(session: Session, photo_ids: list[int]) -> list[bytes]:
    """Deletes photos with their face data and answers, because a person said so.

    Leaves out photos that some file still holds. Gives the content hashes, so that the caller can
    delete the previews once the transaction has succeeded.
    """
    wait_for_other_changes(session)
    gone = list(session.scalars(select(Photo.id).where(Photo.id.in_(photo_ids), is_gone())))
    copies.before_photos_go(session, gone)
    faces = list(session.scalars(select(Face.id).where(Face.photo_id.in_(gone))))
    people = matching.before_faces_go(session, faces)
    session.execute(delete(Answer).where(Answer.face_id.in_(faces)))
    content_hashes = list(
        session.scalars(delete(Photo).where(Photo.id.in_(gone)).returning(Photo.content_hash))
    )
    matching.remove_needless_groups(session, people)
    return content_hashes


def delete_needless_previews(engine: Engine, storage: Storage, content_hashes: list[bytes]) -> None:
    """Deletes previews, except those of photos that have been added again in the meantime."""
    for start in range(0, len(content_hashes), 1000):
        some = content_hashes[start : start + 1000]
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)
            needed = select(Photo.content_hash).where(Photo.content_hash.in_(some))
            storage.delete_previews(list(set(some) - set(session.scalars(needed))))


def delete_needless_stills(
    engine: Engine, storage: Storage, found: Mapping[bytes, Set[int]]
) -> None:
    """Deletes stills of movies that are in the library, except those that show a moment."""
    for content_hash, times in found.items():
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)
            storage.delete_stills(content_hash, times - times_of_stills(session, content_hash))


def times_of_stills(session: Session, content_hash: bytes) -> set[int]:
    """When the moments of this movie are best seen. Empty for a photo."""
    times = (
        select(Face.seen_at_ms)
        .join(Photo, Photo.id == Face.photo_id)
        .where(Photo.content_hash == content_hash, Photo.kind == PhotoKind.MOVIE)
        .where(Face.seen_at_ms.is_not(None))
    )
    return {at_ms for at_ms in session.scalars(times) if at_ms is not None}
