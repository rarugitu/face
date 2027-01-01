"""A connected folder: notices new, changed, moved and missing files. Never writes to it.

A check only looks at names, sizes and times. It reads a file only when that can show that it is a
photo we already know. When in doubt it changes nothing: a photo is never removed here, except by
`forget`, when the owner asks for it. The one exception is `forget_halves`.

`folders.py` says which folders there are. Each is checked for itself.
"""

import hashlib
import logging
import os
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from sqlalchemy import Engine, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from face import reach
from face.database import wait_for_other_changes
from face.favourites import follow_moved_files
from face.folders import FOLDER, PhotoFolders
from face.library import (
    OTHER,
    Found,
    delete_needless_previews,
    is_gone,
    remove_gone_photos,
    save_files,
)
from face.photos import LARGEST_HALF, LONGEST_HALF, live_halves, sort_names
from face.storage import Storage
from face.tables import (
    Answer,
    Face,
    FolderProblem,
    LookalikeChoice,
    Photo,
    PhotoFile,
    PhotoKind,
    Source,
    SourceKind,
)
from face.times import same_time

log = logging.getLogger("face.folder")

# What a Synology NAS keeps for itself: small copies of the photos, deleted files, and old versions.
FOLDERS_OF_THE_NAS = {"@eaDir", "#recycle", "#snapshot", "@tmp", "@sharebin"}
CHECK_LOCK = 7_301  # any fixed number: only one check runs at a time
PART = 1024**2  # bytes to read at once
AT_ONCE = 1000  # rows. More would be too many for one question to the database.


