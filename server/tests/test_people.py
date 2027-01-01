"""P1, P2, P3, P7, P8 and P9: what users do with people, and that it lasts. Uses made-up vectors."""

import copy
import io
import random
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from test_matching import (
    NO,
    NOT_SURE,
    RULES,
    YES,
    Album,
    check_answers,
    close_to,
    expected_matches,
    like,
    only,
    some_times,
    turned,
)

from face import matching, people
from face.app import create_app
from face.library import remove_gone_photos
from face.matching import Gone, Rules
from face.storage import Storage
from face.tables import AnswerKind


class Family(Album):
    """An album whose people are changed the way the website does it."""

    def __init__(self, engine: Engine, storage: Storage) -> None:
        super().__init__(engine)
        self.storage = storage
        settings = settings_for(engine.url.render_as_string(hide_password=False))
        self.app = create_app(settings.model_copy(update={"storage_dir": storage.previews.parent}))
        self.client = TestClient(self.app)
        self.client.post("/api/setup", json={"name": "Owner", "password": "a long password"})

    def get(self, address: str, **options: object) -> Any:
        answer = self.client.get(f"/api/people{address}", params=options)  # type: ignore[arg-type]
        assert answer.status_code == 200, answer.text
        return answer.json()

    def send(self, address: str, expected: int = 200, method: str = "POST", **body: object) -> Any:
        answer = self.client.request(method, f"/api/people{address}", json=body)
        assert answer.status_code == expected, answer.text
        return answer.json() if answer.content else None

    def name(self, person: int, name: str, expected: int = 200, **more: object) -> Any:
        return self.send(f"/{person}/name", expected, "PUT", name=name, **more)

    def group(self, *vectors: matching.Sequence[float]) -> tuple[int, list[int]]:
        """Faces that the software puts into one group."""
        faces = [self.scan(tuple(vector))[0] for vector in vectors]
        [group] = {self.who(face) for face in faces}
        assert group
        return group, faces

    def lasting(self) -> dict[int, tuple[int, str | None, bool]]:
        """The person of each face that belongs to one that a user has touched."""
        rows = self.ask(
            "SELECT face_id, p.id, name, hidden FROM face_people JOIN people p ON p.id = person_id"
            " WHERE decided_by = 'user'"
        )
        return {row[0]: tuple(row[1:]) for row in rows}

    def after_everything(self) -> None:
        """A rescan, a rebuild and other limits must not change what users said."""
        before = self.lasting()
        photos = self.ask("SELECT id FROM photos ORDER BY id")

        def check() -> None:
            self.match()
            assert self.lasting() == before
            check_answers(self)

        check()
        self.run("UPDATE photos SET matched_with = NULL")
        check()
        self.rebuild()
        check()
        for upper in (0.95, 0.4):
            self.rules = Rules("test", upper, upper - 0.1, upper)
            check()
            self.rebuild()
            check()
        self.rules = RULES
        check()
        assert self.ask("SELECT id FROM photos ORDER BY id") == photos


