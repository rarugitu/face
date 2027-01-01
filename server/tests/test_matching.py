"""P4, P5, P6, S5 and M6: who each face is. Uses made-up vectors with known similarities."""

import math
import random
import threading
import time
from collections.abc import Sequence
from itertools import combinations
from typing import Any

import numpy as np
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from face import matching
from face.database import wait_for_other_changes
from face.library import remove_gone_photos
from face.matching import Gone, NewAnswer, Rules
from face.opencv_faces import MODEL
from face.tables import AnswerKind

YES, NO, NOT_SURE = AnswerKind.YES, AnswerKind.NO, AnswerKind.NOT_SURE
RULES = Rules(model="test", upper=0.7, lower=0.5, group=0.7)
Vector = tuple[float, ...]
Time = tuple[int, int]  # when a face in a movie came, and when it went


def like(similarity: float, axis: int = 0, other: int = 1) -> Vector:
    """A vector with this similarity to `only(axis)`, and the rest in another direction."""
    vector = [0.0] * 12
    vector[axis] = similarity
    vector[other] = math.sqrt(1 - similarity**2)
    return tuple(vector)


def only(axis: int) -> Vector:
    return like(1, axis, (axis + 1) % 12)


def turned(degrees: float) -> Vector:
    """The similarity of two of these is the cosine of the angle between them."""
    angle = math.radians(degrees)
    return (math.cos(angle), math.sin(angle))


