"""Lends waiting photos to a helper, and stores what it found (S6).

A helper is the program `scan_helper.py` on another computer of the owner, such as a Mac that is
much faster than the Pi. The scanner of the server keeps working at the same time. A helper gets
each photo with a lease that ends after a few minutes, unless it says that it is still there.
Movies are not lent.

What a helper says comes from outside. It is checked here, and only the server's own reading of a
file decides which photo it is. Nothing is decoded: the preview arrives as plain pixels.
"""

import errno
import logging
import os
import secrets
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from io import BufferedReader
from typing import Annotated, Literal, Self

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, ValidationError, model_validator
from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from face import matching, photos, reach
from face.database import limit_waiting
from face.folders import PhotoFolders
from face.look import LOOK_SIZE, Look
from face.originals import open_inside
from face.photos import SkippedPhoto, SkipReason
from face.recognition import FoundFace
from face.scan import (
    MAX_ATTEMPTS,
    RETRY_AFTER,
    Job,
    NotNow,
    Picture,
    Scanned,
    WaitingList,
    is_lent,
    is_off,
)
from face.similar import is_direction
from face.storage import Storage
from face.tables import HelperLogin, Lease, PhotoFile, ScanJob, Source

log = logging.getLogger("face.helpers")

LEASE = timedelta(minutes=3)
LEAVE_FOR = 60 * 60  # seconds, for a photo that is too large for the helper
MOST_FACES = 2000  # in one photo
MOST_WORDS = 8 * 1024**2  # bytes of JSON for that many faces
MOST_PROFILE = 255 * 65519  # bytes. A JPEG has no room for more.
MOST_PIXELS = 3 * photos.PREVIEW_SIZE**2  # bytes, as red, green and blue
MOST_BYTES = MOST_WORDS + MOST_PROFILE + MOST_PIXELS


class Refused(Exception):  # noqa: N818
    """What the helper sent cannot be right. Nothing of it was used."""


class Gone(Exception):  # noqa: N818  # normal after a pause
    """The helper does not have this photo any more."""


class Outcome(StrEnum):
    SCANNED = "scanned"
    SKIPPED = "skipped"
    FAILED = "failed"  # counts as an attempt, as it does when the scanner fails
    TOO_MUCH = "too much"  # for the memory of the helper. The scanner of the server has to do it.


Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FaceFound(Strict):
    left: Fraction
    top: Fraction
    right: Fraction
    bottom: Fraction
    # They can be outside the photo, but not far away.
    landmarks: Annotated[
        list[Annotated[float, Field(ge=-10, le=10, allow_inf_nan=False)]],
        Field(min_length=10, max_length=10),
    ]
    confidence: Fraction
    vector: Annotated[
        list[Annotated[float, Field(ge=-1.001, le=1.001, allow_inf_nan=False)]],
        Field(max_length=4096),
    ]

    @model_validator(mode="after")
    def check(self) -> Self:
        if not (self.left < self.right and self.top < self.bottom):
            raise ValueError("no area")
        if len(self.vector) != matching.RULES.size or not is_direction(self.vector):
            raise ValueError("not a face")
        return self

    def face(self) -> FoundFace:
        return FoundFace(
            *(self.left, self.top, self.right, self.bottom),
            landmarks=tuple(self.landmarks),
            confidence=self.confidence,
            vector=tuple(self.vector),
        )


class PictureFound(Strict):
    width: Annotated[int, Field(ge=1, le=photos.MAX_PIXELS)]
    height: Annotated[int, Field(ge=1, le=photos.MAX_PIXELS)]
    taken_at: NaiveDatetime | None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None
    model: Annotated[str, Field(max_length=200)]
    faces: Annotated[list[FaceFound], Field(max_length=MOST_FACES)]
    # Nothing in it when the photo cannot be compared. A wrong one hides no photo, because the
    # scanner then compares the previews.
    look: Annotated[str, Field(pattern=f"^([0-9a-f]{{{2 * LOOK_SIZE}}})?$")] | None = None
    profile_size: Annotated[int, Field(ge=0, le=MOST_PROFILE)]

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.width * self.height > photos.MAX_PIXELS:
            raise ValueError("too large")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("half a place")
        if self.model != matching.RULES.model:
            raise ValueError("another model")
        return self


class Result(Strict):
    """The first line of what a helper sends. The colour profile and the pixels follow."""

    outcome: Outcome
    # The other reasons are about the disk of the server, or nobody but the server may give them.
    reason: Literal["unsupported", "damaged", "too large"] | None = None
    picture: PictureFound | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.reason is not None) != (self.outcome is Outcome.SKIPPED):
            raise ValueError("a reason that does not fit")
        if (self.picture is not None) != (self.outcome is Outcome.SCANNED):
            raise ValueError("a picture that does not fit")
        return self


