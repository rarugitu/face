"""What the photo viewer shows: the details of one photo, its full size, the original file, and
other copies of the same picture."""

import asyncio
from collections.abc import Collection
from datetime import datetime
from functools import partial
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Path, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import Engine, Row, func, or_, select
from sqlalchemy.orm import Session, aliased

from face import copies, originals, photo_worker
from face.apart import PersonLeft, ask
from face.database import wait_for_other_changes
from face.folders import UPLOADS, find_folders, shown_path
from face.history_routes import Undone as Said
from face.ids import Id
from face.login import CurrentLogin, Login, LoginOrVisitor
from face.matching import Gone
from face.originals import Original, OriginalProblem, StoredFile, Unavailable
from face.photos import SkippedPhoto, SkipReason
from face.search_routes import LARGEST_ID
from face.sending import FileAnswer, OutsideFile, find_part, open_apart
from face.settings import Settings
from face.shown import IS_SHOWN
from face.storage import Storage
from face.tables import (
    DifferentPicture,
    Face,
    FacePerson,
    Person,
    Photo,
    PhotoFile,
    PhotoKind,
    Place,
    Source,
    SourceKind,
    UploadedFile,
    User,
)
from face.world_map import project

PhotoId = Annotated[int, Path(ge=1, le=LARGEST_ID)]

STATUS = {
    OriginalProblem.FOLDER_OFF: 503,
    OriginalProblem.NO_ACCESS: 503,
    OriginalProblem.CHANGED: 409,
    OriginalProblem.GONE: 410,
}
CANNOT_BE_SHOWN = "cannot_be_shown"
IS_A_MOVIE = "is_a_movie"  # there is no full size of it
NOT_A_MOVIE = "not_a_movie"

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


class CopyDetails(BaseModel):
    """The same picture in another size or format."""

    id: int
    kind: PhotoKind
    length_ms: int | None
    width: int
    height: int
    shown: bool  # in the lists. Of all copies of a picture, one is.
    files: list[FileDetails]


class DifferentDetails(Said):
    """A photo that would be the same picture, had a person not said that it is not."""

    said: int  # for undoing it
    photo_id: int
    may_undo: bool  # whoever asks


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
    # Only in a movie: when the face came, when its best picture was, and when it went.
    seen_from_ms: int | None
    seen_at_ms: int | None
    seen_to_ms: int | None
    person: FacePersonDetails | None


class SpotOnMap(BaseModel):
    """In fractions of the width and height of the map, see world_map.py."""

    x: float
    y: float


class PhotoDetails(BaseModel):
    id: int
    kind: PhotoKind
    length_ms: int | None  # only of a movie
    width: int  # of the upright photo
    height: int
    taken_at: datetime | None  # what the camera's clock showed
    spot: SpotOnMap | None  # can be there without a place, such as at sea
    place: PlaceDetails | None
    files: list[FileDetails]  # all with the same content
    faces: list[FaceDetails]  # from left to right
    shown: bool  # False for a copy that lists leave out
    copies: list[CopyDetails]  # all others of the same picture, the one that is shown first
    different: list[DifferentDetails]  # empty for visitors


class Neighbour(BaseModel):
    id: int
    kind: PhotoKind
    length_ms: int | None


class Neighbours(BaseModel):
    """The photos and movies next to this one in the list of all of them."""

    newer: Neighbour | None
    older: Neighbour | None


class OriginalState(BaseModel):
    problem: OriginalProblem | None


def files_of(session: Session, photo_ids: Collection[int]) -> dict[int, list[FileDetails]]:
    """For each photo, its files that are there first."""
    rows = session.execute(
        select(
            *(PhotoFile.photo_id, shown_path(), UploadedFile.name),
            *(PhotoFile.missing_since, Source.kind),
        )
        .join(Source, Source.id == PhotoFile.source_id)
        .outerjoin(UploadedFile)
        .where(PhotoFile.photo_id.in_(photo_ids))
        .order_by(PhotoFile.missing_since.is_not(None), PhotoFile.id)
    )
    files: dict[int, list[FileDetails]] = {photo_id: [] for photo_id in photo_ids}
    for photo_id, path, name, missing_since, kind in rows:
        files[photo_id or 0].append(
            FileDetails(
                name=name or PurePosixPath(path).name,
                folder=folder_of(path) if kind == SourceKind.FOLDER else None,
                missing=missing_since is not None,
            )
        )
    return files


