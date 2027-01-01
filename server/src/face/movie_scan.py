"""Scans movies, one after the other, while the scanner goes on with everything else (M3).

`movie_worker.py` opens the movie in a process of its own, because that takes minutes, and because
harmful files are a known way to take over the program that opens them. Everything it says is
checked here like the words of a helper, and the JPEGs are made here from plain pixels.

`MovieScanner.go_on` does a little of the work each time. In between, the scanner takes photos that
have arrived, checks folders and matches faces, as if there was no movie.
"""

import errno
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Generator
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass, field
from functools import partial
from io import BufferedReader
from pathlib import Path, PurePosixPath
from typing import Annotated, BinaryIO, Literal, Self, cast

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, ValidationError, model_validator
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from face import confined, matching, photos, reach
from face.folder import hash_parts
from face.folders import PhotoFolders
from face.helpers import FaceFound, Refused
from face.library import times_of_stills
from face.moments import MOST_AT_ONCE, MOST_OPEN, Best, Moment
from face.originals import open_inside
from face.photos import LARGEST_HALF, SkippedPhoto, SkipReason, live_halves
from face.scan import (
    MAX_ATTEMPTS,
    Job,
    NotNow,
    Scanner,
    Scope,
    store_faces,
    store_row,
)
from face.storage import Storage
from face.tables import Photo, PhotoFile, PhotoKind

log = logging.getLogger("face.movie_scan")

WORKER = (sys.executable, "-I", "-m", "face.movie_worker")
NUMBER = 8  # bytes of each number that the worker writes
LONGEST_SILENCE = 10 * 60  # seconds without any progress. After that, the worker is stuck.
WAIT = 0.05  # seconds between two looks for news
AHEAD = 4  # messages to read before somebody needs them. Each can hold a picture.

MOST_WORDS = 1024**2  # bytes of JSON for the faces in one picture
MOST_PIXELS = 3 * photos.PREVIEW_SIZE**2  # bytes, as red, green and blue
MOST_MS = 2**31 - 1  # as in movies.py
# Some movies say that they are shorter than they are. But damaged ones can seem to have no end.
MOST_TOO_LONG = 10 * 60 * 1000
# How often photos may stop one movie. Then it is their turn to wait, or a long movie would never
# end where a few new photos arrive every quarter of an hour.
MOST_STOPS = 3

type Steps[T] = Generator[bool, None, T]  # says whether there is nothing to do for a moment


# What the worker says


Time = Annotated[int, Field(ge=0, le=MOST_MS)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MovieFound(Strict):
    width: Annotated[int, Field(ge=1, le=photos.MAX_PIXELS)]
    height: Annotated[int, Field(ge=1, le=photos.MAX_PIXELS)]
    length_ms: Time
    taken_at: NaiveDatetime | None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None
    model: Annotated[str, Field(max_length=200)]

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.width * self.height > photos.MAX_PIXELS:
            raise ValueError("too large")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("half a place")
        if self.model != matching.RULES.model:
            raise ValueError("another model")
        return self


class MomentFound(FaceFound):
    quality: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    seen_from_ms: Time
    seen_to_ms: Time


type What = Literal[
    "movie",
    "progress",
    "still",
    "preview",
    "end",
    "skipped",
    "failed",
    "unreadable",
    "no models",
]


class Message(Strict):
    what: What
    movie: MovieFound | None = None
    at_ms: Time | None = None
    moments: Annotated[list[MomentFound], Field(max_length=MOST_AT_ONCE + MOST_OPEN)] | None = None
    # Nobody but the scanner may give the other reasons.
    reason: Literal["unsupported", "damaged", "too large"] | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.movie is not None) != (self.what == "movie"):
            raise ValueError("a movie that does not fit")
        if (self.at_ms is not None) != (self.what in {"progress", "still", "preview"}):
            raise ValueError("a time that does not fit")
        if (self.moments is not None) != (self.what == "still"):
            raise ValueError("moments that do not fit")
        if (self.reason is not None) != (self.what == "skipped"):
            raise ValueError("a reason that does not fit")
        for one in self.moments or ():
            if not one.seen_from_ms <= (self.at_ms or 0) <= one.seen_to_ms:
                raise ValueError("a moment at another time")
        return self


