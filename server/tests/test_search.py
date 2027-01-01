"""F1, F2, F4, F5 and F6: finding photos by people, dates and places."""

import random
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from face.app import create_app

KRAKOW, GDANSK, PARIS, OLD_TOWN = 1, 2, 3, 4  # the last is a district of the first
COUNTRIES = {KRAKOW: "PL", GDANSK: "PL", PARIS: "FR"}
AT_SEA = "at sea"  # coordinates, but no town
NOON = datetime(2023, 7, 1, 12)


class Library:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.client = TestClient(
            create_app(settings_for(engine.url.render_as_string(hide_password=False)))
        )
        owner = {"name": "Owner", "password": "a long password"}
        assert self.client.post("/api/setup", json=owner).status_code == 200
        self.run(
            "INSERT INTO places (id, name, country_code, latitude, longitude, city_id) VALUES"
            " (1, 'Kraków', 'PL', 50, 20, NULL), (2, 'Gdańsk', 'PL', 54, 18, NULL),"
            " (3, 'Paris', 'FR', 49, 2, NULL), (4, 'Old Town', 'PL', 50, 20, 1)"
        )

    def run(self, statement: str, **values: object) -> Any:
        with self.engine.begin() as connection:
            result = connection.execute(text(statement), values)
            return result.scalar() if result.returns_rows else None

    def person(self, name: str | None = "Anna", hidden: bool = False) -> int:
        return self.run(
            "INSERT INTO people (name, hidden) VALUES (:name, :hidden) RETURNING id",
            name=name,
            hidden=hidden,
        )

    def photo(
        self,
        *people: int,
        taken: datetime | None = NOON,
        place: int | str | None = None,
        movie: bool = False,
    ) -> int:
        """Each person gets a face of their own."""
        photo_id = self.run(
            "INSERT INTO photos (content_hash, width, height, taken_at, latitude, longitude,"
            " place_id, kind, length_ms, preview_at_ms)"
            " VALUES (sha256(gen_random_uuid()::text::bytea), 1, 1, :taken, :degrees,"
            " :degrees, :place, :kind, :time, :time) RETURNING id",
            taken=taken,
            degrees=None if place is None else 10.0,
            place=place if isinstance(place, int) else None,
            kind="movie" if movie else "photo",
            time=0 if movie else None,
        )
        for person in people:
            face = self.face(photo_id)
            self.run(
                "INSERT INTO face_people (face_id, person_id, decided_by)"
                " VALUES (:face, :person, 'software')",
                face=face,
                person=person,
            )
        return photo_id

    def face(self, photo_id: int) -> int:
        return self.run(
            'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
            " VALUES (:photo, 0, 0, 1, 1, array_fill(0.5, ARRAY[10]), 1) RETURNING id",
            photo=photo_id,
        )

    def search(self, query: str = "", **options: Any) -> dict[str, Any]:
        response = self.client.get(f"/api/search?{query}", params=options or None)
        assert response.status_code == 200, response.text
        return response.json()

    def ids(self, query: str = "") -> list[int]:
        """All on one page, which the caller keeps small enough."""
        answer = self.search(query)
        found = [photo["id"] for photo in answer["photos"]]
        assert answer["next"] is None
        assert answer["total"] == len(found)
        return found

    def refusal(self, query: str) -> tuple[int, Any]:
        response = self.client.get(f"/api/search?{query}")
        return response.status_code, response.json()["detail"]


@pytest.fixture
def library(engine: Engine) -> Library:
    return Library(engine)


def left_out(answer: dict[str, Any]) -> dict[tuple[str | None, str | None], int]:
    return {(row["date"], row["place"]): row["photos"] for row in answer["left_out"]}


def test_searching_needs_a_login(library: Library):
    stranger = TestClient(library.client.app)
    for address in ("/api/search", "/api/search?with=1", "/api/search/choices"):
        response = stranger.get(address)
        assert (response.status_code, response.json()) == (401, {"detail": "not logged in"})


