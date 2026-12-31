"""What the photo viewer shows: the details of one photo, its full size, and the original file."""

import asyncio
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Path, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, aliased

from face import originals, photo_worker
from face.apart import PersonLeft, ask
from face.folders import UPLOADS, find_folders, shown_path
from face.originals import Original, OriginalProblem, StoredFile, Unavailable
from face.photos import SkippedPhoto, SkipReason
from face.search_routes import LARGEST_ID
from face.settings import Settings
from face.storage import Storage
from face.tables import (
    Face,
    FacePerson,
    Person,
    Photo,
    PhotoFile,
    Place,
    Source,
    SourceKind,
    UploadedFile,
)

PhotoId = Annotated[int, Path(ge=1, le=LARGEST_ID)]

STATUS = {
    OriginalProblem.FOLDER_OFF: 503,
    OriginalProblem.NO_ACCESS: 503,
    OriginalProblem.CHANGED: 409,
    OriginalProblem.GONE: 410,
}
CANNOT_BE_SHOWN = "cannot_be_shown"

City = aliased(Place)


class PlaceDetails(BaseModel):
    """The nearest town, which is not always where the photo was taken."""

    town: str
    city: str | None  # only when the town is a district of it
    country: str  # the code, such as PL


class FileDetails(BaseModel):
    name: str  # of an upload, the one it came with
    # Inside the connected folder, empty at its top. With several, it starts with the name of the
    # one it is in. None for uploads.
    folder: str | None
    missing: bool  # since the last check of the folder


class FacePersonDetails(BaseModel):
    id: int
    name: str | None  # None for a group that nobody has named


class FaceDetails(BaseModel):
    """The position is in fractions of the upright photo, from 0 to 1."""

    id: int
    left: float
    top: float
    right: float
    bottom: float
    person: FacePersonDetails | None


class PhotoDetails(BaseModel):
    id: int
    width: int  # of the upright photo
    height: int
    taken_at: datetime | None  # what the camera's clock showed
    has_location: bool  # can be true without a place, such as at sea
    place: PlaceDetails | None
    files: list[FileDetails]  # all with the same content
    faces: list[FaceDetails]  # from left to right


class Neighbours(BaseModel):
    """The photos next to this one in the list of all photos."""

    newer: int | None
    older: int | None


class OriginalState(BaseModel):
    problem: OriginalProblem | None


def photo_details(session: Session, photo_id: int) -> PhotoDetails | None:
    row = session.execute(
        select(Photo, Place.name, Place.country_code, City.name.label("city"))
        .outerjoin(Place, Place.id == Photo.place_id)
        .outerjoin(City, City.id == Place.city_id)
        .where(Photo.id == photo_id)
    ).one_or_none()
    if row is None:
        return None
    photo = row.Photo
    files = session.execute(
        select(shown_path(), UploadedFile.name, PhotoFile.missing_since, Source.kind)
        .join(Source, Source.id == PhotoFile.source_id)
        .outerjoin(UploadedFile)
        .where(PhotoFile.photo_id == photo_id)
        .order_by(PhotoFile.missing_since.is_not(None), PhotoFile.id)
    )
    faces = session.execute(
        select(Face, Person.id.label("person_id"), Person.name)
        .outerjoin(FacePerson, FacePerson.face_id == Face.id)
        .outerjoin(Person, Person.id == FacePerson.person_id)
        .where(Face.photo_id == photo_id)
        .order_by(Face.left, Face.id)
    )
    return PhotoDetails(
        id=photo.id,
        width=photo.width,
        height=photo.height,
        taken_at=photo.taken_at,
        has_location=photo.latitude is not None,
        place=PlaceDetails(town=row.name, city=row.city, country=row.country_code)
        if row.name
        else None,
        files=[
            FileDetails(
                name=name or PurePosixPath(path).name,
                folder=folder_of(path) if kind == SourceKind.FOLDER else None,
                missing=missing_since is not None,
            )
            for path, name, missing_since, kind in files
        ],
        faces=[
            FaceDetails(
                id=face.id,
                left=face.left,
                top=face.top,
                right=face.right,
                bottom=face.bottom,
                person=FacePersonDetails(id=person_id, name=name) if person_id else None,
            )
            for face, person_id, name in faces
        ],
    )


def folder_of(path: str) -> str:
    folder = str(PurePosixPath(path).parent)
    return "" if folder == "." else folder


def problem(status: int, name: str) -> HTTPException:
    return HTTPException(status, {"problem": name})