def understand(words: bytes) -> Message:
    try:
        return Message.model_validate_json(words)
    except ValidationError:
        raise Refused from None  # without its text, which quotes what was said


class Crashed(Exception):  # noqa: N818
    """The worker has ended without a result. Often because of the movie, so the attempt counts."""


class Silent(Exception):  # noqa: N818
    """The worker does not get on, although the folder answers."""


class Background[T]:
    """Work that only reads in a folder. A thread does it, because nobody can interrupt a program
    that waits for a NAS. It is left behind if the folder does not answer any more."""

    def __init__(self, work: Callable[[Callable[[], None]], T]) -> None:
        self.result: Future[T] = Future()
        self.heard_at = time.monotonic()
        self.left_behind = threading.Event()
        threading.Thread(target=self.do, args=(work,), daemon=True).start()

    def do(self, work: Callable[[Callable[[], None]], T]) -> None:
        try:
            self.result.set_result(work(self.show_progress))
        except BaseException as error:
            self.result.set_exception(error)

    def show_progress(self) -> None:
        self.heard_at = time.monotonic()
        if self.left_behind.is_set():
            raise reach.NoAnswer


class Worker:
    """The process that reads one movie. A thread listens to it, so that nobody has to wait."""

    def __init__(self, movie: BinaryIO, task: dict[str, object]) -> None:
        self.process = subprocess.Popen(  # noqa: S603  # a fixed command
            (*WORKER, json.dumps(task)),
            stdin=movie,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # libraries could describe the movie there
            env={},  # above all without the password of the database
        )
        # None at the end. Only a few, so that a fast worker does not fill the memory.
        self.said: queue.Queue[tuple[bytes, bytes] | None] = queue.Queue(AHEAD)
        self.heard_at = time.monotonic()
        self.over = threading.Event()
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self) -> None:
        pipe = cast(BinaryIO, self.process.stdout)
        with pipe:
            going = True
            while going and not self.over.is_set():
                message = read_message(pipe)
                going = message is not None
                self.heard_at = time.monotonic()
                while not self.over.is_set():
                    with suppress(queue.Full):
                        self.said.put(message, timeout=0.5)
                        break

    def stop(self) -> None:
        self.over.set()
        self.process.kill()
        # It can hang in a NAS that is off, and goes once that answers.
        with suppress(subprocess.TimeoutExpired):
            self.process.wait(5)


def read_message(pipe: BinaryIO) -> tuple[bytes, bytes] | None:
    """None at the end, and also when it is too long to be true."""
    parts: list[bytes] = []
    for most in (MOST_WORDS, MOST_PIXELS):
        length = pipe.read(NUMBER)
        size = int.from_bytes(length)
        if len(length) < NUMBER or size > most:
            return None
        part = pipe.read(size)
        if len(part) < size:
            return None
        parts.append(part)
    return parts[0], parts[1]