# F1 and F2: people


def test_all_photos_of_a_person(library: Library):
    anna, tom = library.person("Anna"), library.person("Tom")
    first, both = library.photo(anna), library.photo(tom, anna)
    library.photo(tom)
    library.photo()
    assert library.ids(f"with={anna}") == [both, first]


def test_people_who_must_all_be_there_and_people_who_must_not(library: Library):
    anna, tom, eva = (library.person(name) for name in ("Anna", "Tom", "Eva"))
    both = library.photo(anna, tom)
    all_three = library.photo(anna, tom, eva)
    only_anna = library.photo(anna)
    nobody = library.photo()
    assert library.ids(f"with={anna}&with={tom}") == [all_three, both]
    assert library.ids(f"with={anna}&with={tom}&without={eva}") == [both]
    assert library.ids(f"with={anna}&without={tom}&without={eva}") == [only_anna]
    assert library.ids(f"without={anna}") == [nobody]


def test_a_person_with_two_faces_in_a_photo_finds_it_once(library: Library):
    anna = library.person()
    photo = library.photo(anna, anna)  # such as a mirror
    assert library.ids(f"with={anna}&with={anna}") == [photo]


def test_doubtful_matches_do_not_count(library: Library):
    anna = library.person()
    photo = library.photo()
    library.run("INSERT INTO questions VALUES (:f, :p, 0.57)", f=library.face(photo), p=anna)
    assert library.ids(f"with={anna}") == []
    assert library.ids(f"without={anna}") == [photo]


def test_hidden_people_and_unnamed_groups_can_be_searched_too(library: Library):
    hidden, group = library.person("Stranger", hidden=True), library.person(None)
    photo, other = library.photo(hidden), library.photo(group)
    assert library.ids(f"with={hidden}") == [photo]
    assert library.ids(f"with={group}") == [other]


def test_a_person_without_photos_finds_nothing(library: Library):
    library.photo()
    assert library.ids(f"with={library.person()}") == []


def test_unknown_people_are_named_instead_of_finding_nothing(library: Library):
    anna, gone = library.person(), library.person("Tom")
    library.run("DELETE FROM people WHERE id = :id", id=gone)
    problem = {"problem": "unknown_people", "people": [gone, 999]}
    assert library.refusal(f"with={anna}&with={gone}&without=999") == (404, problem)


def test_the_same_person_cannot_be_there_and_not_there(library: Library):
    anna = library.person()
    problem = {"problem": "with_and_without", "people": [anna]}
    assert library.refusal(f"with={anna}&without={anna}") == (422, problem)


# F4: dates


def test_a_range_includes_its_whole_last_day(library: Library):
    moments = [
        datetime(2023, 6, 30, 23, 59, 59),
        datetime(2023, 7, 1),
        datetime(2023, 7, 2, 23, 59, 59, 999999),
        datetime(2023, 7, 3),
    ]
    before, start, end, after = (library.photo(taken=moment) for moment in moments)
    assert library.ids("from=2023-07-01&to=2023-07-02") == [end, start]
    assert library.ids("from=2023-07-01&to=2023-07-01") == [start]
    assert library.ids("from=2023-07-02") == [after, end]
    assert library.ids("to=2023-07-01") == [start, before]
    assert library.ids("from=0001-01-01&to=9999-12-31") == [after, end, start, before]


def test_the_time_zone_of_the_database_does_not_matter(library: Library):
    photo = library.photo(taken=datetime(2023, 7, 1, 23, 30))
    name = library.engine.url.database
    library.run(f"ALTER DATABASE {name} SET timezone = 'Pacific/Auckland'")
    address = library.engine.url.render_as_string(hide_password=False)
    library.client = TestClient(  # with new connections, which use the new time zone
        create_app(settings_for(address)), cookies=dict(library.client.cookies)
    )
    assert library.ids("from=2023-07-01&to=2023-07-01") == [photo]
    [found] = library.search()["photos"]
    assert (found["id"], found["taken_at"]) == (photo, "2023-07-01T23:30:00")


