"""Where the photos were taken, for the map: photos near each other in circles, and town names.

Movies count as photos here. `movies` says how many of the photos are movies.

The map is the usual square picture of the world (Web Mercator). Places on it are fractions of its
width and height, from 0 to 1, so only this file has to know how it is drawn. The outlines of the
countries in web/src/map are prepared in the same way.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import BigInteger, ColumnElement, cast, func, or_, select, text, tuple_
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by
from sqlalchemy.orm import Session

from face.search import Position, follows
from face.shown import IS_MOVIE, IS_SHOWN, LISTED, ListedPhoto, listed_photos
from face.tables import Photo, Place

LARGEST_ZOOM = 13  # one step more makes the map twice as wide

# At a whole zoom, the map is 256 * 2^zoom pixels wide. Photos are counted in squares of 32 pixels,
# and the fullest squares then take those around them. A circle on the page is 56 pixels wide, so
# two of them never overlap.
SQUARES = 8  # beside each other at zoom 0
REACH = 2  # squares, which is 64 pixels

MOST_CIRCLES = 500  # a page never needs more, because it shows only a part of the map
MOST_TOWNS = 60

LAST_LATITUDE = 85.0511287798066  # here the map ends, so that it is a square

# A town is named from this zoom on, if this many people live there. A fixed number for each zoom
# keeps names from coming and going while someone moves the map.
TOWN_SIZES = {4: 2_000_000, 5: 700_000, 6: 250_000, 7: 100_000, 8: 40_000, 9: 12_000, 10: 3_000}
EVERY_TOWN = 11


@dataclass(frozen=True)
class Area:
    """A part of the map. `right` is more than 1 if it goes across the date line."""

    left: float
    top: float
    right: float
    bottom: float

    def holds(self, x: float, y: float) -> bool:
        return self.top <= y <= self.bottom and (x - self.left) % 1 <= self.right - self.left


@dataclass(frozen=True)
class Square:
    column: int
    row: int
    photos: int
    movies: int
    x: float  # the middle of its photos
    y: float
    newest: int
    taken_at: datetime | None  # of the newest
    place_id: int | None  # the most common one


@dataclass
class Group:
    """Photos that share a circle. The fullest square gives it its place and its name."""

    main: Square
    squares: list[Square] = field(default_factory=list[Square])


@dataclass(frozen=True)
class Circle:
    # Together with the zoom, these find its photos again.
    column: int
    row: int
    x: float
    y: float
    photos: int
    movies: int
    photo_id: int  # the first in the list of its photos
    town: str | None


@dataclass(frozen=True)
class TownName:
    id: int
    name: str
    x: float
    y: float


@dataclass(frozen=True)
class CirclePhotos:
    photos: list[ListedPhoto]
    has_more: bool
    total: int
    movies: int
    town: str | None
    # Of the fullest square, as in the circles of the map. None when no photo is left.
    column: int | None
    row: int | None


@dataclass(frozen=True)
class TownOnMap:
    id: int
    name: str
    photos: int
    movies: int
    area: Area


@dataclass(frozen=True)
class CountryOnMap:
    code: str
    photos: int
    movies: int
    area: Area
    towns: list[TownOnMap]


@dataclass(frozen=True)
class PlacesOnMap:
    photos: int  # with a location
    movies: int
    area: Area | None  # of all of them
    without_location: int
    movies_without_location: int
    without_town: int  # they are on the map, but in no country
    without_town_area: Area | None
    countries: list[CountryOnMap]  # those with the most photos first, and their towns too


def across() -> ColumnElement[float]:
    """The 180th meridian is both edges of the map, and here always the left one."""
    x = (Photo.longitude + 180) / 360
    return x - func.floor(x)


def down() -> ColumnElement[float]:
    latitude = func.least(func.greatest(Photo.latitude, -LAST_LATITUDE), LAST_LATITUDE)
    y = 0.5 - func.ln(func.tand(45 + latitude / 2)) / (2 * math.pi)
    return func.least(func.greatest(y, 0), 1)  # rounding can lead a tiny step too far


def project(latitude: float, longitude: float) -> tuple[float, float]:
    """The same for one place."""
    limited = max(-LAST_LATITUDE, min(LAST_LATITUDE, latitude))
    y = 0.5 - math.log(math.tan(math.radians(45 + limited / 2))) / (2 * math.pi)
    return (longitude + 180) / 360 % 1, y


def latitude_of(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp((0.5 - y) * 2 * math.pi))) - 90


def square_of(zoom: int) -> tuple[ColumnElement[int], ColumnElement[int]]:
    """The column and row of the square that a photo is in."""
    many = SQUARES * 2**zoom

    def number(fraction: ColumnElement[float]) -> ColumnElement[int]:
        return cast(func.least(func.floor(fraction * many), many - 1), BigInteger)

    return number(across()), number(down())


def squares(session: Session, zoom: int) -> list[Square]:
    """Of the whole world, so that a circle stays the same whichever part someone looks at."""
    column, row = square_of(zoom)
    newest_first = aggregate_order_by(Photo.id, Photo.taken_at.desc().nulls_last(), Photo.id.desc())
    rows = session.execute(
        select(
            column.label("column"),
            row.label("row"),
            func.count().label("photos"),
            func.count().filter(IS_MOVIE).label("movies"),
            func.avg(across()).label("x"),
            func.avg(down()).label("y"),
            func.array_agg(newest_first, type_=ARRAY(BigInteger))[1].label("newest"),
            func.max(Photo.taken_at).label("taken_at"),
            func.mode().within_group(Photo.place_id).label("place_id"),
        )
        .where(Photo.latitude.is_not(None), IS_SHOWN)
        .group_by(text("1"), text("2"))
    )
    return [Square(**found) for found in rows.mappings()]


def gather(found: Iterable[Square], zoom: int) -> list[Group]:
    """The fullest square takes those close to it, then the fullest one that is left, and so on."""
    many = SQUARES * 2**zoom
    left = {
        (square.column, square.row): square
        for square in sorted(found, key=lambda one: (-one.photos, one.column, one.row))
    }
    near = range(-REACH, REACH + 1)
    groups: list[Group] = []
    for place, main in list(left.items()):
        if place not in left:
            continue
        group = Group(main)
        # At the lowest zooms, the same square can be on both sides.
        for column in {(main.column + step) % many for step in near}:
            for row in range(main.row - REACH, main.row + REACH + 1):
                square = left.get((column, row))
                if square and distance(main, square) * many <= REACH:
                    group.squares.append(left.pop((column, row)))
        groups.append(group)
    return groups


def distance(one: Square, other: Square) -> float:
    right = abs(one.x - other.x)
    return math.hypot(min(right, 1 - right), one.y - other.y)


def place_in(group: Group) -> int | None:
    """Of the fullest square that has a town nearby."""
    by_size = sorted(group.squares, key=lambda square: (square is not group.main, -square.photos))
    return next((square.place_id for square in by_size if square.place_id is not None), None)


def newest_in(group: Group) -> int:
    def when(square: Square) -> tuple[bool, datetime, int]:
        return square.taken_at is not None, square.taken_at or datetime.min, square.newest

    return max(group.squares, key=when).newest


def circles(session: Session, zoom: int, area: Area) -> list[Circle]:
    """Those in a part of the map, the largest first."""
    groups = [
        group
        for group in gather(squares(session, zoom), zoom)
        if area.holds(group.main.x, group.main.y)
    ]
    sizes = {id(group): sum(square.photos for square in group.squares) for group in groups}
    groups.sort(key=lambda group: -sizes[id(group)])
    groups = groups[:MOST_CIRCLES]
    places = [place_in(group) for group in groups]
    names = {
        row.id: row.name
        for row in session.execute(select(Place.id, Place.name).where(Place.id.in_(set(places))))
    }
    return [
        Circle(
            column=group.main.column,
            row=group.main.row,
            x=group.main.x,
            y=group.main.y,
            photos=sizes[id(group)],
            movies=sum(square.movies for square in group.squares),
            photo_id=newest_in(group),
            town=names.get(place) if place is not None else None,
        )
        for group, place in zip(groups, places, strict=True)
    ]


def circle_photos(
    session: Session, zoom: int, column: int, row: int, after: Position | None, limit: int
) -> CirclePhotos:
    """A page of the photos in a circle, in the same order as search results.

    New photos can make another square the fullest one. The circle is then the one that this square
    now belongs to. Without any photos there, nothing is left to show.
    """
    group = next(
        (
            group
            for group in gather(squares(session, zoom), zoom)
            if any((square.column, square.row) == (column, row) for square in group.squares)
        ),
        None,
    )
    if group is None:
        return CirclePhotos(
            photos=[], has_more=False, total=0, movies=0, town=None, column=None, row=None
        )
    there = [(square.column, square.row) for square in group.squares]
    page = (
        select(*LISTED)
        .where(Photo.latitude.is_not(None), IS_SHOWN, tuple_(*square_of(zoom)).in_(there))
        .order_by(Photo.taken_at.desc().nulls_last(), Photo.id.desc())
        .limit(limit + 1)
    )
    if after is not None:
        page = page.where(follows(after))
    rows = session.execute(page).all()
    place = place_in(group)
    return CirclePhotos(
        photos=listed_photos(session, rows[:limit]),
        has_more=len(rows) > limit,
        total=sum(square.photos for square in group.squares),
        movies=sum(square.movies for square in group.squares),
        town=session.scalar(select(Place.name).where(Place.id == place)),
        column=group.main.column,
        row=group.main.row,
    )


def town_names(session: Session, zoom: int, area: Area) -> list[TownName]:
    """The largest towns in a part of the map. Further out, only large ones are named."""
    smallest = 0 if zoom >= EVERY_TOWN else TOWN_SIZES.get(zoom)
    if smallest is None:
        return []
    west, east = area.left * 360 - 180, area.right * 360 - 180
    between = Place.longitude.between(west, east)
    if east > 180:
        between = or_(between, Place.longitude <= east - 360)
    rows = session.execute(
        select(Place.id, Place.name, Place.latitude, Place.longitude)
        .where(
            Place.city_id.is_(None),
            Place.population >= smallest,
            Place.latitude.between(latitude_of(area.bottom), latitude_of(area.top)),
            between,
        )
        .order_by(Place.population.desc(), Place.id)
        .limit(MOST_TOWNS)
    )
    return [TownName(row.id, row.name, *project(row.latitude, row.longitude)) for row in rows]


@dataclass
class Extent:
    """How far some photos are spread, also counted from the other side of the world."""

    photos: int
    movies: int
    left: float
    right: float
    other_left: float
    other_right: float
    top: float
    bottom: float

    def area(self) -> Area:
        if self.other_right - self.other_left >= self.right - self.left:
            return Area(self.left, self.top, self.right, self.bottom)
        # The shorter way goes across the date line.
        left = self.other_left + 0.5
        turn = math.floor(left)
        return Area(left - turn, self.top, self.other_right + 0.5 - turn, self.bottom)


def together(extents: Sequence[Extent]) -> Extent:
    return Extent(
        photos=sum(one.photos for one in extents),
        movies=sum(one.movies for one in extents),
        left=min(one.left for one in extents),
        right=max(one.right for one in extents),
        other_left=min(one.other_left for one in extents),
        other_right=max(one.other_right for one in extents),
        top=min(one.top for one in extents),
        bottom=max(one.bottom for one in extents),
    )


def places_on_map(session: Session) -> PlacesOnMap:
    """All countries and towns with photos, and the part of the map where those are."""
    x, y = across(), down()
    other = x + 0.5 - func.floor(x + 0.5)
    spread = (
        select(
            Photo.place_id,
            func.count().label("photos"),
            func.count().filter(IS_MOVIE).label("movies"),
            func.min(x).label("left"),
            func.max(x).label("right"),
            func.min(other).label("other_left"),
            func.max(other).label("other_right"),
            func.min(y).label("top"),
            func.max(y).label("bottom"),
        )
        .where(Photo.latitude.is_not(None), IS_SHOWN)
        .group_by(Photo.place_id)
        .subquery()
    )
    nowhere: Extent | None = None
    towns: dict[str, list[tuple[int, str, Extent]]] = {}
    for row in session.execute(
        select(spread, Place.country_code, Place.name)
        .outerjoin(Place, Place.id == spread.c.place_id)
        .order_by(spread.c.photos.desc(), Place.name, Place.id)
    ).mappings():
        extent = Extent(**{name: row[name] for name in Extent.__dataclass_fields__})
        if row["place_id"] is None:
            nowhere = extent
        else:
            some = towns.setdefault(row["country_code"], [])
            some.append((row["place_id"], row["name"], extent))
    all_extents = [extent for some in towns.values() for _, _, extent in some]
    if nowhere:
        all_extents.append(nowhere)
    countries = [
        CountryOnMap(
            code=code,
            photos=whole.photos,
            movies=whole.movies,
            area=whole.area(),
            towns=[
                TownOnMap(id, name, extent.photos, extent.movies, extent.area())
                for id, name, extent in some
            ],
        )
        for code, some in towns.items()
        for whole in [together([extent for _, _, extent in some])]
    ]
    without_location, movies_without_location = session.execute(
        select(func.count(), func.count().filter(IS_MOVIE))
        .select_from(Photo)
        .where(Photo.latitude.is_(None), IS_SHOWN)
    ).one()
    return PlacesOnMap(
        photos=sum(extent.photos for extent in all_extents),
        movies=sum(extent.movies for extent in all_extents),
        area=together(all_extents).area() if all_extents else None,
        without_location=without_location,
        movies_without_location=movies_without_location,
        without_town=nowhere.photos if nowhere else 0,
        without_town_area=nowhere.area() if nowhere else None,
        countries=sorted(countries, key=lambda country: (-country.photos, country.code)),
    )
