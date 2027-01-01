"""Turns waiting files into photos: takes one from the waiting list, reads it, finds the faces.

A photo, its faces and the new state of its job are stored in one transaction, so there is never
half a photo. Everything slow happens before that transaction, without holding any lock that the
website could need. Afterwards it checks that the file is still the one it started with.
"""

import contextlib
import hashlib
import logging
import os
import stat
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Generator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, auto
from functools import partial
from pathlib import Path

from sqlalchemy import (
    ARRAY,
    BigInteger,
    ColumnElement,
    Connection,
    Engine,
    all_,
    delete,
    func,
    insert,
    literal,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import InstrumentedAttribute, Session

from face import confined, copies, folder, look, photos, places, reach, recognition
from face.database import limit_waiting, wait_for_other_changes
from face.folders import UPLOADS, PhotoFolders
from face.library import IS_MOVIE_FILE, delete_needless_previews, delete_needless_stills
from face.look import Look
from face.photos import SkippedPhoto, SkipReason
from face.recognition import FoundFace, Recognizer
from face.storage import Storage
from face.tables import (
    Face,
    FaceVector,
    JobState,
    Lease,
    Photo,
    PhotoFile,
    PreviewSpace,
    ScanJob,
    Source,
    SourceKind,
)

log = logging.getLogger("face.scan")

MAX_ATTEMPTS = 3
RETRY_AFTER = 30  # seconds, for a photo that failed
LOOK_AGAIN_AFTER = 5 * 60  # seconds, for what is not the photo's fault, such as a disk that is off
LONGEST_SCAN = 10 * 60  # seconds for one photo. After that, the scanner is stuck.


class Stopping(Exception):  # noqa: N818  # not an error
    pass


class Stuck(Exception):  # noqa: N818  # the scanner has to be started again
    pass


class Scope(Enum):
    FILE = auto()
    SOURCE = auto()
    EVERYTHING = auto()


class NotNow(Exception):  # noqa: N818  # not the photo's fault
    def __init__(self, scope: Scope) -> None:
        super().__init__(scope.name)
        self.scope = scope


@dataclass(frozen=True)
class Job:
    """A file as it was when the work started."""

    id: int
    attempts: int  # including this one
    file_id: int
    source_id: int
    source: str  # its name
    kind: SourceKind
    path: str
    size: int
    modified_ns: int


@dataclass(frozen=True)
class Picture:
    width: int  # of the upright photo
    height: int
    taken_at: datetime | None
    coordinates: tuple[float, float] | None
    preview: bytes
    model: str
    faces: list[FoundFace]
    # For finding copies. An older helper sends none, and it is then made from the preview.
    look: Look | None = None


@dataclass(frozen=True)
class Scanned:
    content_hash: bytes
    picture: Picture | None  # empty when the photo is known already
    preview: bytes | None = None  # only when a known photo had lost it


@dataclass
class Later:
    """What to leave alone for now, and until when. Forgotten when the scanner restarts."""

    jobs: dict[int, float] = field(default_factory=dict[int, float])
    sources: dict[str, float] = field(default_factory=dict[str, float])
    # Whether the next check of a folder happens because of this, and not because of a person.
    asked_for_check: bool = False

    def forget_past(self) -> None:
        now = time.monotonic()
        self.jobs = {job: until for job, until in self.jobs.items() if until > now}
        self.sources = {name: until for name, until in self.sources.items() if until > now}

    def clear(self) -> None:
        self.jobs.clear()
        self.sources.clear()


class Aside:
    """Does slow work in a thread, because nothing can interrupt a decoder or a face model.

    Always the same thread, because the face models must not be shared between threads. If
    keep_going raises an exception, the work is abandoned, and the scanner has to end. The work
    never changes anything itself, so that is safe.
    """

    def __init__(self, keep_going: Callable[[], None]) -> None:
        self.keep_going = keep_going
        self.thread = ThreadPoolExecutor(1)

    def do[T](self, work: Callable[[], T]) -> T:
        result = self.thread.submit(work)
        deadline = time.monotonic() + LONGEST_SCAN
        while not wait([result], timeout=0.5).done:
            self.keep_going()
            if time.monotonic() > deadline:
                raise Stuck
        return result.result()


def read_file(root: Path, path: str) -> tuple[bytes, bytes]:
    """The bytes and their hash. Raises OSError when the file is not there, or changes meanwhile."""
    file = root / path
    try:
        # A folder check ignores links, because they can lead out of the folder. One may have
        # taken the place of a file or folder since then.
        if Path(os.path.realpath(file)) != Path(os.path.realpath(root)) / path:
            raise FileNotFoundError
        before = file.stat()
        if not stat.S_ISREG(before.st_mode):
            raise FileNotFoundError
        data = photos.load(file)
        after = file.stat()
    except PermissionError as error:
        raise SkippedPhoto(SkipReason.NO_ACCESS) from error
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise BlockingIOError  # someone is still writing it
    return data, hashlib.sha256(data).digest()


def look_at(data: bytes, recognizer: Recognizer) -> Picture:
    photo = photos.read(data)
    small, profile = photos.shrink(photo.image), photo.image.info.get("icc_profile")
    preview = photos.save_preview(small, profile)
    made = look.make_look(small, profile)
    faces = recognizer.find(photo.image)
    return Picture(
        *photo.image.size,
        *(photo.taken_at, photo.coordinates, preview, recognizer.model, faces, made),
    )


def is_off(root: Path) -> bool:
    """Whether the folder looks like one whose disk is not connected."""
    try:
        with os.scandir(root) as entries:
            return all(entry.name.startswith(".") for entry in entries)
    except OSError:
        return True


def look_through_previews(engine: Engine, storage: Storage) -> None:
    """Deletes previews without a photo, asks for those that are missing, and adds up their sizes.
    The stills of movies are treated in the same way.

    A scanner that is killed can leave one behind. All can be missing after the SSD was replaced,
    because nightly backups do not hold them.
    """
    with Session(engine) as session:
        needed: dict[bytes, set[int]] = {
            one: set() for one in session.scalars(select(Photo.content_hash))
        }
        moments = select(Photo.content_hash, Face.seen_at_ms).join(Face, Face.photo_id == Photo.id)
        for row in session.execute(moments.where(Face.seen_at_ms.is_not(None)).distinct()):
            needed[row.content_hash].add(row.seen_at_ms)
    # After the question above, so that a photo that was just added is not taken for one without.
    there = list_previews(storage)
    delete_needless_previews(engine, storage, list(there.keys() - needed.keys()))
    known = {one: there.get(one, Kept()) for one in needed}
    delete_needless_stills(
        *(engine, storage),
        {one: more for one, kept in known.items() if (more := kept.stills - needed[one])},
    )
    ask_for_previews(
        *(engine, storage),
        [one for one, kept in known.items() if not (kept.preview and kept.stills >= needed[one])],
    )
    note = {"size": sum(kept.size for kept in known.values()), "counted_at": func.now()}
    with Session(engine) as session, session.begin():
        session.execute(
            upsert(PreviewSpace)
            .values(id=1, **note)
            .on_conflict_do_update(index_elements=[PreviewSpace.id], set_=note)
        )


@dataclass
class Kept:
    """What the storage holds of a photo or movie."""

    preview: bool = False
    stills: set[int] = field(default_factory=set[int])
    size: int = 0


def list_previews(storage: Storage) -> dict[bytes, Kept]:
    """By content hash. Raises OSError rather than leaving some out."""
    found: defaultdict[bytes, Kept] = defaultdict(Kept)
    if not storage.previews.exists():
        return found
    for part in storage.previews.iterdir():
        if not part.is_dir():
            continue
        with os.scandir(part) as files:
            for file in files:
                name = Path(file.name)
                with contextlib.suppress(ValueError, FileNotFoundError):
                    content_hash = bytes.fromhex(name.stem)
                    if name.suffix == ".jpg":
                        found[content_hash].size += file.stat().st_size
                        found[content_hash].preview = True
                    elif not name.suffix and file.is_dir(follow_symlinks=False):
                        list_stills(Path(file.path), found[content_hash])
    return found


def list_stills(folder: Path, kept: Kept) -> None:
    with os.scandir(folder) as files:
        for file in files:
            name = Path(file.name)
            if name.suffix == ".jpg" and name.stem.isdecimal():
                with contextlib.suppress(FileNotFoundError):
                    kept.size += file.stat().st_size
                    kept.stills.add(int(name.stem))


def ask_for_previews(engine: Engine, storage: Storage, content_hashes: list[bytes]) -> None:
    """Puts the files of these photos back on the waiting list. `PhotoScanner.scan` then makes only
    the preview, so faces, names and answers stay as they are.

    All files of a photo, because one can be in a folder that is off. The first that can be read
    gives the preview, and the others are only looked at.
    """
    if not content_hashes:
        return
    # Without its file, an upload would wait for ever. The connected folder has its own checks.
    no_uploads = storage.uploads_are_off()
    asked = 0
    for start in range(0, len(content_hashes), 1000):
        with Session(engine) as session:
            rows = session.execute(
                select(PhotoFile.id, PhotoFile.path, Source.kind)
                .join(Photo, Photo.id == PhotoFile.photo_id)
                .join(Source, Source.id == PhotoFile.source_id)
                .join(ScanJob, ScanJob.photo_file_id == PhotoFile.id)
                .where(
                    Photo.content_hash.in_(content_hashes[start : start + 1000]),
                    PhotoFile.missing_since.is_(None),
                    ScanJob.state == JobState.DONE,
                )
            ).all()
        # Before the lock below, because the disk with the uploads may take its time.
        files = [
            row.id
            for row in rows
            if row.kind is not SourceKind.UPLOADS
            or (not no_uploads and storage.upload(row.path).is_file())
        ]
        with Session(engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            changed = session.execute(
                update(ScanJob)
                .where(ScanJob.photo_file_id.in_(files), ScanJob.state == JobState.DONE)
                .values(state=JobState.WAITING, attempts=0)
                .returning(ScanJob.id)
            )
            asked += len(changed.all())
    if asked:
        log.info("Files to read again for a lost preview: %d", asked)


def is_lent(job_id: ColumnElement[int] | InstrumentedAttribute[int] | int):
    """Finds the lease of a helper that is working on this job."""
    return select(Lease.job_id).where(Lease.job_id == job_id, Lease.ends_at > func.now())


class WaitingList:
    """What the scanner and `helpers.py` have in common: which files wait, and storing photos."""

    def __init__(self, engine: Engine, storage: Storage, folders: PhotoFolders) -> None:
        self.engine = engine
        self.storage = storage
        self.folders = folders
        self.later = Later()

    def roots(self) -> dict[str, Path]:
        """Where the files of each source are now."""
        return {UPLOADS: self.storage.uploads, **self.folders.now()}

    def root(self, job: Job) -> Path:
        """Raises NotNow when the owner has just disconnected its folder."""
        root = self.roots().get(job.source)
        if root is None:
            raise NotNow(Scope.SOURCE)
        return root

    def can_be_off(self, job: Job) -> bool:
        return job.kind is SourceKind.FOLDER or self.storage.apart

    def waiting(self, busy: list[int], movies: bool = False):
        """The next photo, or the next movie. Uploads come first, and what failed before comes
        last."""
        sources = [name for name in self.roots() if name not in self.later.sources]
        leave = literal([*self.later.jobs, *busy], ARRAY(BigInteger))
        return (
            select(
                ScanJob.id,
                ScanJob.attempts,
                PhotoFile.id.label("file_id"),
                PhotoFile.source_id,
                Source.name.label("source"),
                Source.kind,
                PhotoFile.path,
                PhotoFile.size,
                PhotoFile.modified_ns,
            )
            .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
            .join(Source, Source.id == PhotoFile.source_id)
            .where(
                ScanJob.state == JobState.WAITING,
                PhotoFile.missing_since.is_(None),
                IS_MOVIE_FILE if movies else ~IS_MOVIE_FILE,
                Source.name.in_(sources),
                ScanJob.id != all_(leave),
                ~is_lent(ScanJob.id).exists(),
            )
            .order_by(ScanJob.attempts, Source.kind != SourceKind.UPLOADS, ScanJob.id)
            .limit(1)
        )

    def put_off(self, scope: Scope, job: Job | None = None) -> None:
        until = time.monotonic() + LOOK_AGAIN_AFTER
        if scope is Scope.EVERYTHING:
            self.later.sources |= dict.fromkeys(self.roots(), until)
        elif job and scope is Scope.SOURCE:
            self.later.sources[job.source] = until
        elif job:
            self.later.jobs[job.id] = until

    def is_known(self, content_hash: bytes) -> bool:
        """The same photo in another file. There is nothing left to find out about it (A7)."""
        return self.has_photo(content_hash) and self.storage.preview(content_hash).exists()

    def has_photo(self, content_hash: bytes) -> bool:
        return self.find_photo(content_hash) is not None

    def find_photo(self, content_hash: bytes) -> Photo | None:
        with Session(self.engine) as session:
            return session.scalar(select(Photo).where(Photo.content_hash == content_hash))

    def why_not_now(
        self, job: Job, error: OSError | SkippedPhoto, folder_is_off: Callable[[], bool]
    ) -> NotNow | None:
        """What a file that cannot be read means. None when it is the file's own fault."""
        if isinstance(error, SkippedPhoto) and error.reason is not SkipReason.NO_ACCESS:
            return None
        if self.can_be_off(job) and folder_is_off():
            # Without its name, which is as private as the names of files.
            what = "uploads" if job.kind is SourceKind.UPLOADS else "photos"
            log.warning("A folder with %s is not available", what)
            if job.kind is SourceKind.FOLDER:
                self.ask_for_check(job)
            return NotNow(Scope.SOURCE)
        if isinstance(error, SkippedPhoto):
            return None
        log.warning("A file cannot be read now: %s", type(error).__name__)
        if job.kind is SourceKind.FOLDER and isinstance(error, FileNotFoundError):
            self.ask_for_check(job)
        return NotNow(Scope.FILE)

    def ask_for_check(self, job: Job) -> None:
        """A check forgets files that are gone, and tells the owner when the folder is off.

        Happens rarely, because what caused it is put off for a while.
        """
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            self.later.asked_for_check = folder.request_check(session, [job.source])

    def finish(self, job: Job, result: Scanned | SkipReason) -> None:
        if isinstance(result, SkipReason):
            self.save(job, result)
            return
        content_hash, picture = result.content_hash, result.picture
        data = result.preview or (picture.preview if picture else None)
        files: dict[Path, Path] = {}
        try:
            try:
                if data:
                    files[self.write_preview(data)] = self.storage.preview(content_hash)
            except OSError as error:
                raise self.storage_problem(error) from error
            store = None
            if picture:
                store = partial(store_photo, content_hash=content_hash, picture=picture)
            self.save(job, content_hash, store, files)
        finally:
            for file in files:
                file.unlink(missing_ok=True)

    def save(
        self,
        job: Job,
        result: bytes | SkipReason,
        store: Callable[[Session], int] | None = None,
        files: Mapping[Path, Path] | None = None,
    ) -> None:
        """Stores that a file holds the photo with this content hash, or why it was skipped.

        `store` is for a photo that nobody knows yet. `files` have their temporary names, and get
        those they lead to.
        """
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            # Always the first lock, as everywhere else, so that nobody waits in a circle.
            wait_for_other_changes(session)
            if not is_unchanged(session, job):
                return  # deleted, changed or done by someone else. Its job says what is next.
            if isinstance(result, SkipReason):
                state = {"state": JobState.SKIPPED, "reason": result.value}
            else:
                photo_id = session.scalar(select(Photo.id).where(Photo.content_hash == result))
                if photo_id is None:
                    if store is None:
                        return  # removed a moment ago, so it has to be scanned after all
                    photo_id = store(session)
                session.execute(
                    update(PhotoFile).where(PhotoFile.id == job.file_id).values(photo_id=photo_id)
                )
                state = {"state": JobState.DONE, "reason": None}
            session.execute(
                update(ScanJob).where(ScanJob.id == job.id).values(**state, updated_at=func.now())
            )
            # Last, so that a photo in the database always has its preview. If this stops in
            # between, the database knows nothing of the photo, and the files are tidied up.
            try:
                for file, target in (files or {}).items():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    file.replace(target)
            except OSError as error:
                raise self.storage_problem(error) from error

    def write_preview(self, data: bytes, folder: Path | None = None) -> Path:
        """Saves it under a temporary name, so that no lock is held while the disk is busy."""
        folder = folder or self.storage.new_previews
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / uuid.uuid4().hex
        try:
            with path.open("xb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return path

    def storage_problem(self, error: OSError) -> NotNow:
        log.error("Previews cannot be saved: %s", os.strerror(error.errno or 0))
        return NotNow(Scope.EVERYTHING)


class Scanner(WaitingList):
    """What scanning photos and scanning movies have in common."""

    movies = False  # what this one takes from the waiting list

    def __init__(
        self,
        engine: Engine,
        storage: Storage,
        models: Path,
        folders: PhotoFolders,
        keep_going: Callable[[], None],
    ) -> None:
        super().__init__(engine, storage, folders)
        self.models = models
        self.keep_going = keep_going

    def folder_was_checked(self) -> None:
        """When a person asks for a check, everything that was put off gets a new chance."""
        if not self.later.asked_for_check:
            self.later.clear()
        self.later.asked_for_check = False

    @contextlib.contextmanager
    def next_job(self) -> Generator[Job | None]:
        """Takes a job and keeps other scanners away from it."""
        with self.engine.connect() as connection:
            # Only this connection holds the lock on the job. Not going back to the pool, it is
            # closed in the end, and that releases the lock. So does a crash.
            connection.detach()
            try:
                yield self.take(connection)
            finally:
                # Postgres notices a closed connection only a moment later. Until then, the job
                # would look as if another scanner had it.
                with contextlib.suppress(SQLAlchemyError):
                    connection.execute(select(func.pg_advisory_unlock_all()))

    def take(self, connection: Connection) -> Job | None:
        """Takes a job and counts the attempt before the work starts, in case that kills us.

        A row lock would last only until that is stored, and would make the website wait. So an
        advisory lock keeps other scanners away during the work. Its key is negative, to differ
        from folder.CHECK_LOCK. Helpers leave a job with that lock alone, too, and have a lease.
        """
        busy: list[int] = []
        while True:
            with connection.begin():
                row = connection.execute(
                    self.waiting(busy, self.movies).with_for_update(skip_locked=True, of=ScanJob)
                ).one_or_none()
                if row is None:
                    return None
                if not connection.scalar(select(func.pg_try_advisory_lock(-row.id))):
                    busy.append(row.id)
                    continue
                # Asked again, because a helper can have got it since the question above began.
                if connection.scalar(is_lent(row.id)):
                    connection.execute(select(func.pg_advisory_unlock(-row.id)))
                    busy.append(row.id)
                    continue
                # Whoever had it before comes too late now.
                connection.execute(delete(Lease).where(Lease.job_id == row.id))
                if row.attempts < MAX_ATTEMPTS:
                    connection.execute(
                        update(ScanJob)
                        .where(ScanJob.id == row.id)
                        .values(attempts=row.attempts + 1, updated_at=func.now())
                    )
                return Job(**{**row._mapping, "attempts": row.attempts + 1})  # pyright: ignore[reportPrivateUsage]  # public, despite its name

    def give_back(self, job: Job) -> None:
        """This attempt does not count."""
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            session.execute(
                update(ScanJob)
                .where(
                    ScanJob.id == job.id,
                    ScanJob.state == JobState.WAITING,
                    ScanJob.attempts == job.attempts,
                )
                .values(attempts=job.attempts - 1)
            )

    @contextlib.contextmanager
    def problems(self, job: Job) -> Generator[None]:
        """Decides what a problem means for the job, and whether the attempt counts."""
        try:
            yield
        except Stuck:
            raise
        except Stopping, GeneratorExit:  # the second one ends the scan of a movie
            self.give_back(job)
            raise
        except NotNow as reason:
            self.put_off(reason.scope, job)
            self.give_back(job)
        except (OperationalError, InterfaceError) as error:
            self.later.jobs[job.id] = time.monotonic() + RETRY_AFTER
            if is_busy(error):
                self.give_back(job)
            # Otherwise the database is gone. The attempt counts, because a huge photo can use up
            # the memory so that the database is killed instead of the scanner.
            raise
        except Exception as error:
            # Only the kind of error, because the full text can contain file names.
            what = "movie" if self.movies else "photo"
            log.warning("Scanning a %s failed: %s", what, type(error).__name__)
            if job.attempts >= MAX_ATTEMPTS:
                self.finish(job, SkipReason.FAILED)
            else:
                self.later.jobs[job.id] = time.monotonic() + RETRY_AFTER

    def is_off(self, root: Path) -> bool:
        if not reach.answers(root, keep_going=self.keep_going):
            return True
        try:
            return reach.work_on(root, lambda _: is_off(root), self.keep_going)
        except reach.NoAnswer:
            return True


class PhotoScanner(Scanner):
    def __init__(
        self,
        engine: Engine,
        storage: Storage,
        models: Path,
        folders: PhotoFolders,
        keep_going: Callable[[], None],
        stop_movie: Callable[[], bool] = lambda: False,
    ) -> None:
        """`stop_movie` makes room for a photo that failed, and says whether there was a movie."""
        super().__init__(engine, storage, models, folders, keep_going)
        self.stop_movie = stop_movie
        self.aside = Aside(keep_going)
        self.recognizer: Recognizer | None = None

    def has_work(self) -> bool:
        self.later.forget_past()
        with Session(self.engine) as session:
            return session.execute(self.waiting([])).first() is not None

    def make_room(self) -> None:
        """Closes the face models, which take a few hundred megabytes with all that belongs to them.
        Opening them again takes less than a second."""
        if self.recognizer:
            self.recognizer = None
            confined.give_back_memory()

    def scan_next(self) -> bool:
        """Handles one waiting file. False when there is nothing to do for now."""
        self.later.forget_past()
        if self.recognizer is None:
            if not self.has_work():
                return False
            try:
                self.recognizer = self.aside.do(lambda: recognition.load(self.models))
                confined.limit_scanner()
            except Stopping, Stuck:
                raise
            except Exception as error:
                log.error("The face models cannot be opened: %s", type(error).__name__)
                self.put_off(Scope.EVERYTHING)
                return False
        with self.next_job() as job:
            if job is None:
                return False
            self.handle(job, self.recognizer)
        return True

    def handle(self, job: Job, recognizer: Recognizer) -> None:
        with self.problems(job):
            try:
                result = self.scan(job, recognizer)
            except SkippedPhoto as skipped:
                result = skipped.reason
            self.finish(job, result)

    def scan(self, job: Job, recognizer: Recognizer) -> Scanned | SkipReason:
        if job.attempts > MAX_ATTEMPTS:
            return SkipReason.FAILED  # the scanner did not survive the attempts before
        root = self.root(job)
        try:
            data, content_hash = self.read(root, job)
        except (OSError, SkippedPhoto) as error:
            not_now = self.why_not_now(job, error, lambda: self.is_off(root))
            if not_now is None:
                raise
            raise not_now from error
        if self.is_known(content_hash):
            return Scanned(content_hash, None)
        if self.has_photo(content_hash):
            return Scanned(
                content_hash,
                None,
                self.open(data, lambda: photos.make_preview(photos.read(data).image)),
            )
        return Scanned(content_hash, self.open(data, lambda: look_at(data, recognizer)))

    def open[T](self, data: bytes, work: Callable[[], T]) -> T:
        """A movie that is scanned at the same time makes room for a photo that fails. Its scan
        starts again later. So no photo fails only because of a movie (M3)."""
        try:
            return self.aside.do(work)
        except SkippedPhoto, Stopping, Stuck:
            raise
        except Exception:
            if not self.stop_movie():
                raise
            return self.aside.do(work)

    def read(self, root: Path, job: Job) -> tuple[bytes, bytes]:
        """Not aside, because a folder that hangs must not keep the other photos waiting."""
        if self.can_be_off(job) and not reach.answers(root, reach.LONG_PATIENCE, self.keep_going):
            raise reach.NoAnswer
        return reach.work_on(root, lambda _: read_file(root, job.path), self.keep_going)


def is_busy(error: OperationalError | InterfaceError) -> bool:
    """A lock took too long, or the disk is full. The connection still works."""
    code = str(getattr(error.orig, "sqlstate", None) or "")
    return code[:2] in {"40", "53", "55"}


def is_unchanged(session: Session, job: Job) -> bool:
    found = session.scalar(
        select(ScanJob.id)
        .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
        .where(
            ScanJob.id == job.id,
            ScanJob.state == JobState.WAITING,
            PhotoFile.path == job.path,
            PhotoFile.size == job.size,
            PhotoFile.modified_ns == job.modified_ns,
            PhotoFile.missing_since.is_(None),
        )
        .with_for_update(of=ScanJob)
    )
    return found is not None


def store_photo(session: Session, content_hash: bytes, picture: Picture) -> int:
    photo_id = store_row(
        *(session, content_hash, picture.taken_at, picture.coordinates),
        width=picture.width,
        height=picture.height,
    )
    store_faces(session, photo_id, picture.model, [(face, {}) for face in picture.faces])
    if picture.look:
        copies.store_look(session, photo_id, picture.look)
    return photo_id


def store_row(
    session: Session,
    content_hash: bytes,
    taken_at: datetime | None,
    coordinates: tuple[float, float] | None,
    **details: object,
) -> int:
    latitude, longitude = coordinates or (None, None)
    place_id = None
    if latitude is not None and longitude is not None:
        place_id = places.find_place(session.connection(), latitude, longitude)
    return session.execute(
        insert(Photo)
        .values(
            content_hash=content_hash,
            taken_at=taken_at,
            latitude=latitude,
            longitude=longitude,
            place_id=place_id,
            **details,
        )
        .returning(Photo.id)
    ).scalar_one()


def store_faces(
    session: Session,
    photo_id: int,
    model: str,
    faces: Sequence[tuple[FoundFace, Mapping[str, int]]],
) -> None:
    """Each with its times, if it is from a movie."""
    if not faces:
        return
    ids = session.scalars(
        insert(Face).returning(Face.id, sort_by_parameter_order=True),
        [
            {
                "photo_id": photo_id,
                "left": found.left,
                "top": found.top,
                "right": found.right,
                "bottom": found.bottom,
                "landmarks": list(found.landmarks),
                "confidence": found.confidence,
                **times,
            }
            for found, times in faces
        ],
    ).all()
    session.execute(
        insert(FaceVector),
        [
            {"face_id": face_id, "model": model, "vector": list(found.vector)}
            for face_id, (found, _) in zip(ids, faces, strict=True)
        ],
    )