class Unavailable(Exception):  # noqa: N818  # normal when a disk or NAS is off
    def __init__(self, problem: FolderProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


class Connected(Exception):  # noqa: N818  # not an error
    """The folder is still there, so the library does not forget it."""


class Checking(Exception):  # noqa: N818  # not an error
    """A photo that seems to be gone may have moved to a folder that is still being checked."""


@dataclass
class Listing:
    files: dict[str, Found] = field(default_factory=dict[str, Found])
    # Folders and files that exist but cannot be looked at now. Nothing in them counts as missing.
    unreadable: set[str] = field(default_factory=set[str])
    # The movie halves of Live Photos, which are not among the files.
    halves: dict[str, Found] = field(default_factory=dict[str, Found])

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
                    list_folder(root, list(entries), place, listing, waiting)
            except OSError as error:
                if folder == root or is_cut_off(error, root):
                    raise
                listing.unreadable.add(str(place))
        after = root.stat()
    except OSError as error:
        raise Unavailable(FolderProblem.UNAVAILABLE) from error
    if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
        raise Unavailable(FolderProblem.UNAVAILABLE)  # disconnected while we were looking
    return listing


def is_cut_off(error: OSError, root: Path) -> bool:
    """Whether the whole folder is gone, and not only one thing in it. Trying each of the others
    could then take hours."""
    if isinstance(error, PermissionError | FileNotFoundError | NotADirectoryError):
        return False
    return not reach.answers(root)


def list_folder(
    root: Path,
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
            if entry.name in FOLDERS_OF_THE_NAS:
                continue
            waiting.append((Path(entry.path), place / storable(entry.name)))
        elif entry.is_file(follow_symlinks=False):
            files[entry.name] = entry
    known, unsupported = sort_names(files)
    for names, supported, found in (
        (known, True, listing.files),
        (unsupported, False, listing.files),
        (sorted(live_halves(files)), True, listing.halves),
    ):
        for name in names:
            path = str(place / storable(name))
            try:
                details = files[name].stat(follow_symlinks=False)
            except FileNotFoundError:
                continue  # removed a moment ago
            except OSError as error:
                if is_cut_off(error, root):
                    raise
                listing.unreadable.add(path)
                continue
            # A name that is not proper text cannot be stored, so its file cannot be found again.
            readable = supported and storable(name) == name and storable(str(place)) == str(place)
            if found is listing.halves and details.st_size > LARGEST_HALF:
                listing.files[path] = Found(details.st_size, details.st_mtime_ns, readable)
            else:
                found[path] = Found(details.st_size, details.st_mtime_ns, readable)


def storable(name: str) -> str:
    return os.fsencode(name).decode("utf-8", "replace")


def hash_file(path: Path, go_on: Callable[[], None]) -> bytes | None:
    """The same hash as in face.photos, without holding the whole file in memory."""
    try:
        with path.open("rb") as file:
            return hash_parts(file, go_on)
    except reach.NoAnswer:  # from `go_on`, when nobody waits any more
        raise
    except OSError:
        return None


def hash_parts(file: BinaryIO, go_on: Callable[[], None]) -> bytes:
    """`go_on` is called often, because a long movie on a NAS takes minutes."""
    content_hash = hashlib.sha256()
    while part := file.read(PART):
        content_hash.update(part)
        go_on()
    return content_hash.digest()


def connect(engine: Engine, name: str = FOLDER) -> None:
    """Notes that a folder is connected, and asks for the first check."""
    with Session(engine) as session, session.begin():
        session.execute(
            insert(Source)
            .values(kind=SourceKind.FOLDER, name=name, check_requested_at=func.now())
            .on_conflict_do_nothing(index_elements=[Source.name])
        )


def request_check(session: Session, names: Iterable[str] = (FOLDER,)) -> bool:
    changed = session.execute(
        update(Source)
        .where(Source.name.in_(names), Source.kind == SourceKind.FOLDER)
        .values(check_requested_at=func.clock_timestamp())
        .returning(Source.id)
    )
    return changed.first() is not None


def look_again(engine: Engine, names: Iterable[str]) -> None:
    """New photos appear without anyone asking for them (A11)."""
    with Session(engine) as session, session.begin():
        request_check(session, names)


def is_checking(session: Session, names: Iterable[str]) -> bool:
    asked = select(Source.id).where(Source.name.in_(names), Source.check_requested_at.is_not(None))
    return session.scalar(select(asked.exists())) or False


def check_all_requested(
    engine: Engine, folders: Mapping[str, Path], keep_going: Callable[[], None] = lambda: None
) -> bool:
    """Checks one folder after the other. One that is off does not keep the others from it."""
    with Session(engine) as session:
        if is_checking(session, folders):
            reach.wake(folders.values())
    checked = [check_if_requested(engine, root, keep_going, name) for name, root in folders.items()]
    return any(checked)


def check_if_requested(
    engine: Engine,
    root: Path,
    keep_going: Callable[[], None] = lambda: None,
    name: str = FOLDER,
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
                        Source.name == name, Source.check_requested_at.is_not(None)
                    )
                )
            if source is None:
                return False
            try:
                # One of several was connected on purpose, so it should hold something. The only
                # one of a computer can be new and still empty.
                check(engine, source.id, root, keep_going, may_be_empty=name == FOLDER)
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
    engine: Engine,
    source_id: int,
    root: Path,
    keep_going: Callable[[], None] = lambda: None,
    may_be_empty: bool = True,
) -> None:
    if not reach.answers(root, reach.LONG_PATIENCE, keep_going):
        raise Unavailable(FolderProblem.UNAVAILABLE)
    listing = look_through(root, keep_going)
    with Session(engine) as session:
        # Not as objects, which would take several times the memory with very many files.
        known = {
            row.path: row
            for row in session.execute(
                select(
                    *(PhotoFile.path, PhotoFile.id, PhotoFile.size, PhotoFile.modified_ns),
                    PhotoFile.missing_since.is_not(None).label("missing"),
                ).where(PhotoFile.source_id == source_id)
            )
        }
        known_sizes = set(
            session.scalars(
                select(PhotoFile.size).where(PhotoFile.photo_id.is_not(None)).distinct()
            )
        )
        keep_movies(session, source_id, listing)
    if not listing.files and not (may_be_empty and all(file.missing for file in known.values())):
        # What a folder looks like when its disk is not connected.
        raise Unavailable(FolderProblem.EMPTY)

    new: list[str] = []
    changed: list[str] = []
    for path, found in listing.files.items():
        old = known.get(path)
        if old is None:
            new.append(path)
        elif old.size != found.size or not same_time(old.modified_ns, found.modified_ns):
            changed.append(path)

    # Reading a changed file shows whether it still holds the same photo. A new file with the size
    # of a known photo is probably that photo, moved or copied.
    to_read = [*changed, *(path for path in new if listing.files[path].size in known_sizes)]
    to_read = [path for path in to_read if listing.files[path].supported]
    hashes: dict[str, bytes] = {}
    if to_read:
        for path, content_hash in read_all(root, to_read, keep_going).items():
            if content_hash is not None:
                hashes[path] = content_hash
            elif path in known:
                listing.unreadable.add(path)  # keep what we know, and look again next time

    # If the disk was disconnected while reading, what we have is not to be trusted.
    list_again = look_through(root, keep_going) if hashes or changed else listing
    if not list_again.files and listing.files:
        raise Unavailable(FolderProblem.EMPTY)

    seen_again = [file.id for path, file in known.items() if path in listing.files and file.missing]
    missing = [
        file.id
        for path, file in known.items()
        if path not in listing.files and not file.missing and not listing.may_hold(path)
    ]
    to_save = [path for path in [*new, *changed] if path not in listing.unreadable]
    with Session(engine) as session, session.begin():
        photo_ids: dict[bytes, int] = {}
        for some in in_parts(list(set(hashes.values()))):
            keep_going()
            rows = session.execute(
                select(Photo.content_hash, Photo.id).where(Photo.content_hash.in_(some))
            )
            photo_ids |= {row.content_hash: row.id for row in rows}
        for some in in_parts(to_save):
            keep_going()
            files = {
                path: (listing.files[path], photo_ids.get(hashes.get(path, b""))) for path in some
            }
            save_files(session, source_id, files)
        for ids, since in ((seen_again, None), (missing, func.now())):
            for some in in_parts(ids):
                keep_going()
                session.execute(
                    update(PhotoFile).where(PhotoFile.id.in_(some)).values(missing_since=since)
                )
        follow_moved_files(session, source_id, missing, new)
        forget_needless_files(session)
    forget_halves(engine, source_id, listing.halves.keys())
    log.info(
        "Photo folder checked: %d files, %d new, %d changed, %d missing",
        *(len(listing.files), len(new), len(changed), len(missing)),
    )


