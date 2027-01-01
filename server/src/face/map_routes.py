"""The map on the page "Location". See world_map.py for how places on it are written.

The part of the map that someone looks at can be their home. So it is only ever in the address of
these requests, which neither the browser nor our logs keep.
"""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from face import world_map
from face.photo_routes import LONGEST_PAGE
from face.search_routes import read_position, write_position
from face.shown import ListedPhoto
from face.world_map import LARGEST_ZOOM, SQUARES, Area, Circle, PlacesOnMap, TownName

Zoom = Annotated[int, Field(ge=0, le=LARGEST_ZOOM)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Number = Annotated[int, Field(ge=0, lt=SQUARES * 2**LARGEST_ZOOM)]


class PartQuery(BaseModel):
    """A part of the map. Across the date line, `right` goes on after 1."""

    model_config = ConfigDict(extra="forbid")

    zoom: Zoom
    left: Fraction
    top: Fraction
    right: Annotated[float, Field(ge=0, le=2)]
    bottom: Fraction

    @model_validator(mode="after")
    def is_a_part(self) -> PartQuery:
        if not (self.left < self.right <= self.left + 1 and self.top < self.bottom):
            raise ValueError("not a part of the map")
        return self


class MapPart(BaseModel):
    circles: list[Circle]
    towns: list[TownName]


class CirclePage(BaseModel):
    photos: list[ListedPhoto]
    next: str | None  # empty on the last page
    total: int  # on all pages together, with movies
    movies: int  # how many of them are movies
    town: str | None
    # Which circle on the map it is. Any square in it finds its photos.
    column: int | None
    row: int | None


def map_routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/map")
    # Everything in one answer comes from the same moment, even while a scan adds photos.
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")

    @router.get("")
    def part(query: Annotated[PartQuery, Query()]) -> MapPart:  # pyright: ignore[reportUnusedFunction]
        area = Area(query.left, query.top, query.right, query.bottom)
        with Session(snapshot) as session:
            return MapPart(
                circles=world_map.circles(session, query.zoom, area),
                towns=world_map.town_names(session, query.zoom, area),
            )

    @router.get("/photos")
    def photos(  # pyright: ignore[reportUnusedFunction]
        zoom: Annotated[Zoom, Query()],
        column: Annotated[Number, Query()],
        row: Annotated[Number, Query()],
        after: str | None = None,
        limit: Annotated[int, Query(ge=1, le=LONGEST_PAGE)] = 60,
    ) -> CirclePage:
        position = read_position(after) if after is not None else None
        with Session(snapshot) as session:
            found = world_map.circle_photos(session, zoom, column, row, position, limit)
        return CirclePage(
            photos=found.photos,
            next=write_position(found.photos[-1]) if found.has_more else None,
            total=found.total,
            movies=found.movies,
            town=found.town,
            column=found.column,
            row=found.row,
        )

    @router.get("/places")
    def places() -> PlacesOnMap:  # pyright: ignore[reportUnusedFunction]
        with Session(snapshot) as session:
            return world_map.places_on_map(session)

    return router
