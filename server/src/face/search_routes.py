"""Searching. A search is a web address, so everything about it is in the query."""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from face import search
from face.ids import LARGEST_ID, Id
from face.photo_routes import LONGEST_PAGE
from face.search import Choices, LeftOut, NoDate, NoTown, Position, Search, TimeOrder
from face.shown import ListedPhoto
from face.tables import PhotoKind

MOST_PEOPLE = 50

People = Annotated[list[Id], Field(max_length=MOST_PEOPLE)]


class SearchQuery(BaseModel):
    """Refuses names it does not know. Ignoring one would show photos that do not fit."""

    model_config = ConfigDict(extra="forbid")

    people: People = Field(default=[], alias="with")
    without: People = []
    first_day: date | None = Field(default=None, alias="from")
    last_day: date | None = Field(default=None, alias="to")
    no_date: NoDate | None = Field(default=None, alias="date")
    country: Annotated[str, Field(pattern="^[A-Z]{2}$")] | None = None
    town: Id | None = None
    no_town: NoTown | None = Field(default=None, alias="place")
    kind: PhotoKind | None = None  # without it, both
    order: TimeOrder = TimeOrder.NEWEST  # without it, the newest first
    after: str | None = None  # `next` of the page before, for this order
    limit: Annotated[int, Field(ge=1, le=LONGEST_PAGE)] = 60


class SearchProblem(StrEnum):
    """Why a search has no answer, which is not the same as finding nothing."""

    UNKNOWN_PEOPLE = "unknown_people"  # deleted, merged into someone else, or regrouped
    UNKNOWN_TOWN = "unknown_town"
    WITH_AND_WITHOUT = "with_and_without"  # the same person
    DATES_REVERSED = "dates_reversed"
    DATE_AND_NO_DATE = "date_and_no_date"
    PLACE_AND_NO_PLACE = "place_and_no_place"
    WRONG_PAGE = "wrong_page"
    # Only when searching with an example.
    UNKNOWN_FACE = "unknown_face"  # deleted with its photo
    FACE_NOT_READY = "face_not_ready"  # the scanner has not seen it with the current model
    OTHER_MODEL = "other_model"  # the vector comes from before an update
    NOT_A_FACE = "not_a_face"  # no face model makes such a vector


class SearchPage(BaseModel):
    photos: list[ListedPhoto]
    next: str | None  # empty on the last page
    total: int  # on all pages together, with movies
    movies: int  # how many of them are movies
    left_out: list[LeftOut]


def refuse(status: int, problem: SearchProblem, people: list[int] | None = None) -> HTTPException:
    return HTTPException(status, {"problem": problem, "people": people or []})


def write_position(photo: ListedPhoto) -> str:
    return f"{photo.taken_at.isoformat() if photo.taken_at else 'none'}_{photo.id}"


def read_position(after: str) -> Position:
    moment, _, number = after.rpartition("_")
    try:
        taken_at = None if moment == "none" else datetime.fromisoformat(moment)
        photo_id = int(number)
    except ValueError:
        raise refuse(422, SearchProblem.WRONG_PAGE) from None
    if (taken_at and taken_at.tzinfo) or not 0 < photo_id <= LARGEST_ID:
        raise refuse(422, SearchProblem.WRONG_PAGE)
    return Position(taken_at, photo_id)


def check(query: SearchQuery) -> None:
    """Refuses a search that contradicts itself."""
    if both := sorted(set(query.people) & set(query.without)):
        raise refuse(422, SearchProblem.WITH_AND_WITHOUT, both)
    if query.no_date and (query.first_day or query.last_day):
        raise refuse(422, SearchProblem.DATE_AND_NO_DATE)
    if query.first_day and query.last_day and query.first_day > query.last_day:
        raise refuse(422, SearchProblem.DATES_REVERSED)
    if query.no_town and (query.country or query.town):
        raise refuse(422, SearchProblem.PLACE_AND_NO_PLACE)


def search_routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/search")
    # Everything in one answer comes from the same moment, even while a scan adds photos.
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")

    @router.get("")
    def find(query: Annotated[SearchQuery, Query()]) -> SearchPage:  # pyright: ignore[reportUnusedFunction]
        check(query)
        after = read_position(query.after) if query.after is not None else None
        people = list(dict.fromkeys(query.people))
        without = list(dict.fromkeys(query.without))
        with Session(snapshot) as session:
            if unknown := search.unknown_people(session, [*people, *without]):
                raise refuse(404, SearchProblem.UNKNOWN_PEOPLE, unknown)
            town = search.find_town(session, query.town) if query.town else None
            if query.town and town is None:
                raise refuse(404, SearchProblem.UNKNOWN_TOWN)
            wanted = Search(
                people=people,
                without=without,
                first_day=query.first_day,
                last_day=query.last_day,
                no_date=query.no_date,
                country=query.country,
                town=town,
                no_town=query.no_town,
                kind=query.kind,
                order=query.order,
            )
            found = search.find(session, wanted, after, query.limit)
        return SearchPage(
            photos=found.photos,
            next=write_position(found.photos[-1]) if found.has_more else None,
            total=found.total,
            movies=found.movies,
            left_out=found.left_out,
        )

    @router.get("/choices")
    def choices() -> Choices:  # pyright: ignore[reportUnusedFunction]
        with Session(snapshot) as session:
            return search.choices(session)

    return router
