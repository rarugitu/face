"""What the web interface asks about the connected folders. The scanner does the actual checking.

All of it is only for the owner, see rights.py.
"""

from collections import Counter
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, Engine, exists, func, select
from sqlalchemy.orm import Session

from face import folder
from face.folders import PhotoFolders, find_folders, name_of, shown_path
from face.ids import Id
from face.library import (
    count_waiting_movies,
    delete_needless_previews,
    is_gone,
    photos_per_minute,
    remove_gone_photos,
)
from face.photos import MOVIE_ENDINGS
from face.settings import Settings
from face.shown import IS_MOVIE
from face.storage import Storage
from face.tables import (
    FolderProblem,
    JobState,
    Photo,
    PhotoFile,
    PhotoKind,
    ScanJob,
    Source,
    SourceKind,
)

LONGEST_LIST = 1000
MOVIE_NAME = rf"\.({'|'.join(ending[1:] for ending in sorted(MOVIE_ENDINGS))})$"


class GonePhoto(BaseModel):
    id: int
    kind: PhotoKind
    path: str | None  # empty when a different photo took its place under the same name
    missing_since: datetime | None


class SkippedFile(BaseModel):
    path: str
    reason: str


class OneFolder(BaseModel):
    id: int | None  # empty until the scanner has seen it
    name: str
    connected: bool  # false when the owner has taken it away, but not its photos
    checking: bool
    checked_at: datetime | None
    problem: FolderProblem | None
    files: int  # photos and movies that were there at the last check
    movies: int  # how many of them are movies
    waiting: int
    only_here: int | None  # photos and movies that go when the library forgets this folder
    only_here_movies: int | None  # how many of them are movies


class FolderState(BaseModel):
    """The numbers are those of all folders together."""

    connected: bool
    several: bool  # folders can be connected, as on the Pi
    checking: bool
    checked_at: datetime | None
    problem: FolderProblem | None
    files: int  # that are there now, including those that still have to be scanned
    movies: int  # how many of them are movies
    waiting: int
    movies_waiting: int  # of those waiting. They come after all photos.
    per_minute: float | None  # how fast the scan of photos is, while there is one
    gone_count: int
    gone_movies: int  # how many of them are movies
    gone: list[GonePhoto]  # at most LONGEST_LIST
    skipped_count: int
    skipped: list[SkippedFile]  # at most LONGEST_LIST
    # Each folder for itself, if there are several. Those that are not connected any more come last.
    folders: list[OneFolder]


class PhotosToRemove(BaseModel):
    ids: Annotated[list[Id], Field(max_length=LONGEST_LIST)]


class FolderToForget(BaseModel):
    id: Id


class Removed(BaseModel):
    removed: int


