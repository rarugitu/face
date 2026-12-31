"""Turns coordinates into a town, with a list that is part of the app. See geonames/LICENCE.txt."""

import gzip
import logging
import math
from pathlib import Path
from typing import cast

import psycopg
from sqlalchemy import (
    ColumnElement,
    Connection,
    Engine,
    ScalarSelect,
    func,
    literal,
    select,
    text,
    update,
)
from sqlalchemy.orm import InstrumentedAttribute

from face.tables import Photo, Place

log = logging.getLogger("face.places")

TOWNS = Path(__file__).parent / "geonames" / "towns.tsv.gz"  # made by tools/shorten_geonames.py

# Far enough for national parks, where towns are rare. Photos taken further out at sea get no town.
MAX_DISTANCE_KM = 30
EARTH_RADIUS_KM = 6371

type Degrees = ColumnElement[float] | InstrumentedAttribute[float | None]


def nearest(latitude: Degrees, longitude: Degrees) -> ScalarSelect[int]:
    # The haversine formula, without its last steps. It is correct at the poles and at the 180th
    # meridian, and only the latitude is needed to rule out most towns with the index.
    closeness = func.power(func.sind((Place.latitude - latitude) / 2), 2) + func.cosd(
        latitude
    ) * func.cosd(Place.latitude) * func.power(func.sind((Place.longitude - longitude) / 2), 2)
    angle = MAX_DISTANCE_KM / EARTH_RADIUS_KM
    degrees = math.degrees(angle)
    return (
        select(func.coalesce(Place.city_id, Place.id))
        .where(
            Place.latitude.between(latitude - degrees, latitude + degrees),
            closeness <= math.sin(angle / 2) ** 2,
        )
        .order_by(closeness, Place.id)
        .limit(1)
        .scalar_subquery()
    )


def find_place(connection: Connection, latitude: float, longitude: float) -> int | None:
    """The number of the nearest town in `places`, for `photos.place_id`. None if all are far."""
    return connection.scalar(select(nearest(literal(latitude), literal(longitude))))


def load(engine: Engine, towns: Path = TOWNS) -> None:
    """Makes `places` equal to the list. If that changes anything, looks up all photos again."""
    with engine.begin() as connection:
        connection.execute(text("CREATE TEMPORARY TABLE listed (LIKE places) ON COMMIT DROP"))
        driver = cast("psycopg.Connection", connection.connection.driver_connection)
        with driver.cursor() as cursor:
            columns = "id, name, country_code, latitude, longitude, city_id, population"
            with cursor.copy(f"COPY listed ({columns}) FROM STDIN (NULL '')") as copy:
                copy.write(gzip.decompress(towns.read_bytes()))
        connection.execute(text("ANALYZE listed"))
        changed = connection.execute(
            text(
                f"INSERT INTO places ({columns}) SELECT {columns} FROM listed"  # noqa: S608
                " ON CONFLICT (id) DO UPDATE SET name = excluded.name,"
                " country_code = excluded.country_code, latitude = excluded.latitude,"
                " longitude = excluded.longitude, city_id = excluded.city_id,"
                " population = excluded.population"
                " WHERE (places.*) IS DISTINCT FROM (excluded.*)"
            )
        ).rowcount
        # Photos in a town that is no longer listed have no place for a moment.
        removed = connection.execute(
            text("DELETE FROM places WHERE NOT EXISTS (SELECT FROM listed WHERE id = places.id)")
        ).rowcount
        if not changed and not removed:
            return
        connection.execute(text("ANALYZE places"))
        place = nearest(Photo.latitude, Photo.longitude)
        photos = connection.execute(
            update(Photo)
            .where(Photo.latitude.is_not(None), Photo.place_id.is_distinct_from(place))
            .values(place_id=place)
        ).rowcount
    log.info("Places: %d new or changed, %d removed, %d photos moved", changed, removed, photos)
