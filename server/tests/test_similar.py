"""F3: photos with faces that look like an example, from the library or from outside it."""

import math
from collections.abc import Sequence
from typing import Any

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_matching import NO, NOT_SURE, RULES, Album, like, only

from face import matching, similar
from face.app import create_app
from face.similar import KnownPerson

EXAMPLE = only(0)


class Library(Album):
    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.client = TestClient(
            create_app(settings_for(engine.url.render_as_string(hide_password=False)))
        )
        owner = {"name": "Owner", "password": "a long password"}
        assert self.client.post("/api/setup", json=owner).status_code == 200

    def face(self, similarity: float, other: int = 1) -> int:
        """The only face of a new photo, with this similarity to the example."""
        return self.photo(like(similarity, 0, other))[0]

    def photo_of(self, face: int) -> int:
        return self.ask("SELECT photo_id FROM faces WHERE id = :face", face=face)[0].photo_id

    def photos_of(self, *faces: int) -> list[int]:
        return [self.photo_of(face) for face in faces]

    def names(self, *vectors: Sequence[float], model: str = "test") -> list[str | None]:
        """What the faces in one photo from outside are called."""
        with Session(self.engine) as session:
            found = similar.name_faces(session, model, vectors)
        return [person.name if person else None for person in found]

    def by_face(self, face: int, **options: Any):
        return self.client.get("/api/search/similar", params={"face": face, **options})

    def by_vector(self, vector: Sequence[float] = EXAMPLE, model: str = "test", **options: Any):
        body = {"model": model, "vector": list(vector), **options}
        return self.client.post("/api/search/similar", json=body)