def understand(said: bytes) -> tuple[Result, Picture | None]:
    line, _, rest = said.partition(b"\n")
    if len(line) > MOST_WORDS:
        raise Refused
    try:
        result = Result.model_validate_json(line)
    except ValidationError:
        raise Refused from None  # without its text, which quotes what was sent
    found = result.picture
    if found is None:
        if rest:
            raise Refused
        return result, None
    size = photos.preview_size(found.width, found.height)
    if len(rest) != found.profile_size + size[0] * size[1] * 3:
        raise Refused
    pixels = Image.frombytes("RGB", size, rest[found.profile_size :])
    try:
        # Made here, by the same steps as in the scanner. So a harmful photo that took over the
        # helper cannot put a harmful JPEG among the previews.
        preview = photos.save_preview(pixels, rest[: found.profile_size] or None)
    except (OSError, ValueError) as error:
        raise Refused from error
    place = None
    if found.latitude is not None and found.longitude is not None:
        place = (found.latitude, found.longitude)
    return result, Picture(
        found.width,
        found.height,
        found.taken_at,
        place,
        preview,
        found.model,
        [face.face() for face in found.faces],
        None if found.look is None else Look(bytes.fromhex(found.look) or None),
    )


@dataclass(frozen=True)
class Lent:
    key: str
    job: Job
    file: BufferedReader  # whoever gets this has to close it
    details: os.stat_result


