"""Uploading photos through the browser, and deleting them again."""

import asyncio
import contextlib
import errno
import hashlib
import logging
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timedelta
from io import BufferedWriter
from pathlib import Path, PurePosixPath
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from face import photo_worker, photos, reach
from face.apart import PersonLeft, ask
from face.database import wait_for_other_changes
from face.folders import UPLOADS
from face.ids import Id
from face.library import (
    Found,
    delete_needless_previews,
    remove_gone_photos,
    save_file,
)
from face.login import CurrentLogin
from face.photos import SkippedPhoto, SkipReason
from face.storage import OLD_FOLDER, Storage, safe_name
from face.tables import (
    JobState,
    Photo,
    PhotoFile,
    ScanJob,
    Source,
    SourceKind,
    UnfinishedDeletion,
    UploadedFile,
    Uploader,
)
from face.upload_names import Wish, key, wish

log = logging.getLogger("face.uploads")

LONGEST_LIST = 1000
FORGET_INCOMING_AFTER = 24 * 60 * 60  # seconds, for uploads that were cut off by a crash
MOVIE_IN_WORK = re.compile(r"[0-9a-f]{32}")  # the stills of a movie whose scan was cut off
# To give a photo that has arrived its name. After that, the scanner takes it for a leftover.
TIME_TO_ARRIVE = timedelta(hours=1)

STATUS = {
    SkipReason.TOO_LARGE: 413,
    SkipReason.UNSUPPORTED: 415,
    SkipReason.DAMAGED: 422,
    SkipReason.NO_ACCESS: 500,
    SkipReason.FAILED: 503,
}


class NotYours(Exception):  # noqa: N818  # not an error
    """Someone else has uploaded this photo, too."""


class Upload(BaseModel):
    id: int
    name: str  # the one it came with
    size: int
    uploaded_at: datetime
    taken_at: datetime | None  # known once the photo has been scanned
    state: JobState
    reason: str | None  # why it was skipped
    may_delete: bool  # whoever asks


class Uploads(BaseModel):
    count: int
    uploads: list[Upload]  # the newest first, at most LONGEST_LIST


class Uploaded(BaseModel):
    id: int
    already_there: bool


async def receive(request: Request, target: Path) -> bytes:
    """Saves the body of a request without holding it in memory. Gives its hash."""
    if int(request.headers.get("content-length") or 0) > photos.MAX_BYTES:
        raise SkippedPhoto(SkipReason.TOO_LARGE)
    content_hash = hashlib.sha256()
    size = 0
    # Always in another thread, because the disk may be a NAS that takes its time.
    file = await run_in_threadpool(target.open, "xb")
    try:
        async for part in request.stream():
            size += len(part)
            if size > photos.MAX_BYTES:
                raise SkippedPhoto(SkipReason.TOO_LARGE)
            content_hash.update(part)
            await run_in_threadpool(file.write, part)
        await run_in_threadpool(save_for_good, file)
    finally:
        await run_in_threadpool(file.close)
    await run_in_threadpool(set_time, target)
    return content_hash.digest()


def save_for_good(file: BufferedWriter) -> None:
    """A NAS says only now whether it really has everything."""
    file.flush()
    os.fsync(file.fileno())


def set_time(file: Path) -> None:
    """Sets the time to a full second of this computer, once the file is closed.

    A NAS puts its own time there when the file is closed, and SMB can still show another one for
    a moment. Then the file would look as if somebody had changed it.
    """
    now = int(time.time())
    os.utime(file, (now, now))


def find_source(session: Session) -> int:
    session.execute(
        insert(Source)
        .values(kind=SourceKind.UPLOADS, name=UPLOADS)
        .on_conflict_do_nothing(index_elements=[Source.name])
    )
    return session.execute(select(Source.id).where(Source.name == UPLOADS)).scalar_one()


def find_upload(session: Session, digest: bytes) -> int | None:
    return session.scalar(
        select(UploadedFile.photo_file_id).where(UploadedFile.content_hash == digest)
    )


def used_paths(session: Session, folder: str) -> set[str]:
    """The uploads that the library holds in this folder."""
    return set(
        session.scalars(
            select(PhotoFile.path)
            .join(Source)
            .where(Source.name == UPLOADS, PhotoFile.path.startswith(f"{folder}/", autoescape=True))
        )
    )