class Album:
    """A library whose photos were scanned already."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @property
    def rules(self) -> Rules:
        return matching.RULES

    @rules.setter
    def rules(self, rules: Rules) -> None:
        matching.RULES = rules  # the fixture below puts the real ones back

    def run(self, statement: str, **values: object) -> Any:
        with self.engine.begin() as connection:
            return connection.execute(text(statement), values)

    def ask(self, question: str, **values: object) -> list[Any]:
        with self.engine.connect() as connection:
            return list(connection.execute(text(question), values))

    def photo(
        self, *vectors: Vector, model: str = "test", times: Sequence[Time] | None = None
    ) -> list[int]:
        """Adds a photo with these faces, without matching them. With times, it is a movie."""
        with self.engine.begin() as connection:
            photo_id = connection.execute(
                text(
                    "INSERT INTO photos (content_hash, width, height, kind, length_ms,"
                    " preview_at_ms) VALUES (sha256(gen_random_uuid()::text::bytea), 1, 1,"
                    " :kind, :length, :start) RETURNING id"
                ),
                {"kind": "movie", "length": 60_000, "start": 0}
                if times is not None
                else {"kind": "photo", "length": None, "start": None},
            ).scalar_one()
            faces: list[int] = []
            for number, vector in enumerate(vectors):
                came, went = times[number] if times is not None else (None, None)
                face_id = connection.execute(
                    text(
                        'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks,'
                        " confidence, seen_from_ms, seen_at_ms, seen_to_ms) VALUES (:photo, 0, 0,"
                        " 1, 1, array_fill(0.5, ARRAY[10]), 1, :came, :came, :went) RETURNING id"
                    ),
                    {"photo": photo_id, "came": came, "went": went},
                ).scalar_one()
                faces.append(face_id)
                self.describe(connection, face_id, vector, model)
        return faces

    def describe(self, connection: Any, face_id: int, vector: Sequence[float], model: str) -> None:
        connection.execute(
            text("INSERT INTO face_vectors VALUES (:face, :model, CAST(:vector AS vector))"),
            {"face": face_id, "model": model, "vector": str(list(vector))},
        )

    def match(self) -> None:
        while matching.match_waiting(self.engine):
            pass

    def scan(self, *vectors: Vector) -> list[int]:
        faces = self.photo(*vectors)
        self.match()
        return faces

    def movie(self, *vectors: Vector, times: Sequence[Time] | None = None) -> list[int]:
        """Scans a movie with these moments, one after another unless it says when."""
        if times is None:
            times = [(number * 2000, number * 2000 + 1000) for number in range(len(vectors))]
        faces = self.photo(*vectors, times=times)
        self.match()
        return faces

    def person(self, name: str | None = None, *vectors: Vector, model: str = "test") -> int:
        """A person with these confirmed faces, each in its own photo."""
        [(person_id,)] = self.run("INSERT INTO people (name) VALUES (:n) RETURNING id", n=name)
        faces = [self.photo(vector, model=model)[0] for vector in vectors]
        self.answer(*[(face, person_id, YES) for face in faces])
        return person_id

    def answer(self, *answers: tuple[int, int, AnswerKind], match: bool = True) -> list[int]:
        with Session(self.engine) as session, session.begin():
            given = [NewAnswer(*answer) for answer in answers]
            numbers = matching.record_answers(session, given, None)
        if match:
            self.match()
        return numbers

    def undo(self, *answers: int, match: bool = True) -> None:
        for number in answers:
            with Session(self.engine) as session, session.begin():
                matching.undo_answer(session, number, None)
        if match:
            self.match()

    def who(self, face_id: int) -> int | None:
        rows = self.ask("SELECT person_id FROM face_people WHERE face_id = :f", f=face_id)
        return rows[0][0] if rows else None

    def question(self, face_id: int) -> int | None:
        rows = self.ask("SELECT person_id FROM questions WHERE face_id = :f", f=face_id)
        return rows[0][0] if rows else None

    def groups(self) -> set[frozenset[int]]:
        rows = self.ask(
            "SELECT array_agg(face_id) FROM face_people JOIN people p ON p.id = person_id"
            " WHERE name IS NULL GROUP BY person_id"
        )
        return {frozenset(row[0]) for row in rows}

    def rebuild(self) -> None:
        with Session(self.engine) as session, session.begin():
            matching.rebuild(session)

    def people_and_questions(self) -> tuple[set[Any], set[Any]]:
        """What must not depend on the order of things: all but the groups."""
        people = self.ask(
            "SELECT face_id, person_id, decided_by, round(similarity::numeric, 5)::text"
            " FROM face_people fp JOIN people p ON p.id = person_id"
            " WHERE name IS NOT NULL OR EXISTS (SELECT FROM face_people c"
            " WHERE c.person_id = p.id AND c.decided_by = 'user')"
        )
        questions = self.ask(
            "SELECT face_id, person_id, round(similarity::numeric, 5)::text FROM questions"
        )
        return {tuple(row) for row in people}, {tuple(row) for row in questions}


@pytest.fixture
def album(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Album:
    monkeypatch.setattr(matching, "RULES", RULES)
    return Album(engine)


# P4: the two limits


def test_the_limits_belong_to_the_model_the_scanner_uses():
    rules = matching.RULES  # without the fixture, so the real ones
    assert rules.model == MODEL
    assert 0 < rules.lower <= rules.upper < 1


@pytest.mark.parametrize(
    ("similarity", "expected"),
    [(0.9, "added"), (0.7, "added"), (0.69, "asked"), (0.5, "asked"), (0.49, "left alone")],
)
def test_the_limits_decide(album: Album, similarity: float, expected: str):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(similarity))
    results = {"added": (anna, None), "asked": (None, anna), "left alone": (None, None)}
    assert (album.who(face), album.question(face)) == results[expected]


def test_a_face_goes_to_the_most_similar_person(album: Album):
    album.person("Anna", like(0.8, 0, 1))
    tom = album.person("Tom", like(0.9, 0, 2))
    [face] = album.scan(only(0))
    assert album.who(face) == tom


def test_faces_added_by_the_software_attract_no_others(album: Album):
    """Otherwise one person could slowly turn into another."""
    anna = album.person("Anna", turned(0))
    [near] = album.scan(turned(40))
    [far] = album.scan(turned(80))
    assert (album.who(near), album.who(far), album.question(far)) == (anna, None, None)


def test_vectors_of_another_model_are_never_compared(album: Album):
    album.person("Anna", only(0))
    [other] = album.photo(only(0), model="another")
    [also] = album.photo((1.0, 0.0), model="another")
    [face] = album.scan(only(5))
    assert [album.who(one) for one in (other, also, face)] == [None] * 3
    assert album.ask("SELECT count(*) FROM questions") == [(0,)]


def test_only_named_people_who_are_not_hidden_are_asked_about(album: Album):
    stranger = album.person(None, only(0))
    [face] = album.scan(like(0.6))
    assert album.question(face) is None

    def change(sql: str) -> None:
        album.run(f"UPDATE people SET {sql} WHERE id = {stranger}")
        with Session(album.engine) as session, session.begin():
            matching.person_changed(session, stranger)

    change("name = 'Tom'")
    assert album.question(face) == stranger
    change("hidden = true")
    assert album.question(face) is None
    change("hidden = false")
    assert album.question(face) == stranger


def test_questions_come_with_the_most_similar_first(album: Album):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(5))
    [one] = album.scan(like(0.55))
    [two] = album.scan(like(0.65, 0, 2))
    [three] = album.scan(like(0.6, 5, 6))
    with Session(album.engine) as session:
        questions = matching.open_questions(session, 10)
        assert [(q.face_id, q.person_id) for q in questions] == [
            (two, anna),
            (three, tom),
            (one, anna),
        ]
        assert [q.face_id for q in matching.open_questions(session, 1, anna)] == [two]
        assert [q.face_id for q in matching.open_questions(session, 2, first=one)] == [one, two]
        assert [q.face_id for q in matching.open_questions(session, 1, first=999)] == [two]


# P6: one person can look different


def test_each_confirmed_face_counts_and_not_an_average(album: Album):
    """Like a child at 2 and at 12. The average of both is much more similar to the last one."""
    anna = album.person("Anna", only(0), only(5))
    [small] = album.scan(like(0.75, 0, 1))
    [tall] = album.scan(like(0.75, 5, 6))
    [between] = album.scan((0.6, 0, 0, 0, 0, 0.6, 0, 0, math.sqrt(0.28), 0, 0, 0))
    assert (album.who(small), album.who(tall)) == (anna, anna)
    assert (album.who(between), album.question(between)) == (None, anna)


# P5: a person's answer always wins


def test_no_rules_a_person_out_for_good(album: Album):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", like(0.8, 0, 3))
    [face] = album.scan(like(0.95))
    assert album.who(face) == anna
    album.answer((face, anna, NO))
    assert album.who(face) == tom, "the next most similar person"
    album.answer((face, tom, NO))
    album.person("Eve", only(8))
    album.answer((album.photo(like(0.95))[0], anna, YES))
    album.rebuild()
    album.match()
    assert (album.who(face), album.question(face)) == (None, None)


def test_yes_fixes_a_face_however_different_it_looks(album: Album):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(5))
    [face] = album.scan(like(0.99))
    album.answer((face, tom, YES))
    album.run("UPDATE photos SET matched_with = NULL")
    album.match()
    assert album.who(face) == tom
    album.answer((face, tom, NO))
    assert album.who(face) == anna


def test_the_newest_answer_counts(album: Album):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(5))
    [face] = album.scan(only(9))
    for answers, expected in [
        ([(face, anna, NO), (face, anna, YES)], anna),
        ([(face, tom, YES)], tom),
        ([(face, anna, YES)], anna),
        ([(face, anna, NOT_SURE)], tom),
        ([(face, tom, NO)], None),
    ]:
        album.answer(*answers)
        assert album.who(face) == expected


def test_not_sure_keeps_the_question_away_until_the_match_is_clear(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.6))
    album.answer((face, anna, NOT_SURE))
    album.rebuild()
    album.match()
    assert (album.who(face), album.question(face)) == (None, None)

    album.answer((album.photo(like(0.65, 0, 4))[0], anna, YES))
    assert album.question(face) is None, "nothing much has changed"
    album.answer((album.photo(like(0.65))[0], anna, YES))
    assert (album.who(face), album.question(face)) == (None, anna), "asked, but never added"
    album.answer((face, anna, NOT_SURE))
    assert album.question(face) is None


def test_not_sure_about_an_added_face_takes_it_away(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.9))
    album.answer((face, anna, NOT_SURE))
    assert (album.who(face), album.question(face)) == (None, None)


def test_an_answer_changes_the_matches_of_other_faces_at_once(album: Album):
    """T16: later matches take the answer into account."""
    anna = album.person("Anna", turned(0))
    [asked] = album.scan(turned(50))
    [similar] = album.scan(turned(80))
    [doubtful] = album.scan(turned(108))
    assert (album.question(asked), album.question(similar)) == (anna, None)
    album.answer((asked, anna, YES), match=False)
    assert (album.who(similar), album.question(doubtful)) == (anna, anna)
    album.answer((asked, anna, NO), match=False)
    assert (album.who(similar), album.question(doubtful)) == (None, None)


def test_an_answer_about_something_that_is_gone_stores_nothing(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(only(5))
    for wrong in [(face, 999, YES), (999, anna, NO)]:
        with pytest.raises(Gone):
            album.answer((face, anna, YES), wrong)
    assert album.ask("SELECT count(*) FROM answers") == [(1,)]


# T16: undo


@pytest.mark.parametrize("kind", AnswerKind)
def test_after_undoing_the_question_comes_back(album: Album, kind: AnswerKind):
    anna = album.person("Anna", turned(0))
    [asked] = album.scan(turned(50))
    [similar] = album.scan(turned(80))
    before = album.people_and_questions()
    assert (album.question(asked), album.who(similar)) == (anna, None)
    [number] = album.answer((asked, anna, kind))
    assert album.question(asked) is None
    album.undo(number, match=False)
    assert album.people_and_questions() == before, "at once, also for other faces"
    album.undo(number)
    album.rebuild()
    album.match()
    assert album.people_and_questions() == before
    assert album.ask("SELECT count(*) FROM answers WHERE face_id = :f", f=asked) == [(1,)]


def test_undoing_brings_back_the_answer_before_and_not_a_guess(album: Album):
    """P5: a slip of the finger must not cost someone's earlier answer."""
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(5))
    [face] = album.scan(only(9))
    album.answer((face, tom, YES))
    [slip, second] = album.answer((face, tom, NO), (face, anna, YES))
    assert album.who(face) == anna
    album.undo(second)
    assert album.who(face) is None
    album.undo(slip)
    assert album.who(face) == tom
    album.rebuild()
    assert album.who(face) == tom


