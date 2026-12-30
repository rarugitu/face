"""The connected folder: notices new, changed, moved and missing files. Never writes to it.

A check only looks at names, sizes and times. It reads a file only when that can show that it is a
photo we already know. When in doubt it changes nothing: a photo is never removed here.
"""

import hashlib
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from face.photos import SkipReason, sort_names
from face.tables import (
    Answer,
    Face,
    FolderProblem,
    JobState,
    Photo,
    PhotoFile,
    ScanJob,
    Source,
    SourceKind,
)

log = logging.getLogger("face.folder")

FOLDER = "photos"  # the name of the source. Version 1 has one connected folder.
OTHER = aliased(PhotoFile)
CHECK_LOCK = 7_301  # any fixed number: only one check runs at a time


class Unavailable(Exception):  # noqa: N818  # normal when a disk or NAS is off
    def __init__(self, problem: FolderProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


@dataclass(frozen=True)
class Found:
    size: int
    modified_ns: int
    supported: bool


@dataclass
class Listing:
    files: dict[str, Found] = field(default_factory=dict[str, Found])
    # Folders and files that exist but cannot be looked at now. Nothing in them counts as missing.
    unreadable: set[str] = field(default_factory=set[str])

    def may_hold(self, path: str) -> bool:
        parents = {str(parent) for parent in PurePosixPath(path).parents}
        return path in self.unreadable or not self.unreadable.isdisjoint(parents)


def list_files(root: Path, keep_going: Callable[[], None] = lambda: None) -> Listing:
    """Everything in the folder. Does not follow links, which could lead out of it."""
    listing = Listing()
    try:
        before = root.stat()
        waiting = [(root, PurePosixPath())]
        while waiting:
            keep_going()
            folder, place = waiting.pop()
            try:
                with os.scandir(folder) as entries:
                    list_folder(list(entries), place, listing, waiting)
            except OSError:
                if folder == root:
                    raise
                listing.unreadable.add(str(place))
        after = root.stat()
    except OSError as error:
        raise Unavailable(FolderProblem.UNAVAILABLE) from error
    if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
        raise Unavailable(FolderProblem.UNAVAILABLE)  # disconnected while we were looking
    return listing


def list_folder(
    entries: list[os.DirEntry[str]],
    place: PurePosixPath,
    listing: Listing,
    waiting: list[tuple[Path, PurePosixPath]],
) -> None:
    files: dict[str, os.DirEntry[str]] = {}
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_dir(follow_symlinks=False):
            waiting.append((Path(entry.path), place / storable(entry.name)))
        elif entry.is_file(follow_symlinks=False):
            files[entry.name] = entry
    photos, unsupported = sort_names(files)
    for names, supported in ((photos, True), (unsupported, False)):
        for name in names:
            path = str(place / storable(name))
            try:
                details = files[name].stat(follow_symlinks=False)
            except FileNotFoundError:
                continue  # removed a moment ago
            except OSError:
                listing.unreadable.add(path)
                continue
            # A name that is not proper text cannot be stored, so its file cannot be found again.
            readable = supported and storable(name) == name and storable(str(place)) == str(place)
            listing.files[path] = Found(details.st_size, details.st_mtime_ns, readable)


def storable(name: str) -> str:
    return os.fsencode(name).decode("utf-8", "replace")


def hash_file(path: Path) -> bytes | None:
    """The same hash as in face.photos, without holding the whole file in memory."""
    try:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").digest()
    except OSError:
        return None


def connect(engine: Engine) -> None:
    """Notes that a folder is connected, and asks for the first check."""
    with Session(engine) as session, session.begin():
        session.execute(
            insert(Source)
            .values(kind=SourceKind.FOLDER, name=FOLDER, check_requested_at=func.now())
            .on_conflict_do_nothing(index_elements=[Source.name])
        )


def request_check(session: Session) -> bool:
    changed = session.execute(
        update(Source)
        .where(Source.name == FOLDER)
        .values(check_requested_at=func.clock_timestamp())
        .returning(Source.id)
    )
    return changed.first() is not None


def check_if_requested(
    engine: Engine, root: Path, keep_going: Callable[[], None] = lambda: None
) -> bool:
    """Does the check that someone asked for. An interrupted check is done again later."""
    with engine.connect() as connection:
        locked = connection.scalar(select(func.pg_try_advisory_lock(CHECK_LOCK)))
        connection.commit()
        if not locked:
            return False
        try:
            with Session(engine) as session:
                source = session.scalar(
                    select(Source).where(
                        Source.name == FOLDER, Source.check_requested_at.is_not(None)
                    )
                )
            if source is None:
                return False
            try:
                check(engine, source.id, root, keep_going)
                result = {"problem": None, "checked_at": func.now()}
            except Unavailable as error:
                log.warning("Photo folder not checked: %s", error)
                result = {"problem": error.problem}
            with Session(engine) as session, session.begin():
                session.execute(update(Source).where(Source.id == source.id).values(result))
                # Someone may have asked again in the meantime. That request stays.
                session.execute(
                    update(Source)
                    .where(
                        Source.id == source.id,
                        Source.check_requested_at == source.check_requested_at,
                    )
                    .values(check_requested_at=None)
                )
            return True
        finally:
            connection.execute(select(func.pg_advisory_unlock(CHECK_LOCK)))
            connection.commit()


def check(
    engine: Engine, source_id: int, root: Path, keep_going: Callable[[], None] = lambda: None
) -> None:
    listing = list_files(root, keep_going)
    with Session(engine) as session:
        known = {
            file.path: file
            for file in session.scalars(select(PhotoFile).where(PhotoFile.source_id == source_id))
        }
        known_sizes = set(
            session.scalars(select(PhotoFile.size).where(PhotoFile.photo_id.is_not(None)))
        )
    if not listing.files and any(file.missing_since is None for file in known.values()):
        # What a folder looks like when its disk is not connected.
        raise Unavailable(FolderProblem.EMPTY)

    new: list[str] = []
    changed: list[str] = []
    for path, found in listing.files.items():
        old = known.get(path)
        if old is None:
            new.append(path)
        elif (old.size, old.modified_ns) != (found.size, found.modified_ns):
            changed.append(path)

    # Reading a changed file shows whether it still holds the same photo. A new file with the size
    # of a known photo is probably that photo, moved or copied.
    hashes: dict[str, bytes] = {}
    for path in [*changed, *(path for path in new if listing.files[path].size in known_sizes)]:
        keep_going()
        if listing.files[path].supported:
            content_hash = hash_file(root / path)
            if content_hash is not None:
                hashes[path] = content_hash
            elif path in known:
                listing.unreadable.add(path)  # keep what we know, and look again next time

    # If the disk was disconnected while reading, what we have is not to be trusted.
    list_again = list_files(root, keep_going) if hashes or changed else listing
    if not list_again.files and listing.files:
        raise Unavailable(FolderProblem.EMPTY)

    seen_again = [
        file.id for path, file in known.items() if path in listing.files and file.missing_since
    ]
    missing = [
        file.id
        for path, file in known.items()
        if path not in listing.files and file.missing_since is None and not listing.may_hold(path)
    ]
    with Session(engine) as session, session.begin():
        photo_ids = {
            photo.content_hash: photo.id
            for photo in session.execute(
                select(Photo.id, Photo.content_hash).where(
                    Photo.content_hash.in_(set(hashes.values()))
                )
            )
        }
        for path in [*new, *changed]:
            if path not in listing.unreadable:
                photo_id = photo_ids.get(hashes.get(path, b""))
                save_file(session, source_id, path, listing.files[path], photo_id)
        for ids, since in ((seen_again, None), (missing, func.now())):
            for start in range(0, len(ids), 1000):
                session.execute(
                    update(PhotoFile)
                    .where(PhotoFile.id.in_(ids[start : start + 1000]))
                    .values(missing_since=since)
                )
        forget_needless_files(session, source_id)
    log.info(
        "Photo folder checked: %d files, %d new, %d changed, %d missing",
        *(len(listing.files), len(new), len(changed), len(missing)),
    )


def save_file(
    session: Session, source_id: int, path: str, found: Found, photo_id: int | None
) -> None:
    """Stores what was found. A photo exists only once it has been scanned, so it needs no job."""
    values = {
        "photo_id": photo_id,
        "size": found.size,
        "modified_ns": found.modified_ns,
        "missing_since": None,
    }
    file_id = session.scalar(
        insert(PhotoFile)
        .values(source_id=source_id, path=path, **values)
        .on_conflict_do_update(index_elements=[PhotoFile.source_id, PhotoFile.path], set_=values)
        .returning(PhotoFile.id)
    )
    if not found.supported:
        job = {"state": JobState.SKIPPED, "reason": SkipReason.UNSUPPORTED.value}
    else:
        job = {"state": JobState.DONE if photo_id else JobState.WAITING, "reason": None}
    job |= {"attempts": 0, "updated_at": func.now()}
    session.execute(
        insert(ScanJob)
        .values(photo_file_id=file_id, **job)
        .on_conflict_do_update(index_elements=[ScanJob.photo_file_id], set_=job)
    )


def forget_needless_files(session: Session, source_id: int) -> None:
    """Forgets missing files that lose nothing: the photo is elsewhere, or was never read."""
    elsewhere = (
        select(OTHER.id)
        .where(OTHER.photo_id == PhotoFile.photo_id, OTHER.missing_since.is_(None))
        .exists()
    )
    session.execute(
        delete(PhotoFile).where(
            PhotoFile.source_id == source_id,
            PhotoFile.missing_since.is_not(None),
            PhotoFile.photo_id.is_(None) | elsewhere,
        )
    )


def is_gone():
    """A condition: no file holds this photo any more."""
    return ~(
        select(OTHER.id).where(OTHER.photo_id == Photo.id, OTHER.missing_since.is_(None)).exists()
    )


def remove_gone_photos(session: Session, photo_ids: list[int]) -> int:
    """Deletes photos with their face data and answers, because the owner said so.

    Leaves out photos that have come back since the owner saw the list.
    """
    # Wait for a check that is saving its results, so that it cannot bring back a photo meanwhile.
    session.execute(text("LOCK TABLE photo_files IN SHARE ROW EXCLUSIVE MODE"))
    gone = list(session.scalars(select(Photo.id).where(Photo.id.in_(photo_ids), is_gone())))
    faces = select(Face.id).where(Face.photo_id.in_(gone))
    session.execute(delete(Answer).where(Answer.face_id.in_(faces)))
    session.execute(delete(Photo).where(Photo.id.in_(gone)))
    return len(gone)