def scanned_halves(session: Session, source_id: int, paths: Iterable[str]) -> dict[str, int]:
    """The movies among these files that were scanned already, because their photo came later."""
    found: dict[str, int] = {}
    for some in in_parts(list(paths)):
        rows = session.execute(
            select(PhotoFile.path, Photo.id)
            .join(Photo, Photo.id == PhotoFile.photo_id)
            .where(PhotoFile.source_id == source_id, PhotoFile.path.in_(some))
            .where(Photo.kind == PhotoKind.MOVIE)
        )
        found |= {row.path: row.id for row in rows}
    return found


def movies_to_keep(session: Session, movie_ids: Iterable[int]) -> set[int]:
    """Those that are too long for the half of a Live Photo, so they only have the name of a photo,
    and those that somebody has said something about (P5)."""
    answered = select(Answer.id).join(Face, Face.id == Answer.face_id)
    return set(
        session.scalars(
            select(Photo.id).where(
                Photo.id.in_(list(movie_ids)),
                (Photo.length_ms > LONGEST_HALF)
                | answered.where(Face.photo_id == Photo.id).exists(),
            )
        )
    )


def keep_movies(session: Session, source_id: int, listing: Listing) -> None:
    """Not everything that is called like the movie half of a Live Photo goes."""
    halves = scanned_halves(session, source_id, listing.halves)
    stays = movies_to_keep(session, halves.values())
    for path, movie_id in halves.items():
        if movie_id in stays:
            listing.files[path] = listing.halves.pop(path)


def forget_halves(engine: Engine, source_id: int, paths: Collection[str]) -> None:
    """Removes the others from the library, where the software alone had put them. That loses
    nothing, and otherwise the owner would hear that a movie is missing. The scanner deletes their
    previews when it tidies up."""
    if not paths:
        return
    with Session(engine) as session, session.begin():
        wait_for_other_changes(session)
        halves = set(scanned_halves(session, source_id, paths).values())
        # Asked again, because an answer can have come since the check began.
        remove_gone_photos(session, list(halves - movies_to_keep(session, halves)))