def test_undoing_an_older_answer_leaves_the_newer_one(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.6))
    [older] = album.answer((face, anna, YES))
    [newer] = album.answer((face, anna, NO))
    album.undo(older)
    assert (album.who(face), album.question(face)) == (None, None)
    album.undo(newer)
    assert (album.who(face), album.question(face)) == (None, anna)


def test_an_answer_can_be_given_again_after_undoing(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.6))
    album.undo(*album.answer((face, anna, NO)))
    album.answer((face, anna, YES))
    assert album.who(face) == anna


def test_an_undone_no_no_longer_keeps_a_face_out_of_a_group(album: Album):
    [one], [two] = album.scan(turned(0)), album.scan(turned(5))
    group = album.who(one)
    assert group
    answers = album.answer((two, group, NO))
    [three] = album.scan(turned(1))
    assert (album.who(three), album.who(two)) == (group, None)
    album.undo(*answers)
    assert {album.who(one), album.who(two), album.who(three)} == {group}


def test_undoing_can_turn_a_group_into_a_person_again(album: Album):
    """Then its other faces have to be similar to the confirmed one, as with every person."""
    [one], [two] = album.scan(turned(0)), album.scan(turned(5))
    group = album.who(one)
    assert group
    tom = album.person("Tom", turned(200))
    album.answer((one, group, YES))
    answers = album.answer((one, tom, YES))
    [stranger] = album.scan(turned(100))
    album.run("INSERT INTO face_people VALUES (:f, :p, 'software')", f=stranger, p=group)
    album.undo(*answers)
    assert [album.who(face) for face in (one, two, stranger)] == [group, group, None]
    after = album.people_and_questions()
    album.rebuild()
    assert album.people_and_questions() == after


def test_undoing_something_that_is_gone_changes_nothing(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.6))
    [number] = album.answer((face, anna, NO))
    [[photo]] = album.ask("SELECT photo_id FROM faces WHERE id = :f", f=face)
    album.undo(number)
    with Session(album.engine) as session, session.begin():
        remove_gone_photos(session, [photo])
    with pytest.raises(Gone):
        album.undo(number)
    assert album.ask("SELECT * FROM undone_answers") == []


def test_deleting_a_confirmed_face_withdraws_the_matches_it_caused(album: Album):
    anna = album.person("Anna", only(0))
    [[confirmed]] = album.ask("SELECT photo_id FROM faces")
    [face] = album.scan(like(0.9))
    with Session(album.engine) as session, session.begin():
        remove_gone_photos(session, [confirmed])
    album.match()
    assert album.who(face) is None
    assert album.ask("SELECT id FROM people") == [(anna,)], "a named person stays"


