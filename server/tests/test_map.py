"""F7: the photos on a map. All photos here are only rows in the database."""

import random
import time
from datetime import datetime
from typing import Any

import pytest
from conftest import settings_for
from family import join, make_owner
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from face import places
from face.app import create_app
from face.world_map import LARGEST_ZOOM, latitude_of, project

KRAKOW = (50.0614, 19.9366)
LISBON = (38.7169, -9.1399)
WHOLE = {"left": 0, "top": 0, "right": 1, "bottom": 1}


class Library:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.app = create_app(settings_for(engine.url.render_as_string(hide_password=False)))
        self.client = make_owner(self.app)
        self.add_town(1, "Kraków", "PL", KRAKOW, 755_000)
        self.add_town(2, "Lisbon", "PT", LISBON, 518_000)

    def add_town(
        self,
        number: int,
        name: str,
        country: str,
        where: tuple[float, float],
        people: int,
        city: int | None = None,
    ) -> None:
        self.run(
            "INSERT INTO places VALUES (:id, :name, :country, :lat, :long, :city, :people)",
            id=number,
            name=name,
            country=country,
            lat=where[0],
            long=where[1],
            city=city,
            people=people,
        )

    def run(self, statement: str, **values: object) -> Any:
        with self.engine.begin() as connection:
            result = connection.execute(text(statement), values)
            return result.scalar() if result.returns_rows else None

    def photo(
        self, where: tuple[float, float] | None, day: int | None = 1, town: int | None = None
    ) -> int:
        with self.engine.begin() as connection:
            if where and town is None:
                town = places.find_place(connection, *where)
        latitude, longitude = where or (None, None)
        return self.run(
            "INSERT INTO photos (content_hash, width, height, taken_at, latitude, longitude,"
            " place_id) VALUES (sha256(gen_random_uuid()::text::bytea), 1, 1, :taken,"
            " :latitude, :longitude, :place) RETURNING id",
            taken=datetime(2023, 7, day) if day else None,
            latitude=latitude,
            longitude=longitude,
            place=town,
        )

    def get(self, address: str, **params: object) -> Any:
        answer = self.client.get(address, params=params)  # pyright: ignore[reportArgumentType]
        assert answer.status_code == 200, answer.text
        return answer.json()

    def circles(self, zoom: int, **part: float) -> list[dict[str, Any]]:
        return self.get("/api/map", zoom=zoom, **(WHOLE | part))["circles"]

    def names(self, zoom: int, **part: float) -> list[str]:
        towns = self.get("/api/map", zoom=zoom, **(WHOLE | part))["towns"]
        return [town["name"] for town in towns]

    def inside(self, zoom: int, circle: dict[str, Any], **page: object) -> dict[str, Any]:
        place = {"column": circle["column"], "row": circle["row"]}
        return self.get("/api/map/photos", zoom=zoom, **place, **page)


@pytest.fixture
def library(engine: Engine) -> Library:
    return Library(engine)


def ids(page: dict[str, Any]) -> list[int]:
    return [photo["id"] for photo in page["photos"]]


# Circles


def test_photos_near_each_other_share_a_circle(library: Library):
    first = library.photo(KRAKOW, day=1)
    last = library.photo((50.07, 19.95), day=9)
    undated = library.photo(KRAKOW, day=None)
    library.photo(LISBON)
    krakow, lisbon = library.circles(3)
    assert (krakow["photos"], krakow["town"]) == (3, "Kraków")
    assert (lisbon["photos"], lisbon["town"]) == (1, "Lisbon")
    assert krakow["photo_id"] == last, "the picture is the first photo in the list"
    x, y = project(*KRAKOW)
    assert krakow["x"] == pytest.approx(x, abs=0.001)
    assert krakow["y"] == pytest.approx(y, abs=0.001)

    page = library.inside(3, krakow)
    assert ids(page) == [last, first, undated]
    assert (page["total"], page["town"], page["next"]) == (3, "Kraków", None)


def test_circles_split_when_zooming_in(library: Library):
    for where in [KRAKOW, KRAKOW, (50.3, 19.9), (52.2, 21.0)]:
        library.photo(where)
    counts = {zoom: [one["photos"] for one in library.circles(zoom)] for zoom in (0, 4, 7, 10)}
    assert counts == {0: [4], 4: [4], 7: [3, 1], 10: [2, 1, 1]}


@pytest.mark.parametrize("zoom", [0, 2, 5, 9, LARGEST_ZOOM])
def test_circles_never_overlap_and_hold_every_photo_once(library: Library, zoom: int):
    chance = random.Random(zoom)  # not a secret
    all_ids = {
        library.photo((chance.gauss(50, 0.5), chance.gauss(20, 0.5)), day=None) for _ in range(60)
    } | {library.photo((chance.uniform(-90, 90), chance.uniform(-180, 180))) for _ in range(60)}
    circles = library.circles(zoom)
    size = 256 * 2**zoom  # pixels
    for index, one in enumerate(circles):
        for other in circles[:index]:
            right = abs(one["x"] - other["x"])
            away = max(min(right, 1 - right), abs(one["y"] - other["y"])) * size
            assert away > 64 / 2**0.5, "a circle is 56 pixels wide"
    found = [photo for circle in circles for photo in ids(library.inside(zoom, circle, limit=200))]
    assert sorted(found) == sorted(all_ids)
    assert sum(circle["photos"] for circle in circles) == len(all_ids)


