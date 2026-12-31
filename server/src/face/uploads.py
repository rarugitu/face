"""Uploading photos through the browser, and deleting them again."""

import asyncio
import contextlib
import errno
import hashlib
import logging
import os
import time
import uuid
from datetime import datetime
from io import BufferedWriter
from pathlib import Path, PurePosixPath
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from face import photo_worker, photos, reach
from face.apart import PersonLeft, ask
from face.database import wait_for_other_changes
from face.ids import Id
from face.library import (
    Found,
    delete_needless_previews,
    remove_gone_photos,
    save_file,
)
from face.login import CurrentLogin
from face.photos import SkippedPhoto, SkipReason
from face.storage import Storage, safe_name
from face.tables import (
    JobState,
    Photo,
    PhotoFile,
    ScanJob,
    Source,
    SourceKind,
    UnfinishedDeletion,
    Uploader,
)

log = logging.getLogger("face.uploads")

UPLOADS = "uploads"  # the name of the source
LONGEST_LIST = 1000
FORGET_INCOMING_AFTER = 24 * 60 * 60  # seconds, for uploads that were cut off by a crash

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
    name: str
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
    return content_hash.digest()


def save_for_good(file: BufferedWriter) -> None:
    """A NAS says only now whether it really has everything."""
    file.flush()
    os.fsync(file.fileno())


def find_source(session: Session) -> int:
    session.execute(
        insert(Source)
        .values(kind=SourceKind.UPLOADS, name=UPLOADS)
        .on_conflict_do_nothing(index_elements=[Source.name])
    )
    return session.execute(select(Source.id).where(Source.name == UPLOADS)).scalar_one()


def find_upload(session: Session, digest: str) -> int | None:
    return session.scalar(
        select(PhotoFile.id)
        .join(Source)
        .where(Source.name == UPLOADS, PhotoFile.path.startswith(f"{digest}/", autoescape=True))
    )


def keep(
    engine: Engine, storage: Storage, arrived: Path, name: str, digest: bytes, user_id: int
) -> Uploaded:
    """Moves a checked photo to its place, unless the same photo was uploaded before."""
    path = f"{digest.hex()}/{name}"
    with Session(engine) as session, session.begin():
        source_id = find_source(session)
        wait_for_other_changes(session)
        earlier = find_upload(session, digest.hex())
        if earlier is not None:
            note_uploader(session, earlier, user_id)
            return Uploaded(id=earlier, already_there=True)
        details = arrived.stat()
        photo_id = session.scalar(select(Photo.id).where(Photo.content_hash == digest))
        file_id = save_file(
            *(session, source_id, path),
            Found(details.st_size, details.st_mtime_ns, supported=True),
            photo_id,
        )
        note_uploader(session, file_id, user_id)
        # Before the end of the transaction, so that the database never lists a file without one.
        target = storage.upload(path)
        storage.uploads.mkdir(parents=True, exist_ok=True)
        # Left behind by a crash or an unfinished deletion, because the database has no such file.
        storage.delete_upload(digest)
        session.execute(delete(UnfinishedDeletion).where(UnfinishedDeletion.content_hash == digest))
        target.parent.mkdir(parents=True)
        arrived.replace(target)
    return Uploaded(id=file_id, already_there=False)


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
        file = session.execute(
            delete(PhotoFile)
            .where(
                PhotoFile.id == file_id,
                PhotoFile.source_id.in_(select(Source.id).where(Source.name == UPLOADS)),
            )
            .returning(PhotoFile.path, PhotoFile.photo_id)
        ).one_or_none()
        if file is None:
            return None
        if only_from is not None and uploaders != {only_from}:
            raise NotYours  # which also takes back the deletion above
        if file.photo_id:
            remove_gone_photos(session, [file.photo_id])
        digest = bytes.fromhex(PurePosixPath(file.path).parts[0])
        note_deletions(session, [digest])
    # Only now, so that a failed transaction loses nothing.
    finished = finish_deletion(engine, storage, digest)
    if not finished:
        log.warning("An upload cannot be deleted now")
    # Even without a photo, because a scanner that was killed can leave a preview behind.
    delete_needless_previews(engine, storage, [digest])
    return finished


def note_deletions(session: Session, digests: list[bytes]) -> None:
    """From the end of this transaction on, the files of these uploads have to go."""
    for digest in digests:
        session.execute(
            insert(UnfinishedDeletion).values(content_hash=digest).on_conflict_do_nothing()
        )


def finish_deletion(engine: Engine, storage: Storage, digest: bytes) -> bool:
    """False when the file cannot be deleted now."""
    with Session(engine) as session, session.begin():
        wait_for_other_changes(session)
        # The same photo may have been uploaded again since then, and that one must stay.
        if find_upload(session, digest.hex()) is None:
            try:
                storage.delete_upload(digest)
            except OSError:
                return False
        session.execute(delete(UnfinishedDeletion).where(UnfinishedDeletion.content_hash == digest))
    return True


def finish_deletions(engine: Engine, storage: Storage) -> None:
    """For the scanner: deletes what a crash or a disk that refused has left."""
    with Session(engine) as session:
        waiting = list(session.scalars(select(UnfinishedDeletion.content_hash)))
    failed = sum(not finish_deletion(engine, storage, digest) for digest in waiting)
    if failed:
        log.warning("Uploads that cannot be deleted now: %d", failed)


def discard(arrived: Path) -> None:
    """If the disk refuses, `clear_incoming` does it later."""
    with contextlib.suppress(OSError):
        arrived.unlink(missing_ok=True)


def clear_incoming(storage: Storage) -> None:
    for folder in {storage.new_previews, storage.incoming}:
        folder.mkdir(parents=True, exist_ok=True)
        for file in folder.iterdir():
            # Others move and delete their files at any moment.
            with contextlib.suppress(FileNotFoundError):
                if time.time() - file.stat().st_mtime > FORGET_INCOMING_AFTER:
                    file.unlink()


def upload_routes(engine: Engine, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api/uploads")
    # Opening a large photo takes hundreds of megabytes. Those who wait hold no thread.
    one_at_a_time = asyncio.Lock()

    async def check(request: Request, arrived: Path) -> None:
        async with one_at_a_time:
            file = await run_in_threadpool(arrived.open, "rb")
            try:
                await ask(request, photo_worker.CHECK, file)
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
                select(PhotoFile, ScanJob.state, ScanJob.reason, Photo.taken_at, only_mine)
                .join(Source)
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
                        name=PurePosixPath(file.path).name,
                        size=file.size,
                        uploaded_at=datetime.fromtimestamp(file.modified_ns / 1e9).astimezone(),
                        taken_at=taken_at,
                        state=state,
                        reason=reason,
                        may_delete=login.is_owner or bool(mine),
                    )
                    for file, state, reason, taken_at, mine in rows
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
            await run_in_threadpool(clear_incoming, storage)
            digest = await receive(request, arrived)
            await check(request, arrived)
            result = await run_in_threadpool(
                keep, engine, storage, arrived, name, digest, login.user_id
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