# Two faces in one photo


def test_only_one_face_in_a_photo_is_added_to_a_person(album: Album):
    anna = album.person("Anna", only(0))
    sister, face = album.scan(like(0.8), like(0.9))
    assert (album.who(face), album.question(sister)) == (anna, anna)
    album.answer((sister, anna, YES))
    assert (album.who(sister), album.who(face), album.question(face)) == (anna, None, anna)
    album.answer((face, anna, YES))
    assert album.who(face) == anna, "a person may say that both are, as in a mirror"


def test_faces_in_one_photo_are_never_grouped(album: Album):
    one, two = album.scan(only(0), only(0))
    assert album.groups() == set()
    [three] = album.scan(only(0))
    assert album.groups() == {frozenset({one, three})}
    [four] = album.scan(only(0))
    assert album.groups() == {frozenset({one, three, four})}
    assert album.who(two) is None


# M6: movies


def test_one_person_can_be_in_many_moments_of_a_movie(album: Album):
    anna = album.person("Anna", only(0))
    faces = album.movie(*[like(0.9 - number / 50, 0, number + 1) for number in range(5)])
    assert [album.who(face) for face in faces] == [anna] * 5
    assert album.ask("SELECT * FROM questions") == []


@pytest.mark.parametrize(
    ("second", "is_added"),
    [
        ((2000, 3000), False),  # in the middle of the other one
        ((0, 9000), False),
        ((4000, 6000), False),  # the picture at that second shows both
        ((0, 1000), False),
        ((4001, 6000), True),
        ((0, 999), True),
    ],
)
def test_two_moments_at_the_same_time_are_not_the_same_person(
    album: Album, second: Time, is_added: bool
):
    anna = album.person("Anna", only(0))
    clear, other = album.movie(like(0.9), like(0.8, 0, 2), times=[(1000, 4000), second])
    assert album.who(clear) == anna
    assert album.who(other) == (anna if is_added else None)
    assert album.question(other) == (None if is_added else anna)
    album.answer((other, anna, YES))
    assert album.who(other) == anna
    assert album.who(clear) == (anna if is_added else None), "what a person says comes first"


def test_only_the_most_similar_doubtful_moment_is_asked_about(album: Album):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(6))
    one, best, third = album.movie(like(0.55), like(0.65, 0, 2), like(0.6, 0, 3))
    [elsewhere] = album.movie(like(0.52, 0, 4))
    [photo] = album.scan(like(0.51, 0, 5))
    tom_too = album.movie(like(0.6, 6, 7), like(0.55, 0, 8))

    def asked() -> set[tuple[int, int]]:
        return {tuple(row) for row in album.ask("SELECT face_id, person_id FROM questions")}

    others = {(elsewhere, anna), (photo, anna), (tom_too[0], tom), (tom_too[1], anna)}
    assert asked() == {(best, anna)} | others
    [no] = album.answer((best, anna, NO), match=False)
    assert asked() == {(third, anna)} | others, "at once, without waiting for the scanner"
    [not_sure] = album.answer((third, anna, NOT_SURE), match=False)
    assert asked() == {(one, anna)} | others
    album.undo(not_sure, match=False)
    assert asked() == {(third, anna)} | others
    album.undo(no, match=False)
    assert asked() == {(best, anna)} | others
    album.match()
    before = album.people_and_questions()
    album.rebuild()
    album.match()
    assert album.people_and_questions() == before


def test_a_yes_often_settles_the_other_moments(album: Album):
    """They have the same light and clothes. It counts in photos and other movies too."""
    anna = album.person("Anna", turned(0))
    asked, near, doubtful = album.movie(turned(50), turned(58), turned(110))
    [photo], [movie] = album.scan(turned(75)), album.movie(turned(80))
    assert [album.question(face) for face in (asked, near, doubtful)] == [anna, None, None]
    album.answer((asked, anna, YES), match=False)
    assert [album.who(face) for face in (asked, near, photo, movie)] == [anna] * 4
    assert album.question(doubtful) == anna


def test_moments_that_wait_for_their_question_are_grouped(album: Album):
    anna = album.person("Anna", only(0))
    asked, *waiting = album.movie(like(0.65), like(0.6), like(0.6))
    assert album.question(asked) == anna
    assert album.groups() == {frozenset(waiting)}
    group = album.who(waiting[0])
    album.answer((asked, anna, NOT_SURE))
    assert (album.question(waiting[0]), album.who(waiting[0])) == (anna, None)
    assert (group,) not in album.ask("SELECT id FROM people"), "one face is no group"


def test_no_scan_changes_an_answer_about_a_movie(album: Album):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(6))
    yes, no, not_sure, moved = album.movie(only(3), like(0.95), like(0.9), like(0.99))
    album.answer((yes, anna, YES), (no, anna, NO), (not_sure, anna, NOT_SURE), (moved, tom, YES))
    limits = [RULES, Rules("test", 0.4, 0.3, 0.4), Rules("test", 0.7, 0.5, 0.7, movies=(0.3, 0.2))]
    for rules in limits:
        album.rules = rules
        for again in (lambda: None, album.rebuild):
            again()
            album.run("UPDATE photos SET matched_with = NULL")
            album.match()
            assert (album.who(yes), album.who(moved)) == (anna, tom)
            assert anna not in {album.who(no), album.who(not_sure), album.question(no)}


def test_moments_are_grouped_unless_they_overlap(album: Album):
    one, two, at_once = album.movie(
        only(0), only(0), only(0), times=[(0, 1000), (2000, 3000), (2500, 4000)]
    )
    assert album.groups() == {frozenset({one, two})}, "also within a single movie"
    other, twin = album.movie(only(0), only(0), times=[(0, 1000), (0, 1000)])
    assert album.groups() == {frozenset({one, two, other}), frozenset({at_once, twin})}


