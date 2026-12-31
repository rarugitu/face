"""M7 and M8: movies stand among the photos in every list, once, and searches tell them apart."""

import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import settings_for
from family import make_owner
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_matching import RULES, Album, Vector, like, only

from face import matching
from face.app import create_app

NOON = datetime(2023, 7, 1, 12)
PHOTO = ("photo", None)
MOVIE = ("movie", 65_000)


class Library(Album):
    def __init__(self, engine: Engine, folder: Path) -> None:
        super().__init__(engine)
        settings = settings_for(engine.url.render_as_string(hide_password=False))
        self.app = create_app(settings.model_copy(update={"photos_dir": folder}))
        self.client = make_owner(self.app)
        self.run(
            "INSERT INTO places (id, name, country_code, latitude, longitude, population)"
            " VALUES (1, 'Kraków', 'PL', 50, 20, 755000)"
        )

    def number(self, statement: str, **values: object) -> int:
        with self.engine.begin() as connection:
            return connection.exec_driver_sql(statement, values).scalar_one()

    def add_photo(self, *vectors: Vector, taken: datetime | None = NOON) -> int:
        photo = self.number(
            "INSERT INTO photos (content_hash, width, height, taken_at)"
            " VALUES (sha256(gen_random_uuid()::text::bytea), 1, 1, %(taken)s) RETURNING id",
            taken=taken,
        )
        self.add_faces(photo, [(vector, None) for vector in vectors])
        return photo

    def add_movie(self, *moments: tuple[Vector, int], taken: datetime | None = NOON) -> int:
        """Each moment is a face, and the second in which it comes. It stays for two more."""
        movie = self.number(
            "INSERT INTO photos (content_hash, kind, length_ms, preview_at_ms, width, height,"
            " taken_at) VALUES (sha256(gen_random_uuid()::text::bytea), 'movie', 65000, 0, 1, 1,"
            " %(taken)s) RETURNING id",
            taken=taken,
        )
        self.add_faces(movie, list(moments))
        return movie

    def add_faces(self, photo: int, faces: list[tuple[Vector, int | None]]) -> None:
        for vector, second in faces:
            moment = [None] * 3 if second is None else [second * 1000 + n for n in (0, 500, 2000)]
            face = self.number(
                'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence,'
                " seen_from_ms, seen_at_ms, seen_to_ms) VALUES (%(photo)s, 0, 0, 1, 1,"
                " array_fill(0.5, ARRAY[10]), 1, %(start)s, %(best)s, %(end)s) RETURNING id",
                **{"photo": photo, "start": moment[0], "best": moment[1], "end": moment[2]},
            )
            with self.engine.begin() as connection:
                self.describe(connection, face, vector, "test")

    def faces_in(self, photo: int) -> list[int]:
        rows = self.ask("SELECT id FROM faces WHERE photo_id = :photo ORDER BY id", photo=photo)
        return [row.id for row in rows]

    def say(self, name: str, *faces: int) -> int:
        """Says who these faces are, without the software guessing about others."""
        person = self.number("INSERT INTO people (name) VALUES (%(name)s) RETURNING id", name=name)
        for face in faces:
            self.run(
                "INSERT INTO face_people (face_id, person_id, decided_by)"
                " VALUES (:face, :person, 'user')",
                face=face,
                person=person,
            )
        return person

    def get(self, address: str, client: TestClient | None = None) -> Any:
        answer = (client or self.client).get(f"/api{address}")
        assert answer.status_code == 200, answer.text
        return answer.json()