def test_photos_without_a_date_are_counted_and_can_be_asked_for(library: Library):
    anna = library.person()
    undated, dated = library.photo(anna, taken=None), library.photo(anna)
    library.photo(taken=None)  # does not fit anyway
    answer = library.search(f"with={anna}&from=2023-01-01")
    assert [photo["id"] for photo in answer["photos"]] == [dated]
    assert left_out(answer) == {("none", None): 1}
    assert library.ids(f"with={anna}&date=none") == [undated]
    assert library.ids(f"with={anna}") == [dated, undated], "they come last without a range"


# F5: places


def test_countries_and_towns(library: Library):
    krakow, gdansk, paris = (library.photo(place=place) for place in (KRAKOW, GDANSK, PARIS))
    assert library.ids("country=PL") == [gdansk, krakow]
    assert library.ids(f"town={PARIS}") == [paris]
    assert library.ids(f"country=PL&town={KRAKOW}") == [krakow]
    assert library.ids(f"country=FR&town={KRAKOW}") == []
    assert library.ids("country=DE") == []


def test_photos_without_a_place_are_counted_and_can_be_asked_for(library: Library):
    nowhere, at_sea, paris = (library.photo(place=place) for place in (None, AT_SEA, PARIS))
    for query in ("country=FR", f"town={PARIS}"):
        answer = library.search(query)
        assert [photo["id"] for photo in answer["photos"]] == [paris]
        assert left_out(answer) == {(None, "none"): 1, (None, "no_town"): 1}
    assert library.ids("place=none") == [nowhere]
    assert library.ids("place=no_town") == [at_sea]


def test_a_town_that_became_a_district_finds_its_city(library: Library):
    photo = library.photo(place=KRAKOW)
    assert library.ids(f"town={OLD_TOWN}") == [photo]


def test_an_unknown_town_is_not_an_empty_result(library: Library):
    assert library.refusal("town=99") == (404, {"problem": "unknown_town", "people": []})


# F6: everything together


@dataclass
class MadeUp:
    """A photo as the simple search below sees it."""

    id: int
    taken: datetime | None
    place: int | str | None
    people: set[int] = field(default_factory=set[int])
    movie: bool = False

    @property
    def kind(self) -> str:
        return "movie" if self.movie else "photo"


def kinds_of(photo: MadeUp, search: dict[str, Any]) -> tuple[str | None, str | None] | None:
    """Which of the counts has this photo: (None, None) is the result, and None is not at all."""
    if not set(search["with"]) <= photo.people or set(search["without"]) & photo.people:
        return None
    if search.get("kind", photo.kind) != photo.kind:
        return None
    day = place = None
    first, last = search.get("from"), search.get("to")
    if "date" in search:
        if photo.taken:
            return None
    elif first or last:
        if photo.taken is None:
            day = "none"
        elif not (first or date.min) <= photo.taken.date() <= (last or date.max):
            return None
    here = "none" if photo.place is None else "no_town" if photo.place == AT_SEA else None
    country, town = search.get("country"), search.get("town")
    if "place" in search:
        if here != search["place"]:
            return None
    elif country or town:
        place = here
        if isinstance(photo.place, int) and (
            (country and COUNTRIES[photo.place] != country) or (town and photo.place != town)
        ):
            return None
    return day, place