def test_groups_with_moments_at_the_same_time_never_join(album: Album):
    left, right = album.movie(turned(0), turned(50), times=[(0, 2000), (1000, 3000)])
    [one], [two] = album.scan(turned(-1)), album.scan(turned(51))
    before = album.groups()
    assert before == {frozenset({left, one}), frozenset({right, two})}
    album.rules = Rules("test", upper=0.7, lower=0.5, group=0.6)
    album.match()
    assert album.groups() == before
    album.run("UPDATE faces SET seen_from_ms = 2001, seen_at_ms = 2001 WHERE id = :f", f=right)
    album.rules = Rules("test", upper=0.7, lower=0.5, group=0.61)
    album.match()
    assert album.groups() == {frozenset({left, right, one, two})}


def test_movies_can_get_limits_of_their_own_later(album: Album):
    """Without matching the photos again, and without a scan."""
    anna = album.person("Anna", only(0))
    [photo], [movie], [low] = (
        album.scan(like(0.8)),
        album.movie(like(0.8, 0, 2)),
        album.movie(like(0.45, 0, 3)),
    )
    assert (album.who(photo), album.who(movie), album.question(low)) == (anna, anna, None)
    [[before]] = album.ask(
        "SELECT DISTINCT matched_with FROM photos WHERE matched_with IS NOT NULL"
    )
    album.rules = Rules("test", 0.7, 0.5, 0.7, movies=(0.85, 0.4))
    waiting: list[int] = []
    with Session(album.engine) as session, session.begin():
        while photo_id := matching.next_photo(session, album.rules):
            waiting.append(photo_id)
            matching.match_photo(session, photo_id, album.rules)
    movies = album.ask("SELECT id FROM photos WHERE kind = 'movie' ORDER BY id DESC")
    assert waiting == [row[0] for row in movies]
    assert album.ask("SELECT DISTINCT matched_with FROM photos WHERE kind = 'photo'") == [(before,)]
    assert (album.who(photo), album.who(movie)) == (anna, None)
    assert (album.question(movie), album.question(low)) == (anna, anna)
    with Session(album.engine) as session:
        found = {face.face_id for face in matching.similar_faces(session, only(0))}
    assert {photo, movie, low} <= found
    # An answer reaches the doubtful moments below the limit for photos too.
    [far] = album.movie(like(0.45, 8, 9))
    assert album.question(far) is None
    album.answer((album.photo(only(8))[0], anna, YES), match=False)
    assert album.question(far) == anna


def test_a_new_model_never_leads_to_two_questions_about_one_movie(album: Album):
    """The old question stays until the new model has seen that moment."""
    anna = album.person("Anna", only(0))
    asked, other = album.movie(like(0.65), like(0.6, 0, 2))
    album.rules = Rules("newer", upper=0.7, lower=0.5, group=0.7)
    [[confirmed]] = album.ask("SELECT face_id FROM face_people WHERE decided_by = 'user'")
    with album.engine.begin() as connection:
        album.describe(connection, confirmed, only(0), "newer")
        album.describe(connection, other, like(0.68), "newer")
    [far] = album.photo(only(9), model="newer")
    album.answer((far, anna, YES), (other, anna, NOT_SURE))
    album.undo(album.ask("SELECT max(id) FROM answers")[0][0])
    assert (album.question(asked), album.question(other)) == (anna, None)
    with album.engine.begin() as connection:
        album.describe(connection, asked, like(0.6), "newer")
    album.match()
    assert (album.question(asked), album.question(other)) == (None, anna)


# Groups


def test_similar_unnamed_faces_are_grouped_as_they_arrive(album: Album):
    [one] = album.scan(only(0))
    assert album.ask("SELECT * FROM people") == []
    [two] = album.scan(like(0.8))
    [other] = album.scan(only(6))
    assert album.groups() == {frozenset({one, two})}
    assert album.who(other) is None


def test_a_face_in_between_does_not_connect_two_people(album: Album):
    people = [[album.scan(turned(angle))[0] for angle in (start, start + 5)] for start in (0, 80)]
    [between] = album.scan(turned(42.5))
    assert album.who(people[0][0]) != album.who(people[1][0])
    assert album.who(between) in {album.who(people[0][0]), album.who(people[1][0])}


def test_a_chain_of_similar_faces_does_not_become_one_group(album: Album):
    faces = [album.scan(turned(angle))[0] for angle in range(0, 180, 20)]
    assert album.who(faces[0]) != album.who(faces[-1])
    for group in album.groups():
        angles = [faces.index(face) * 20 for face in group]
        assert max(angles) - min(angles) <= 90


def test_groups_join_when_they_turn_out_to_be_one_person(album: Album):
    one = [album.scan(turned(angle))[0] for angle in (0, 1, 2)]
    two = [album.scan(turned(angle))[0] for angle in (50, 51)]
    assert len(album.groups()) == 2
    first = album.who(one[0])
    album.scan(turned(24))
    assert len(album.groups()) == 2, "the faces themselves are still too different"
    album.rules = Rules("test", upper=0.7, lower=0.5, group=0.65)
    album.match()
    assert {album.who(face) for face in one + two} == {first}, "the larger group keeps its number"


def test_the_software_never_removes_a_person_or_group_that_someone_touched(album: Album):
    [one] = album.scan(turned(0))
    [two] = album.scan(turned(5))
    group = album.who(one)
    assert group
    album.answer((two, group, NO))
    assert (album.who(one), album.who(two)) == (group, None)
    album.scan(turned(3))
    album.rebuild()
    album.match()
    assert album.who(two) != group
    assert (group,) in album.ask("SELECT id FROM people")
    assert album.ask("SELECT count(*) FROM answers") == [(1,)]


