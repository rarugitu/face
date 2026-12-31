"""What the web interface asks about the connected folder. The scanner does the actual checking."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from face import folder
from face.ids import Id
from face.library import delete_needless_previews, is_gone, photos_per_minute, remove_gone_photos
from face.login import CurrentLogin, only_owner
from face.settings import Settings
from face.storage import Storage
from face.tables import FolderProblem, JobState, Photo, PhotoFile, ScanJob, Source

LONGEST_LIST = 1000


class GonePhoto(BaseModel):
    id: int
    path: str | None  # empty when a different photo took its place under the same name
    missing_since: datetime | None


class SkippedFile(BaseModel):
    path: str
    reason: str


class FolderState(BaseModel):
    connected: bool
    checking: bool
    checked_at: datetime | None
    problem: FolderProblem | None
    files: int  # photos that are there now, including those that still have to be scanned
    waiting: int
    per_minute: float | None  # how fast the scan is, while there is one
    gone_count: int
    gone: list[GonePhoto]  # at most LONGEST_LIST
    skipped_count: int
    skipped: list[SkippedFile]  # at most LONGEST_LIST


class PhotosToRemove(BaseModel):
    ids: Annotated[list[Id], Field(max_length=LONGEST_LIST)]


class Removed(BaseModel):
    removed: int


def folder_state(session: Session, connected: bool) -> FolderState:
    source = session.scalar(select(Source).where(Source.name == folder.FOLDER))
    source_id = source.id if source else None
    jobs = (
        select(ScanJob.state, func.count())
        .join(PhotoFile)
        .where(PhotoFile.source_id == source_id)
        .where(PhotoFile.missing_since.is_(None))
        .group_by(ScanJob.state)
    )
    counts = {state: count for state, count in session.execute(jobs)}
    skipped = session.execute(
        select(PhotoFile.path, ScanJob.reason)
        .join(ScanJob)
        .where(PhotoFile.source_id == source_id, PhotoFile.missing_since.is_(None))
        .where(ScanJob.state == JobState.SKIPPED)
        .order_by(PhotoFile.path)
        .limit(LONGEST_LIST)
    )
    gone = session.execute(
        select(Photo.id, func.min(PhotoFile.path), func.max(PhotoFile.missing_since))
        .outerjoin(PhotoFile)
        .where(is_gone())
        .group_by(Photo.id)
        .order_by(func.min(PhotoFile.path), Photo.id)
        .limit(LONGEST_LIST)
    )
    return FolderState(
        connected=connected,
        # Before the scanner has started for the first time, there is no source yet.
        checking=connected and (source is None or source.check_requested_at is not None),
        checked_at=source.checked_at if source else None,
        problem=source.problem if source else None,
        files=counts.get(JobState.DONE, 0) + counts.get(JobState.WAITING, 0),
        waiting=counts.get(JobState.WAITING, 0),
        per_minute=photos_per_minute(session) if counts.get(JobState.WAITING) else None,
        gone_count=session.scalar(select(func.count(Photo.id)).where(is_gone())) or 0,
        gone=[GonePhoto(id=row[0], path=row[1], missing_since=row[2]) for row in gone],
        skipped_count=counts.get(JobState.SKIPPED, 0),
        skipped=[SkippedFile(path=path, reason=reason or "") for path, reason in skipped],
    )


def folder_routes(engine: Engine, settings: Settings, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api/folder")
    connected = settings.photos_dir is not None

    @router.get("")
    def state(login: CurrentLogin) -> FolderState:  # pyright: ignore[reportUnusedFunction]
        only_owner(login)
        with Session(engine) as session:
            return folder_state(session, connected)

    @router.post("/check", status_code=202)
    def check(login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        only_owner(login)
        with Session(engine) as session, session.begin():
            if not connected or not folder.request_check(session):
                raise HTTPException(409, "no folder connected")

    @router.post("/remove")
    def remove(photos: PhotosToRemove, login: CurrentLogin) -> Removed:  # pyright: ignore[reportUnusedFunction]
        """Removes missing photos from the library. The only way they ever leave it."""
        only_owner(login)
        with Session(engine) as session, session.begin():
            removed = remove_gone_photos(session, photos.ids)
        if storage:
            delete_needless_previews(engine, storage, removed)
        return Removed(removed=len(removed))

    return router
