"""What the web interface shows about scanned photos: the progress, the list and the previews."""

from collections import Counter
from pathlib import Path as FilePath
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Path, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import Engine, func, or_, select
from sqlalchemy.orm import Session

from face.copies import are_left
from face.folders import PhotoFolders, find_folders, name_of
from face.ids import LARGEST_ID, Id
from face.library import count_waiting_movies, photos_per_minute
from face.photos import SkipReason
from face.settings import Settings
from face.shown import IS_MOVIE, IS_SHOWN, LISTED, ListedPhoto, listed_photos
from face.storage import Storage
from face.tables import (
    Face,
    FolderProblem,
    JobState,
    Photo,
    PhotoFile,
    PhotoKind,
    ScanJob,
    Source,
    SourceKind,
)

LONGEST_PAGE = 200


class Progress(BaseModel):
    """Counts files, so a photo that was added twice counts twice. Leaves out other files."""

    total: int
    done: int
    waiting: int
    skipped: int
    movies_waiting: int  # of those waiting. They come after all photos.
    per_minute: float | None  # how fast the scan of photos is, while there is one
    checking: bool  # the folder is being checked, so more photos may follow
    comparing: bool  # some photos may still turn out to be copies, which lists then hide
    problem: FolderProblem | None  # why waiting photos of a folder may have to wait longer
    problem_folders: list[str]  # which ones, if there are several
    photos: int  # in the library, each picture counted once, with movies
    movies: int  # how many of those are movies
    faces: int


class PhotoPage(BaseModel):
    photos: list[ListedPhoto]  # the newest in the library first
    has_older: bool


def progress(session: Session, folders: PhotoFolders) -> Progress:
    connected = folders.now()
    jobs = (
        select(Source.name, ScanJob.state, func.count())
        .join(PhotoFile, PhotoFile.id == ScanJob.photo_file_id)
        .join(Source, Source.id == PhotoFile.source_id)
        .where(PhotoFile.missing_since.is_(None))
        .where(or_(ScanJob.reason.is_(None), ScanJob.reason != SkipReason.UNSUPPORTED.value))
        # Nobody works on the files of a folder that is not connected any more.
        .where(or_(Source.kind != SourceKind.FOLDER, Source.name.in_(connected)))
        .group_by(Source.name, ScanJob.state)
    )
    counts: Counter[JobState] = Counter()
    waiting_in: set[str] = set()
    for name, state, count in session.execute(jobs):
        counts[state] += count
        if state == JobState.WAITING:
            waiting_in.add(name)
    sources = {
        source.name: source
        for source in session.scalars(select(Source).where(Source.name.in_(connected)))
    }
    # With several folders, only those that keep photos waiting. Others are on the folder page.
    in_trouble = [
        source
        for name, source in sorted(sources.items())
        if source.problem and (name_of(name) is None or name in waiting_in)
    ]
    # Movies are only in folders, because uploads refuse them.
    movies_waiting = count_waiting_movies(session, connected)
    photos, movies = session.execute(
        select(func.count(), func.count().filter(IS_MOVIE)).select_from(Photo).where(IS_SHOWN)
    ).one()
    return Progress(
        total=sum(counts.values()),
        done=counts.get(JobState.DONE, 0),
        waiting=counts.get(JobState.WAITING, 0),
        skipped=counts.get(JobState.SKIPPED, 0),
        movies_waiting=movies_waiting,
        per_minute=photos_per_minute(session)
        if counts[JobState.WAITING] > movies_waiting
        else None,
        # Before the scanner has started for the first time, there is no source yet.
        checking=any(
            name not in sources or sources[name].check_requested_at is not None
            for name in connected
        ),
        comparing=are_left(session),
        problem=in_trouble[0].problem if in_trouble else None,
        problem_folders=[name for one in in_trouble if (name := name_of(one.name))],
        photos=photos,
        movies=movies,
        faces=session.scalar(
            select(func.count(Face.id)).where(
                Face.photo_id.not_in(select(Photo.id).where(Photo.copy_of.is_not(None)))
            )
        )
        or 0,
    )


def picture_headers(tag: str) -> dict[str, str]:
    return {
        # The browser may keep it, but has to ask each time. So nobody sees it after logging out,
        # or after the photo was deleted.
        "Cache-Control": "private, no-cache",
        "ETag": tag,
        "X-Content-Type-Options": "nosniff",
    }


def send_picture(file: FilePath, name: str, if_none_match: str) -> Response:
    if not file.is_file():
        raise HTTPException(404, "no such picture")
    tag = f'"{name}"'
    headers = picture_headers(tag)
    if tag in if_none_match:
        return Response(status_code=304, headers=headers)
    return FileResponse(file, media_type="image/jpeg", headers=headers)


def photo_routes(engine: Engine, settings: Settings, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api")
    folders = find_folders(settings)

    @router.get("/scan")
    def scan() -> Progress:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            return progress(session, folders)

    @router.get("/photos")
    def list_photos(  # pyright: ignore[reportUnusedFunction]
        before: Id | None = None, limit: Annotated[int, Query(ge=1, le=LONGEST_PAGE)] = 60
    ) -> PhotoPage:
        """A page of photos. `before` is the last photo of the page before it."""
        photos = select(*LISTED).where(IS_SHOWN)
        photos = photos.order_by(Photo.id.desc()).limit(limit + 1)
        if before is not None:
            photos = photos.where(Photo.id < before)
        with Session(engine) as session:
            rows = session.execute(photos).all()
            listed = listed_photos(session, rows[:limit])
        return PhotoPage(photos=listed, has_older=len(rows) > limit)

    @router.get("/photos/{photo_id}/preview")
    def preview(  # pyright: ignore[reportUnusedFunction]
        photo_id: Id, if_none_match: Annotated[str, Header()] = ""
    ) -> Response:
        with Session(engine) as session:
            content_hash = session.scalar(select(Photo.content_hash).where(Photo.id == photo_id))
        if content_hash is None or storage is None:
            raise HTTPException(404, "no such photo")
        return send_picture(storage.preview(content_hash), content_hash.hex(), if_none_match)

    @router.get("/photos/{photo_id}/stills/{at_ms}")
    def still(  # pyright: ignore[reportUnusedFunction]
        photo_id: Id,
        at_ms: Annotated[int, Path(ge=0, le=LARGEST_ID)],
        if_none_match: Annotated[str, Header()] = "",
    ) -> Response:
        """The picture in which a face in a movie is best seen, at `seen_at_ms` of that face."""
        with Session(engine) as session:
            content_hash = session.scalar(
                select(Photo.content_hash)
                .join(Face, Face.photo_id == Photo.id)
                .where(Photo.id == photo_id, Photo.kind == PhotoKind.MOVIE)
                .where(Face.seen_at_ms == at_ms)
                .limit(1)
            )
        if content_hash is None or storage is None:
            raise HTTPException(404, "no such moment")
        tag = f"{content_hash.hex()}-{at_ms}"
        return send_picture(storage.still(content_hash, at_ms), tag, if_none_match)

    return router