@pytest.fixture
def library(engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Library:
    monkeypatch.setattr(matching, "RULES", RULES)
    return Library(engine, tmp_path)


def listed(photos: list[dict[str, Any]]) -> list[tuple[int, str, int | None]]:
    return [(photo["id"], photo["kind"], photo["length_ms"]) for photo in photos]


def times(face: dict[str, Any]) -> tuple[int | None, ...]:
    return face["seen_from_ms"], face["seen_at_ms"], face["seen_to_ms"]


def test_every_list_of_photos_says_which_are_movies(library: Library):
    photo = library.add_photo()
    movie = library.add_movie()
    library.run("UPDATE photos SET latitude = 50, longitude = 20, place_id = 1")
    both = [(movie, *MOVIE), (photo, *PHOTO)]

    assert listed(library.get("/photos")["photos"]) == both
    assert listed(library.get("/search")["photos"]) == both
    [circle] = library.get("/map?zoom=3&left=0&top=0&right=1&bottom=1")["circles"]
    assert (circle["photos"], circle["movies"]) == (2, 1)
    there = library.get(f"/map/photos?zoom=3&column={circle['column']}&row={circle['row']}")
    assert listed(there["photos"]) == both
    assert (there["total"], there["movies"]) == (2, 1)

    kind, length = MOVIE
    assert library.get(f"/photos/{photo}/neighbours") == {
        "newer": {"id": movie, "kind": kind, "length_ms": length},
        "older": None,
    }
    assert listed([library.get(f"/photos/{movie}"), library.get(f"/photos/{photo}")]) == both


def test_a_person_with_many_moments_finds_the_movie_once(library: Library):
    movie = library.add_movie((only(0), 1), (only(0), 10), (only(0), 40))
    photo = library.add_photo(only(0))
    faces = [*library.faces_in(movie), *library.faces_in(photo)]
    anna = library.say("Anna", *faces)
    found = library.get(f"/search?with={anna}")
    assert listed(found["photos"]) == [(photo, *PHOTO), (movie, *MOVIE)]
    assert (found["total"], found["movies"]) == (2, 1)

    person = library.get(f"/people/{anna}")
    assert (person["faces"], person["photos"], person["movies"]) == (4, 2, 1)
    [same] = library.get("/people")["people"]
    assert same == person


def test_faces_of_a_person_say_when_they_can_be_seen(library: Library):
    movie = library.add_movie((only(0), 1), (only(0), 10))
    photo = library.add_photo(only(0))
    anna = library.say("Anna", *library.faces_in(movie), *library.faces_in(photo))
    faces = library.get(f"/people/{anna}/faces")["faces"]
    assert [(face["photo_id"], times(face)) for face in faces] == [
        (photo, (None, None, None)),
        (movie, (10_000, 10_500, 12_000)),
        (movie, (1_000, 1_500, 3_000)),
    ]
    for face in faces:
        assert times(library.get(f"/faces/{face['id']}")) == times(face)
    details = library.get(f"/photos/{movie}")["faces"]
    assert [times(face) for face in details] == [times(faces[2]), times(faces[1])]


def test_similar_faces_find_a_movie_once_at_its_most_similar_moment(library: Library):
    movie = library.add_movie((like(0.8), 1), (like(0.95), 10), (like(0.7), 40))
    photo = library.add_photo(like(0.85))
    example = library.add_movie((only(0), 7))
    [face] = library.faces_in(example)
    by_face = library.get(f"/search/similar?face={face}")
    assert (by_face["photo_id"], times(by_face)) == (example, (7_000, 7_500, 9_000))
    body = {"model": "test", "vector": list(only(0))}
    by_vector = library.client.post("/api/search/similar", json=body).json()

    best = library.faces_in(movie)[1]
    for page, before in ((by_face, []), (by_vector, [(example, *MOVIE)])):
        assert listed(page["photos"]) == [*before, (movie, *MOVIE), (photo, *PHOTO)]
        assert (page["total"], page["movies"]) == (len(before) + 2, len(before) + 1)
        in_movie, in_photo = page["photos"][-2:]
        assert (in_movie["face_id"], times(in_movie)) == (best, (10_000, 10_500, 12_000))
        assert times(in_photo) == (None, None, None)


def test_movies_that_someone_ruled_out_are_counted(library: Library):
    example, movie, photo = (
        library.add_photo(only(0)),
        library.add_movie((like(0.9, 0, 1), 1)),
        library.add_photo(like(0.9, 0, 2)),
    )
    [face] = library.faces_in(example)
    library.say("Anna", face)
    library.say("Tom", *library.faces_in(movie), *library.faces_in(photo))
    page = library.get(f"/search/similar?face={face}")
    assert (page["total"], page["movies"]) == (0, 0)
    assert (page["ruled_out"], page["ruled_out_movies"]) == (2, 1)


# M8


def test_a_search_can_be_limited_to_photos_or_movies(library: Library):
    photo, old_photo = library.add_photo(only(0)), library.add_photo(taken=datetime(2001, 1, 1))
    movie, undated = library.add_movie((only(0), 1)), library.add_movie(taken=None)
    anna = library.say("Anna", *library.faces_in(photo), *library.faces_in(movie))

    def search(query: str) -> tuple[list[int], int, int]:
        page = library.get(f"/search?{query}")
        return [one["id"] for one in page["photos"]], page["total"], page["movies"]

    assert search("") == ([movie, photo, old_photo, undated], 4, 2)
    assert search("kind=photo") == ([photo, old_photo], 2, 0)
    assert search("kind=movie") == ([movie, undated], 2, 2)
    assert search(f"kind=movie&with={anna}&from=2023-01-01") == ([movie], 1, 1)
    assert search("kind=photo&date=none") == ([], 0, 0)
    first = library.get("/search?kind=movie&limit=1")
    assert search(f"kind=movie&after={first['next']}") == ([undated], 2, 2)


def test_photos_that_cannot_be_judged_are_counted_by_kind(library: Library):
    for taken in (NOON, None, None):
        library.add_photo(taken=taken)
    library.add_movie(taken=None)
    for query, photos, movies in (("", 3, 1), ("&kind=photo", 2, 0), ("&kind=movie", 1, 1)):
        page = library.get(f"/search?from=2023-01-01{query}")
        assert page["left_out"] == [
            {"date": "none", "place": None, "photos": photos, "movies": movies}
        ]


def test_visitors_can_limit_a_search_too(library: Library):
    library.add_photo()
    movie = library.add_movie()
    assert library.client.put("/api/visitors", json={"may_look": True}).is_success
    found = library.get("/search?kind=movie", TestClient(library.app))
    assert listed(found["photos"]) == [(movie, *MOVIE)]


def test_another_kind_is_refused(library: Library):
    for kind in ("film", "", "Movie"):
        assert library.client.get(f"/api/search?kind={kind}").status_code == 422


# Counts


def test_counts_say_how_many_are_movies(library: Library):
    library.add_photo()
    library.add_movie()
    library.add_movie()
    choices, progress = library.get("/search/choices"), library.get("/scan")
    assert (choices["photos"], choices["movies"]) == (3, 2)
    assert (progress["photos"], progress["movies"]) == (3, 2)

    places = library.get("/map/places")
    assert (places["photos"], places["movies"]) == (0, 0)
    assert (places["without_location"], places["movies_without_location"]) == (3, 2)
    library.run("UPDATE photos SET latitude = 50, longitude = 20, place_id = 1")
    places = library.get("/map/places")
    [country] = places["countries"]
    for part in (places, country, *country["towns"]):
        assert (part["photos"], part["movies"]) == (3, 2)
    assert (places["without_location"], places["movies_without_location"]) == (0, 0)


def test_the_folder_counts_its_movies(library: Library):
    photo, movie, gone = library.add_photo(), library.add_movie(), library.add_movie()
    source = library.number(
        "INSERT INTO sources (kind, name) VALUES ('folder', 'photos') RETURNING id"
    )
    for path, item, state in (
        ("a.jpg", photo, "done"),
        ("b/C.MOV", movie, "done"),
        ("not yet.mp4", None, "waiting"),
        ("damaged.mp4", None, "skipped"),
        ("not a.mov.jpg", None, "waiting"),
        ("gone.mp4", gone, "done"),
    ):
        file = library.number(
            "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns, missing_since)"
            " VALUES (%(source)s, %(item)s, %(path)s, 1, 1,"
            " CASE WHEN %(path)s = 'gone.mp4' THEN now() END) RETURNING id",
            **{"source": source, "item": item, "path": path},
        )
        library.run(
            "INSERT INTO scan_jobs (photo_file_id, state, reason) VALUES (:file, :state, :reason)",
            file=file,
            state=state,
            reason="damaged" if state == "skipped" else None,
        )
    folder = library.get("/folder")
    assert (folder["files"], folder["movies"]) == (4, 2)
    assert (folder["gone_count"], folder["gone_movies"]) == (1, 1)
    assert [(one["id"], one["kind"]) for one in folder["gone"]] == [(gone, "movie")]


# Speed


def test_a_search_in_20000_photos_and_3000_movies_is_quick(library: Library):
    """Without statistics, as during a scan. It is far below the limit, so this is not fragile."""
    library.run(
        "INSERT INTO photos (content_hash, width, height, taken_at, kind, length_ms, preview_at_ms)"
        " SELECT sha256(n::text::bytea), 1, 1, timestamp '2003-01-01' + n * interval '5 hours',"
        " CASE WHEN n % 23 < 3 THEN 'movie' ELSE 'photo' END,"
        " CASE WHEN n % 23 < 3 THEN 60000 END, CASE WHEN n % 23 < 3 THEN 0 END"
        " FROM generate_series(1, 23000) n"
    )
    library.run(
        'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence,'
        " seen_from_ms, seen_at_ms, seen_to_ms)"
        " SELECT id, 0, 0, 1, 1, array_fill(0.5, ARRAY[10]), 1,"
        " CASE WHEN kind = 'movie' THEN n END, CASE WHEN kind = 'movie' THEN n END,"
        " CASE WHEN kind = 'movie' THEN n END"
        " FROM photos, generate_series(1, CASE WHEN kind = 'movie' THEN 5 ELSE 2 END) n"
    )
    people = [library.say(name) for name in ("Anna", "Tom", "Eva")]
    library.run(
        "INSERT INTO face_people (face_id, person_id, decided_by)"
        " SELECT id, CASE id % 7 WHEN 0 THEN :eva WHEN 1 THEN :tom ELSE :anna END, 'software'"
        " FROM faces",
        **dict(zip(("anna", "tom", "eva"), people, strict=True)),
    )
    anna, tom, eva = people
    for query in (
        "kind=movie",
        "from=2005-01-01",
        f"with={anna}",
        f"kind=movie&with={anna}&with={tom}&without={eva}&from=2005-01-01",
    ):
        start = time.perf_counter()
        assert library.get(f"/search?{query}")["movies"] > 0
        took = time.perf_counter() - start
        print(f"{query}: {took * 1000:.0f} ms")
        assert took < 1