def test_a_hidden_group_stays_hidden_and_takes_new_faces(album: Album):
    [one] = album.scan(only(0))
    album.scan(only(0))
    group = album.who(one)
    album.run("UPDATE people SET hidden = true")
    [three] = album.scan(like(0.9))
    assert album.who(three) == group
    assert album.ask("SELECT id, hidden FROM people") == [(group, True)]


def test_naming_a_group_finds_the_rest_of_the_person(album: Album):
    faces = [album.scan(turned(angle))[0] for angle in (0, 5, 10)]
    [doubtful] = album.scan(turned(60))
    group = album.who(faces[0])
    assert group
    album.run("UPDATE people SET name = 'Anna'")
    album.answer(*[(face, group, YES) for face in faces])
    [new] = album.scan(turned(-20))
    assert (album.who(new), album.question(doubtful)) == (group, group)


def test_groups_do_not_depend_on_the_order_when_people_differ_clearly(
    album: Album, databases: Any, template: str
):
    generator = np.random.default_rng(5)
    centres = np.linalg.qr(generator.normal(size=(12, 12)))[0][:6]
    photos: list[tuple[int, Vector]] = []
    for who in list(range(6)) * 6:
        vector = centres[who] + generator.normal(scale=0.08, size=12)
        photos.append((who, tuple((vector / np.linalg.norm(vector)).tolist())))
    for seed in range(3):
        some = Album(databases.create(template))
        random.Random(seed).shuffle(photos)
        faces = [(who, some.scan(vector)[0]) for who, vector in photos]
        expected = {frozenset(face for who, face in faces if who == one) for one in range(6)}
        assert some.groups() == expected
        some.rebuild()
        some.match()
        assert some.groups() == expected


def test_a_group_is_not_shuffled_when_its_photos_are_matched_again(album: Album):
    for angle in random.Random(3).sample(range(0, 180, 6), 30):
        album.scan(turned(angle))
    before = album.ask("SELECT * FROM face_people ORDER BY face_id")
    assert len(album.groups()) > 1
    album.run("UPDATE photos SET match_again = true")
    album.match()
    assert album.ask("SELECT * FROM face_people ORDER BY face_id") == before


# Photos scanned before, new limits and new models


def test_photos_scanned_by_an_older_version_are_matched_without_scanning(album: Album):
    faces = [album.photo(only(0))[0] for _ in range(3)]
    album.photo()  # without faces
    assert album.groups() == set()
    album.match()
    assert album.groups() == {frozenset(faces)}
    assert not matching.match_waiting(album.engine)


def test_new_limits_change_guesses_but_no_answers(album: Album):
    anna = album.person("Anna", only(0))
    [clear], [doubtful], [ruled_out], [fixed] = (
        album.scan(like(similarity, 0, other))
        for similarity, other in ((0.8, 1), (0.6, 2), (0.9, 3), (0.1, 4))
    )
    album.answer((ruled_out, anna, NO), (fixed, anna, YES))
    album.rules = Rules("test", upper=0.85, lower=0.7, group=0.85)
    album.match()
    assert (album.who(clear), album.question(clear)) == (None, anna)
    assert (album.who(doubtful), album.question(doubtful)) == (None, None)
    assert (album.who(ruled_out), album.who(fixed)) == (None, anna)
    album.rules = RULES
    album.match()
    assert (album.who(clear), album.question(doubtful)) == (anna, anna)


def test_a_new_model_keeps_answers_and_waits_for_its_vectors(album: Album):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.9))
    [ruled_out] = album.scan(like(0.95))
    album.answer((ruled_out, anna, NO))
    album.rules = Rules("newer", upper=0.4, lower=0.3, group=0.4)
    album.match()
    assert album.who(face) == anna, "nothing is known yet that speaks against it"
    faces = [row[0] for row in album.ask("SELECT id FROM faces ORDER BY id")]
    with album.engine.begin() as connection:
        for number, one in enumerate(faces):
            album.describe(connection, one, turned(0 if one != face else 90 + number), "newer")
    album.match()
    assert (album.who(faces[0]), album.who(face), album.who(ruled_out)) == (anna, None, None)


# P5 again: many things in any order


def newest(album: Album) -> dict[int, dict[int, tuple[int, str]]]:
    """For each face and person, the number and kind of the newest answer that was not undone."""
    result: dict[int, dict[int, tuple[int, str]]] = {}
    for number, face, person, answer in album.ask(
        "SELECT id, face_id, person_id, answer FROM answers"
        " WHERE id NOT IN (SELECT answer_id FROM undone_answers) ORDER BY id"
    ):
        result.setdefault(face, {})[person] = (number, answer)
    return result


def fixed_faces(answers: dict[int, dict[int, tuple[int, str]]]) -> dict[int, tuple[int, int]]:
    """The person of each confirmed face, and the number of that answer."""
    result: dict[int, tuple[int, int]] = {}
    for face, given in answers.items():
        if yes := [(number, person) for person, (number, kind) in given.items() if kind == "yes"]:
            number, person = max(yes)
            result[face] = (person, number)
    return result