def taken_paths(session: Session, folder: str) -> set[str]:
    """Also those of files that are arriving, or have not been deleted yet."""
    leaving = select(UnfinishedDeletion.path).where(
        UnfinishedDeletion.path.startswith(f"{folder}/", autoescape=True)
    )
    return used_paths(session, folder) | set(session.scalars(leaving))


def keep(
    engine: Engine,
    storage: Storage,
    arrived: Path,
    name: str,
    digest: bytes,
    taken_at: datetime | None,
    user_id: int,
) -> Uploaded:
    """Gives a checked photo its place, unless the same photo was uploaded before.

    The disk may be a NAS that hangs, so nothing here touches it while holding a lock that others
    wait for. If this stops halfway, the scanner deletes the file, because its path is still in
    `unfinished_deletions`.
    """
    with Session(engine) as session, session.begin():
        wait_for_other_changes(session)
        if earlier := already_there(session, digest, user_id):
            return earlier
    # Often there is none. It only makes the old name free again.
    finish_deletions(engine, storage, digest)
    details = arrived.stat()
    found = Found(details.st_size, details.st_mtime_ns, supported=True)
    path = find_place(engine, storage, arrived, wish(name, taken_at, datetime.now()), digest, found)
    try:
        storage.save_folder(path)
        result = add_to_library(engine, path, name, digest, found, user_id)
    except BaseException:
        give_up(engine, storage, path)
        raise
    if result.already_there:  # the same photo came twice at once
        finish_deletion(engine, storage, path)
    return result


def already_there(session: Session, digest: bytes, user_id: int) -> Uploaded | None:
    earlier = find_upload(session, digest)
    if earlier is None:
        return None
    note_uploader(session, earlier, user_id)
    return Uploaded(id=earlier, already_there=True)


def find_place(
    engine: Engine, storage: Storage, arrived: Path, wished: Wish, digest: bytes, found: Found
) -> str:
    """Puts the file under the first free name, and never over another file. Gives its path."""
    tried: set[str] = set()
    while True:
        with Session(engine) as session:
            taken = taken_paths(session, wished.folder) | tried
        path = next(
            path for path in wished.free(taken) if not os.path.lexists(storage.upload(path))
        )
        tried.add(path)
        if not reserve(engine, wished, path, digest, found):
            continue
        try:
            storage.place(arrived, path)
        except FileExistsError:  # not one of ours
            with Session(engine) as session, session.begin():
                session.execute(delete(UnfinishedDeletion).where(UnfinishedDeletion.path == path))
        except BaseException:
            give_up(engine, storage, path)
            raise
        else:
            return path


def give_up(engine: Engine, storage: Storage, path: str) -> None:
    """After an error. The scanner does it later if this fails, too. If the library holds the file
    in spite of the error, nothing happens, because the path is no longer waiting."""
    with contextlib.suppress(SQLAlchemyError):
        finish_deletion(engine, storage, path)


def reserve(engine: Engine, wished: Wish, path: str, digest: bytes, found: Found) -> bool:
    """False when another upload has just got this name."""
    with Session(engine) as session, session.begin():
        wait_for_other_changes(session)
        if wished.key(path) in {wished.key(one) for one in taken_paths(session, wished.folder)}:
            return False
        session.execute(
            insert(UnfinishedDeletion).values(
                path=path,
                content_hash=digest,
                size=found.size,
                modified_ns=found.modified_ns,
                not_before=func.now() + TIME_TO_ARRIVE,
            )
        )
    return True


def add_to_library(
    engine: Engine, path: str, name: str, digest: bytes, found: Found, user_id: int
) -> Uploaded:
    with Session(engine) as session, session.begin():
        # First, and without holding anything else, because the scanner may be deleting the file.
        reserved = session.scalar(
            select(UnfinishedDeletion.path).where(UnfinishedDeletion.path == path).with_for_update()
        )
        if reserved is None:
            raise TimeoutError("The disk took too long, and the scanner has tidied up")
        file_id = add_file(session, path, name, digest, found)
        if file_id is None:
            earlier = already_there(session, digest, user_id)
            assert earlier  # noqa: S101  # nobody can delete it before this transaction ends
            return earlier
        note_uploader(session, file_id, user_id)
        session.execute(delete(UnfinishedDeletion).where(UnfinishedDeletion.path == path))
    return Uploaded(id=file_id, already_there=False)