def random_search(chance: random.Random, people: list[int]) -> dict[str, Any]:
    some = chance.sample(people, chance.choice([0, 0, 1, 1, 2, 3]))
    split = chance.randint(0, len(some))
    search: dict[str, Any] = {"with": some[:split], "without": some[split:]}
    days = sorted(date(2023, 1, 1) + timedelta(chance.randrange(12)) for _ in range(2))
    kind = chance.choice(["any", "none", "from", "to", "both", "both"])
    if kind == "none":
        search["date"] = "none"
    if kind in ("from", "both"):
        search["from"] = days[0]
    if kind in ("to", "both"):
        search["to"] = days[1]
    kind = chance.choice(["any", "none", "no_town", "country", "country", "town", "both"])
    if kind in ("none", "no_town"):
        search["place"] = kind
    if kind in ("country", "both"):
        search["country"] = chance.choice(["PL", "FR"])
    if kind in ("town", "both"):
        search["town"] = chance.choice(list(COUNTRIES))
    kind = chance.choice([None, None, None, "photo", "movie"])
    if kind:
        search["kind"] = kind
    return search


def test_combinations_give_the_same_as_a_simple_search(library: Library):
    chance = random.Random(17)
    people = [library.person(name) for name in ("Anna", "Tom", "Eva", None)]
    album: list[MadeUp] = []
    for _ in range(250):
        taken = None
        if chance.random() < 0.8:  # few different hours, so that many are equal
            taken = datetime(2023, 1, 1) + timedelta(hours=6 * chance.randrange(48))
        place = chance.choice([KRAKOW, GDANSK, PARIS, AT_SEA, None])
        shown = {person for person in people if chance.random() < 0.5}
        movie = chance.random() < 0.3
        number = library.photo(*shown, taken=taken, place=place, movie=movie)
        album.append(MadeUp(number, taken, place, shown, movie))
    album.sort(key=lambda photo: (photo.taken or datetime.min, photo.id), reverse=True)

    found_something = 0
    by_id = {photo.id: photo for photo in album}
    for turn in range(300):
        search = random_search(chance, people)
        # Half of the searches ask for the oldest first. That must not change the RNG.
        if turn % 2:
            search["order"] = "oldest"
        kinds = [(photo.id, kinds_of(photo, search)) for photo in album]
        expected = [number for number, kind in kinds if kind == (None, None)]
        if search.get("order") == "oldest":
            expected = in_time_order([by_id[number] for number in expected], True)
        movies = sum(photo.movie for photo in album if photo.id in expected)
        counts: dict[Any, int] = {}
        for _, kind in kinds:
            if kind not in (None, (None, None)):
                counts[kind] = counts.get(kind, 0) + 1

        found: list[int] = []
        after: dict[str, str] = {}
        while True:
            answer = library.search(**search, **after, limit=chance.choice([7, 60, 200]))
            found += [photo["id"] for photo in answer["photos"]]
            assert (answer["total"], answer["movies"]) == (len(expected), movies), search
            assert left_out(answer) == counts, search
            if answer["next"] is None:
                break
            after = {"after": answer["next"]}
        assert found == expected, search
        found_something += bool(expected)

        # Each count leads to exactly those photos.
        for (day, place), count in counts.items():
            other = dict(search)
            if day:
                other = {k: v for k, v in other.items() if k not in ("from", "to")} | {"date": day}
            if place:
                other = {k: v for k, v in other.items() if k not in ("country", "town")}
                other["place"] = place
            assert library.search(**other)["total"] == count, search
    assert found_something > 150


# Pages


def in_time_order(photos: list[MadeUp], oldest: bool) -> list[int]:
    """The order a search uses: no date at the end, and the higher number first when newest."""
    dated = [photo for photo in photos if photo.taken]
    undated = [photo for photo in photos if not photo.taken]
    dated.sort(key=lambda photo: (photo.taken or datetime.min, photo.id), reverse=not oldest)
    undated.sort(key=lambda photo: photo.id, reverse=not oldest)
    return [photo.id for photo in dated + undated]