def viewer_routes(engine: Engine, settings: Settings, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api/photos/{photo_id}")
    # Everything in one answer comes from the same moment, even while a scan is running.
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")
    # Converting a large photo takes hundreds of megabytes. Those who wait hold no thread, so the
    # rest of the website stays responsive.
    one_at_a_time = asyncio.Lock()
    folders = find_folders(settings)
    uploads = {UPLOADS: storage.uploads} if storage else {}
    can_be_off = {
        SourceKind.FOLDER: True,
        SourceKind.UPLOADS: storage is not None and storage.apart,
    }

    def find_hash(photo_id: int) -> bytes:
        with Session(engine) as session:
            content_hash = session.scalar(select(Photo.content_hash).where(Photo.id == photo_id))
        if content_hash is None:
            raise HTTPException(404, "no such photo")
        return content_hash

    def open_original(photo_id: int) -> Original:
        """Raises Unavailable, and never holds the database while a slow disk answers."""
        content_hash = find_hash(photo_id)
        with Session(engine) as session:
            rows = session.execute(
                select(
                    *(PhotoFile.path, UploadedFile.name),
                    *(PhotoFile.size, PhotoFile.modified_ns, Source.kind, Source.name),
                )
                .join(Source, Source.id == PhotoFile.source_id)
                .outerjoin(UploadedFile)
                .where(PhotoFile.photo_id == photo_id)
                .order_by(PhotoFile.missing_since.is_not(None), PhotoFile.id)
            ).all()
        roots = {**uploads, **folders.now()}
        files = [
            StoredFile(
                *(roots.get(source), can_be_off[kind], path),
                *(name or PurePosixPath(path).name, size, modified_ns),
            )
            for path, name, size, modified_ns, kind, source in rows
        ]
        return originals.open_original(files, content_hash)

    def open_or_refuse(photo_id: int) -> Original:
        try:
            return open_original(photo_id)
        except Unavailable as unavailable:
            raise problem(STATUS[unavailable.problem], unavailable.problem) from unavailable

    @router.get("")
    def details(photo_id: PhotoId) -> PhotoDetails:  # pyright: ignore[reportUnusedFunction]
        """Comes from the database alone, so it works when the folder is off."""
        with Session(snapshot) as session:
            found = photo_details(session, photo_id)
        if found is None:
            raise HTTPException(404, "no such photo")
        return found

    @router.get("/neighbours")
    def neighbours(photo_id: PhotoId) -> Neighbours:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            return Neighbours(
                newer=session.scalar(select(func.min(Photo.id)).where(Photo.id > photo_id)),
                older=session.scalar(select(func.max(Photo.id)).where(Photo.id < photo_id)),
            )

    @router.get("/original/state")
    def original_state(photo_id: PhotoId) -> OriginalState:  # pyright: ignore[reportUnusedFunction]
        """Says whether the original can be opened now, for messages next to the picture."""
        try:
            open_original(photo_id).file.close()
        except Unavailable as unavailable:
            return OriginalState(problem=unavailable.problem)
        return OriginalState(problem=None)

    @router.get("/original")
    def original(photo_id: PhotoId) -> Response:  # pyright: ignore[reportUnusedFunction]
        """The file itself, unchanged, to be saved and never opened by the browser."""
        found = open_or_refuse(photo_id)
        return StreamingResponse(
            originals.read_parts(found),
            media_type="application/octet-stream",
            headers={
                "Content-Length": str(found.size),
                # A name can contain anything. In this form no character has a special meaning.
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(found.name, safe='')}",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/full")
    async def full(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        photo_id: PhotoId,
        accept: Annotated[str, Header()] = "",
        if_none_match: Annotated[str, Header()] = "",
    ) -> Response:
        """The photo in full size, in a form that this browser shows upright."""
        content_hash = await run_in_threadpool(find_hash, photo_id)
        shows_heic = "image/heic" in accept  # Safari says so, Chromium browsers do not
        tag = f'"{content_hash.hex()}{"-heic" if shows_heic else ""}"'
        headers = {
            # As for previews: the browser asks each time, and nobody sees it after logging out.
            "Cache-Control": "private, no-cache",
            "ETag": tag,
            "Vary": "Accept",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        }
        if tag in if_none_match:
            return Response(status_code=304, headers=headers)
        found = await run_in_threadpool(open_or_refuse, photo_id)
        try:
            converted = b""
            shown = await run_in_threadpool(originals.quick_kind, found.file, shows_heic)
            if shown is None:
                async with one_at_a_time:
                    answer, converted = await ask(request, photo_worker.CONVERT, found.file)
                shown = answer.kind
                if shown is None:
                    raise SkippedPhoto(SkipReason.FAILED)
        except PersonLeft:  # someone who has moved on to another photo no longer needs this one
            found.file.close()
            return Response(status_code=204)
        except SkippedPhoto as skipped:
            found.file.close()
            raise problem(422, CANNOT_BE_SHOWN) from skipped
        except BaseException:
            found.file.close()
            raise
        if converted:
            found.file.close()
            return Response(converted, media_type="image/jpeg", headers=headers)
        found.file.seek(0)
        headers["Content-Length"] = str(found.size)
        return StreamingResponse(originals.read_parts(found), media_type=shown, headers=headers)

    return router