@pytest.fixture
def family(engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Family:
    monkeypatch.setattr(matching, "RULES", RULES)
    return Family(engine, Storage(tmp_path))


# Lists


def test_people_are_listed_by_name_and_groups_by_size(family: Family):
    small, _ = family.group(only(0), only(0))
    large, faces = family.group(only(3), only(3), only(3))
    for name in ("tom", "Eve", "Anna"):
        family.person(name, only(6 + len(name)))
    empty = family.person("Zoe")
    hidden, _ = family.group(only(5), only(5))
    family.send("/hide", 204, people=[hidden], hidden=True)

    named = family.get("")
    assert [one["name"] for one in named["people"]] == ["Anna", "Eve", "tom", "Zoe"]
    assert named["people"][3] == {
        "id": empty,
        "name": "Zoe",
        "hidden": False,
        "faces": 0,
        "photos": 0,
        "movies": 0,
        "face_id": None,
        "face_chosen": False,
    }
    unnamed = family.get("", show="unnamed")
    assert [(one["id"], one["faces"]) for one in unnamed["people"]] == [(large, 3), (small, 2)]
    assert unnamed["people"][0]["face_id"] in faces
    assert [one["id"] for one in family.get("", show="hidden")["people"]] == [hidden]


def test_a_movie_counts_once_however_often_someone_is_in_it(family: Family):
    """M7, and a stranger who is in a single movie does not come before the family."""
    anna = family.person("Anna", only(0))
    faces = family.movie(*[like(0.9)] * 5)
    strangers = family.movie(*[only(5)] * 4)
    family_member, _ = family.group(only(7), only(7))
    one = family.get(f"/{anna}")
    assert (one["faces"], one["photos"]) == (6, 2)
    assert [face["id"] for face in family.get(f"/{anna}/faces")["faces"][:5]] == faces[::-1]
    groups = family.get("", show="unnamed")["people"]
    assert [(group["id"], group["faces"], group["photos"]) for group in groups] == [
        (family_member, 2, 2),
        (family.who(strangers[0]), 4, 1),
    ]


def test_naming_a_group_settles_all_its_moments(family: Family):
    faces = family.movie(turned(0), turned(1), turned(2))
    group = family.who(faces[0])
    assert group
    family.name(group, "Anna")
    [photo] = family.scan(turned(20))
    assert [family.who(face) for face in (*faces, photo)] == [group] * 4
    family.after_everything()
    family.send(f"/{group}/faces/remove", faces=[faces[1]])
    assert (family.who(faces[0]), family.who(faces[1])) == (group, None)
    family.after_everything()


def test_people_come_in_pages(family: Family):
    for number in range(5):
        family.person(f"Person {number}")
    pages = [family.get("", offset=offset, limit=2) for offset in (0, 2, 4, 6)]
    assert [len(page["people"]) for page in pages] == [2, 2, 1, 0]
    assert {page["total"] for page in pages} == {5}
    assert len({one["id"] for page in pages for one in page["people"]}) == 5


def test_faces_of_a_person_come_in_pages_and_say_who_decided(family: Family):
    anna = family.person("Anna", only(0))
    [sure] = family.ask("SELECT face_id FROM face_people")[0]
    guesses = [family.scan(like(0.9))[0] for _ in range(4)]
    first = family.get(f"/{anna}/faces", limit=3)
    second = family.get(f"/{anna}/faces", limit=3, before=first["faces"][-1]["id"])
    faces = first["faces"] + second["faces"]
    assert (first["has_older"], second["has_older"]) == (True, False)
    assert [face["id"] for face in faces] == [*reversed(guesses), sure]
    assert [face["confirmed"] for face in faces] == [False] * 4 + [True]
    photo_of = {row[0]: row[1] for row in family.ask("SELECT id, photo_id FROM faces")}
    assert all(face["photo_id"] == photo_of[face["id"]] for face in faces)


def test_the_face_to_show_is_confirmed_and_then_the_largest(family: Family):
    anna = family.person("Anna", only(0))
    [sure] = family.ask("SELECT face_id FROM face_people")[0]
    [other] = family.scan(like(0.9))
    [largest] = family.scan(like(0.9))
    family.run("UPDATE photos SET width = 100 WHERE id > 1")
    assert family.get(f"/{anna}")["face_id"] == sure
    family.send(f"/{anna}/faces", faces=[other, largest])
    family.run('UPDATE faces SET "right" = 0.5 WHERE id = :f', f=other)
    assert family.get(f"/{anna}")["face_id"] == largest


# P9: the main picture


def picture(family: Family, person: int) -> tuple[int | None, bool]:
    """The face that stands for a person, and whether a user chose it. The same in every list."""
    one = family.get(f"/{person}")
    show = "hidden" if one["hidden"] else "named" if one["name"] else "unnamed"
    assert one in family.get("", show=show)["people"]
    return one["face_id"], one["face_chosen"]


def choose(family: Family, person: int, face: int, expected: int = 200) -> Any:
    return family.send(f"/{person}/picture", expected, "PUT", face=face)


def face_of(family: Family, person: int) -> int:
    return family.ask("SELECT min(face_id) FROM face_people WHERE person_id = :p", p=person)[0][0]


def test_a_chosen_picture_lasts_until_the_software_may_pick_again(family: Family):
    anna = family.person("Anna", only(0), like(0.9))
    first = face_of(family, anna)
    assert picture(family, anna) == (first, False)
    answers = family.ask("SELECT * FROM answers")
    answer = choose(family, anna, first + 1)
    assert (answer["face_id"], answer["face_chosen"]) == (first + 1, True)
    assert family.ask("SELECT * FROM answers") == answers, "it was confirmed already"
    family.after_everything()
    family.name(anna, "Ania")
    family.send("/hide", 204, people=[anna], hidden=True)
    assert picture(family, anna) == (first + 1, True)

    answer = family.send(f"/{anna}/picture", 200, "DELETE")
    assert (answer["face_id"], answer["face_chosen"]) == (first, False)
    family.send(f"/{anna}/picture", 200, "DELETE")  # twice does no harm
    assert picture(family, anna) == (first, False)


def test_choosing_a_guess_confirms_it(family: Family):
    """Other limits could otherwise take the face away from Anna, and her picture with it."""
    anna = family.person("Anna", only(0))
    [guess] = family.scan(like(0.75))
    choose(family, anna, guess)
    assert family.lasting()[guess] == (anna, "Anna", False)
    given = family.ask("SELECT answer, user_id FROM answers WHERE face_id = :f", f=guess)
    assert given == [("yes", 1)]
    family.after_everything()
    family.rules = Rules("test", 0.95, 0.9, 0.95)
    family.rebuild()
    family.match()
    assert picture(family, anna) == (guess, True)
    family.send(f"/{anna}/picture", 200, "DELETE")
    assert family.who(guess) == anna, "still confirmed"


def test_choosing_a_picture_for_a_group_makes_the_group_last(family: Family):
    group, faces = family.group(only(0), only(0), only(0))
    choose(family, group, faces[2])
    assert family.lasting() == {face: (group, None, False) for face in faces}
    family.after_everything()
    family.name(group, "Anna")
    assert picture(family, group) == (faces[2], True)


def test_the_software_picks_again_when_the_chosen_photo_is_deleted(family: Family):
    anna = family.person("Anna", only(0), like(0.9))
    first = face_of(family, anna)
    choose(family, anna, first)
    photo = family.ask("SELECT photo_id FROM faces WHERE id = :f", f=first)[0][0]
    with Session(family.engine) as session, session.begin():
        remove_gone_photos(session, [photo])
    assert picture(family, anna) == (first + 1, False)
    family.after_everything()


@pytest.mark.parametrize("rejected", [True, False])
def test_a_choice_counts_only_while_the_face_is_this_person(family: Family, rejected: bool):
    anna, tom = family.person("Anna", only(0), only(0)), family.person("Tom", only(5))
    first, toms = face_of(family, anna), face_of(family, tom)
    choose(family, anna, first)
    if rejected:
        family.send(f"/{anna}/faces/remove", faces=[first])
    else:
        family.send(f"/{tom}/faces", faces=[first])
        family.run('UPDATE faces SET "right" = 0.5 WHERE id = :f', f=first)
        assert picture(family, tom) == (toms, False), "nobody chose it for Tom"
    assert picture(family, anna) == (first + 1, False)
    family.after_everything()
    # It was a mistake. Correcting it brings everything back.
    family.send(f"/{anna}/faces", faces=[first])
    assert picture(family, anna) == (first, True)


def test_undoing_an_answer_never_leaves_someone_else_as_the_picture(family: Family):
    anna = family.person("Anna", only(0))
    [doubtful] = family.scan(like(0.6))
    [answer] = family.answer((doubtful, anna, YES))
    choose(family, anna, doubtful)
    family.undo(answer)
    assert picture(family, anna) == (face_of(family, anna), False)
    assert family.question(doubtful) == anna
    family.answer((doubtful, anna, YES))
    assert picture(family, anna) == (doubtful, True)


@pytest.mark.parametrize(
    ("chosen_for", "wins"),
    [("both", "Anna"), ("Anna", "Anna"), ("Ann", "Ann"), ("neither", None)],
)
def test_after_merging_the_chosen_picture_of_who_stays_wins(
    family: Family, chosen_for: str, wins: str | None
):
    last: dict[str, int] = {}
    ids = {name: family.person(name, only(n), only(n)) for n, name in enumerate(("Anna", "Ann"))}
    for name, person in ids.items():
        last[name] = face_of(family, person) + 1  # the software would pick the one before it
        if chosen_for in (name, "both"):
            choose(family, person, last[name])
    family.send(f"/{ids['Anna']}/merge", others=[ids["Ann"]])
    if wins:
        assert picture(family, ids["Anna"]) == (last[wins], True)
    else:
        assert picture(family, ids["Anna"]) == (last["Anna"] - 1, False)
    family.after_everything()


def test_merging_ignores_a_choice_that_no_longer_counts(family: Family):
    anna, ann = family.person("Anna", only(0), only(0)), family.person("Ann", only(3), only(3))
    tom = family.person("Tom", only(6))
    lost, chosen = face_of(family, anna), face_of(family, ann) + 1
    choose(family, anna, lost)
    choose(family, ann, chosen)
    family.send(f"/{tom}/faces", faces=[lost])
    family.send(f"/{anna}/merge", others=[ann])
    assert picture(family, anna) == (chosen, True)


def test_merging_into_a_group_keeps_the_picture_of_the_one_with_the_name(family: Family):
    anna = family.person("Anna", only(5), only(5))
    group, faces = family.group(only(0), only(0))
    chosen = face_of(family, anna) + 1
    choose(family, group, faces[1])
    choose(family, anna, chosen)
    family.send(f"/{group}/merge", others=[anna])
    assert picture(family, group) == (chosen, True)


def test_a_deleted_person_takes_the_choice_along(family: Family):
    anna = family.person("Anna", only(0), only(0))
    first = face_of(family, anna)
    choose(family, anna, first + 1)
    family.send(f"/{anna}", 204, "DELETE")
    family.match()
    group = family.who(first)
    assert group
    assert group != anna
    assert picture(family, group) == (first, False)


def test_only_a_face_of_this_person_can_be_the_picture(family: Family):
    anna, tom = family.person("Anna", only(0)), family.person("Tom", only(5))
    before = family.ask("SELECT * FROM answers"), family.ask("SELECT * FROM people")
    choose(family, anna, face_of(family, tom), expected=404)
    choose(family, anna, 999, expected=404)
    choose(family, 99, face_of(family, anna), expected=404)
    choose(family, anna, 2**63, expected=422)
    family.send("/99/picture", 404, "DELETE")
    assert (family.ask("SELECT * FROM answers"), family.ask("SELECT * FROM people")) == before


# P1 and P7: names


def test_naming_a_group_lasts_and_finds_the_rest_of_the_person(family: Family):
    group, faces = family.group(turned(0), turned(5), turned(10))
    [doubtful] = family.scan(turned(65))
    answer = family.name(group, "Anna")
    assert (answer["id"], answer["name"], answer["faces"]) == (group, "Anna", 3)
    assert family.question(doubtful) == group
    assert family.lasting() == {face: (group, "Anna", False) for face in faces}
    users = family.ask("SELECT DISTINCT user_id, answer FROM answers")
    assert users == [(1, "yes")]
    family.after_everything()


def test_renaming_changes_only_the_name(family: Family):
    anna = family.person("Ana", only(0))
    family.scan(like(0.9))
    before = family.people_and_questions(), family.ask("SELECT * FROM answers")
    assert family.name(anna, "Anna")["name"] == "Anna"
    assert (family.people_and_questions(), family.ask("SELECT * FROM answers")) == before
    family.after_everything()


@pytest.mark.parametrize("name", ["anna maria", "  Anna   Maria ", "ANNA\u00a0MARIA"])
def test_a_name_that_exists_is_a_question_and_never_a_merge(family: Family, name: str):
    anna = family.person("Anna Maria", only(5))
    group, _ = family.group(only(0), only(0))
    detail = family.name(group, name, expected=409)["detail"]
    assert detail["reason"] == "name taken"
    assert [(one["id"], one["faces"]) for one in detail["people"]] == [(anna, 1)]
    assert family.get(f"/{group}")["name"] is None
    assert family.ask("SELECT count(*) FROM answers") == [(1,)]
    assert family.name(group, name, same_name=True)["name"] == " ".join(name.split())
    assert len(family.get("")["people"]) == 2


def test_a_hidden_person_with_that_name_is_offered_too(family: Family):
    anna = family.person("Anna", only(5))
    family.send("/hide", 204, people=[anna], hidden=True)
    detail = family.name(family.person(None, only(0)), "anna", expected=409)["detail"]
    assert [(one["id"], one["hidden"]) for one in detail["people"]] == [(anna, True)]


def test_a_person_can_change_the_capitals_of_their_own_name(family: Family):
    anna = family.person("anna")
    assert family.name(anna, "Anna")["name"] == "Anna"


def test_accents_written_in_two_ways_are_one_name(family: Family):
    family.person("Zo\u00eb")
    family.name(family.person(None, only(0)), "Zoe\u0308", expected=409)


@pytest.mark.parametrize("name", ["", "   ", "a\nb", "x" * 101])
def test_names_nobody_could_read_are_refused(family: Family, name: str):
    family.name(family.person("Anna"), name, expected=422)


# P2: merging


def test_merging_two_groups_lasts(family: Family):
    one, faces = family.group(only(0), only(0))
    two, others = family.group(only(5), only(5), only(5))
    answer = family.send(f"/{one}/merge", others=[two])
    assert (answer["id"], answer["name"], answer["faces"]) == (one, None, 5)
    assert family.client.get(f"/api/people/{two}").status_code == 404
    assert family.lasting() == {face: (one, None, False) for face in faces + others}
    family.after_everything()


def test_merging_several_people_keeps_the_name_and_who_said_what(family: Family):
    anna, tom = family.person("Anna", only(0)), family.person("Anna Smith", only(3))
    group, _ = family.group(only(6), only(6))
    family.run("UPDATE people SET created_at = '2020-01-01'")
    [guess] = family.scan(like(0.9, 3, 4))
    [doubtful] = family.scan(like(0.6, 3, 8))
    old = family.ask(
        "SELECT face_id, user_id, answered_at FROM answers WHERE person_id = :p", p=tom
    )
    answer = family.send(f"/{anna}/merge", others=[tom, group])
    assert (answer["name"], answer["faces"]) == ("Anna", 5)
    assert (family.who(guess), family.question(doubtful)) == (anna, anna)
    copied = family.ask(
        "SELECT face_id, user_id, answered_at FROM answers WHERE face_id = :f", f=old[0][0]
    )
    assert copied == old
    assert family.ask("SELECT id FROM people") == [(anna,)]
    family.after_everything()


@pytest.mark.parametrize("hidden", [True, False])
def test_a_name_is_not_lost_when_its_person_is_merged_into_a_group(family: Family, hidden: bool):
    anna = family.person("Anna", only(5))
    group, _ = family.group(only(0), only(0))
    [doubtful] = family.scan(like(0.6))
    family.send("/hide", 204, people=[anna if hidden else group], hidden=True)
    answer = family.send(f"/{group}/merge", others=[anna])
    assert (answer["id"], answer["name"], answer["hidden"]) == (group, "Anna", hidden)
    assert family.question(doubtful) == (None if hidden else group)
    family.after_everything()


@pytest.mark.parametrize(
    ("about_anna", "about_other", "expected"),
    [
        (NO, YES, YES),  # moved from one to the other, before noticing that they are one person
        (YES, NO, YES),
        (NO, None, NO),
        (None, NO, NO),
        (NO, NOT_SURE, NO),
        (NOT_SURE, NO, NO),
        (None, NOT_SURE, NOT_SURE),
        (NOT_SURE, None, NOT_SURE),
        (NOT_SURE, YES, YES),
    ],
)
@pytest.mark.parametrize("anna_first", [True, False])
def test_merging_with_answers_about_the_same_face(
    family: Family,
    about_anna: AnswerKind | None,
    about_other: AnswerKind | None,
    expected: AnswerKind,
    anna_first: bool,
):
    anna, other = family.person("Anna", only(0)), family.person("Ann", like(0.9))
    [face] = family.scan(like(0.95))
    answers = [(face, anna, about_anna), (face, other, about_other)]
    for one, person, kind in answers if anna_first else answers[::-1]:
        if kind:
            family.answer((one, person, kind))
    family.send(f"/{anna}/merge", others=[other])
    given = family.ask("SELECT answer FROM answers WHERE face_id = :f ORDER BY id", f=face)
    assert given[-1] == (expected.value,)
    assert family.who(face) == (anna if expected is YES else None)
    # Ann's face is a new and clear reason to ask about Anna once more.
    asked_again = (about_anna, about_other) == (NOT_SURE, None)
    assert family.question(face) == (anna if asked_again else None)
    family.after_everything()


def test_merging_does_not_bring_back_an_answer_that_was_overruled(family: Family):
    anna, ann, tom = (family.person(name, only(n)) for n, name in enumerate(("Anna", "Ann", "Tom")))
    [face] = family.scan(only(6))
    family.answer((face, ann, YES), (face, tom, YES))
    family.send(f"/{anna}/merge", others=[ann])
    assert family.who(face) == tom
    family.after_everything()


@pytest.mark.parametrize(
    ("answers", "stays_with_anna"),
    [
        ([NO], True),
        ([NOT_SURE], True),
        ([NO, YES], False),  # the "no" counts again
        ([NOT_SURE, NO], False),  # and so does the "not sure"
    ],
)
def test_merging_does_not_bring_back_an_undone_answer(
    family: Family, answers: list[AnswerKind], stays_with_anna: bool
):
    anna, ann = family.person("Anna", only(0)), family.person("Ann", only(3))
    [face] = family.scan(like(0.9))
    numbers = [family.answer((face, ann, answer))[0] for answer in answers]
    family.undo(numbers[-1])
    family.send(f"/{anna}/merge", others=[ann])
    assert family.who(face) == (anna if stays_with_anna else None)
    family.after_everything()


def test_merging_someone_with_themselves_changes_nothing(family: Family):
    anna = family.person("Anna", only(0))
    assert family.send(f"/{anna}/merge", others=[anna])["faces"] == 1


# P3: wrong faces


def test_faces_taken_away_stay_away(family: Family):
    anna = family.person("Anna", only(0))
    wrong = [family.scan(like(0.9))[0] for _ in range(2)]
    [right] = family.scan(like(0.95))
    assert family.send(f"/{anna}/faces/remove", faces=wrong)["faces"] == 2
    family.match()
    assert family.who(right) == anna
    assert family.who(wrong[0]) == family.who(wrong[1]) != anna
    family.after_everything()
    assert anna not in {family.who(face) for face in wrong}


def test_a_face_taken_away_from_a_group_does_not_come_back(family: Family):
    group, faces = family.group(only(0), only(0), only(0))
    assert family.send(f"/{group}/faces/remove", faces=faces[:1])["faces"] == 2
    family.after_everything()
    assert family.who(faces[0]) is None
    assert [family.who(face) for face in faces[1:]] == [group] * 2


def test_not_all_faces_can_be_taken_away_from_a_group(family: Family):
    group, faces = family.group(only(0), only(0))
    family.send(f"/{group}/faces/remove", 409, faces=faces)
    assert family.ask("SELECT count(*) FROM answers") == [(0,)]
    anna = family.person("Anna", only(5))
    [[face]] = family.ask("SELECT face_id FROM face_people WHERE person_id = :p", p=anna)
    assert family.send(f"/{anna}/faces/remove", faces=[face])["faces"] == 0


def test_faces_move_to_another_person(family: Family):
    anna, tom = family.person("Anna", only(0)), family.person("Tom", only(5))
    faces = [family.scan(like(0.9, 0, other))[0] for other in (2, 3, 4)]
    assert family.send(f"/{tom}/faces", faces=[*faces[:2], faces[0]])["faces"] == 3
    assert [family.who(face) for face in faces] == [tom, tom, anna]
    kinds = family.ask(
        "SELECT person_id, answer FROM answers WHERE face_id = :f ORDER BY id", f=faces[0]
    )
    assert kinds == [(anna, "no"), (tom, "yes")]
    family.after_everything()
    family.send(f"/{tom}/faces/remove", faces=faces[:1])
    family.match()
    assert family.who(faces[0]) != anna, "it was moved away from there"


def test_moving_a_face_where_it_is_confirms_it_once(family: Family):
    anna = family.person("Anna", only(0))
    [face] = family.scan(like(0.9))
    for _ in range(2):
        family.send(f"/{anna}/faces", faces=[face])
    assert family.lasting()[face] == (anna, "Anna", False)
    assert family.ask("SELECT count(*) FROM answers") == [(2,)]


def test_moving_a_face_to_a_group_keeps_the_group(family: Family):
    group, faces = family.group(only(0), only(0))
    [face] = family.scan(only(5))
    assert family.send(f"/{group}/faces", faces=[face])["faces"] == 3
    assert family.lasting().keys() == {*faces, face}
    family.after_everything()


def test_a_group_disappears_when_its_faces_have_moved(family: Family):
    group, faces = family.group(only(0), only(0))
    anna = family.person("Anna", only(5))
    family.send(f"/{anna}/faces", faces=faces)
    assert family.ask("SELECT id FROM people") == [(anna,)], str(group)


@pytest.mark.parametrize("name", ["Eve", None])
def test_faces_move_to_a_new_person(family: Family, name: str | None):
    anna = family.person("Anna", only(0))
    [face] = family.scan(like(0.9))
    eve = family.send("", 201, faces=[face], name=name)
    assert (eve["name"], eve["faces"], eve["face_id"]) == (name, 1, face)
    assert family.get(f"/{anna}")["faces"] == 1
    family.after_everything()


def undo(family: Family, answers: list[int], expected: int = 204) -> None:
    response = family.client.post("/api/faces/undo", json={"answers": answers})
    assert response.status_code == expected, response.text


def test_undoing_a_move_brings_every_face_back_to_its_person(family: Family):
    anna, tom = family.person("Anna", only(0)), family.person("Tom", only(5))
    [first] = family.ask("SELECT face_id FROM face_people WHERE person_id = :p", p=anna)[0]
    [guess] = family.scan(like(0.9))
    before = family.people_and_questions(), family.lasting()
    moved = family.send(f"/{tom}/faces", faces=[first, guess])
    assert moved["faces"] == 3
    undo(family, moved["answers"])
    assert (family.people_and_questions(), family.lasting()) == before
    undo(family, moved["answers"])  # twice changes nothing more
    assert family.lasting() == before[1]
    family.after_everything()


def test_undoing_takes_a_person_back_who_was_only_made_for_it(family: Family):
    anna = family.person("Anna", only(0))
    [face] = family.scan(like(0.9))
    eve = family.send("", 201, faces=[face], name="Eve")
    undo(family, eve["answers"])
    assert family.who(face) == anna
    assert family.ask("SELECT id FROM people") == [(anna,)]
    undo(family, eve["answers"], 404)

    # But not when someone has said more about them since.
    eve = family.send("", 201, faces=[face], name="Eve")
    [other] = family.scan(only(5))
    family.send(f"/{eve['id']}/faces", faces=[other])
    undo(family, eve["answers"])
    assert (family.who(face), family.who(other)) == (anna, eve["id"])
    family.after_everything()


def test_undoing_keeps_what_someone_said_later(family: Family):
    anna, tom = family.person("Anna", only(0)), family.person("Tom", only(5))
    [face] = family.scan(like(0.9))
    first = family.send(f"/{tom}/faces", faces=[face])
    family.send(f"/{tom}/faces/remove", faces=[face])
    undo(family, first["answers"])
    assert family.who(face) == anna
    assert (face, tom) in {
        tuple(row) for row in family.ask("SELECT face_id, person_id FROM answers WHERE id > 0")
    }


def test_undoing_what_was_taken_away(family: Family):
    anna = family.person("Anna", only(0))
    [face] = family.scan(like(0.9))
    away = family.send(f"/{anna}/faces/remove", faces=[face])
    assert family.who(face) != anna
    undo(family, away["answers"])
    assert family.who(face) == anna
    family.after_everything()


def test_a_face_moved_away_from_a_question_is_not_asked_about_again(family: Family):
    anna, tom = family.person("Anna", only(0)), family.person("Tom", only(5))
    [face] = family.scan(like(0.6))
    asked = "SELECT person_id FROM questions WHERE face_id = :f"
    assert family.ask(asked, f=face) == [(anna,)]
    moved = family.send(f"/{tom}/faces", faces=[face], instead_of=anna)
    family.send(f"/{tom}/faces/remove", faces=[face])
    family.match()
    assert family.ask(asked, f=face) == [], "it is neither Tom nor Anna"
    later = family.ask("SELECT max(id) FROM answers")[0][0]
    undo(family, [*moved["answers"], later])
    assert family.ask(asked, f=face) == [(anna,)]
    # Someone who was deleted meanwhile does not get in the way.
    family.send(f"/{tom}/faces", faces=[face], instead_of=9999)
    assert family.who(face) == tom


def test_one_face_says_who_it_is(family: Family):
    anna = family.person("Anna", only(0))
    [guess, stranger] = [family.scan(like(0.9))[0], family.scan(only(5))[0]]

    def look(face: int, expected: int = 200) -> Any:
        response = family.client.get(f"/api/faces/{face}")
        assert response.status_code == expected
        return response.json()

    found = look(guess)
    assert (found["person"], found["confirmed"]) == ({"id": anna, "name": "Anna"}, False)
    family.send(f"/{anna}/faces", faces=[guess])
    assert look(guess)["confirmed"]
    assert look(stranger)["confirmed"] is False
    look(9999, 404)


def test_a_new_person_with_a_name_that_exists_is_a_question(family: Family):
    family.person("Anna", only(0))
    [face] = family.scan(only(5))
    assert family.send("", 409, faces=[face], name="ANNA")["detail"]["reason"] == "name taken"
    assert family.ask("SELECT count(*) FROM people") == [(1,)]
    family.send("", 201, faces=[face], name="ANNA", same_name=True)


# P7: deleting


def test_deleting_a_person_leaves_photos_and_files(family: Family):
    anna, tom = family.person("Anna", only(0), only(0)), family.person("Tom", like(0.75))
    [[content]] = family.ask("SELECT content_hash FROM photos WHERE id = 1")
    preview = family.storage.preview(content)
    preview.parent.mkdir(parents=True)
    preview.write_bytes(b"preview")
    [face] = family.scan(like(0.99))
    [ruled_out] = family.scan(like(0.98))
    family.answer((ruled_out, anna, NO))
    before = family.ask("SELECT * FROM photos ORDER BY id"), family.ask("SELECT * FROM faces")
    family.send(f"/{anna}", 204, "DELETE")
    assert family.who(face) == tom, "now the most similar person"
    assert family.ask("SELECT count(*) FROM answers WHERE person_id = :p", p=anna) == [(0,)]
    family.match()
    after = family.ask("SELECT * FROM photos ORDER BY id"), family.ask("SELECT * FROM faces")
    assert [row[0] for row in after[0]] == [row[0] for row in before[0]]
    assert after[1] == before[1]
    assert preview.read_bytes() == b"preview"
    family.after_everything()


def test_the_faces_of_a_deleted_person_return_to_groups(family: Family):
    anna = family.person("Anna", only(0), only(0))
    other = family.person("Other", only(6))
    faces = [row[0] for row in family.ask("SELECT face_id FROM face_people WHERE person_id = 1")]
    family.send(f"/{other}/faces", faces=faces[:1])
    family.send(f"/{anna}/faces", faces=faces[:1])
    family.send(f"/{anna}", 204, "DELETE")
    family.after_everything()
    assert family.groups() == {frozenset(faces)}
    assert family.name(family.who(faces[0]) or 0, "Anna")["faces"] == 2, "the name is free again"


def test_a_group_cannot_be_deleted(family: Family):
    group, _ = family.group(only(0), only(0))
    family.send(f"/{group}", 409, "DELETE")


# P8: hiding


def test_hidden_groups_stay_hidden_and_collect_their_faces(family: Family):
    groups = [family.group(only(n), only(n))[0] for n in (0, 4)]
    family.send("/hide", 204, people=groups, hidden=True)
    assert family.get("", show="unnamed")["total"] == 0
    [new] = family.scan(like(0.9))
    assert family.who(new) == groups[0]
    family.after_everything()
    assert family.get("", show="hidden")["total"] == 2
    family.send("/hide", 204, people=groups, hidden=False)
    family.after_everything()
    assert family.get("", show="unnamed")["total"] == 2


def test_nobody_is_asked_about_a_hidden_person(family: Family):
    anna = family.person("Anna", only(0))
    [guess] = family.scan(like(0.9))
    [doubtful] = family.scan(like(0.6, 0, 2))
    answers = family.ask("SELECT * FROM answers")
    for hidden, asked in ((True, None), (False, anna)):
        family.send("/hide", 204, people=[anna], hidden=hidden)
        assert (family.who(guess), family.question(doubtful)) == (anna, asked)
        family.after_everything()
    assert family.ask("SELECT * FROM answers") == answers, "nothing was said about its faces"


# Things that are gone, and several users


def test_an_action_on_something_that_is_gone_stores_nothing(family: Family):
    anna = family.person("Anna", only(0))
    [face] = family.scan(like(0.9))
    before = family.ask("SELECT * FROM answers"), family.ask("SELECT * FROM people")
    family.name(99, "Tom", expected=404)
    family.send("/99/merge", 404, others=[anna])
    family.send(f"/{anna}/merge", 404, others=[99])
    family.send("/99/faces", 404, faces=[face])
    family.send(f"/{anna}/faces", 404, faces=[face, 99])
    family.send(f"/{anna}/faces/remove", 404, faces=[face, 99])
    family.send("", 404, faces=[face, 99], name="Tom")
    family.send("/hide", 404, people=[anna, 99], hidden=True)
    family.send("/99", 404, "DELETE")
    for address in ("/api/people/99", "/api/people/99/faces", "/api/faces/99/picture"):
        assert family.client.get(address).status_code == 404
    assert (family.ask("SELECT * FROM answers"), family.ask("SELECT * FROM people")) == before


def test_numbers_the_database_cannot_hold_are_refused(family: Family):
    anna = family.person("Anna")
    family.send(f"/{anna}/faces", 422, faces=[2**63])
    family.send(f"/{anna}/faces", 422, faces=[])
    assert family.client.get(f"/api/people/{2**63}").status_code == 422
    assert family.client.get(f"/api/faces/{2**63}/picture").status_code == 422


def at_once(*actions: Callable[[], object]) -> list[BaseException | None]:
    """Runs all of them at the same moment, and gives what went wrong in each."""
    results: list[BaseException | None] = [None] * len(actions)
    start = threading.Barrier(len(actions))

    def run(number: int, action: Callable[[], object]) -> None:
        start.wait()
        try:
            action()
        except BaseException as error:
            results[number] = error

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(actions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def test_two_users_merge_the_same_people_in_opposite_directions(family: Family):
    one, two = family.person("One", only(0)), family.person("Two", only(5))

    def merging(stays: int, goes: int) -> Callable[[], None]:
        def merge() -> None:
            with Session(family.engine) as session, session.begin():
                people.merge(session, stays, [goes], None)

        return merge

    results = at_once(merging(one, two), merging(two, one))
    assert [type(result) for result in results if result] == [Gone]
    assert [
        faces for _, faces in family.ask("SELECT person_id, count(*) FROM face_people GROUP BY 1")
    ] == [2]
    family.after_everything()


def test_users_change_people_while_the_scanner_works(family: Family):
    anna = family.person("Anna", only(0))
    faces, others = zip(*[family.photo(like(0.9), only(5)) for _ in range(20)], strict=True)
    group = family.person(None, only(8))

    def take_away() -> None:
        for face in faces[:10]:
            with Session(family.engine) as session, session.begin():
                people.take_faces_away(session, [face], anna, None)

    def change() -> None:
        with Session(family.engine) as session, session.begin():
            people.name_person(session, group, "Tom", False, None)
        with Session(family.engine) as session, session.begin():
            people.move_faces(session, others[10:12], group, None)

    assert at_once(family.match, family.match, take_away, change) == [None] * 4
    family.match()
    assert [family.who(face) == anna for face in faces] == [False] * 10 + [True] * 10
    assert {family.who(face) for face in others} == {group}, "they all look like the moved ones"
    family.after_everything()


# Many actions in any order, compared with a simple model


class Model:
    """What users said, as simply as possible."""

    def __init__(self) -> None:
        self.person: dict[int, int] = {}  # of the faces that a user has decided about
        self.ruled_out: set[tuple[int, int]] = set()
        self.known: dict[int, tuple[str | None, bool]] = {}  # name, and hidden or not
        self.picture: dict[int, int] = {}  # the chosen face, also while it is someone else

    def confirm(self, faces: set[int], person: int) -> None:
        for face in faces:
            self.person[face] = person
            self.ruled_out.discard((face, person))
        self.known.setdefault(person, (None, False))

    def is_known(self, person: int) -> bool:
        name, hidden = self.known.get(person, (None, False))
        return name is not None or hidden or person in self.person.values()


@pytest.mark.parametrize("seed", range(10))
def test_actions_in_any_order_match_a_simple_model(family: Family, seed: int):
    chance = random.Random(seed)
    generator = np.random.default_rng(seed)
    centres = generator.normal(size=(6, 12))
    centres /= np.linalg.norm(centres, axis=1)[:, None]
    model = Model()
    names = iter(f"Person {number}" for number in range(1000))

    def new_photo() -> None:
        vectors = centres[generator.integers(0, 6, chance.randint(1, 3))]
        vectors = vectors + generator.normal(scale=0.15, size=vectors.shape)
        vectors /= np.linalg.norm(vectors, axis=1)[:, None]
        rounded = [tuple(round(float(x), 6) for x in vector) for vector in vectors]
        family.photo(*rounded, times=chance.choice([None, some_times(chance, len(rounded))]))

    def members() -> dict[int, set[int]]:
        found: dict[int, set[int]] = {row[0]: set() for row in family.ask("SELECT id FROM people")}
        for face, person in family.ask("SELECT face_id, person_id FROM face_people"):
            found[person].add(face)
        return found

    def some_faces(chosen: set[int] | None = None) -> set[int]:
        faces = sorted(chosen or {row[0] for row in family.ask("SELECT id FROM faces")})
        return set(chance.sample(faces, min(len(faces), chance.choice([1, 1, 2, 5]))))

    def do(action: Callable[..., Any], *arguments: Any) -> Any:
        with Session(family.engine) as session, session.begin():
            return action(session, *arguments)

    def is_group(person: int) -> bool:
        return model.known.get(person, (None, False))[0] is None

    def name() -> None:
        now = members()
        person, new = chance.choice(sorted(now)), next(names)
        do(people.name_person, person, new, False, None)
        if is_group(person):
            model.confirm(now[person], person)
        model.known[person] = (new, model.known.get(person, (None, False))[1])

    def hide() -> None:
        now = members()
        chosen, hidden = chance.sample(sorted(now), min(2, len(now))), chance.random() < 0.6
        do(people.hide, chosen, hidden, None)
        for person in chosen:
            old, was_hidden = model.known.get(person, (None, False))
            if was_hidden != hidden:
                if is_group(person):
                    model.confirm(now[person], person)
                model.known[person] = (old, hidden)

    def choose_picture() -> None:
        now = members()
        person = chance.choice(sorted(now))
        if not now[person] or chance.random() < 0.2:
            do(people.forget_picture, person)
            model.picture.pop(person, None)
            return
        face = chance.choice(sorted(now[person]))
        do(people.choose_picture, person, face, None)
        model.confirm(now[person] if is_group(person) else {face}, person)
        model.picture[person] = face

    def maybe_undo(before: Model, answers: list[int]) -> None:
        nonlocal model
        if answers and chance.random() < 0.4:
            check()
            do(people.undo, answers, None)
            model = before

    def move() -> None:
        before = copy.deepcopy(model)
        now, faces = members(), some_faces()
        target = chance.choice([None, *sorted(now)])
        known = {person for person in now if model.is_known(person)}
        old = {face: person for person, some in now.items() for face in some & faces}
        if target is None:
            new = chance.choice([None, next(names)])
            target, answers = do(people.new_person, faces, new, False, None)
            assert isinstance(target, int)
            model.known[target] = (new, False)
        else:
            answers = do(people.move_faces, faces, target, None)
            if is_group(target):
                model.confirm(now[target], target)
        for face, person in old.items():
            if person != target and person in known:
                model.ruled_out.add((face, person))
        model.confirm(faces, target)
        maybe_undo(before, answers)

    def take_away() -> None:
        before = copy.deepcopy(model)
        now = members()
        person = chance.choice(sorted(now))
        faces = some_faces(now[person])
        if is_group(person) and now[person] <= faces:
            with pytest.raises(people.NothingLeft):
                do(people.take_faces_away, faces, person, None)
            return
        answers = do(people.take_faces_away, faces, person, None)
        if is_group(person):
            model.confirm(now[person] - faces, person)
        for face in faces:
            model.ruled_out.add((face, person))
            if model.person.get(face) == person:
                del model.person[face]
        model.known.setdefault(person, (None, False))
        maybe_undo(before, answers)

    def merge() -> None:
        now = members()
        if len(now) < 2:
            return
        stays, *goes = chance.sample(sorted(now), min(len(now), chance.choice([2, 2, 3])))
        do(people.merge, stays, goes, None)
        named = [person for person in (stays, *goes) if not is_group(person)]
        identity = model.known.get(named[0] if named else stays, (None, False))
        order = [*named[:1], stays, *goes]
        counts = [one for one in order if model.picture.get(one) in now[one]]
        if counts:
            model.picture[stays] = model.picture[counts[0]]
        for person in goes:
            model.picture.pop(person, None)
        sure = {face for face, person in model.person.items() if person in (stays, *goes)}
        for person in (stays, *goes):
            if is_group(person):
                sure |= now[person]
        for face, person in list(model.ruled_out):
            if person in goes:
                model.ruled_out.remove((face, person))
                model.ruled_out.add((face, stays))
        for person in goes:
            model.known.pop(person, None)
        model.confirm(sure, stays)
        model.known[stays] = identity

    def delete() -> None:
        person = chance.choice(sorted(members()))
        if is_group(person):
            with pytest.raises(people.NotNamed):
                do(people.delete_person, person)
            return
        do(people.delete_person, person)
        model.person = {face: one for face, one in model.person.items() if one != person}
        model.ruled_out = {pair for pair in model.ruled_out if pair[1] != person}
        del model.known[person]
        model.picture.pop(person, None)

    def delete_photo() -> None:
        photo = chance.choice(family.ask("SELECT id FROM photos"))[0]
        faces = {row[0] for row in family.ask("SELECT id FROM faces WHERE photo_id = :p", p=photo)}
        do(remove_gone_photos, [photo])
        model.person = {face: one for face, one in model.person.items() if face not in faces}
        model.ruled_out = {pair for pair in model.ruled_out if pair[0] not in faces}
        model.picture = {one: face for one, face in model.picture.items() if face not in faces}

    def new_limits() -> None:
        upper = chance.choice([0.6, 0.7, 0.8])
        family.rules = Rules("test", upper, upper - 0.15, chance.choice([0.6, 0.75]))

    def check() -> None:
        check_answers(family)
        now = {row[0]: row[1] for row in family.ask("SELECT face_id, person_id FROM face_people")}
        asked = {row[0]: row[1] for row in family.ask("SELECT face_id, person_id FROM questions")}
        assert {
            row[0]: row[1]
            for row in family.ask("SELECT * FROM face_people WHERE decided_by = 'user'")
        } == model.person
        for face, person in model.ruled_out:
            assert now.get(face) != person
            assert asked.get(face) != person
        rows = family.ask("SELECT id, name, hidden FROM people")
        stored: dict[int, tuple[str | None, bool]] = {row[0]: (row[1], row[2]) for row in rows}
        for person, state in model.known.items():
            if state != (None, False) or person in model.person.values():
                assert stored.pop(person) == state
        assert all(state == (None, False) for state in stored.values())
        with Session(family.engine) as session:
            for one in people.summaries(session, [row[0] for row in rows]):
                chosen = model.picture.get(one.id)
                assert one.face_chosen == (chosen is not None and now.get(chosen) == one.id)
                assert not one.face_chosen or one.face_id == chosen
        assert not {photo for (photo,) in photos} - {
            row[0] for row in family.ask("SELECT id FROM photos")
        }

    for _ in range(12):
        new_photo()
    family.match()
    actions = [
        name,
        hide,
        choose_picture,
        choose_picture,
        move,
        move,
        take_away,
        take_away,
        merge,
        merge,
        delete,
    ]
    actions += [new_photo, family.match, new_limits, family.rebuild, delete_photo]
    for step in range(50):
        action = chance.choice(actions)
        photos = family.ask("SELECT id FROM photos") if action != delete_photo else []
        if members() or action in {new_photo, family.match, new_limits, family.rebuild}:
            action()
        if len(family.ask("SELECT FROM photos")) < 8:
            new_photo()
        check()
        if step % 10 == 9:
            family.match()
            check()
            step_by_step = family.people_and_questions()
            wanted = expected_matches(family)
            assert close_to(step_by_step[0], wanted[0])
            assert close_to(step_by_step[1], wanted[1])
            family.rebuild()
            check()
            family.match()
            check()
            assert family.people_and_questions() == step_by_step


# Pictures of faces


def add_picture(family: Family, size: tuple[int, int], place: tuple[float, float, float, float]):
    """A white preview in which the face is red."""
    [face] = family.photo(only(0))
    image = Image.new("RGB", size, "white")
    left, top, right, bottom = (
        round(part * length) for part, length in zip(place, size * 2, strict=True)
    )
    image.paste("red", (left, top, right, bottom))
    [[content]] = family.ask("SELECT content_hash FROM photos ORDER BY id DESC LIMIT 1")
    preview = family.storage.preview(content)
    preview.parent.mkdir(parents=True, exist_ok=True)
    image.save(preview, "JPEG", quality=95)
    names = ("left", "top", "right", "bottom")
    family.run(
        'UPDATE faces SET "left" = :left, top = :top, "right" = :right, bottom = :bottom'
        " WHERE id = :face",
        face=face,
        **dict(zip(names, place, strict=True)),
    )
    return face, preview


def is_red(pixel: Any) -> bool:
    return pixel[0] > 200 and pixel[1] < 90


@pytest.mark.parametrize(
    ("size", "place", "side", "centre_is_red"),
    [
        ((1280, 960), (0.4, 0.4, 0.6, 0.7), 256, True),
        ((1280, 960), (0, 0, 0.1, 0.1), 205, True),  # in a corner
        ((1280, 960), (0.95, 0.9, 1, 1), 154, True),
        ((960, 1280), (0, 0, 1, 1), 256, True),  # nothing but the face
        ((1280, 960), (0.5, 0.5, 0.5078125, 0.51), 16, True),  # 10 pixels wide
        ((5, 1280), (0, 0.5, 1, 0.501), 5, None),
    ],
)
def test_the_picture_is_a_square_around_the_face(
    family: Family, size: Any, place: Any, side: int, centre_is_red: bool | None
):
    face, _ = add_picture(family, size, place)
    answer = family.client.get(f"/api/faces/{face}/picture")
    assert (answer.status_code, answer.headers["content-type"]) == (200, "image/jpeg")
    with Image.open(io.BytesIO(answer.content)) as image:
        assert image.size == (side, side)
        colours = [image.getpixel((x, y)) for x in range(side) for y in range(side)]
        if centre_is_red:
            assert any(is_red(colour) for colour in colours)
        if place == (0.4, 0.4, 0.6, 0.7):
            assert is_red(image.getpixel((side // 2, side // 2)))
            assert not any(is_red(image.getpixel((x, y))) for x in (3, 252) for y in (3, 252))


def test_pictures_are_private_and_checked_every_time(family: Family):
    face, preview = add_picture(family, (100, 100), (0.2, 0.2, 0.8, 0.8))
    address = f"/api/faces/{face}/picture"
    answer = family.client.get(address)
    assert answer.headers["cache-control"] == "private, no-cache"
    assert answer.headers["x-content-type-options"] == "nosniff"
    known = {"If-None-Match": answer.headers["etag"]}
    assert family.client.get(address, headers=known).status_code == 304
    assert TestClient(family.app).get(address, headers=known).status_code == 401
    preview.unlink()
    assert family.client.get(address, headers=known).status_code == 404


def test_errors_never_show_names(engine: Engine):
    with pytest.raises(Exception, match="no_such_table") as error, engine.connect() as connection:
        connection.execute(text("SELECT :name FROM no_such_table"), {"name": "Anna Smith"})
    assert "Anna" not in str(error.value)