def add_file(session: Session, path: str, name: str, digest: bytes, found: Found) -> int | None:
    """None when the library holds the same upload already."""
    source_id = find_source(session)
    wait_for_other_changes(session)
    if find_upload(session, digest) is not None:
        return None
    photo_id = session.scalar(select(Photo.id).where(Photo.content_hash == digest))
    file_id = save_file(session, source_id, path, found, photo_id)
    session.execute(
        insert(UploadedFile).values(photo_file_id=file_id, content_hash=digest, name=name)
    )
    return file_id


def note_uploader(session: Session, file_id: int, user_id: int) -> None:
    session.execute(
        insert(Uploader)
        .values(photo_file_id=file_id, user_id=user_id)
        .on_conflict_do_nothing(index_elements=[Uploader.photo_file_id, Uploader.user_id])
    )


def delete_upload(
    engine: Engine, storage: Storage, file_id: int, only_from: int | None = None
) -> bool | None:
    """Deletes an upload. Its photo goes too, unless the connected folder also holds it.

    With `only_from`, it raises NotYours unless that user is the only one who uploaded it. Someone
    else who has uploaded the same photo trusts that it is there.

    None when there is no such upload. False when the file itself could not be deleted yet, and the
    scanner has to do it later.
    """
    with Session(engine) as session, session.begin():
        wait_for_other_changes(session)
        uploaders = set(
            session.scalars(select(Uploader.user_id).where(Uploader.photo_file_id == file_id))
        )
        digest = session.scalar(
            select(UploadedFile.content_hash).where(UploadedFile.photo_file_id == file_id)
        )
        if digest is None:
            return None
        if only_from is not None and uploaders != {only_from}:
            raise NotYours
        file = session.execute(
            delete(PhotoFile)
            .where(PhotoFile.id == file_id)
            .returning(PhotoFile.path, PhotoFile.photo_id, PhotoFile.size, PhotoFile.modified_ns)
        ).one()
        if file.photo_id:
            remove_gone_photos(session, [file.photo_id])
        session.execute(
            insert(UnfinishedDeletion).values(
                path=file.path,
                content_hash=digest,
                size=file.size,
                modified_ns=file.modified_ns,
            )
        )
    # Only now, so that a failed transaction loses nothing.
    finished = finish_deletion(engine, storage, file.path)
    if not finished:
        log.warning("An upload cannot be deleted now")
    # Even without a photo, because a scanner that was killed can leave a preview behind.
    delete_needless_previews(engine, storage, [digest])
    return finished


def finish_deletion(engine: Engine, storage: Storage, path: str) -> bool:
    """False when the file cannot be deleted now.

    Nobody else waits while the disk is busy, except for an upload that wants this very path.
    """
    this_one = UnfinishedDeletion.path == path
    with Session(engine) as session, session.begin():
        waiting = session.scalar(
            select(UnfinishedDeletion).where(this_one).with_for_update(skip_locked=True)
        )
        if waiting is None:  # done, or someone else is at it
            return session.scalar(select(UnfinishedDeletion.path).where(this_one)) is None
        if not is_used(session, path):
            try:
                storage.delete_upload(path, waiting.content_hash, waiting.size, waiting.modified_ns)
            except OSError:
                return False
        session.execute(delete(UnfinishedDeletion).where(this_one))
    return True


def is_used(session: Session, path: str) -> bool:
    """Never true unless something else went wrong. But then it saves a photo."""
    if OLD_FOLDER.fullmatch(path):
        return bool(used_paths(session, path))
    folder = str(PurePosixPath(path).parent)
    return key(path) in {key(used) for used in used_paths(session, folder)}


def finish_deletions(engine: Engine, storage: Storage, digest: bytes | None = None) -> None:
    """For the scanner: deletes what a crash or a disk that refused has left.

    With `digest`, only the files of that photo.
    """
    with Session(engine) as session:
        waiting = select(UnfinishedDeletion.path).where(
            func.coalesce(UnfinishedDeletion.not_before <= func.now(), True)
        )
        if digest:
            waiting = waiting.where(UnfinishedDeletion.content_hash == digest)
        paths = list(session.scalars(waiting))
    failed = sum(not finish_deletion(engine, storage, path) for path in paths)
    if failed:
        log.warning("Uploads that cannot be deleted now: %d", failed)


def discard(arrived: Path) -> None:
    """If the disk refuses, `clear_incoming` does it later."""
    with contextlib.suppress(OSError):
        arrived.unlink(missing_ok=True)