@pytest.fixture
def library(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Library:
    monkeypatch.setattr(matching, "RULES", RULES)  # asks from 0.5, and is sure from 0.7
    return Library(engine)


def ids(response: Any) -> list[int]:
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["next"] is None
    found = [photo["id"] for photo in answer["photos"]]
    assert answer["total"] == len(found)
    return found


def problem(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["problem"]


def test_the_most_similar_photo_comes_first(library: Library):
    unsure, sure, _too_different = (library.face(value) for value in (0.55, 0.9, 0.45))
    example = library.photo(EXAMPLE)[0]
    library.run("UPDATE photos SET taken_at = '2023-07-01 12:30' WHERE id = :id", id=1)
    expected = library.photos_of(sure, unsure)
    found = library.by_face(example)
    assert ids(found) == expected
    assert found.json()["photo_id"] == library.photo_of(example)
    assert [photo["taken_at"] for photo in found.json()["photos"]] == [None, "2023-07-01T12:30:00"]
    assert ids(library.by_vector()) == [library.photo_of(example), *expected]


def test_each_photo_says_which_face_is_similar_and_who_it_is(library: Library):
    [face] = library.photo(EXAMPLE)
    known, stranger = library.face(0.9), library.face(0.55, 2)
    new = {"faces": [known], "name": "Anna"}
    anna = library.client.post("/api/people", json=new).json()["id"]
    photos = library.by_face(face).json()["photos"]
    assert [(one["face_id"], one["person"]) for one in photos] == [
        (known, {"id": anna, "name": "Anna"}),
        (stranger, None),
    ]


def test_a_photo_with_several_similar_faces_is_found_once(library: Library):
    group = library.photo(like(0.6), like(0.95), only(5))
    between = library.face(0.8)
    assert ids(library.by_vector()) == library.photos_of(group[0], between)


def test_the_photo_of_the_example_is_not_a_result(library: Library):
    example, _in_the_mirror = library.photo(EXAMPLE, like(0.9))
    other = library.face(0.8)
    assert ids(library.by_face(example)) == library.photos_of(other)


def test_hidden_people_are_found_too(library: Library):
    stranger = library.person("Stranger", like(0.9))
    library.run("UPDATE people SET hidden = true WHERE id = :id", id=stranger)
    assert len(ids(library.by_vector())) == 1
    assert len(ids(library.by_face(library.photo(EXAMPLE)[0]))) == 1


def test_a_face_rejected_as_this_person_is_left_out(library: Library):
    anna = library.person("Anna", EXAMPLE)
    example = library.ask("SELECT face_id FROM face_people")[0].face_id
    rejected, unsure, other = library.face(0.8, 1), library.face(0.85, 2), library.face(0.9, 3)
    answers = library.answer((rejected, anna, NO), (unsure, anna, NOT_SURE))
    found = library.by_face(example)
    assert ids(found) == library.photos_of(other, unsure)
    assert found.json()["ruled_out"] == 1
    # The same for an example that only the software takes for Anna.
    assert library.photo_of(rejected) not in ids(library.by_face(other))
    # From outside, nobody knows who the example is.
    assert len(ids(library.by_vector())) == 4

    library.undo(answers[0])
    found = library.by_face(example)
    assert ids(found) == library.photos_of(other, unsure, rejected)
    assert found.json()["ruled_out"] == 0


def test_the_example_can_be_the_one_that_was_rejected(library: Library):
    example = library.photo(EXAMPLE)[0]
    tom = library.person("Tom", like(0.9))
    assert len(ids(library.by_face(example))) == 1
    library.answer((example, tom, NO))
    found = library.by_face(example)
    assert (ids(found), found.json()["ruled_out"]) == ([], 1)


def test_people_with_two_names_are_two_people(library: Library):
    library.person("Anna", EXAMPLE)
    example = library.ask("SELECT face_id FROM face_people")[0].face_id
    library.person("Ewa", like(0.9))
    group = library.person(None, like(0.8, 0, 2))
    found = library.by_face(example)
    kept = library.ask("SELECT face_id FROM face_people WHERE person_id = :id", id=group)
    # A group without a name can still be Anna.
    assert ids(found) == library.photos_of(kept[0].face_id)
    assert found.json()["ruled_out"] == 1


def test_a_photo_with_another_similar_face_is_not_left_out(library: Library):
    anna = library.person("Anna", EXAMPLE)
    example = library.ask("SELECT face_id FROM face_people")[0].face_id
    rejected, _other = library.photo(like(0.9), like(0.6, 0, 2))
    library.answer((rejected, anna, NO))
    found = library.by_face(example)
    assert (ids(found), found.json()["ruled_out"]) == ([library.photo_of(rejected)], 0)


@pytest.mark.parametrize("outside", [False, True])
def test_pages_hold_every_photo_once(library: Library, outside: bool):
    example = library.photo(EXAMPLE)[0]
    # Several with exactly the same similarity.
    faces = [library.face(value) for value in (0.9, 0.8, 0.8, 0.8, 0.7, 0.6, 0.6)]
    expected = [library.photo_of(faces[number]) for number in (0, 3, 2, 1, 4, 6, 5)]
    if outside:
        expected.insert(0, library.photo_of(example))
    seen: list[int] = []
    after: dict[str, Any] = {}
    while True:
        response = (
            library.by_vector(limit=2, **after)
            if outside
            else library.by_face(example, limit=2, **after)
        )
        answer = response.json()
        page = [photo["id"] for photo in answer["photos"]]
        seen += page
        if answer["next"] is None:
            break
        after = {"after": answer["next"]}
        # The place still counts when its photo is gone.
        library.run("DELETE FROM photos WHERE id = :id", id=page[-1])
    assert seen == expected


@pytest.mark.parametrize(
    "after", ["", "1", "x_1", "nan_1", "inf_1", "0.5_0", "0.5_-1", f"0.5_{2**63}", "0.5_x"]
)
def test_places_that_make_no_sense_are_refused(library: Library, after: str):
    example = library.photo(EXAMPLE)[0]
    assert problem(library.by_face(example, after=after)) == (422, "wrong_page")
    assert problem(library.by_vector(after=after)) == (422, "wrong_page")


def test_faces_that_cannot_be_searched_with(library: Library):
    assert problem(library.by_face(999)) == (404, "unknown_face")
    old = library.photo(EXAMPLE, model="the model before")[0]
    assert problem(library.by_face(old)) == (409, "face_not_ready")
    assert library.by_face(0).status_code == 422
    assert library.client.get("/api/search/similar?face=1&colour=red").status_code == 422


def test_vectors_from_the_browser_are_not_trusted(library: Library):
    library.face(0.9)
    assert problem(library.by_vector(model="the model before")) == (409, "other_model")
    for vector in ([1.0], [0.0] * 12, [0.5] * 12, [1.0] * 12):
        assert problem(library.by_vector(vector)) == (422, "not_a_face"), vector
    unusable: list[list[float]] = [[], [2.0] + [0.0] * 11, [1.0] + [0.0] * 5000]
    for vector in unusable:
        assert library.by_vector(vector).status_code == 422
    for value in ("NaN", "Infinity", "1e999", '"1,2]"', "null"):
        body = f'{{"model": "test", "vector": [{value}{", 0" * 11}]}}'
        assert library.client.post("/api/search/similar", content=body).status_code == 422, value


def test_an_empty_library_has_no_similar_faces(library: Library):
    found = library.by_vector()
    assert ids(found) == []
    assert found.headers["cache-control"] == "no-store"


# Names of faces from outside


@pytest.mark.parametrize(
    ("similarity", "expected"), [(1, "Anna"), (0.7, "Anna"), (0.69, None), (0.4, None)]
)
def test_only_a_sure_match_gives_a_name(library: Library, similarity: float, expected: str | None):
    library.person("Anna", EXAMPLE)
    assert library.names(like(similarity)) == [expected]


def test_the_most_similar_person_gives_the_name(library: Library):
    library.person("Anna", like(0.8))
    library.person("Tom", like(0.9, 0, 2))
    assert library.names(EXAMPLE, only(5)) == ["Tom", None]
    # Even if that is a group without a name.
    library.person(None, like(0.95, 0, 3))
    assert library.names(EXAMPLE) == [None]


def test_faces_that_only_the_software_added_give_no_name(library: Library):
    library.person("Anna", only(0))
    library.scan(like(0.8))
    assert library.names(like(0.8)) == ["Anna"]
    # Close to the added face, but not to the confirmed one.
    assert library.names((0.4, math.sqrt(1 - 0.4**2), *[0.0] * 10)) == [None]


def test_only_one_face_in_a_photo_is_the_same_person(library: Library):
    library.person("Anna", EXAMPLE)
    assert library.names(like(0.8), like(0.9), like(0.7)) == [None, "Anna", None]


def test_two_people_with_the_same_name_stay_two_people(library: Library):
    one, other = library.person("Anna", only(0)), library.person("Anna", only(5))
    with Session(library.engine) as session:
        found = similar.name_faces(session, "test", [only(5), only(0)])
    assert found == [KnownPerson(other, "Anna"), KnownPerson(one, "Anna")]


def test_hidden_people_keep_their_name_as_in_the_viewer(library: Library):
    library.person("Neighbour", EXAMPLE)
    library.run("UPDATE people SET hidden = true")
    assert library.names(EXAMPLE) == ["Neighbour"]


def test_vectors_that_cannot_be_compared_give_no_name(library: Library):
    assert library.names() == library.names(model="other") == []
    assert library.names(EXAMPLE) == [None]  # nobody is known yet
    library.person("Anna", EXAMPLE)
    assert library.names(EXAMPLE, model="the model before") == [None]
    for vector in ((1.0,), (0.0,) * 12, (1.0,) * 12, (math.nan,) * 12, (math.inf,) * 12, ()):
        assert library.names(vector) == [None], vector


def test_searching_changes_nothing(library: Library):
    library.person("Anna", like(0.9))
    example = library.scan(EXAMPLE)[0]
    before = library.people_and_questions()
    assert len(ids(library.by_face(example))) == 1
    assert len(ids(library.by_vector())) == 2
    assert library.people_and_questions() == before


def test_a_movie_is_one_result_with_its_most_similar_moment(library: Library):
    example = library.photo(EXAMPLE)[0]
    faces = library.movie(like(0.6), like(0.9), like(0.8))
    found = library.by_face(example).json()
    assert (found["total"], [photo["face_id"] for photo in found["photos"]]) == (1, [faces[1]])