def test_a_circle_across_the_date_line(library: Library):
    """Fiji is on both sides of it."""
    east, west = library.photo((-16.8, 179.97), day=2), library.photo((-16.8, -179.97))
    edges = [library.photo((-16.8, 180.0), day=4), library.photo((-16.8, -180.0), day=3)]
    [circle] = library.circles(5)
    assert ids(library.inside(5, circle)) == [*edges, east, west]
    assert len(library.circles(5, left=0.9, right=1.1)) == 1
    assert library.circles(5, left=0.1, right=0.9) == []
    # Seen from close by, they are apart, and a part across the line shows all of them.
    parts = library.circles(13, left=0.99, right=1.01)
    assert [circle["photos"] for circle in parts] == [2, 1, 1]


def test_strange_places_break_nothing(library: Library):
    for where in [(90.0, 0.0), (-90.0, 180.0), (0.0, 0.0), (85.06, -180.0)]:
        library.photo(where)
    for zoom in range(LARGEST_ZOOM + 1):
        assert sum(circle["photos"] for circle in library.circles(zoom)) == 4
    assert library.circles(LARGEST_ZOOM)[0]["town"] is None


def test_only_the_visible_part_and_only_photos_with_a_location(library: Library):
    library.photo(None)
    library.photo(KRAKOW)
    library.photo(LISBON)
    x, y = project(*LISBON)
    around = {"left": x - 0.01, "right": x + 0.01, "top": y - 0.01, "bottom": y + 0.01}
    assert [circle["town"] for circle in library.circles(6, **around)] == ["Lisbon"]
    assert len(library.circles(6)) == 2


def test_pages_of_a_circle(library: Library):
    photos = [library.photo(KRAKOW, day=day) for day in (1, 1, 2, 3)] + [
        library.photo(KRAKOW, day=None)
    ]
    [circle] = library.circles(8)
    seen: list[int] = []
    after: str | None = None
    for _ in range(3):
        page = library.inside(8, circle, limit=2, **({"after": after} if after else {}))
        assert page["total"] == 5
        seen += ids(page)
        after = page["next"]
    assert after is None
    assert seen == [photos[3], photos[2], photos[1], photos[0], photos[4]]


def test_the_spot_of_a_photo_leads_to_its_circle(library: Library):
    """The page of a photo only knows the spot, see web/src/parts/PhotoFacts.tsx."""
    photo = library.photo((50.0750, 19.9366))  # north of most others, and in another square
    for _ in range(3):
        library.photo(KRAKOW)
    library.photo(LISBON)
    spot = library.get(f"/api/photos/{photo}")["spot"]
    zoom = 11
    many = 8 * 2**zoom
    asked = {"column": int(spot["x"] * many), "row": int(spot["y"] * many)}
    page = library.inside(zoom, asked)
    [circle] = [one for one in library.circles(zoom) if one["town"] == "Kraków"]
    assert photo in ids(page)
    assert (page["column"], page["row"]) == (circle["column"], circle["row"])
    assert asked["row"] != circle["row"]


def test_a_circle_is_found_again_after_the_library_has_changed(library: Library):
    alone = library.photo(KRAKOW)
    [circle] = library.circles(8)
    near = (50.0614, 20.05)  # in another square, which is now the fullest one
    more = [library.photo(near, day=day) for day in (4, 3)]
    assert library.circles(8)[0]["column"] != circle["column"]
    assert ids(library.inside(8, circle)) == [*more, alone]
    library.run("DELETE FROM photos")
    nothing: dict[str, Any] = {
        "photos": [],
        "next": None,
        "total": 0,
        "movies": 0,
        "town": None,
        "column": None,
        "row": None,
    }
    assert library.inside(8, circle) == nothing


# Names of towns


def test_larger_towns_first_and_small_ones_when_zoomed_in(library: Library):
    library.add_town(3, "Village", "PL", (50.1, 19.9), 600)
    library.add_town(4, "District", "PL", (50.0614, 19.94), 60_000, city=1)
    library.add_town(5, "Date Line", "FJ", (-16.8, -179.95), 0)
    assert library.names(3) == []
    assert library.names(5) == ["Kraków"]
    assert library.names(6) == ["Kraków", "Lisbon"]
    x, y = project(*KRAKOW)
    around = {"left": x - 0.001, "right": x + 0.001, "top": y - 0.001, "bottom": y + 0.001}
    assert library.names(11, **around) == ["Kraków", "Village"]
    assert library.names(11, left=0.99, right=1.01) == ["Date Line"]