def different_from(
    session: Session, photo_ids: Collection[int], login: Login
) -> list[DifferentDetails]:
    """What people said about these copies of one picture."""
    rows = session.execute(
        select(DifferentPicture, User.shown_name)
        .outerjoin(User, User.id == DifferentPicture.user_id)
        .where(
            or_(DifferentPicture.photo_id.in_(photo_ids), DifferentPicture.other_id.in_(photo_ids))
        )
        .order_by(DifferentPicture.id)
    )
    return [
        DifferentDetails(
            said=said.id,
            photo_id=said.other_id if said.photo_id in photo_ids else said.photo_id,
            by=name,
            by_you=said.user_id == login.user_id,
            at=said.said_at,
            may_undo=login.is_owner or said.user_id == login.user_id,
        )
        for said, name in rows
    ]


def photo_details(session: Session, photo_id: int, login: Login | None) -> PhotoDetails | None:
    row = session.execute(
        select(Photo, Place.name, Place.country_code, City.name.label("city"))
        .outerjoin(Place, Place.id == Photo.place_id)
        .outerjoin(City, City.id == Place.city_id)
        .where(Photo.id == photo_id)
    ).one_or_none()
    if row is None:
        return None
    photo = row.Photo
    spot = None
    if photo.latitude is not None and photo.longitude is not None:
        x, y = project(photo.latitude, photo.longitude)
        spot = SpotOnMap(x=x, y=y)
    picture = photo.copy_of or photo_id
    others = session.scalars(
        select(Photo)
        .where(or_(Photo.id == picture, Photo.copy_of == picture), Photo.id != photo_id)
        .order_by(Photo.copy_of.is_not(None), (Photo.width * Photo.height).desc(), Photo.id)
    ).all()
    files = files_of(session, [photo_id, *(other.id for other in others)])
    faces = session.execute(
        select(Face, Person.id.label("person_id"), Person.name)
        # In a copy, who the same face is in the photo that is shown.
        .outerjoin(FacePerson, FacePerson.face_id == func.coalesce(Face.copy_of, Face.id))
        .outerjoin(Person, Person.id == FacePerson.person_id)
        .where(Face.photo_id == photo_id)
        .order_by(Face.left, Face.id)
    )
    return PhotoDetails(
        id=photo.id,
        kind=photo.kind,
        length_ms=photo.length_ms,
        width=photo.width,
        height=photo.height,
        taken_at=photo.taken_at,
        spot=spot,
        place=PlaceDetails(town=row.name, city=row.city, country=row.country_code)
        if row.name
        else None,
        files=files[photo_id],
        faces=[
            FaceDetails(
                id=face.id,
                left=face.left,
                top=face.top,
                right=face.right,
                bottom=face.bottom,
                seen_from_ms=face.seen_from_ms,
                seen_at_ms=face.seen_at_ms,
                seen_to_ms=face.seen_to_ms,
                person=FacePersonDetails(id=person_id, name=name) if person_id else None,
            )
            for face, person_id, name in faces
        ],
        shown=photo.copy_of is None,
        copies=[
            CopyDetails(
                id=other.id,
                kind=other.kind,
                length_ms=other.length_ms,
                width=other.width,
                height=other.height,
                shown=other.copy_of is None,
                files=files[other.id],
            )
            for other in others
        ],
        different=different_from(session, list(files), login) if login else [],
    )


def describe_neighbour(row: Row[int, PhotoKind, int | None] | None) -> Neighbour | None:
    if row is None:
        return None
    number, kind, length_ms = row
    return Neighbour(id=number, kind=kind, length_ms=length_ms)


def folder_of(path: str) -> str:
    folder = str(PurePosixPath(path).parent)
    return "" if folder == "." else folder


def problem(status: int, name: str) -> HTTPException:
    return HTTPException(status, {"problem": name})