def check_answers(album: Album) -> None:
    answers = newest(album)
    fixed = fixed_faces(answers)
    current = {row[0]: row for row in album.ask("SELECT * FROM face_people")}
    questions = {row[0]: row[1] for row in album.ask("SELECT * FROM questions")}
    assert {f: row[1] for f, row in current.items() if row[2] == "user"} == {
        face: person for face, (person, _) in fixed.items()
    }
    assert not current.keys() & questions.keys()
    for face, given in answers.items():
        for person, (_, kind) in given.items():
            if kind == "no":
                assert questions.get(face) != person
            if kind != "yes" and face in current:
                assert current[face][1] != person
    times = times_of(album)
    for table in ("face_people WHERE decided_by = 'software'", "questions"):
        faces_of: dict[tuple[int, int], list[int]] = {}
        for face, person in album.ask(f"SELECT face_id, person_id FROM {table}"):
            faces_of.setdefault((times[face][0], person), []).append(face)
        for some in faces_of.values():
            if table == "questions":
                assert len(some) == 1 or times[some[0]][1] is None, "one for each movie"
            else:
                assert not any(meet(times[a], times[b]) for a, b in combinations(some, 2))


def times_of(album: Album) -> dict[int, tuple[int, Time | None]]:
    """The photo or movie of each face, and in a movie the time."""
    rows = album.ask("SELECT id, photo_id, seen_from_ms, seen_to_ms FROM faces")
    return {row[0]: (row[1], None if row[2] is None else (row[2], row[3])) for row in rows}


def meet(one: tuple[int, Time | None], other: tuple[int, Time | None]) -> bool:
    if one[0] != other[0]:
        return False
    if one[1] is None or other[1] is None:
        return True
    return max(one[1][0], other[1][0]) <= min(one[1][1], other[1][1])


def expected_matches(album: Album) -> tuple[set[Any], set[Any]]:
    """The rules once more, as simply as possible, to compare the real thing with."""
    vectors = {
        row[0]: np.array([float(x) for x in row[1][1:-1].split(",")])
        for row in album.ask("SELECT face_id, vector::text FROM face_vectors")
    }
    times = times_of(album)
    visible = {row[0] for row in album.ask("SELECT id FROM people WHERE name <> '' AND NOT hidden")}
    answers = newest(album)
    fixed = fixed_faces(answers)
    taken = [(times[face], person) for face, (person, _) in fixed.items()]
    people: set[Any] = {(face, person, "user", None) for face, (person, _) in fixed.items()}
    asked: list[tuple[int, int, float]] = []
    clear: list[tuple[float, int, int]] = []
    for face, vector in vectors.items():
        given = answers.get(face, {})
        if face in fixed:
            continue
        upper, lower = album.rules.upper, album.rules.lower
        if times[face][1] and album.rules.movies:
            upper, lower = album.rules.movies
        found = [
            (float(vector @ vectors[other]), -person, number)
            for other, (person, number) in fixed.items()
            if given.get(person, (0, ""))[1] != "no"
        ]
        if not found or max(found)[0] < lower:
            continue
        best, person = max(found)[0], -max(found)[1]
        if person in given:
            later = [s for s, p, number in found if -p == person and number > given[person][0]]
            if max(later, default=0) >= upper:
                asked.append((face, person, best))
        elif best >= upper:
            clear.append((-best, face, person))
        else:
            asked.append((face, person, best))
    for best, face, person in sorted(clear):
        if any(meet(times[face], time) for time, one in taken if one == person):
            asked.append((face, person, -best))
        else:
            taken.append((times[face], person))
            people.add((face, person, "software", f"{-best:.5f}"))
    questions: set[Any] = set()
    for face, person, best in asked:
        others = [(-s, f) for f, p, s in asked if p == person and times[f][0] == times[face][0]]
        if person in visible and (times[face][1] is None or min(others) == (-best, face)):
            questions.add((face, person, f"{best:.5f}"))
    return people, questions


def close_to(some: set[Any], others: set[Any]) -> bool:
    """Compares the last value as a number, because each side rounds it in its own way."""
    left, right = ({row[:-1]: row[-1] for row in rows} for rows in (some, others))
    return left.keys() == right.keys() and all(
        (left[key] is None and right[key] is None)
        or abs(float(left[key]) - float(right[key])) < 3e-5
        for key in left
    )


def some_times(chance: random.Random, count: int) -> list[Time]:
    """Some of these moments overlap, and some only touch."""
    starts = [chance.randint(0, 8) * 1000 for _ in range(count)]
    return [(start, start + chance.randint(0, 3) * 1000) for start in starts]


