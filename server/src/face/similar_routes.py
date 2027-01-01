"""Searching with an example: a face in the library, or a photo from outside it (F3).

The search from a face is a web address, like every other search. The one with a photo from outside
is not: nothing about that photo may end up in an address, a log or the database.
"""

import asyncio
import math
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.requests import ClientDisconnect

from face import matching, photos, similar
from face.example_photo import ExampleFace, ExamplePhoto, LookedAt, PersonLeft, find_faces
from face.ids import LARGEST_ID, Id
from face.photo_routes import LONGEST_PAGE
from face.photos import SkippedPhoto, SkipReason
from face.search_routes import SearchProblem, refuse
from face.similar import FoundSimilar, KnownPerson, Position, SimilarPhoto

LONGEST_VECTOR = 2048  # much more than any face model needs

STATUS = {
    SkipReason.TOO_LARGE: 413,
    SkipReason.UNSUPPORTED: 415,
    SkipReason.DAMAGED: 422,
}


class SimilarQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    after: str | None = None  # `next` of the page before
    limit: Annotated[int, Field(ge=1, le=LONGEST_PAGE)] = 60


class FaceQuery(SimilarQuery):
    face: Id


class VectorQuery(SimilarQuery):
    """The browser got both from `POST /api/search/example`."""

    model: Annotated[str, Field(max_length=200)]
    vector: Annotated[
        list[Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)]],
        Field(min_length=1, max_length=LONGEST_VECTOR),
    ]


class SimilarPage(BaseModel):
    photos: list[SimilarPhoto]
    next: str | None  # empty on the last page
    total: int  # on all pages together, with movies
    movies: int  # how many of them are movies
    ruled_out: int  # photos left out because someone said that they show someone else
    ruled_out_movies: int


class SimilarToFace(SimilarPage):
    photo_id: int  # the photo that the example is in
    # When it can be seen there, if that is a movie.
    seen_from_ms: int | None
    seen_at_ms: int | None
    seen_to_ms: int | None


class NamedFace(ExampleFace):
    person: KnownPerson | None  # who the software takes it for, if it is sure and has a name


class NamedPhoto(LookedAt):
    faces: list[NamedFace]


def write_position(position: Position | None) -> str | None:
    return f"{position.similarity!r}_{position.photo_id}" if position else None


def read_position(after: str | None) -> Position | None:
    if after is None:
        return None
    similarity, _, number = after.rpartition("_")
    try:
        position = Position(float(similarity), int(number))
    except ValueError:
        raise refuse(422, SearchProblem.WRONG_PAGE) from None
    if not math.isfinite(position.similarity) or not 0 < position.photo_id <= LARGEST_ID:
        raise refuse(422, SearchProblem.WRONG_PAGE)
    return position


def similar_routes(engine: Engine, models: Path | None) -> APIRouter:
    router = APIRouter(prefix="/api/search")
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")
    # A large photo can take 2 GB of memory. Those who wait hold no thread, and their photo is
    # still in their browser.
    one_at_a_time = asyncio.Lock()

    def describe(found: FoundSimilar) -> SimilarPage:
        return SimilarPage(
            photos=found.photos,
            next=write_position(found.end),
            total=found.total,
            movies=found.movies,
            ruled_out=found.ruled_out,
            ruled_out_movies=found.ruled_out_movies,
        )

    def add_names(photo: ExamplePhoto) -> NamedPhoto:
        with Session(snapshot) as session:
            people = similar.name_faces(session, photo.model, [face.vector for face in photo.faces])
        # Without checking everything again. That would also decode the preview a second time.
        return NamedPhoto.model_construct(
            **{name: getattr(photo, name) for name in LookedAt.model_fields},
            faces=[
                NamedFace.model_construct(**dict(face), person=person)
                for face, person in zip(photo.faces, people, strict=True)
            ],
        )

    @router.get("/similar")
    def similar_to_face(query: Annotated[FaceQuery, Query()]) -> SimilarToFace:  # pyright: ignore[reportUnusedFunction]
        after = read_position(query.after)
        with Session(snapshot) as session:
            face = similar.find_face(session, query.face)
            if face is None:
                raise refuse(404, SearchProblem.UNKNOWN_FACE)
            if face.vector is None:
                raise refuse(409, SearchProblem.FACE_NOT_READY)
            found = similar.find_similar(session, face.vector, face, after, query.limit)
        return SimilarToFace(
            **dict(describe(found)),
            photo_id=face.photo_id,
            seen_from_ms=face.seen_from_ms,
            seen_at_ms=face.seen_at_ms,
            seen_to_ms=face.seen_to_ms,
        )

    @router.post("/similar")
    def similar_to_vector(query: VectorQuery, response: Response) -> SimilarPage:  # pyright: ignore[reportUnusedFunction]
        """Changes nothing. It is a POST because the vector must not be in an address."""
        response.headers["Cache-Control"] = "no-store"
        after = read_position(query.after)
        if query.model != matching.RULES.model:  # the app was updated since then
            raise refuse(409, SearchProblem.OTHER_MODEL)
        with Session(snapshot) as session:
            if not similar.is_direction(query.vector) or similar.has_other_size(
                session, query.vector
            ):
                raise refuse(422, SearchProblem.NOT_A_FACE)
            found = similar.find_similar(session, query.vector, None, after, query.limit)
        return describe(found)

    @router.post("/example", response_model=NamedPhoto)
    async def faces_in_example(request: Request, response: Response) -> NamedPhoto | Response:  # pyright: ignore[reportUnusedFunction]
        """Takes one photo, as the plain body of the request, and forgets it again."""
        response.headers["Cache-Control"] = "no-store"
        if models is None:
            raise HTTPException(503, "no face models")
        if int(request.headers.get("content-length") or 0) > photos.MAX_BYTES:
            raise HTTPException(413, SkipReason.TOO_LARGE.value)
        try:
            async with one_at_a_time:
                photo = await find_faces(request, models)
                # Only now, so that nothing holds a connection to the database during the wait.
                return await run_in_threadpool(add_names, photo)
        except PersonLeft, ClientDisconnect:
            return Response(status_code=204)  # nobody is there to read it
        except SkippedPhoto as skipped:
            raise HTTPException(STATUS.get(skipped.reason, 503), skipped.reason.value) from skipped

    return router