def test_oldest_first_is_the_other_way_round_and_keeps_pages(library: Library):
    anna = library.person()
    other = library.person("Tom")
    moments = [NOON - timedelta(days=2), NOON, NOON, None]
    photos = [library.photo(anna, taken=moment) for moment in moments]
    library.photo(other, taken=NOON - timedelta(days=9))
    made = [
        MadeUp(number, moment, None, {anna}) for number, moment in zip(photos, moments, strict=True)
    ]
    newest = in_time_order(made, False)
    oldest = in_time_order(made, True)
    assert library.ids(f"with={anna}") == newest
    assert library.ids(f"with={anna}&order=newest") == newest
    assert library.ids(f"with={anna}&order=oldest") == oldest
    assert oldest == [photos[0], photos[1], photos[2], photos[3]]

    seen: list[int] = []
    after: dict[str, str] = {}
    while True:
        # One query string. Extra parameters would replace it, and drop the person.
        query = urlencode({"with": anna, "order": "oldest", "limit": 1, **after})
        answer = library.search(query)
        seen.append(answer["photos"][0]["id"])
        if answer["next"] is None:
            break
        after = {"after": answer["next"]}
    assert seen == oldest
    assert library.client.get("/api/search?order=sideways").status_code == 422


def test_pages_stay_in_order_while_a_scan_adds_and_removes_photos(library: Library):
    photos = [library.photo(taken=NOON - timedelta(days=day)) for day in range(4)]
    photos += reversed([library.photo(taken=None) for _ in range(3)])
    seen: list[int] = []
    after: dict[str, str] = {}
    for turn in range(4):
        answer = library.search(limit=2, **after)
        seen += [photo["id"] for photo in answer["photos"]]
        library.photo(taken=NOON + timedelta(days=turn))  # belongs to the first page
        library.photo(taken=None)  # newer than the others without a date, so it comes first
        library.run("DELETE FROM photos WHERE id = :id", id=seen[-1])
        after = {"after": answer["next"]}
    old = [photo for photo in seen if photo in photos]
    assert old[:4] == photos[:4]
    assert old == photos[: len(old)], "nothing is repeated or left out"
    assert len(seen) == len(set(seen))


def test_equal_dates_and_fractions_of_a_second_do_not_confuse_the_pages(library: Library):
    moments = [NOON, NOON, NOON + timedelta(microseconds=1), NOON, NOON]
    photos = [library.photo(taken=moment) for moment in moments]
    seen: list[int] = []
    after: dict[str, str] = {}
    while True:
        answer = library.search(limit=1, **after)
        seen.append(answer["photos"][0]["id"])
        if answer["next"] is None:
            break
        after = {"after": answer["next"]}
    assert seen == [photos[index] for index in (2, 4, 3, 1, 0)]


def test_files_do_not_matter(library: Library):
    """A photo with several files is one result, and one whose files are missing still counts."""
    two_files, gone = library.photo(place=PARIS), library.photo(place=PARIS)
    library.run("INSERT INTO sources (kind, name) VALUES ('folder', 'photos')")
    for path, photo, missing in (("a", two_files, None), ("b", two_files, None), ("c", gone, NOON)):
        library.run(
            "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns, missing_since)"
            " SELECT id, :photo, :path, 1, 1, :missing FROM sources",
            photo=photo,
            path=path,
            missing=missing,
        )
    assert library.ids("country=FR") == [gone, two_files]
    assert library.client.get("/api/search/choices").json()["countries"][0]["photos"] == 2


# Addresses that make no sense


@pytest.mark.parametrize(
    ("query", "problem"),
    [
        ("from=2023-07-02&to=2023-07-01", "dates_reversed"),
        ("from=2023-07-02&date=none", "date_and_no_date"),
        ("country=PL&place=none", "place_and_no_place"),
        ("town=1&place=no_town", "place_and_no_place"),
        ("after=", "wrong_page"),
        ("after=5", "wrong_page"),
        ("after=2023-13-01T00:00:00_5", "wrong_page"),
        ("after=2023-01-01T00:00:00Z_5", "wrong_page"),
        ("after=none_0", "wrong_page"),
        (f"after=none_{2**63}", "wrong_page"),
    ],
)
def test_contradictions_are_refused(library: Library, query: str, problem: str):
    assert library.refusal(query) == (422, {"problem": problem, "people": []})