def clear_incoming(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for file in folder.iterdir():
        # Others move and delete their files at any moment.
        with contextlib.suppress(FileNotFoundError):
            if time.time() - file.stat().st_mtime < FORGET_INCOMING_AFTER:
                continue
            if not file.is_dir():
                file.unlink()
            elif MOVIE_IN_WORK.fullmatch(file.name):  # a NAS puts folders of its own here
                shutil.rmtree(file)


def upload_routes(engine: Engine, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api/uploads")
    # Opening a large photo takes hundreds of megabytes. Those who wait hold no thread.
    one_at_a_time = asyncio.Lock()

    async def check(request: Request, arrived: Path) -> datetime | None:
        """Gives the date the photo was taken."""
        async with one_at_a_time:
            file = await run_in_threadpool(arrived.open, "rb")
            try:
                answer, _ = await ask(request, photo_worker.CHECK, file)
                return answer.taken_at
            finally:
                file.close()

    @router.get("")
    def list_uploads(login: CurrentLogin) -> Uploads:  # pyright: ignore[reportUnusedFunction]
        in_uploads = Source.name == UPLOADS
        only_mine = (
            select(func.bool_and(func.coalesce(Uploader.user_id == login.user_id, False)))
            .where(Uploader.photo_file_id == PhotoFile.id)
            .scalar_subquery()
        )
        with Session(engine) as session:
            count = session.scalar(select(func.count(PhotoFile.id)).join(Source).where(in_uploads))
            rows = session.execute(
                select(
                    *(PhotoFile, UploadedFile.name, ScanJob.state, ScanJob.reason),
                    *(Photo.taken_at, only_mine),
                )
                .join(Source)
                .join(UploadedFile)
                .join(ScanJob)
                .outerjoin(Photo)
                .where(in_uploads)
                .order_by(PhotoFile.id.desc())
                .limit(LONGEST_LIST)
            )
            return Uploads(
                count=count or 0,
                uploads=[
                    Upload(
                        id=file.id,
                        name=name,
                        size=file.size,
                        uploaded_at=datetime.fromtimestamp(file.modified_ns / 1e9).astimezone(),
                        taken_at=taken_at,
                        state=state,
                        reason=reason,
                        may_delete=login.is_owner or bool(mine),
                    )
                    for file, name, state, reason, taken_at, mine in rows
                ],
            )

    @router.post("", status_code=201)
    async def upload(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        response: Response,
        login: CurrentLogin,
        name: Annotated[str, Query(max_length=1000)],
    ) -> Uploaded:
        """Takes one photo, as the plain body of the request."""
        if storage is None:
            raise HTTPException(503, "no storage")
        name = safe_name(name)
        if PurePosixPath(name).suffix.lower() not in photos.PHOTO_ENDINGS:
            raise HTTPException(415, SkipReason.UNSUPPORTED.value)
        if storage.apart and not await run_in_threadpool(reach.answers, storage.uploads_disk):
            raise HTTPException(503, "the disk for uploads is off")
        arrived = storage.incoming / uuid.uuid4().hex
        try:
            await run_in_threadpool(clear_incoming, storage.incoming)
            digest = await receive(request, arrived)
            taken_at = await check(request, arrived)
            result = await run_in_threadpool(
                keep, engine, storage, arrived, name, digest, taken_at, login.user_id
            )
        except SkippedPhoto as skipped:
            raise HTTPException(STATUS[skipped.reason], skipped.reason.value) from skipped
        except PersonLeft as left:
            raise HTTPException(400, "cut off") from left  # nobody is there to read it
        except OSError as error:
            if error.errno in {errno.ENOSPC, errno.EDQUOT}:
                raise HTTPException(507, "no space left") from error
            if storage.apart:
                log.warning("An upload cannot be saved: %s", type(error).__name__)
                raise HTTPException(503, "the disk for uploads is off") from error
            raise
        finally:
            await run_in_threadpool(discard, arrived)
        if result.already_there:
            response.status_code = 200
        return result

    @router.delete("/{file_id}", status_code=204)
    def delete_one(file_id: Id, login: CurrentLogin, response: Response) -> None:  # pyright: ignore[reportUnusedFunction]
        only_from = None if login.is_owner else login.user_id
        try:
            finished = delete_upload(engine, storage, file_id, only_from) if storage else None
        except NotYours:
            raise HTTPException(403, "someone else uploaded it") from None
        if finished is None:
            raise HTTPException(404, "no such upload")
        if not finished:
            response.status_code = 202  # out of the library, but its file is still on the disk

    return router
