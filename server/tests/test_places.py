"""F5: turning coordinates into a town and country, without a network."""

import gzip
from pathlib import Path

import pytest
import shorten_geonames
from sqlalchemy import Connection, Engine, select, text

from face import places
from face.tables import Place

# number, name, country, latitude, longitude, number of its city, people. All made up.
FIRST_LIST = [
    "1\tHarbour\tAA\t10.0\t20.0\t\t500",
    "2\tHarbour Old Town\tAA\t10.0\t20.05\t1\t500",
    "3\tInland\tAA\t10.0\t20.4\t\t500",
    "4\tDate Line\tBB\t-16.8\t-179.95\t\t500",
    "5\tNorth Camp\tCC\t89.95\t0.0\t\t500",
    "6\tSouth Camp\tCC\t-89.95\t0.0\t\t500",
]


def load(engine: Engine, folder: Path, lines: list[str]) -> None:
    file = folder / "towns.tsv.gz"
    file.write_bytes(gzip.compress("".join(line + "\n" for line in lines).encode()))
    places.load(engine, file)


def add_photo(connection: Connection, number: int, latitude: float | None, longitude: float | None):
    connection.execute(
        text(
            "INSERT INTO photos (id, content_hash, width, height, latitude, longitude)"
            " OVERRIDING SYSTEM VALUE VALUES (:id, sha256(:hash), 1, 1, :latitude, :longitude)"
        ),
        {
            "id": number,
            "hash": str(number).encode(),
            "latitude": latitude,
            "longitude": longitude,
        },
    )


def places_of_photos(engine: Engine) -> dict[int, int | None]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT id, place_id FROM photos"))
        return {row.id: row.place_id for row in rows}


@pytest.mark.parametrize(
    ("latitude", "longitude", "expected"),
    [
        (10.01, 20.01, 1),
        (10.0, 20.06, 1),  # nearest to the district, which belongs to the city
        (10.0, 20.3, 3),
        (10.26, 20.0, 1),  # 29 km away
        (10.28, 20.0, None),  # 31 km away
        (0.0, -30.0, None),  # at sea
        (-16.8, 179.95, 4),  # on the other side of the 180th meridian
        (-16.8, 180.0, 4),
        (90.0, 120.0, 5),
        (89.95, 180.0, 5),  # on the other side of the pole
        (-90.0, 0.0, 6),
    ],
)
def test_finds_the_nearest_town(
    engine: Engine, tmp_path: Path, latitude: float, longitude: float, expected: int | None
):
    load(engine, tmp_path, FIRST_LIST)
    with engine.connect() as connection:
        assert places.find_place(connection, latitude, longitude) == expected


def test_photos_that_were_already_there_get_a_place(engine: Engine, tmp_path: Path):
    with engine.begin() as connection:
        add_photo(connection, 1, 10.0, 20.0)
        add_photo(connection, 2, 0.0, -30.0)
        add_photo(connection, 3, None, None)
    load(engine, tmp_path, FIRST_LIST)
    assert places_of_photos(engine) == {1: 1, 2: None, 3: None}


def test_a_newer_list_keeps_every_photo_in_a_listed_town(engine: Engine, tmp_path: Path):
    load(engine, tmp_path, FIRST_LIST)
    with engine.begin() as connection:
        for number, longitude in enumerate([20.0, 20.4], start=1):
            add_photo(connection, number, 10.0, longitude)
            place = places.find_place(connection, 10.0, longitude)
            connection.execute(
                text("UPDATE photos SET place_id = :place WHERE id = :id"),
                {"place": place, "id": number},
            )
    assert places_of_photos(engine) == {1: 1, 2: 3}

    # The city is gone, its district is now a town, and another town has a new name.
    load(
        engine,
        tmp_path,
        ["2\tOld Town\tAA\t10.0\t20.05\t\t9", "3\tInland City\tAA\t10.0\t20.4\t\t0"],
    )

    assert places_of_photos(engine) == {1: 2, 2: 3}
    with engine.connect() as connection:
        towns = connection.execute(select(Place.name, Place.population).order_by(Place.id)).all()
    assert [tuple(town) for town in towns] == [("Old Town", 9), ("Inland City", 0)]


def test_loading_the_same_list_again_changes_nothing(engine: Engine, tmp_path: Path):
    def versions() -> list[str]:
        with engine.connect() as connection:
            return list(connection.scalars(text("SELECT xmin::text FROM places ORDER BY id")))

    load(engine, tmp_path, FIRST_LIST)
    before = versions()
    load(engine, tmp_path, FIRST_LIST)
    assert versions() == before


def test_the_list_in_the_app(engine: Engine):
    places.load(engine)
    expected = {
        (50.0617, 19.9373): ("Kraków", "PL"),
        (48.8584, 2.2945): ("Paris", "FR"),  # listed as "Paris 16 Passy"
        (52.535, 13.2): ("Berlin", "DE"),  # in a district far from the centre
        (48.8049, 2.1204): ("Versailles", "FR"),
        (78.22, 15.64): ("Longyearbyen", "SJ"),
        (55.6, 18.5): None,  # in the Baltic Sea
        (35.0, -40.0): None,  # in the Atlantic Ocean
    }
    with engine.connect() as connection:
        for (latitude, longitude), town in expected.items():
            number = places.find_place(connection, latitude, longitude)
            place = connection.execute(
                select(Place.name, Place.country_code).where(Place.id == number)
            ).one_or_none()
            assert (tuple(place) if place else None) == town


def geonames_line(
    number: int, name: str, longitude: float, kind: str, population: int, country: str = "AA"
) -> str:
    columns = [""] * 19
    columns[0], columns[1], columns[4], columns[5] = str(number), name, "10.00004", str(longitude)
    columns[7], columns[8], columns[14] = kind, country, str(population)
    return "\t".join(columns) + "\n"


def test_shortening_the_geonames_file():
    shortened = shorten_geonames.shorten(
        [
            geonames_line(9, "Other Country", 20.02, "PPL", 500, country="BB"),
            geonames_line(1, "Large City", 20.0, "PPL", 1_000_000),  # about 8 km to its edge
            geonames_line(2, "District", 20.09, "PPLX", 0),  # just outside, but surely a district
            geonames_line(3, "Listed as a Town", 20.05, "PPL", 90_000),
            geonames_line(4, "Seat of a Region", 20.05, "PPLA2", 90_000),
            geonames_line(5, "Village", 20.1, "PPL", 600),
            geonames_line(6, "Abandoned", 20.2, "PPLQ", 0),
            geonames_line(7, "District of an Unknown City", 40.0, "PPLX", 5000),
        ]
    )
    assert shortened.splitlines() == [
        "1\tLarge City\tAA\t10.0000\t20.0000\t\t1000000",
        "2\tDistrict\tAA\t10.0000\t20.0900\t1\t0",
        "3\tListed as a Town\tAA\t10.0000\t20.0500\t1\t90000",
        "4\tSeat of a Region\tAA\t10.0000\t20.0500\t\t90000",
        "5\tVillage\tAA\t10.0000\t20.1000\t\t600",
        "9\tOther Country\tBB\t10.0000\t20.0200\t\t500",
    ]