@pytest.mark.parametrize(
    "query",
    [
        *("with=anna", "with=0", f"with={2**63}", "town=x", "country=Poland", "country=pl"),
        *("from=2023-02-30", "to=yesterday", "date=2023-07-01", "place=sea", "limit=0"),
        *("limit=201", "whit=1", "&".join(f"with={number}" for number in range(1, 52))),
    ],
)
def test_wrong_values_and_unknown_names_are_refused(library: Library, query: str):
    status, detail = library.refusal(query)
    assert status == 422
    assert isinstance(detail, list)


# What there is to choose from


def test_choices_of_an_empty_library(library: Library):
    assert library.client.get("/api/search/choices").json() == {
        "photos": 0,
        "movies": 0,
        "first_day": None,
        "last_day": None,
        "without_date": 0,
        "without_location": 0,
        "without_town": 0,
        "countries": [],
    }


def test_choices_are_what_occurs_in_the_library(library: Library):
    for place, day in ((KRAKOW, 3), (GDANSK, 2), (GDANSK, 9), (PARIS, 5), (None, 4), (AT_SEA, 6)):
        library.photo(taken=datetime(2023, 7, day, 23, 59), place=place)
    library.photo(taken=None)
    assert library.client.get("/api/search/choices").json() == {
        "photos": 7,
        "movies": 0,
        "first_day": "2023-07-02",
        "last_day": "2023-07-09",
        "without_date": 1,
        "without_location": 2,
        "without_town": 1,
        "countries": [
            {
                "code": "PL",
                "photos": 3,
                "towns": [
                    {"id": GDANSK, "name": "Gdańsk", "photos": 2},
                    {"id": KRAKOW, "name": "Kraków", "photos": 1},
                ],
            },
            {"code": "FR", "photos": 1, "towns": [{"id": PARIS, "name": "Paris", "photos": 1}]},
        ],
    }


# Speed


def test_a_search_in_1000_photos_takes_less_than_half_a_second(library: Library):
    """Without statistics, as during a scan. It is far below the limit, so this is not fragile."""
    anna, tom, eva = (library.person(name) for name in ("Anna", "Tom", "Eva"))
    library.run(
        "INSERT INTO photos (content_hash, width, height, taken_at, latitude, longitude, place_id)"
        " SELECT sha256(n::text::bytea), 1, 1, timestamp '2023-01-01' + n * interval '1 hour',"
        " 10, 10, 1 + n % 3 FROM generate_series(1, 1000) n"
    )
    library.run(
        'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
        " SELECT id, 0, 0, 1, 1, array_fill(0.5, ARRAY[10]), 1 FROM photos, generate_series(1, 3)"
    )
    library.run(
        "INSERT INTO face_people (face_id, person_id, decided_by)"
        " SELECT id, CASE id % 7 WHEN 0 THEN :eva WHEN 1 THEN :tom ELSE :anna END, 'software'"
        " FROM faces",
        anna=anna,
        tom=tom,
        eva=eva,
    )
    query = f"with={anna}&with={tom}&without={eva}&from=2023-01-05&to=2023-02-05&country=PL"
    start = time.perf_counter()
    assert library.search(query)["total"] > 0
    assert time.perf_counter() - start < 0.5


def test_a_movie_with_many_moments_of_a_person_is_one_result(library: Library):
    """M7. The same for everyone who is in it."""
    anna, tom = library.person("Anna"), library.person("Tom")
    movie = library.photo(anna, anna, tom, anna, tom)
    library.run(
        "UPDATE photos SET kind = 'movie', length_ms = 9000, preview_at_ms = 0 WHERE id = :id",
        id=movie,
    )
    for people in ([anna], [anna, tom]):
        found = library.client.get("/api/search", params={"with": people}).json()
        assert ([photo["id"] for photo in found["photos"]], found["total"]) == ([movie], 1)