@pytest.mark.parametrize("seed", range(12))
def test_answers_survive_everything_in_any_order(album: Album, seed: int):
    chance = random.Random(seed)
    generator = np.random.default_rng(seed)
    centres = generator.normal(size=(5, 12))
    centres /= np.linalg.norm(centres, axis=1)[:, None]
    people = [album.person(name) for name in ("Anna", "Tom", "Eve")]

    def new_photo() -> None:
        vectors = centres[generator.integers(0, 5, chance.randint(1, 6))]
        vectors = vectors + generator.normal(scale=0.2, size=vectors.shape)
        vectors /= np.linalg.norm(vectors, axis=1)[:, None]
        rounded = [tuple(round(float(x), 6) for x in vector) for vector in vectors]
        album.photo(*rounded, times=chance.choice([None, some_times(chance, len(rounded))]))

    def match_some() -> None:
        matching.match_waiting(album.engine, seconds=chance.choice([0.01, 0.1]))

    def answer() -> None:
        faces = [row[0] for row in album.ask("SELECT id FROM faces")]
        groups = [row[0] for row in album.ask("SELECT id FROM people WHERE name IS NULL")]
        some = [
            (
                chance.choice(faces),
                chance.choice(groups if groups and chance.random() < 0.2 else people),
                chance.choice([YES, YES, NO, NOT_SURE]),
            )
            for _ in range(chance.choice([1, 1, 3]))
        ]
        album.answer(*some, match=False)

    def answer_question() -> None:
        with Session(album.engine) as session:
            for question in matching.open_questions(session, 1):
                kind = chance.choice([YES, NO, NOT_SURE])
                album.answer((question.face_id, question.person_id, kind), match=False)

    def undo() -> None:
        """Mostly the last answer, as people do."""
        answers = [row[0] for row in album.ask("SELECT id FROM answers ORDER BY id DESC")]
        if answers:
            album.undo(chance.choice([answers[0], chance.choice(answers)]), match=False)

    def name_group() -> None:
        groups = album.ask(
            "SELECT person_id, array_agg(face_id) FROM face_people"
            " JOIN people p ON p.id = person_id WHERE name IS NULL GROUP BY 1"
        )
        if groups and len(people) < 6:
            person, faces = chance.choice(groups)
            album.run("UPDATE people SET name = 'New' WHERE id = :p", p=person)
            people.append(person)
            album.answer(*[(face, person, YES) for face in faces], match=False)

    def new_limits() -> None:
        upper = chance.choice([0.6, 0.7, 0.8])
        movies = chance.choice([None, (upper + 0.05, upper - 0.2), (upper - 0.05, upper - 0.1)])
        group = chance.choice([0.6, 0.75])
        album.rules = Rules("test", upper, upper - 0.15, group, movies=movies)

    def match_again() -> None:
        album.run("UPDATE photos SET matched_with = NULL WHERE random() < 0.5")

    def delete_photo() -> None:
        photo = chance.choice(album.ask("SELECT id FROM photos"))[0]
        with Session(album.engine) as session, session.begin():
            remove_gone_photos(session, [photo])

    def hide() -> None:
        person = chance.choice(people)
        album.run("UPDATE people SET hidden = NOT hidden WHERE id = :p", p=person)
        with Session(album.engine) as session, session.begin():
            matching.person_changed(session, person)

    for _ in range(6):
        new_photo()
    actions = [new_photo, match_some, answer, answer_question] * 4 + [undo] * 3
    actions += [name_group, new_limits, match_again, delete_photo, hide, album.rebuild]
    for step in range(60):
        chance.choice(actions)()
        if not album.ask("SELECT FROM photos"):
            new_photo()
        check_answers(album)
        if step % 10 == 9:
            album.match()
            check_answers(album)
            step_by_step = album.people_and_questions()
            wanted = expected_matches(album)
            assert close_to(step_by_step[0], wanted[0])
            assert close_to(step_by_step[1], wanted[1])
            album.rebuild()
            assert album.people_and_questions() == step_by_step
            album.match()
            assert album.people_and_questions() == step_by_step


# Several at once


def test_two_scanners_and_answers_at_the_same_time(album: Album):
    anna = album.person("Anna", only(0))
    faces = [album.photo(like(0.9), only(5))[0] for _ in range(30)]
    errors: list[BaseException] = []

    def scan() -> None:
        try:
            album.match()
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=scan) for _ in range(2)]
    for thread in threads:
        thread.start()
    for face in faces[:10]:
        album.answer((face, anna, NO), match=False)
    for thread in threads:
        thread.join(timeout=60)
    album.match()
    assert errors == []
    assert [album.who(face) == anna for face in faces] == [False] * 10 + [True] * 20
    assert max(len(group) for group in album.groups()) == 30, "all faces like only(5)"
    check_answers(album)


def test_matching_takes_turns_but_reading_never_waits(
    album: Album, monkeypatch: pytest.MonkeyPatch
):
    album.photo(only(0))
    with Session(album.engine) as session, session.begin():
        wait_for_other_changes(session)
        started = time.monotonic()

        def limit(session: Session) -> None:
            session.execute(text("SET LOCAL lock_timeout = '100ms'"))

        monkeypatch.setattr(matching, "limit_waiting", limit)
        with pytest.raises(OperationalError):
            matching.match_waiting(album.engine)
        with Session(album.engine) as reader:
            assert matching.open_questions(reader, 10) == []
        assert time.monotonic() - started < 5
    album.match()


# T18: search with an example


def test_faces_from_outside_are_recognised_by_the_same_rules_as_new_ones(album: Album):
    """Whatever the scanner would do with them in a new photo, without storing anything."""
    chance = random.Random(4)

    def someone() -> Vector:
        vector = np.array([chance.gauss(0, 1) for _ in range(3)] + [0.0] * 9)
        return tuple((vector / np.linalg.norm(vector)).tolist())

    for name in ("Anna", "Tom", None, "Eva"):
        album.person(name, *(someone() for _ in range(2)))
    album.run("UPDATE people SET hidden = true WHERE name = 'Eva'")
    results: set[str] = set()
    for _ in range(40):
        faces = [someone() for _ in range(chance.randint(1, 3))]
        before = album.people_and_questions()
        with Session(album.engine) as session:
            found = matching.recognise(session, faces)
        assert album.people_and_questions() == before
        added = album.scan(*faces)
        named = [
            person
            if (person := album.who(face))
            and (person,)
            in album.ask("SELECT DISTINCT person_id FROM face_people WHERE decided_by = 'user'")
            else None
            for face in added
        ]
        assert found == named
        results |= {"asked" if album.question(face) else "not asked" for face in added}
        results |= {"added" if person else "not added" for person in found}
    assert results == {"asked", "not asked", "added", "not added"}


def test_similar_faces_come_in_order_without_changing_anything(album: Album):
    [one] = album.scan(like(0.6))
    [two] = album.scan(like(0.9, 0, 3))
    album.scan(only(7))
    before = album.ask("SELECT * FROM face_people")
    with Session(album.engine) as session:
        found = matching.similar_faces(session, only(0))
    assert [(face.face_id, round(face.similarity, 3)) for face in found] == [(two, 0.9), (one, 0.6)]
    assert album.ask("SELECT * FROM face_people") == before
