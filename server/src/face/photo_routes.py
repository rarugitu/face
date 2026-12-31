"""What the web interface shows about scanned photos: the progress, the list and the previews."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import Engine, func, or_, select
from sqlalchemy.orm import Session

from face import folder
from face.ids import Id
from face.library import photos_per_minute
from face.photos import SkipReason
from face.settings import Settings
from face.storage import Storage
from face.tables import Face, FolderProblem, JobState, Photo, PhotoFile, ScanJob, Source, SourceKind

LONGEST_PAGE = 200


class Progress(BaseModel):
    """Counts files, so a photo that was added twice counts twice. Leaves out other files."""

    total: int
    done: int
    waiting: int
    skipped: int
    per_minute: float | None  # how fast the scan is, while there is one
    checking: bool  # the folder is being checked, so more photos may follow
    problem: FolderProblem | None  # why waiting photos of the folder may have to wait longer
    photos: int  # in the library, each counted once
    faces: int


class ScannedPhoto(BaseModel):
    id: int
    taken_at: datetime | None


class PhotoPage(BaseModel):
    photos: list[ScannedPhoto]  # the newest in the library first
    has_older: bool


def progress(session: Session, connected: bool) -> Progress:
    jobs = (
        select(ScanJob.state, func.count())
        .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
        .join(Source, Source.id == PhotoFile.source_id)
        .where(PhotoFile.missing_since.is_(None))
        .where(or_(ScanJob.reason.is_(None), ScanJob.reason != SkipReason.UNSUPPORTED.value))
        .group_by(ScanJob.state)
    )
    if not connected:  # nobody works on those files
        jobs = jobs.where(Source.kind != SourceKind.FOLDER)
    counts = {state: count for state, count in session.execute(jobs)}
    source = session.scalar(select(Source).where(Source.name == folder.FOLDER))
    return Progress(
        total=sum(counts.values()),
        done=counts.get(JobState.DONE, 0),
        waiting=counts.get(JobState.WAITING, 0),
        skipped=counts.get(JobState.SKIPPED, 0),
        per_minute=photos_per_minute(session) if counts.get(JobState.WAITING) else None,
        checking=connected and (source is None or source.check_requested_at is not None),
        problem=source.problem if connected and source else None,
        photos=session.scalar(select(func.count(Photo.id))) or 0,
        faces=session.scalar(select(func.count(Face.id))) or 0,
    )


def picture_headers(tag: str) -> dict[str, str]:
    return {
        # The browser may keep it, but has to ask each time. So nobody sees it after logging out,
        # or after the photo was deleted.
        "Cache-Control": "private, no-cache",
        "ETag": tag,
        "X-Content-Type-Options": "nosniff",
    }


def photo_routes(engine: Engine, settings: Settings, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/scan")
    def scan() -> Progress:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            return progress(session, connected=settings.photos_dir is not None)

    @router.get("/photos")
    def list_photos(  # pyright: ignore[reportUnusedFunction]
        before: Id | None = None, limit: Annotated[int, Query(ge=1, le=LONGEST_PAGE)] = 60
    ) -> PhotoPage:
        """A page of photos. `before` is the last photo of the page before it."""
        photos = select(Photo.id, Photo.taken_at).order_by(Photo.id.desc()).limit(limit + 1)
        if before is not None:
            photos = photos.where(Photo.id < before)
        with Session(engine) as session:
            rows = session.execute(photos).all()
        return PhotoPage(
            photos=[ScannedPhoto(id=row.id, taken_at=row.taken_at) for row in rows[:limit]],
            has_older=len(rows) > limit,
        )

    @router.get("/photos/{photo_id}/preview")
    def preview(  # pyright: ignore[reportUnusedFunction]
        photo_id: Id, if_none_match: Annotated[str, Header()] = ""
    ) -> Response:
        with Session(engine) as session:
            content_hash = session.scalar(select(Photo.content_hash).where(Photo.id == photo_id))
        if content_hash is None or storage is None or not storage.preview(content_hash).is_file():
            raise HTTPException(404, "no such photo")
        tag = f'"{content_hash.hex()}"'
        headers = picture_headers(tag)
        if tag in if_none_match:
            return Response(status_code=304, headers=headers)
        return FileResponse(storage.preview(content_hash), media_type="image/jpeg", headers=headers)

    return router