def test_places_on_the_map_are_the_same_in_both_directions():
    for latitude in (-85, -10.5, 0, 38.7, 85):
        assert latitude_of(project(latitude, 0)[1]) == pytest.approx(latitude)
    assert project(0, 0) == pytest.approx((0.5, 0.5))
    assert project(90, 180) == pytest.approx((0, 0))


# The list of places


def test_countries_and_towns_with_their_part_of_the_map(library: Library):
    library.add_town(3, "Gdańsk", "PL", (54.35, 18.65), 460_000)
    library.add_town(4, "West", "FJ", (-16.8, 179.9), 1000)
    library.add_town(5, "East", "FJ", (-16.8, -179.9), 1000)
    for where in [KRAKOW, KRAKOW, (54.35, 18.65), LISBON, (-16.8, 179.9), (-16.8, -179.9), None]:
        library.photo(where)
    library.photo((35, -40))  # at sea
    answer = library.get("/api/map/places")
    assert (answer["photos"], answer["without_location"], answer["without_town"]) == (7, 1, 1)
    poland, fiji, portugal = answer["countries"]
    assert [(one["code"], one["photos"]) for one in answer["countries"]] == [
        *(("PL", 3), ("FJ", 2), ("PT", 1))
    ]
    assert [(town["name"], town["photos"]) for town in poland["towns"]] == [
        *(("Kraków", 2), ("Gdańsk", 1))
    ]
    left, bottom = project(KRAKOW[0], 18.65)
    right, top = project(54.35, KRAKOW[1])
    assert poland["area"] == pytest.approx(
        {"left": left, "top": top, "right": right, "bottom": bottom}
    )
    assert portugal["area"]["left"] == portugal["area"]["right"]
    # Not once around the world.
    assert fiji["area"]["left"] == pytest.approx((179.9 + 180) / 360)
    assert fiji["area"]["right"] == pytest.approx(1 + 0.1 / 360)
    assert answer["without_town_area"]["left"] == pytest.approx(140 / 360)
    assert answer["area"]["right"] > answer["area"]["left"]


def test_a_library_without_locations(library: Library):
    library.photo(None)
    assert library.get("/api/map/places") == {
        "photos": 0,
        "movies": 0,
        "area": None,
        "without_location": 1,
        "movies_without_location": 0,
        "without_town": 0,
        "without_town_area": None,
        "countries": [],
    }
    assert library.circles(2) == []


# Rights and wrong input


def test_family_members_see_the_same_map(library: Library):
    library.photo(KRAKOW)
    [circle] = library.circles(4)
    _, eve = join(library.app, library.client, "Eve")
    stranger = TestClient(library.app)
    square = f"zoom=4&column={circle['column']}&row={circle['row']}"
    for address in (
        "/api/map?zoom=4&left=0&top=0&right=1&bottom=1",
        f"/api/map/photos?{square}",
        "/api/map/places",
    ):
        assert eve.get(address).json() == library.client.get(address).json()
        assert eve.get(address).headers["cache-control"] == "no-store"
        assert stranger.get(address).status_code == 401


@pytest.mark.parametrize(
    "wrong",
    [
        *({"zoom": value} for value in (-1, LARGEST_ZOOM + 1, 10**30, "x", 1.5)),
        *({"left": value} for value in ("nan", "inf", "-inf", -0.1, 1.1, 1e308, "")),
        *({"right": value} for value in ("nan", 0, 2.1, 1e308)),
        *({"top": value} for value in ("nan", 1, -1)),
        *({"bottom": value} for value in ("nan", 0, 2)),
        {"left": 0.1, "right": 1.2},
        {"other": 1},
    ],
)
def test_what_is_not_a_part_of_the_map_is_refused(library: Library, wrong: dict[str, object]):
    part = {"zoom": 3} | WHOLE | wrong
    assert library.client.get("/api/map", params=part).status_code == 422  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    "wrong",
    [
        *({name: value} for name in ("column", "row") for value in (-1, 2**16, 10**30, "nan")),
        *({"after": value} for value in ("", "x", "none_0", "2023-07-01T00:00:00+02:00_1")),
        *({"limit": value} for value in (0, 10**6)),
        {"zoom": 14},
    ],
)
def test_wrong_circles_are_refused(library: Library, wrong: dict[str, object]):
    square = {"zoom": 3, "column": 1, "row": 1} | wrong
    assert library.client.get("/api/map/photos", params=square).status_code == 422  # pyright: ignore[reportArgumentType]


# Speed


def test_the_map_is_quick_with_20000_photos(library: Library):
    """The worst case is a different place for every photo. It is far below the limit."""
    library.run(
        "INSERT INTO photos (content_hash, width, height, taken_at, latitude, longitude, place_id)"
        " SELECT sha256(n::text::bytea), 1, 1, :start + n * interval '1 hour',"
        " 35 + random() * 30, -10 + random() * 40, 1 + n % 2 FROM generate_series(1, 20000) n",
        start=datetime(2000, 1, 1),
    )
    for zoom in (3, 8, LARGEST_ZOOM):
        start = time.perf_counter()
        circle = library.circles(zoom)[0]
        library.inside(zoom, circle)
        assert time.perf_counter() - start < 2