def folder_state(session: Session, folders: PhotoFolders) -> FolderState:
    connected = folders.now()
    in_folders = Source.kind == SourceKind.FOLDER
    # By its name, because nothing else is known before the scan.
    is_movie = func.lower(PhotoFile.path).regexp_match(MOVIE_NAME)
    sources = {source.name: source for source in session.scalars(select(Source).where(in_folders))}
    jobs = (
        select(PhotoFile.source_id, ScanJob.state, func.count(), func.count().filter(is_movie))
        .join(ScanJob)
        .join(Source)
        .where(in_folders, PhotoFile.missing_since.is_(None))
        .group_by(PhotoFile.source_id, ScanJob.state)
    )
    by_source: dict[int, Counter[JobState]] = {}
    movies = Counter[int]()
    for source_id, state, count, some in session.execute(jobs):
        by_source.setdefault(source_id, Counter())[state] = count
        if state != JobState.SKIPPED:
            movies[source_id] += some
    # Nobody works on the files of a folder that is not connected any more.
    counts = Counter[JobState]()
    for name in connected.keys() & sources.keys():
        counts.update(by_source.get(sources[name].id, {}))
    skipped = session.execute(
        select(shown_path().label("path"), ScanJob.reason)
        .select_from(PhotoFile)
        .join(ScanJob)
        .join(Source)
        .where(in_folders, PhotoFile.missing_since.is_(None))
        .where(ScanJob.state == JobState.SKIPPED)
        .order_by("path")
        .limit(LONGEST_LIST)
    )
    path = func.min(shown_path())
    gone = session.execute(
        select(Photo.id, Photo.kind, path, func.max(PhotoFile.missing_since))
        .outerjoin(PhotoFile)
        .outerjoin(Source)
        .where(is_gone())
        .group_by(Photo.id)
        .order_by(path, Photo.id)
        .limit(LONGEST_LIST)
    )

    def is_checking(name: str) -> bool:
        # Before the scanner has seen the folder, there is no source yet.
        source = sources.get(name)
        return name in connected and (source is None or source.check_requested_at is not None)

    def count_photos(which: ColumnElement[bool]) -> tuple[int, int]:
        """All of them, and how many of them are movies."""
        photos = select(func.count(), func.count().filter(IS_MOVIE)).select_from(Photo)
        count, movies = session.execute(photos.where(which)).one()
        return count, movies

    def describe(name: str) -> OneFolder:
        source = sources.get(name)
        found = by_source.get(source.id, Counter[JobState]()) if source else Counter[JobState]()
        only_here = only_here_movies = None
        if source and name not in connected:
            only_here, only_here_movies = count_photos(folder.only_here(source.id))
        return OneFolder(
            id=source.id if source else None,
            name=name_of(name) or name,
            connected=name in connected,
            checking=is_checking(name),
            checked_at=source.checked_at if source else None,
            problem=source.problem if source and name in connected else None,
            files=found[JobState.DONE] + found[JobState.WAITING],
            movies=movies[source.id] if source else 0,
            waiting=found[JobState.WAITING],
            only_here=only_here,
            only_here_movies=only_here_movies,
        )

    several = folders.several is not None
    # One that never held a photo, such as a mistake in the list of folders, just goes away.
    held_any = exists().where(PhotoFile.source_id == Source.id)
    old = select(Source.name).where(in_folders, Source.name.not_in(connected), held_any)
    names = [*connected, *sorted(session.scalars(old))]
    now = [sources[name] for name in connected if name in sources]
    checked = [source.checked_at for source in now]
    movies_waiting = count_waiting_movies(session, connected)
    gone_count, gone_movies = count_photos(is_gone())
    return FolderState(
        connected=bool(connected),
        several=several,
        checking=any(is_checking(name) for name in connected),
        # The oldest, because this is about all of them.
        checked_at=min((time for time in checked if time), default=None),
        problem=next((source.problem for source in now if source.problem), None),
        files=counts[JobState.DONE] + counts[JobState.WAITING],
        movies=sum(movies[source.id] for source in now),
        waiting=counts[JobState.WAITING],
        movies_waiting=movies_waiting,
        per_minute=photos_per_minute(session)
        if counts[JobState.WAITING] > movies_waiting
        else None,
        gone_count=gone_count,
        gone_movies=gone_movies,
        gone=[GonePhoto(id=row[0], kind=row[1], path=row[2], missing_since=row[3]) for row in gone],
        skipped_count=counts[JobState.SKIPPED],
        skipped=[SkippedFile(path=path, reason=reason or "") for path, reason in skipped],
        folders=[describe(name) for name in names] if several else [],
    )


def folder_routes(engine: Engine, settings: Settings, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api/folder")
    folders = find_folders(settings)

    @router.get("")
    def state() -> FolderState:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            return folder_state(session, folders)

    @router.post("/check", status_code=202)
    def check() -> None:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            if not folder.request_check(session, folders.now()):
                raise HTTPException(409, "no folder connected")

    @router.post("/remove")
    def remove(photos: PhotosToRemove) -> Removed:  # pyright: ignore[reportUnusedFunction]
        """Removes missing photos from the library. Only this and `forget` ever do that."""
        with Session(engine) as session, session.begin():
            # A photo that has moved to another folder is missing until that one is checked, too.
            if folders.several and folder.is_checking(session, folders.now()):
                raise HTTPException(409, "still looking")
            removed = remove_gone_photos(session, photos.ids)
        if storage:
            delete_needless_previews(engine, storage, removed)
        return Removed(removed=len(removed))

    @router.post("/forget")
    def forget(one: FolderToForget) -> Removed:  # pyright: ignore[reportUnusedFunction]
        """Removes the photos of a folder that is not connected any more."""
        try:
            return Removed(removed=folder.forget(engine, storage, one.id, folders))
        except folder.Connected:
            raise HTTPException(409, "still connected") from None
        except folder.Checking:
            raise HTTPException(423, "still looking") from None
        except OSError as error:
            raise HTTPException(503, "no way to tell") from error

    return router