class Helpers(WaitingList):
    """Used by many requests at once."""

    def __init__(self, engine: Engine, storage: Storage, folders: PhotoFolders) -> None:
        super().__init__(engine, storage, folders)
        self.lock = threading.Lock()  # for `later`

    def is_waiting_for_folder(self) -> bool:
        with self.lock:
            self.later.forget_past()
            return bool(self.later.sources)

    # Lending

    def lend(self, token_hash: bytes) -> Lent | None:
        """The next photo, already open. None when there is nothing to do for now.

        Raises Gone when the login of this helper has ended.
        """
        while lease := self.take(token_hash):
            key, job = lease
            try:
                file, details = self.open(job)
            except (OSError, SkippedPhoto) as error:
                self.cannot_read(key, job, error)
                continue
            return Lent(key, job, file, details)
        return None

    def take(self, token_hash: bytes) -> tuple[str, Job] | None:
        busy: list[int] = []
        while True:
            with self.lock:
                self.later.forget_past()
                # A photo that has failed too often is for the scanner, which says so.
                waiting = self.waiting(busy).where(ScanJob.attempts < MAX_ATTEMPTS)
            with Session(self.engine) as session, session.begin():
                limit_waiting(session)
                # Nobody can end the login until the lease is there, and then both go. So a helper
                # that stops right now leaves no lease behind.
                helper_id = session.scalar(
                    select(HelperLogin.id)
                    .where(HelperLogin.token_hash == token_hash)
                    .with_for_update(read=True, key_share=True)
                )
                if helper_id is None:
                    raise Gone
                row = session.execute(
                    waiting.with_for_update(skip_locked=True, of=ScanJob)
                ).one_or_none()
                if row is None:
                    return None
                # The scanner holds this lock while it works on a photo. Asked again whether
                # somebody has a lease, because that can be newer than the question above.
                is_free = session.scalar(select(func.pg_try_advisory_xact_lock(-row.id)))
                if not is_free or session.scalar(is_lent(row.id)):
                    busy.append(row.id)
                    continue
                values = {
                    "helper_id": helper_id,
                    "key": secrets.token_urlsafe(16),
                    "ends_at": func.now() + LEASE,
                    "size": row.size,
                    "modified_ns": row.modified_ns,
                    "content_hash": None,
                }
                session.execute(
                    insert(Lease)
                    .values(job_id=row.id, **values)
                    .on_conflict_do_update(index_elements=[Lease.job_id], set_=values)
                )
                return str(values["key"]), Job(**row._mapping)  # pyright: ignore[reportPrivateUsage]  # public, despite its name

    def open(self, job: Job) -> tuple[BufferedReader, os.stat_result]:
        root = self.roots().get(job.source)
        if root is None:  # disconnected a moment ago
            raise reach.NoAnswer
        if self.can_be_off(job) and not reach.answers(root):
            raise reach.NoAnswer
        try:
            file = open_inside(root, job.path)
        except PermissionError as error:
            raise SkippedPhoto(SkipReason.NO_ACCESS) from error
        except OSError as error:
            if error.errno in {errno.ELOOP, errno.ENOTDIR}:  # a link has taken its place
                raise FileNotFoundError from error
            raise
        try:
            details = os.fstat(file.fileno())
            if details.st_size > photos.MAX_BYTES:
                raise SkippedPhoto(SkipReason.TOO_LARGE)
        except BaseException:
            file.close()
            raise
        return file, details

    def cannot_read(self, key: str, job: Job, error: OSError | SkippedPhoto) -> None:
        def folder_is_off() -> bool:
            root = self.roots().get(job.source)
            return root is None or not reach.answers(root) or is_off(root)

        not_now = self.why_not_now(job, error, folder_is_off)
        if not_now:
            with self.lock:
                self.put_off(not_now.scope, job)
        elif isinstance(error, SkippedPhoto):
            self.finish(job, error.reason)
        self.give_back([key])

    def sent(self, lent: Lent, content_hash: bytes) -> None:
        """Before the last part of a photo leaves. Raises OSError if the file has changed."""
        now = os.fstat(lent.file.fileno())
        if (now.st_size, now.st_mtime_ns) != (lent.details.st_size, lent.details.st_mtime_ns):
            raise BlockingIOError  # someone is still writing it
        with Session(self.engine) as session, session.begin():
            session.execute(
                update(Lease)
                .where(Lease.key == lent.key)
                .values(content_hash=content_hash, ends_at=func.now() + LEASE)
            )

    def keep(self, keys: Sequence[str]) -> None:
        """The helper is still there, and works on these."""
        with Session(self.engine) as session, session.begin():
            session.execute(
                update(Lease).where(Lease.key.in_(keys)).values(ends_at=func.now() + LEASE)
            )

    def give_back(self, keys: Sequence[str]) -> None:
        """Somebody else can have them at once. No attempt counts."""
        with Session(self.engine) as session, session.begin():
            session.execute(delete(Lease).where(Lease.key.in_(keys)))

    # Taking back

    def receive(self, key: str, said: bytes) -> None:
        """Stores what a helper found, as if the scanner had found it."""
        result, picture = understand(said)
        job, content_hash = self.find(key)
        try:
            # A photo that is known already keeps what is known, whatever the helper says.
            if self.is_known(content_hash):
                self.finish(job, Scanned(content_hash, None))
            elif picture:
                self.finish(job, Scanned(content_hash, picture))
            elif result.reason:
                self.finish(job, SkipReason(result.reason))
            elif result.outcome is Outcome.TOO_MUCH:
                with self.lock:
                    self.later.jobs[job.id] = time.monotonic() + LEAVE_FOR
            else:
                self.count_failure(job)
        except NotNow as reason:
            with self.lock:
                self.put_off(reason.scope, job)
        # After any other problem, the helper still has the photo and can try again.
        self.give_back([key])

    def find(self, key: str) -> tuple[Job, bytes]:
        """Also makes sure that nobody else gets the photo now."""
        with Session(self.engine) as session, session.begin():
            lease = session.execute(
                update(Lease)
                .where(Lease.key == key, Lease.content_hash.is_not(None))
                .values(ends_at=func.now() + LEASE)
                .returning(Lease.job_id, Lease.size, Lease.modified_ns, Lease.content_hash)
            ).one_or_none()
            if lease is None:
                raise Gone
            row = session.execute(
                select(
                    ScanJob.id,
                    ScanJob.attempts,
                    PhotoFile.id.label("file_id"),
                    PhotoFile.source_id,
                    Source.name.label("source"),
                    Source.kind,
                    PhotoFile.path,
                )
                .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
                .join(Source, Source.id == PhotoFile.source_id)
                .where(ScanJob.id == lease.job_id)
            ).one()
        # As it was when the helper got it. If it is different now, `finish` stores nothing.
        job = Job(**row._mapping, size=lease.size, modified_ns=lease.modified_ns)  # pyright: ignore[reportPrivateUsage]  # public, despite its name
        return job, lease.content_hash

    def count_failure(self, job: Job) -> None:
        log.warning("A helper failed to scan a photo")
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            attempts = session.scalar(
                update(ScanJob)
                .where(ScanJob.id == job.id)
                .values(attempts=ScanJob.attempts + 1, updated_at=func.now())
                .returning(ScanJob.attempts)
            )
        if attempts and attempts >= MAX_ATTEMPTS:
            self.finish(job, SkipReason.FAILED)
        else:
            with self.lock:
                self.later.jobs[job.id] = time.monotonic() + RETRY_AFTER


def close(lent: Lent) -> None:
    with suppress(OSError):
        lent.file.close()