def encoded(name: str) -> str:
    """A name can contain anything. In this form no character has a special meaning."""
    return f"filename*=UTF-8''{quote(name, safe='')}"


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

    def find_photo(photo_id: int) -> tuple[bytes, PhotoKind]:
        """Its content hash, and whether it is a movie."""
        with Session(engine) as session:
            found = session.execute(
                select(Photo.content_hash, Photo.kind).where(Photo.id == photo_id)
            ).one_or_none()
        if found is None:
            raise HTTPException(404, "no such photo")
        content_hash, kind = found
        return content_hash, kind

    def open_original(photo_id: int, quick_for_movies: bool = False) -> Original:
        """Raises Unavailable, and never holds the database while a slow disk answers."""
        content_hash, kind = find_photo(photo_id)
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
        quick = quick_for_movies and kind is PhotoKind.MOVIE
        return originals.open_original(files, content_hash, quick)

    def open_or_refuse(photo_id: int) -> Original:
        try:
            return open_original(photo_id)
        except Unavailable as unavailable:
            raise problem(STATUS[unavailable.problem], unavailable.problem) from unavailable

    @router.get("")
    def details(photo_id: PhotoId, login: LoginOrVisitor) -> PhotoDetails:  # pyright: ignore[reportUnusedFunction]
        """Comes from the database alone, so it works when the folder is off."""
        with Session(snapshot) as session:
            found = photo_details(session, photo_id, login)
        if found is None:
            raise HTTPException(404, "no such photo")
        return found

    @router.post("/different", status_code=204)
    def not_the_same_picture(photo_id: PhotoId, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        """Shows a copy by itself from now on, because a person says that it is no copy."""
        with Session(engine) as session, session.begin():
            try:
                copies.set_apart(session, photo_id, login.user_id)
            except Gone:
                raise HTTPException(404, "not a copy") from None

    @router.delete("/different/{said}", status_code=204)
    def undo_different(photo_id: PhotoId, said: Id, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)
            found = session.get(DifferentPicture, said)
            if found is None or photo_id not in (found.photo_id, found.other_id):
                raise HTTPException(404, "nobody said that")
            if not login.is_owner and found.user_id != login.user_id:
                raise HTTPException(403, "someone else said it")
            copies.put_together_again(session, found)

    @router.get("/neighbours")
    def neighbours(photo_id: PhotoId) -> Neighbours:  # pyright: ignore[reportUnusedFunction]
        beside = select(Photo.id, Photo.kind, Photo.length_ms).where(IS_SHOWN).limit(1)
        with Session(engine) as session:
            newer = session.execute(beside.where(Photo.id > photo_id).order_by(Photo.id))
            older = session.execute(beside.where(Photo.id < photo_id).order_by(Photo.id.desc()))
            return Neighbours(
                newer=describe_neighbour(newer.one_or_none()),
                older=describe_neighbour(older.one_or_none()),
            )

    def state_of(photo_id: int) -> OriginalState:
        try:
            open_original(photo_id, quick_for_movies=True).file.close()
        except Unavailable as unavailable:
            return OriginalState(problem=unavailable.problem)
        return OriginalState(problem=None)

    @router.get("/original/state")
    async def original_state(photo_id: PhotoId) -> OriginalState:  # pyright: ignore[reportUnusedFunction]
        """Says whether the original can be opened now, for messages next to the picture."""
        return await open_apart(partial(state_of, photo_id))

    @router.get("/original")
    async def original(photo_id: PhotoId) -> Response:  # pyright: ignore[reportUnusedFunction]
        """The file itself, unchanged, to be saved and never opened by the browser."""
        _, kind = await run_in_threadpool(find_photo, photo_id)
        is_movie = kind is PhotoKind.MOVIE
        found = await open_apart(partial(open_or_refuse, photo_id), is_movie)
        return FileAnswer(
            found,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; {encoded(found.name)}",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/movie")
    async def movie(  # pyright: ignore[reportUnusedFunction]
        photo_id: PhotoId,
        wanted: Annotated[str, Header(alias="Range")] = "",
        if_range: Annotated[str, Header()] = "",
    ) -> Response:
        """The original of a movie, for playing it. Browsers ask for it part by part."""
        content_hash, kind = await run_in_threadpool(find_photo, photo_id)
        if kind is not PhotoKind.MOVIE:
            raise problem(422, NOT_A_MOVIE)
        found = await open_apart(partial(open_or_refuse, photo_id), is_movie=True)
        tag = f'"{content_hash.hex()}"'
        headers = {
            "Accept-Ranges": "bytes",
            "ETag": tag,  # so that a browser knows that all parts belong together
            # Movies are large, and nobody may see them after logging out.
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            # For saving it from the player.
            "Content-Disposition": f"inline; {encoded(found.name)}",
        }
        try:
            # A browser that has parts of something else needs all of this.
            part = find_part(wanted, found.size) if if_range in {"", tag} else None
        except OutsideFile:
            await open_apart(found.file.close)
            headers["Content-Range"] = f"bytes */{found.size}"
            return Response(status_code=416, headers=headers)
        # Chrome does not know video/quicktime. Both kinds are so alike that Safari and Chrome play
        # MOV files under this name too.
        return FileAnswer(found, media_type="video/mp4", headers=headers, part=part)

    @router.get("/full")
    async def full(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        photo_id: PhotoId,
        accept: Annotated[str, Header()] = "",
        if_none_match: Annotated[str, Header()] = "",
    ) -> Response:
        """The photo in full size, in a form that this browser shows upright."""
        content_hash, kind = await run_in_threadpool(find_photo, photo_id)
        if kind is PhotoKind.MOVIE:
            raise problem(422, IS_A_MOVIE)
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
        found = await open_apart(partial(open_or_refuse, photo_id))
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
        return FileAnswer(found, media_type=shown, headers=headers)

    return router
