"""A13: the same picture in several sizes or formats is shown once, and P5 for its faces."""

from collections.abc import Collection, Iterator
from typing import Any

import pytest
from conftest import settings_for
from family import join as join_family
from family import make_owner
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from test_matching import NO, NOT_SURE, RULES, YES, Album, Vector, like, only

from face import copies, matching, people
from face.app import create_app
from face.library import remove_gone_photos
from face.matching import Gone

LARGE, SMALL = (4000, 3000), (2000, 1500)
Faces = dict[float, Vector]  # by the left edge of each


class Library(Album):
    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.run("INSERT INTO sources (kind, name) VALUES ('folder', 'photos')")
        self.app = create_app(settings_for(engine.url.render_as_string(hide_password=False)))
        self.client = make_owner(self.app)

    def add(
        self,
        faces: Faces | None = None,
        size: tuple[int, int] = LARGE,
        path: str | None = None,
        taken_at: str | None = None,
        degrees: float | None = None,
    ) -> int:
        """A photo that was scanned, with a file."""
        [(photo,)] = self.run(
            "INSERT INTO photos (content_hash, width, height, taken_at, latitude, longitude)"
            " VALUES (sha256(gen_random_uuid()::text::bytea), :width, :height,"
            " CAST(:taken_at AS timestamp), :degrees, :degrees) RETURNING id",
            taken_at=taken_at,
            degrees=degrees,
            width=size[0],
            height=size[1],
        )
        self.run(
            "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns)"
            " VALUES (1, :photo, :path, 1, 1)",
            photo=photo,
            path=path or f"{photo}.jpg",
        )
        for left, vector in (faces or {}).items():
            self.add_face(photo, left, vector)
        return photo

    def add_face(self, photo: int, left: float, vector: Vector) -> int:
        [(face,)] = self.run(
            'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
            " VALUES (:photo, :left, 0.1, CAST(:left AS float) + 0.1, 0.3,"
            " array_fill(0.5, ARRAY[10]), 1) RETURNING id",
            photo=photo,
            left=left,
        )
        with self.engine.begin() as connection:
            self.describe(connection, face, vector, "test")
        return face

    def face(self, photo: int, number: int = 0) -> int:
        """Its faces from left to right."""
        rows = self.ask('SELECT id FROM faces WHERE photo_id = :p ORDER BY "left", id', p=photo)
        return rows[number].id

    def join(self, *photos: int) -> None:
        """As the scanner does it, once it knows that they look the same."""
        first, *others = photos
        known = [first]
        for other in others:
            with Session(self.engine) as session, session.begin():
                copies.wait_for_other_changes(session)
                assert copies.join(session, other, known)
            known.append(other)
        self.match()

    def settle(self) -> None:
        with Session(self.engine) as session, session.begin():
            for picture, best in copies.wrongly_shown(session, 100):
                copies.show(session, best, copies.copies_of(session, picture))
        self.match()

    def shown(self) -> list[int]:
        return [
            row.id for row in self.ask("SELECT id FROM photos WHERE copy_of IS NULL ORDER BY id")
        ]

    def lose(self, photo: int) -> None:
        self.run("UPDATE photo_files SET missing_since = now() WHERE photo_id = :p", p=photo)

    def remove(self, *photos: int) -> None:
        for photo in photos:
            self.lose(photo)
        with Session(self.engine) as session, session.begin():
            remove_gone_photos(session, list(photos))
        self.match()

    def get(self, address: str, client: TestClient | None = None) -> Any:
        answer = (client or self.client).get(f"/api/{address}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def photos_of(self, person: int) -> list[int]:
        return [photo["id"] for photo in self.get(f"search?with={person}")["photos"]]


@pytest.fixture
def library(engine: Engine) -> Iterator[Library]:
    before = matching.RULES
    library = Library(engine)
    library.rules = RULES
    yield library
    matching.RULES = before


# Which copy


@pytest.mark.parametrize(
    ("photos", "best"),
    [
        ([(SMALL, "a.heic"), (LARGE, "b.jpg")], 1),  # the most pixels
        ([(LARGE, "a.webp"), (LARGE, "b.JPG"), (LARGE, "c.HEIC"), (LARGE, "d.png")], 2),
        ([(LARGE, "a.jpg"), (LARGE, "b.jpeg")], 0),  # the one that was there first
    ],
)
def test_the_best_copy_is_shown(
    library: Library, photos: list[tuple[tuple[int, int], str]], best: int
):
    ids = [library.add(size=size, path=path) for size, path in photos]
    library.join(*ids)
    assert library.shown() == [ids[best]]


def test_a_copy_whose_file_is_there_is_shown(library: Library):
    large, middle, small = (library.add(size=size) for size in (LARGE, (3000, 2250), SMALL))
    library.join(small, large, middle)
    assert library.shown() == [large]
    library.lose(large)
    library.settle()
    assert library.shown() == [middle]
    library.run("UPDATE photo_files SET missing_since = NULL")
    library.settle()
    assert library.shown() == [large]
    library.run("UPDATE photo_files SET missing_since = now()")
    library.settle()
    assert library.shown() == [large], "all are missing, and that must not make it disappear"


@pytest.mark.parametrize(("taken_at", "degrees"), [("2023-07-01 12:30", None), (None, 50)])
def test_a_photo_is_not_hidden_behind_one_that_says_less(
    library: Library, taken_at: str | None, degrees: float | None
):
    ids = [library.add(size=LARGE)]
    ids.append(library.add(size=SMALL, taken_at=taken_at, degrees=degrees))
    library.join(*ids)
    assert library.shown() == ids


# Every list


def test_every_list_shows_a_picture_once(library: Library):
    anna, tom = library.person("Anna", only(0)), library.person("Tom", only(5))
    before = library.shown()
    faces: Faces = {0.1: like(0.9), 0.5: like(0.9, 5, 6), 0.8: only(9)}
    large, small = (
        library.add(faces, size, taken_at="2023-07-01 12:30", degrees=50) for size in (LARGE, SMALL)
    )
    asked = library.add({0.1: like(0.6)}, LARGE), library.add({0.1: like(0.6)}, SMALL)
    library.match()
    assert len(library.ask("SELECT FROM questions")) == 2
    assert library.get("people?show=unnamed")["total"] == 1, "both faces of the stranger"
    library.join(large, small)
    library.join(*asked)

    page = library.get("photos")["photos"]
    assert [photo["id"] for photo in page] == [asked[0], large, *reversed(before)]
    assert [photo["copies"] for photo in page] == [1, 1] + [0] * len(before)
    progress = library.get("scan")
    assert (progress["photos"], progress["faces"]) == (len(before) + 2, 2 + 3 + 1)

    assert library.photos_of(anna) == [large, before[0]]
    found = library.get(f"search?with={anna}&with={tom}")
    assert ([photo["id"] for photo in found["photos"]], found["total"]) == ([large], 1)
    assert found["photos"][0]["copies"] == 1
    assert library.get("search?from=2023-01-01")["total"] == 1
    choices = library.get("search/choices")
    assert (choices["photos"], choices["without_location"]) == (4, 3)

    summary = library.get(f"people/{anna}")
    assert (summary["faces"], summary["photos"]) == (2, 2)
    assert len(library.get(f"people/{anna}/faces")["faces"]) == 2
    assert library.get("people?show=unnamed")["total"] == 0, "one face alone is no group"
    assert [one["face_id"] for one in library.get("questions")["questions"]] == [
        library.face(asked[0])
    ]

    similar = library.get(f"search/similar?face={library.face(before[0])}")["photos"]
    assert [(photo["id"], photo["copies"]) for photo in similar] == [(large, 1), (asked[0], 1)]

    [circle] = library.get("map?zoom=0&left=0&top=0&right=1&bottom=1")["circles"]
    assert (circle["photos"], circle["photo_id"]) == (1, large)
    in_circle = library.get(f"map/photos?zoom=0&column={circle['column']}&row={circle['row']}")
    assert [(photo["id"], photo["copies"]) for photo in in_circle["photos"]] == [(large, 1)]
    places = library.get("map/places")
    assert (places["photos"], places["without_location"]) == (1, 3)

    assert library.get(f"photos/{before[0]}/neighbours")["newer"]["id"] == before[1]
    assert library.get(f"photos/{before[1]}/neighbours")["newer"]["id"] == large
    beside = library.get(f"photos/{large}/neighbours")
    assert (beside["newer"]["id"], beside["older"]["id"]) == (asked[0], before[1])


# P5: answers count on every copy


def test_an_answer_on_a_copy_counts_whichever_copy_is_shown(library: Library):
    anna = library.person("Anna", only(0))
    large, small = library.add({0.1: only(7)}, LARGE), library.add({0.1: only(7)}, SMALL)
    library.answer((library.face(small), anna, YES))
    library.join(large, small)
    assert library.shown()[-1] == large
    assert library.who(library.face(large)) == anna
    assert large in library.photos_of(anna)

    library.lose(large)
    library.settle()
    assert small in library.photos_of(anna)
    assert library.get(f"people/{anna}")["photos"] == 2
    library.rebuild()
    library.match()
    assert small in library.photos_of(anna)


@pytest.mark.parametrize("answer", [YES, NO, NOT_SURE])
def test_an_answer_outlives_the_copy_it_was_given_on(library: Library, answer: Any):
    anna = library.person("Anna", only(0))
    faces: Faces = {0.1: only(7) if answer is YES else like(0.9)}
    large, small = library.add(faces, LARGE), library.add(faces, SMALL)
    library.join(large, small)
    library.answer((library.face(large), anna, answer))
    library.remove(large)
    assert library.shown()[-1] == small
    assert library.who(library.face(small)) == (anna if answer is YES else None)
    given = library.ask("SELECT face_id, answer FROM answers ORDER BY id DESC LIMIT 1")
    assert [tuple(row) for row in given] == [(library.face(small), answer.value)]


def test_an_answer_outlives_a_hidden_copy(library: Library):
    anna = library.person("Anna", only(0))
    large, small = library.add({0.1: only(7)}, LARGE), library.add({0.1: only(7)}, SMALL)
    library.answer((library.face(small), anna, YES))
    library.join(large, small)
    library.remove(small)
    assert library.who(library.face(large)) == anna


def test_deleting_a_copy_repeats_only_what_counts(library: Library):
    anna, tom = library.person("Anna", only(0)), library.person("Tom", only(5))
    large, small = library.add({0.1: only(7)}, LARGE), library.add({0.1: only(7)}, SMALL)
    face = library.face(small)
    undone = library.answer((face, anna, YES), (face, anna, NO), (face, anna, YES))
    library.answer((face, tom, YES))
    library.join(large, small)
    with Session(library.engine) as session, session.begin():
        matching.undo_answers(session, undone[:1], None)
    library.remove(small)
    assert library.who(library.face(large)) == tom


def test_an_answered_face_that_the_other_copy_lacks_is_not_lost(library: Library):
    anna = library.person("Anna", only(0))
    large, small = library.add({0.5: only(9)}, LARGE), library.add({0.1: only(7)}, SMALL)
    library.answer((library.face(small), anna, YES))
    library.join(large, small)
    assert large in library.photos_of(anna)
    assert library.who(library.face(large, 0)) == anna
    library.remove(small)
    assert large in library.photos_of(anna)


def test_answers_through_an_old_page_count_for_the_photo_that_is_shown(library: Library):
    anna = library.person("Anna", only(0))
    faces: Faces = {0.1: only(7), 0.5: only(8)}
    large, small = library.add({0.1: only(7)}, LARGE), library.add(faces, SMALL)
    library.join(large, small)
    hidden, alone = library.face(small), library.face(small, 1)
    with Session(library.engine) as session, session.begin():
        given = people.move_faces(session, [hidden], anna, None)
        people.choose_picture(session, anna, hidden, None)
    assert library.who(library.face(large)) == anna
    assert library.get(f"people/{anna}")["face_id"] == library.face(large)
    assert library.get(f"faces/{hidden}")["photo_id"] == large
    [said] = library.get(f"faces/{hidden}/history")["actions"]
    assert [one["answer_id"] for one in said["said"]] == given
    answer = library.client.post(f"/api/faces/{hidden}/history/undo", json={"answers": given})
    assert (answer.status_code, answer.json()["person"]) == (200, None)

    library.answer((alone, anna, YES))
    assert library.who(library.face(large, 1)) == anna


def test_the_main_picture_and_the_group_move_to_the_copy_that_is_shown(library: Library):
    faces: Faces = {0.1: only(3)}
    large, small = library.add(faces, LARGE), library.add(faces, SMALL)
    other = library.add({0.1: like(0.9, 3, 4)})
    library.match()
    group = library.who(library.face(small))
    assert group and library.who(library.face(other)) == group
    library.join(large, small)
    assert library.who(library.face(large)) == library.who(library.face(other)) == group
    with Session(library.engine) as session, session.begin():
        people.name_person(session, group, "Eve", False, None)
        people.choose_picture(session, group, library.face(large), None)
    library.lose(large)
    library.settle()
    summary = library.get(f"people/{group}")
    assert (summary["face_id"], summary["face_chosen"]) == (library.face(small), True)
    assert (summary["name"], summary["photos"]) == ("Eve", 2)


def test_people_can_be_merged_and_deleted_with_answers_on_copies(library: Library):
    anna, tom = library.person("Anna", only(0)), library.person("Tom", only(5))
    large, small = library.add({0.1: only(7)}, LARGE), library.add({0.1: only(7)}, SMALL)
    library.answer((library.face(small), tom, YES))
    library.join(large, small)
    with Session(library.engine) as session, session.begin():
        people.merge(session, anna, [tom], None)
    assert library.who(library.face(large)) == anna
    with Session(library.engine) as session, session.begin():
        people.delete_person(session, anna)
    assert library.who(library.face(large)) is None


@pytest.mark.parametrize("kind", ["two people", "yes and no", "one person twice"])
def test_answers_that_contradict_each_other_keep_photos_apart(library: Library, kind: str):
    anna, tom = library.person("Anna", only(0)), library.person("Tom", only(5))
    faces: Faces = {0.1: only(7), 0.5: only(8)}
    large, small = library.add(faces, LARGE), library.add(faces, SMALL)
    library.answer((library.face(large), anna, YES))
    [given] = library.answer(
        {
            "two people": (library.face(small), tom, YES),
            "yes and no": (library.face(small), anna, NO),
            "one person twice": (library.face(small, 1), anna, YES),
        }[kind]
    )
    for photo in (large, small):
        library.run("INSERT INTO photo_looks (photo_id, compared_with) VALUES (:p, '1')", p=photo)
    library.join(large, small)
    assert library.shown()[-2:] == [large, small]
    waiting = "SELECT count(*) FROM photo_looks WHERE compared_with IS NULL"
    assert library.ask(waiting) == [(0,)]
    library.answer((library.face(large, 1), tom, NO))
    assert library.ask(waiting) == [(2,)], "the scanner compares both again"
    with Session(library.engine) as session, session.begin():
        matching.undo_answer(session, given, None)
    library.join(large, small)
    assert library.shown()[-1] == large
    assert library.who(library.face(large)) == anna


# Not the same picture


def different(library: Library, photo: int, client: TestClient | None = None) -> int:
    return (client or library.client).post(f"/api/photos/{photo}/different").status_code


def test_a_person_can_say_that_it_is_another_picture(library: Library):
    anna = library.person("Anna", only(0))
    faces: Faces = {0.1: like(0.9)}
    large, small, tiny = (library.add(faces, size) for size in (LARGE, SMALL, (1000, 750)))
    library.join(large, small, tiny)
    assert different(library, small) == 204
    library.match()
    assert library.shown()[-2:] == [large, small]
    assert library.photos_of(anna)[:2] == [small, large], "each has its faces again"
    assert different(library, small) == different(library, large) == 404

    with Session(library.engine) as session, session.begin():
        assert not copies.join(session, small, [large, tiny])
        assert copies.candidates(session, small) == []
        copies.work_out_again(session)
    library.join(large, tiny)
    with Session(library.engine) as session, session.begin():
        assert not copies.join(session, small, [large, tiny])

    library.remove(large)  # then it is still another picture than what is left
    with Session(library.engine) as session, session.begin():
        assert not copies.join(session, small, [tiny])
    assert library.shown()[-2:] == [small, tiny]


def test_saying_so_can_be_undone(library: Library):
    large, small, other = library.add(size=LARGE), library.add(size=SMALL), library.add(size=SMALL)
    library.join(large, small, other)
    assert different(library, small) == 204
    [said] = library.get(f"photos/{large}")["different"]
    assert (said["photo_id"], said["by"], said["may_undo"]) == (small, "Owner", True)
    assert library.get(f"photos/{small}")["different"][0]["photo_id"] == large
    undo = f"/api/photos/{large}/different/{said['said']}"
    assert library.client.delete(undo).status_code == 204
    assert library.shown() == [large]
    assert library.client.delete(undo).status_code == 404


def test_undoing_it_waits_for_the_scanner_when_there_are_new_copies(library: Library):
    large, small, other = library.add(size=LARGE), library.add(size=SMALL), library.add(size=SMALL)
    library.join(large, small)
    different(library, small)
    library.join(small, other)
    for photo in (large, small, other):
        library.run("INSERT INTO photo_looks (photo_id, compared_with) VALUES (:p, '1')", p=photo)
    said = library.get(f"photos/{large}")["different"][0]["said"]
    assert library.client.delete(f"/api/photos/{large}/different/{said}").status_code == 204
    assert library.shown() == [large, small, other]
    waiting = library.ask("SELECT photo_id FROM photo_looks WHERE compared_with IS NULL ORDER BY 1")
    assert [row.photo_id for row in waiting] == [small, other]


def test_who_may_say_and_undo_it(library: Library):
    _, eve = join_family(library.app, library.client, "Eve")
    _, tom = join_family(library.app, library.client, "Tom")
    visitor = TestClient(library.app)
    library.client.put("/api/visitors", json={"may_look": True})
    large, small = library.add(size=LARGE), library.add(size=SMALL)
    library.join(large, small)
    assert library.get(f"photos/{large}", visitor)["copies"][0]["files"] == [
        {"name": f"{small}.jpg", "folder": "", "missing": False}
    ]
    assert different(library, small, visitor) == 401
    assert different(library, small, eve) == 204
    [said] = library.get(f"photos/{large}", tom)["different"]
    assert (said["by"], said["by_you"], said["may_undo"]) == ("Eve", False, False)
    assert library.get(f"photos/{large}", visitor)["different"] == []
    undo = f"/api/photos/{large}/different/{said['said']}"
    assert [who.delete(undo).status_code for who in (visitor, tom, eve)] == [401, 403, 204]


# The viewer


def test_the_viewer_lists_all_copies(library: Library):
    anna = library.person("Anna", only(0))
    large = library.add({0.1: like(0.9)}, LARGE, "2023/one.heic")
    small = library.add({0.1: like(0.9)}, SMALL, "export/one.jpg")
    library.lose(small)
    library.join(large, small)
    shown, hidden = library.get(f"photos/{large}"), library.get(f"photos/{small}")
    assert (shown["shown"], hidden["shown"]) == (True, False)
    assert shown["copies"] == [
        {
            **{"id": small, "kind": "photo", "length_ms": None},
            **{"width": 2000, "height": 1500, "shown": False},
            "files": [{"name": "one.jpg", "folder": "export", "missing": True}],
        }
    ]
    assert [(one["id"], one["shown"]) for one in hidden["copies"]] == [(large, True)]
    assert hidden["faces"][0]["person"]["id"] == anna, "as in the photo that is shown"


# Leaving no trace


def everything(library: Library, tables: Collection[str]) -> dict[str, list[tuple[object, ...]]]:
    return {
        table: [tuple(row) for row in library.ask(f"SELECT * FROM {table} ORDER BY 1")]
        for table in tables
    }


def test_nothing_is_lost_and_all_can_be_worked_out_again(library: Library):
    anna = library.person("Anna", only(0))
    faces: Faces = {0.1: like(0.9), 0.5: only(7)}
    large, small = library.add(faces, LARGE), library.add(faces, SMALL)
    library.answer((library.face(small, 1), anna, YES))
    tables = ("photos", "photo_files", "faces", "face_vectors", "answers")
    library.match()
    before = everything(library, tables)
    library.join(large, small)
    assert library.shown()[-1] == large
    with Session(library.engine) as session, session.begin():
        copies.work_out_again(session)
    library.match()
    assert everything(library, tables) == before
    assert library.who(library.face(small, 1)) == anna
    assert library.who(library.face(large, 1)) == anna, "because it looks like that face"


def test_a_photo_that_is_gone_cannot_be_set_apart(library: Library):
    with Session(library.engine) as session, session.begin(), pytest.raises(Gone):
        copies.set_apart(session, 1, 1)


def test_deleting_all_copies_deletes_all(library: Library):
    anna = library.person("Anna", only(0))
    before = library.shown()
    large, small = library.add({0.1: only(7)}, LARGE), library.add({0.1: only(7)}, SMALL)
    library.answer((library.face(small), anna, YES))
    library.join(large, small)
    library.remove(large, small)
    assert library.shown() == before
    assert library.ask("SELECT count(*) FROM answers") == [(1,)]
    with library.engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM faces")) == 1