class Patience:
    """Notices when work has stopped, and whether that is because its folder does not answer."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.question: reach.Question | None = None
        self.asked_at = time.monotonic()

    def check(self, heard_at: float) -> None:
        """Raises NoAnswer or Silent. Never waits."""
        now = time.monotonic()
        if self.question:
            if self.question.answer.done():
                if not self.question.answer.result():
                    raise reach.NoAnswer
                self.question = None
            elif now - self.question.asked_at > reach.LONG_PATIENCE:
                raise reach.NoAnswer
        elif now - max(heard_at, self.asked_at) > reach.ASK_AGAIN:
            self.question = reach.ask(self.root)
            self.asked_at = now
        if now - heard_at > LONGEST_SILENCE:
            raise Silent


@dataclass
class Found:
    """What the worker has said about a movie so far. The pictures are on the disk."""

    write: Callable[[bytes], Path]  # saves a JPEG under a temporary name
    size: tuple[int, int] | None = None  # of every picture
    wanted: set[int] | None = None  # only these, when the movie is known and has lost them
    movie: MovieFound | None = None
    files: dict[int, Path] = field(default_factory=dict[int, Path])  # by their time
    preview: tuple[int, Path] | None = None
    best: Best = field(init=False)
    latest: int = -1
    stills: int = 0  # since the last progress

    def __post_init__(self) -> None:
        self.best = Best(self.leave_out)

    def leave_out(self, moment: Moment) -> None:
        at_ms = moment.seen_at_ms
        if all(one.seen_at_ms != at_ms for _, _, one in self.best.kept) and at_ms in self.files:
            self.files.pop(at_ms).unlink(missing_ok=True)

    def add(self, message: Message, pixels: bytes) -> bool:
        """Whether this was the end. Raises Refused when it cannot be true."""
        at_ms = message.at_ms
        if message.what == "movie":
            if self.size or pixels or message.movie is None:
                raise Refused
            self.movie = message.movie
            self.size = photos.preview_size(self.movie.width, self.movie.height)
        elif self.size is None:
            raise Refused
        elif message.what == "progress" and at_ms is not None:
            # So it cannot go on for ever.
            longest = 2 * self.movie.length_ms + MOST_TOO_LONG if self.movie else 0
            if pixels or not self.latest < at_ms <= longest:
                raise Refused
            self.latest = at_ms
            self.stills = 0
        elif at_ms is None:  # the end, when only lost pictures were wanted
            return True
        elif message.what == "preview":
            self.preview = (at_ms, self.save(pixels))
            return True
        elif self.wanted is not None:
            if at_ms not in self.wanted or at_ms in self.files:
                raise Refused
            self.files[at_ms] = self.save(pixels)
        else:
            self.stills += 1
            if self.stills > MOST_AT_ONCE + MOST_OPEN:
                raise Refused
            for one in message.moments or ():
                self.best.add(
                    Moment(one.face(), one.quality, one.seen_from_ms, at_ms, one.seen_to_ms)
                )
            is_kept = any(one.seen_at_ms == at_ms for _, _, one in self.best.kept)
            if is_kept and at_ms not in self.files:
                self.files[at_ms] = self.save(pixels)
        return False

    def save(self, pixels: bytes) -> Path:
        assert self.size  # noqa: S101  # checked before
        width, height = self.size
        if len(pixels) != width * height * 3:
            raise Refused
        # Made here, so that a harmful movie that took over the worker cannot put a harmful JPEG
        # among the previews.
        return self.write(photos.save_preview(Image.frombytes("RGB", self.size, pixels), None))


def store_movie(
    session: Session,
    content_hash: bytes,
    movie: MovieFound,
    preview_at_ms: int,
    moments: list[Moment],
) -> int:
    place = None
    if movie.latitude is not None and movie.longitude is not None:
        place = (movie.latitude, movie.longitude)
    photo_id = store_row(
        *(session, content_hash, movie.taken_at, place),
        width=movie.width,
        height=movie.height,
        kind=PhotoKind.MOVIE,
        # Some movies say too little.
        length_ms=max([movie.length_ms, preview_at_ms, *(one.seen_to_ms for one in moments)]),
        preview_at_ms=preview_at_ms,
    )
    times = ("seen_from_ms", "seen_at_ms", "seen_to_ms")
    faces = [(one.face, {name: getattr(one, name) for name in times}) for one in moments]
    store_faces(session, photo_id, movie.model, faces)
    return photo_id


@dataclass(frozen=True)
class OpenMovie:
    file: BufferedReader  # whoever gets this has to close it
    details: os.stat_result
    content_hash: bytes


def open_movie(root: Path, path: str, go_on: Callable[[], None]) -> OpenMovie:
    try:
        file = open_inside(root, path)
    except PermissionError as error:
        raise SkippedPhoto(SkipReason.NO_ACCESS) from error
    except OSError as error:
        if error.errno in {errno.ELOOP, errno.ENOTDIR}:  # a link has taken its place
            raise FileNotFoundError from error
        raise
    try:
        details = os.fstat(file.fileno())
        content_hash = hash_parts(file, go_on)
        check_unchanged(root, path, file, details)
        file.seek(0)
    except BaseException:
        file.close()
        raise
    return OpenMovie(file, details, content_hash)


def check_unchanged(root: Path, path: str, file: BufferedReader, before: os.stat_result) -> None:
    """Raises OSError when someone is still writing the movie, or has put another one there."""
    for now in (os.fstat(file.fileno()), (root / path).stat(follow_symlinks=False)):
        if (now.st_size, now.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise BlockingIOError


def is_live_half(root: Path, path: str) -> bool:
    """Whether a photo has come since the folder was checked, and this is the movie half of it."""
    file = PurePosixPath(path)
    with os.scandir(root / file.parent) as entries:
        return file.name in live_halves(entry.name for entry in entries)


class MovieScanner(Scanner):
    movies = True

    def __init__(
        self,
        engine: Engine,
        storage: Storage,
        models: Path,
        folders: PhotoFolders,
        keep_going: Callable[[], None],
        time_zone: str | None = None,
    ) -> None:
        super().__init__(engine, storage, models, folders, keep_going)
        self.time_zone = time_zone
        self.steps: Steps[bool] | None = None  # what is left to do for the movie in work
        self.job_id: int | None = None  # of that movie
        self.stops = Counter[int | None]()  # how often photos have stopped a movie, by its job

    def go_on(self, seconds: float = 1) -> bool:
        """Works on a movie for about this long. False when there is none to scan for now."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.keep_going()
            if self.steps is None:
                self.later.forget_past()
                with Session(self.engine) as session:
                    if session.execute(self.waiting([], movies=True)).first() is None:
                        return False
                self.steps = self.scan_one()
            try:
                nothing_new = next(self.steps)
            except StopIteration as done:
                self.steps = None
                return bool(done.value)
            except BaseException:
                self.steps = None
                raise
            if nothing_new:
                time.sleep(WAIT)
        return True

    def stop(self) -> bool:
        """Gives the movie back, and its scan starts again later. False when there was none."""
        if self.steps is None:
            return False
        steps, self.steps = self.steps, None
        steps.close()
        return True

    def give_way(self) -> bool:
        """Stops the movie for a photo. False when that has happened too often, and it has to end
        first."""
        if self.steps is None:
            return True
        if self.stops[self.job_id] >= MOST_STOPS:
            return False
        self.stops[self.job_id] += 1
        return self.stop()

    def scan_one(self) -> Steps[bool]:
        """Gives False when another scanner has the only movie."""
        with self.next_job() as job:
            if job is None:
                return False
            self.job_id = job.id
            with self.problems(job):
                try:
                    yield from self.scan(job)
                except SkippedPhoto as skipped:
                    self.finish(job, skipped.reason)
            del self.stops[job.id]
        return True

    def scan(self, job: Job) -> Steps[None]:
        if job.attempts > MAX_ATTEMPTS:
            raise SkippedPhoto(SkipReason.FAILED)  # the scanner did not survive the attempts before
        root = self.root(job)
        # One that is in the library already has only lost a picture. Whether it stays there is up
        # to the check of the folder, and asking for that again and again would bring nothing back.
        may_be_half = job.size <= LARGEST_HALF and not self.is_in_library(job)
        if may_be_half and (
            yield from self.read(job, root, lambda _: is_live_half(root, job.path))
        ):
            self.ask_for_check(job)  # which leaves it out
            raise NotNow(Scope.FILE)
        movie = yield from self.read(job, root, lambda go_on: open_movie(root, job.path, go_on))
        folder = self.storage.new_previews / uuid.uuid4().hex
        try:
            yield from self.look_at(job, root, movie, folder)
        finally:
            movie.file.close()
            shutil.rmtree(folder, ignore_errors=True)

    def look_at(self, job: Job, root: Path, movie: OpenMovie, folder: Path) -> Steps[None]:
        content_hash = movie.content_hash
        found = Found(partial(self.write_still, folder))
        known = self.find_photo(content_hash)
        lost = self.lost_pictures(known) if known else {}
        if known:
            if not lost:
                self.save(job, content_hash)
                return
            found.size = photos.preview_size(known.width, known.height)
            found.wanted = set(lost.values())
        task: dict[str, object] = {
            "models": None if known else str(self.models),
            "time_zone": self.time_zone,
            "times": sorted(found.wanted or ()),
            "size": found.size,
        }
        try:
            yield from self.listen(job, root, movie.file, task, found)
        except (Refused, Crashed, SkippedPhoto) as problem:
            # First whether it was the movie at all.
            yield from self.expect_unchanged(job, root, movie)
            raise problem
        yield from self.expect_unchanged(job, root, movie)
        if known:
            if found.files.keys() != found.wanted:
                raise Refused
            self.save(job, content_hash, None, self.copy_each(folder, found, lost))
            return
        if found.movie is None or found.preview is None:
            raise Refused
        preview_at_ms, preview = found.preview
        store = partial(
            store_movie,
            content_hash=content_hash,
            movie=found.movie,
            preview_at_ms=preview_at_ms,
            moments=found.best.moments(),
        )
        files = {file: self.storage.still(content_hash, at) for at, file in found.files.items()}
        files[preview] = self.storage.preview(content_hash)
        self.save(job, content_hash, store, files)

    def listen(
        self, job: Job, root: Path, file: BinaryIO, task: dict[str, object], found: Found
    ) -> Steps[None]:
        worker = Worker(file, task)
        patience = Patience(root)
        try:
            # The scanner has to leave the worker its part of the memory.
            confined.limit_scanner(during_movie=True)
            while True:
                heard_at = worker.heard_at  # before looking, because the next news can come now
                try:
                    said = worker.said.get_nowait()
                except queue.Empty:
                    patience.check(heard_at)
                    yield True
                    continue
                # The worker may have waited while the scanner was busy with a photo.
                worker.heard_at = time.monotonic()
                if said is None:
                    raise Crashed
                message = understand(said[0])
                if message.what == "unreadable":
                    raise self.not_now(job, root, OSError())
                if message.what == "no models":
                    log.error("The face models cannot be opened")
                    raise NotNow(Scope.EVERYTHING)
                if message.what == "failed":
                    raise Crashed
                if message.reason:
                    raise SkippedPhoto(SkipReason(message.reason))
                if found.add(message, said[1]):
                    return
                yield False
        except reach.NoAnswer as error:
            raise self.not_now(job, root, error) from error
        finally:
            worker.stop()
            confined.limit_scanner()

    def is_in_library(self, job: Job) -> bool:
        with Session(self.engine) as session:
            photo_id = session.scalar(select(PhotoFile.photo_id).where(PhotoFile.id == job.file_id))
        return photo_id is not None

    def lost_pictures(self, movie: Photo) -> dict[Path, int]:
        """All that the storage should have of a known movie, and has not. Each with its time."""
        if movie.preview_at_ms is None:  # a photo that is called like a movie
            return {}
        storage, content_hash = self.storage, movie.content_hash
        with Session(self.engine) as session:
            stills = times_of_stills(session, content_hash)
        pictures = {storage.still(content_hash, at_ms): at_ms for at_ms in stills}
        pictures[storage.preview(content_hash)] = movie.preview_at_ms
        return {place: at_ms for place, at_ms in pictures.items() if not place.exists()}

    def copy_each(self, folder: Path, found: Found, lost: dict[Path, int]) -> dict[Path, Path]:
        """A file for each place, because one picture can be the preview and a still."""
        files = {folder / uuid.uuid4().hex: (place, at_ms) for place, at_ms in lost.items()}
        try:
            for file, (_, at_ms) in files.items():
                shutil.copyfile(found.files[at_ms], file)
        except OSError as error:
            raise self.storage_problem(error) from error
        return {file: place for file, (place, _) in files.items()}

    def write_still(self, folder: Path, data: bytes) -> Path:
        try:
            return self.write_preview(data, folder)
        except OSError as error:
            raise self.storage_problem(error) from error

    # Reading in the folder

    def read[T](self, job: Job, root: Path, work: Callable[[Callable[[], None]], T]) -> Steps[T]:
        background = Background(work)
        patience = Patience(root)
        try:
            while not background.result.done():
                try:
                    patience.check(background.heard_at)
                except Silent:
                    raise reach.NoAnswer from None
                yield True
            return background.result.result()
        except (OSError, SkippedPhoto) as error:
            raise self.not_now(job, root, error) from error
        finally:
            background.left_behind.set()

    def expect_unchanged(self, job: Job, root: Path, movie: OpenMovie) -> Steps[None]:
        yield from self.read(
            *(job, root),
            lambda _: check_unchanged(root, job.path, movie.file, movie.details),
        )

    def not_now(
        self, job: Job, root: Path, error: OSError | SkippedPhoto
    ) -> NotNow | OSError | SkippedPhoto:
        return self.why_not_now(job, error, lambda: self.is_off(root)) or error
