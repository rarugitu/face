"""Finds photos and movies by who is in them, and when and where they were taken.

"Photo" here means both, as in the database.

Some photos cannot be judged: a photo without a date is neither inside nor outside a range of
dates. It is not a result, but the answer says how many such photos there are, and what to search
for to see them. So nothing is guessed, and nothing disappears silently.

Statistics are often outdated during a scan, and joins then become several times slower. So the
conditions here are written as something Postgres cannot turn into a join. Measure with 50,000
faces after changing one.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum
from itertools import product

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from face.shown import IS_MOVIE, IS_SHOWN, LISTED, ListedPhoto, listed_photos
from face.tables import Face, FacePerson, Person, Photo, PhotoKind, Place


class NoDate(StrEnum):
    NONE = "none"


class TimeOrder(StrEnum):
    """Which way the dates run. Photos without a date are last either way."""

    NEWEST = "newest"
    OLDEST = "oldest"


class NoTown(StrEnum):
    """Photos that no country or town can find."""

    NONE = "none"  # no coordinates
    NO_TOWN = "no_town"  # coordinates, but no town within 30 km, such as at sea


@dataclass(frozen=True)
class Search:
    """Everything is optional, and a photo has to fit all of it."""

    people: Sequence[int] = ()  # all of them are in the photo
    without: Sequence[int] = ()  # none of them is
    first_day: date | None = None
    last_day: date | None = None  # this whole day counts
    no_date: NoDate | None = None  # instead of the days
    country: str | None = None
    town: int | None = None
    no_town: NoTown | None = None  # instead of a country and town
    kind: PhotoKind | None = None  # only photos, or only movies
    order: TimeOrder = TimeOrder.NEWEST


@dataclass(frozen=True)
class Position:
    """Where a page ended. Still works after that photo was deleted."""

    taken_at: datetime | None
    photo_id: int


@dataclass(frozen=True)
class LeftOut:
    """Photos that may fit, but lack a date or town. Fits the search with these values instead."""

    date: NoDate | None  # None: as in the search
    place: NoTown | None
    photos: int  # with movies
    movies: int  # how many of them are movies


@dataclass(frozen=True)
class Found:
    photos: list[ListedPhoto]
    has_more: bool
    total: int
    movies: int  # how many of them are movies
    left_out: list[LeftOut]  # no photo is in two of them


@dataclass(frozen=True)
class TownChoice:
    id: int
    name: str
    photos: int


@dataclass(frozen=True)
class CountryChoice:
    code: str
    photos: int
    towns: list[TownChoice]


@dataclass(frozen=True)
class Choices:
    """Everything called photos includes the movies."""

    photos: int
    movies: int  # how many of them are movies
    first_day: date | None
    last_day: date | None
    without_date: int
    without_location: int
    without_town: int  # have coordinates
    countries: list[CountryChoice]  # those with the most photos first, and their towns too


def unknown_people(session: Session, people: Sequence[int]) -> list[int]:
    known = set(session.scalars(select(Person.id).where(Person.id.in_(people))))
    return [person for person in people if person not in known]


def find_town(session: Session, number: int) -> int | None:
    """None if it is not listed. A newer list can turn a town into a district of a city."""
    return session.scalar(select(func.coalesce(Place.city_id, Place.id)).where(Place.id == number))


def find(session: Session, search: Search, after: Position | None, limit: int) -> Found:
    """A page of photos. The newest come first, unless the search asks for the oldest.

    Photos without a date are at the end either way, because a missing date is not a guess.
    """
    people = and_(IS_SHOWN, *who(search))
    if search.kind:
        people = and_(people, Photo.kind == search.kind)
    dates, places = when(search), where(search)
    fits = and_(people, dates[None], places[None])
    page = (
        select(*LISTED)
        .where(fits)
        .order_by(*time_order(search.order))
        .limit(limit + 1)
    )
    if after is not None:
        page = page.where(follows(after, search.order))
    rows = session.execute(page).all()

    kinds = list(product(dates, places))  # the first is the search itself
    parts = [and_(dates[day], places[place]) for day, place in kinds]
    row = session.execute(
        select(
            *(func.count().filter(part) for part in parts),
            *(func.count().filter(part, IS_MOVIE) for part in parts),
        )
        .select_from(Photo)
        .where(people)
    ).one()
    counts, movies = row[: len(kinds)], row[len(kinds) :]
    return Found(
        photos=listed_photos(session, rows[:limit]),
        has_more=len(rows) > limit,
        total=counts[0],
        movies=movies[0],
        left_out=[
            LeftOut(day, place, count, some)
            for (day, place), count, some in list(zip(kinds, counts, movies, strict=True))[1:]
            if count
        ],
    )


def who(search: Search) -> list[ColumnElement[bool]]:
    def shows(person: int) -> ColumnElement[bool]:
        faces = (
            select(Face.photo_id)
            .join(FacePerson, FacePerson.face_id == Face.id)
            .where(FacePerson.person_id == person)
        )
        # "IS true" and "IS false" keep Postgres from making this a join.
        return Photo.id.in_(faces)

    return [
        *(shows(person).is_(True) for person in search.people),
        *(shows(person).is_(False) for person in search.without),
    ]


def when(search: Search) -> dict[NoDate | None, ColumnElement[bool]]:
    """What the date has to be. If there is a range, also which photos it cannot judge."""
    undated = Photo.taken_at.is_(None)
    if search.no_date:
        return {None: undated}
    # Dates have no time zone: a day is what the camera's clock showed.
    limits: list[ColumnElement[bool]] = []
    if search.first_day:
        limits.append(Photo.taken_at >= datetime.combine(search.first_day, time.min))
    if search.last_day:
        limits.append(Photo.taken_at <= datetime.combine(search.last_day, time.max))
    if not limits:
        return {None: true()}
    return {None: and_(*limits), NoDate.NONE: undated}


def where(search: Search) -> dict[NoTown | None, ColumnElement[bool]]:
    """What the place has to be, in the same way."""
    without: dict[NoTown, ColumnElement[bool]] = {
        NoTown.NONE: Photo.latitude.is_(None),
        NoTown.NO_TOWN: and_(Photo.latitude.is_not(None), Photo.place_id.is_(None)),
    }
    if search.no_town:
        return {None: without[search.no_town]}
    limits: list[ColumnElement[bool]] = []
    if search.country:
        country = select(Place.country_code).where(Place.id == Photo.place_id).scalar_subquery()
        limits.append(country == search.country)
    if search.town:
        limits.append(Photo.place_id == search.town)
    if not limits:
        return {None: true()}
    return {None: and_(*limits), **without}


def time_order(order: TimeOrder):
    """Newest first, or oldest first. The same moment keeps a stable order, by number."""
    if order is TimeOrder.OLDEST:
        return Photo.taken_at.asc().nulls_last(), Photo.id.asc()
    return Photo.taken_at.desc().nulls_last(), Photo.id.desc()


def follows(after: Position, order: TimeOrder = TimeOrder.NEWEST) -> ColumnElement[bool]:
    """Photos that come after this one in `order`. The default is what the map uses."""
    undated = Photo.taken_at.is_(None)
    if order is TimeOrder.OLDEST:
        if after.taken_at is None:
            return and_(undated, Photo.id > after.photo_id)
        same_moment = and_(Photo.taken_at == after.taken_at, Photo.id > after.photo_id)
        return or_(Photo.taken_at > after.taken_at, same_moment, undated)
    if after.taken_at is None:
        return and_(undated, Photo.id < after.photo_id)
    same_moment = and_(Photo.taken_at == after.taken_at, Photo.id < after.photo_id)
    return or_(Photo.taken_at < after.taken_at, same_moment, undated)


def choices(session: Session) -> Choices:
    """What there is to choose from: only dates and places that occur in the library."""
    totals = session.execute(
        select(
            func.count(),
            func.count().filter(IS_MOVIE),
            func.min(Photo.taken_at),
            func.max(Photo.taken_at),
            func.count().filter(Photo.taken_at.is_(None)),
            func.count().filter(Photo.latitude.is_(None)),
            func.count().filter(Photo.latitude.is_not(None), Photo.place_id.is_(None)),
        )
        .select_from(Photo)
        .where(IS_SHOWN)
    ).one()
    photos, movies, first, last, without_date, without_location, without_town = totals
    counted = (
        select(Photo.place_id, func.count().label("photos"))
        .where(Photo.place_id.is_not(None), IS_SHOWN)
        .group_by(Photo.place_id)
        .subquery()
    )
    towns: dict[str, list[TownChoice]] = {}
    for row in session.execute(
        select(Place.country_code, Place.id, Place.name, counted.c.photos)
        .join(counted, counted.c.place_id == Place.id)
        .order_by(counted.c.photos.desc(), Place.name, Place.id)
    ):
        towns.setdefault(row.country_code, []).append(TownChoice(row.id, row.name, row.photos))
    countries = [
        CountryChoice(code, sum(town.photos for town in some), some) for code, some in towns.items()
    ]
    return Choices(
        photos=photos,
        movies=movies,
        first_day=first.date() if first else None,
        last_day=last.date() if last else None,
        without_date=without_date,
        without_location=without_location,
        without_town=without_town,
        countries=sorted(countries, key=lambda country: (-country.photos, country.code)),
    )