def in_parts[T](everything: list[T]) -> Iterable[list[T]]:
    return (everything[start : start + AT_ONCE] for start in range(0, len(everything), AT_ONCE))


def look_through(root: Path, keep_going: Callable[[], None]) -> Listing:
    try:
        return reach.work_on(root, lambda go_on: list_files(root, go_on), keep_going)
    except reach.NoAnswer as error:
        raise Unavailable(FolderProblem.UNAVAILABLE) from error


def read_all(
    root: Path, paths: list[str], keep_going: Callable[[], None]
) -> dict[str, bytes | None]:
    """The hash of each file, and None for one that cannot be read."""

    def read(go_on: Callable[[], None]) -> dict[str, bytes | None]:
        hashes: dict[str, bytes | None] = {}
        for path in paths:
            go_on()
            hashes[path] = hash_file(root / path, go_on)
        return hashes

    try:
        return reach.work_on(root, read, keep_going)
    except reach.NoAnswer as error:
        raise Unavailable(FolderProblem.UNAVAILABLE) from error


def forget_needless_files(session: Session, even_chosen: bool = False) -> None:
    """Forgets missing files that lose nothing: the photo is elsewhere, or was never read.

    In all folders, because a photo can have moved from one to another. A file that somebody chose
    to keep stays known, so that the software does not quietly choose another one (P5).
    """
    elsewhere = (
        select(OTHER.id)
        .where(OTHER.photo_id == PhotoFile.photo_id, OTHER.missing_since.is_(None))
        .exists()
    )
    needless = delete(PhotoFile).where(
        PhotoFile.missing_since.is_not(None), PhotoFile.photo_id.is_(None) | elsewhere
    )
    if not even_chosen:
        chosen = select(LookalikeChoice.photo_id).where(
            LookalikeChoice.photo_file_id == PhotoFile.id,
            LookalikeChoice.photo_id == PhotoFile.photo_id,
        )
        needless = needless.where(~chosen.exists())
    session.execute(needless)


def only_here(source_id: int):
    """A condition: no file outside this source holds this photo."""
    elsewhere = select(OTHER.id).where(
        OTHER.photo_id == Photo.id, OTHER.source_id != source_id, OTHER.missing_since.is_(None)
    )
    here = select(OTHER.id).where(OTHER.photo_id == Photo.id, OTHER.source_id == source_id)
    return here.exists() & ~elsewhere.exists()


def forget(engine: Engine, storage: Storage | None, source_id: int, folders: PhotoFolders) -> int:
    """Removes a folder that the owner has disconnected on purpose, with its photos (A8).

    Photos that are also in another folder or among the uploads stay. Raises Connected when the
    folder is still there, Checking while others are checked, and OSError when nobody can say.
    If this stops halfway, asking again does the rest. Gives the number of photos removed.
    """
    with Session(engine) as session, session.begin():
        wait_for_other_changes(session)
        name = session.scalar(
            select(Source.name).where(Source.id == source_id, Source.kind == SourceKind.FOLDER)
        )
        if name is None:
            return 0
        others = folders.look()
        if name in others:
            raise Connected
        if is_checking(session, others):
            raise Checking
        session.execute(
            update(PhotoFile)
            .where(PhotoFile.source_id == source_id, PhotoFile.missing_since.is_(None))
            .values(missing_since=func.now())
        )
        forget_needless_files(session, even_chosen=True)
    count = 0
    while True:
        # In small steps, so that others can change something in between.
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)
            of_this_folder = select(PhotoFile.photo_id).where(
                PhotoFile.source_id == source_id, PhotoFile.missing_since.is_not(None)
            )
            photo_ids = list(
                session.scalars(
                    select(Photo.id)
                    .where(Photo.id.in_(of_this_folder), is_gone())
                    .order_by(Photo.id)
                    .limit(AT_ONCE // 2)
                )
            )
            removed = remove_gone_photos(session, photo_ids)
            if not photo_ids:
                # Unless the folder has just come back, and was checked already.
                any_left = exists().where(PhotoFile.source_id == source_id)
                session.execute(delete(Source).where(Source.id == source_id, ~any_left))
                return count
        if storage:
            delete_needless_previews(engine, storage, removed)
        count += len(removed)
