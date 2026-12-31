"""Decides who each face is: a person, a question for the user, a group of similar faces, or nobody.

Two parts that work differently:

- **People.** `decide` compares faces with the ones people have confirmed. Its result depends only
  on the vectors, the answers, and which people are named and visible. The order in which things
  happened does not matter, so `face_people` and `questions` can be rebuilt at any time.
- **Groups.** What is left over is put into groups of similar faces, one face at a time. Groups
  depend a little on that order, because they stay as they are while the library grows.

A movie is a photo here, and each moment of it a face (M6). Two things differ, because someone can
come and go in a movie: only moments that overlap are like two faces in one photo, and the app asks
about one moment of a movie at a time for each person.

Photos that are copies of another one (`copies.py`) are left out, as if they were not there. What
people said about a face in a copy counts for the same face in the photo that is shown.

A person's answer always wins. This module only ever adds to `answers`, and reads the newest answer
for each face and person. Undoing one adds a row to `undone_answers`, and then the answer before it
counts again. So nothing may read `answers` directly to find out what someone said: `STANDING`
leaves out the undone ones. This module never removes a person who has a name, is hidden or has
answers, undone or not.

Everything here that changes something calls `wait_for_other_changes` first, so that two scanners
and the website take turns. Code that names, hides, merges or deletes people has to do so as well.
"""

import time
from collections.abc import Callable, Collection, Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray
from pgvector import Vector
from sqlalchemy import Engine, Row, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.orm import Session

from face.database import limit_waiting, wait_for_other_changes
from face.tables import (
    Answer,
    AnswerKind,
    DecidedBy,
    Face,
    FacePerson,
    OpenQuestion,
    Person,
    Photo,
    PhotoKind,
    UndoneAnswer,
)
from face.twins import bring_along, copies_of_faces, shown_face_of, shown_faces


@dataclass(frozen=True)
class Rules:
    """The limits belong to one model. A similarity equal to a limit counts as above it."""

    model: str
    upper: float  # from here on, a face is added to a person without asking
    lower: float  # from here on, the app asks
    group: float  # from here on, two unnamed faces count as similar
    size: int = 128  # how many numbers the model gives for each face
    movies: tuple[float, float] | None = None  # upper and lower, if movies need their own

    def limits(self, in_movie: bool) -> tuple[float, float]:
        """The upper and the lower one."""
        return self.movies if in_movie and self.movies else (self.upper, self.lower)

    @property
    def lowest(self) -> float:
        """Below this, no face says anything about another one."""
        return min(self.lower, self.limits(in_movie=True)[1])

    @property
    def key(self) -> str:
        """Stored with each photo. When it changes, the software's guesses are made again."""
        return self._key(in_movie=False)

    @property
    def movie_key(self) -> str:
        """The same for movies. So other limits for movies leave the photos alone."""
        return self._key(in_movie=True)

    def _key(self, in_movie: bool) -> str:
        upper, lower = self.limits(in_movie)
        return f"{self.model} {upper} {lower} {self.group}"


# The first two limits were measured by the prototype, and may change after the trial with 1,000
# photos: see docs/prototype-results.md. Nothing has been measured for groups. Putting
# two faces together without asking needs the same certainty as adding one to a person, so groups
# use the upper limit. Changing a number here is enough: the scanner then goes through all photos
# again in the background.
RULES = Rules(model="sface_2021dec", upper=0.583, lower=0.555, group=0.583)

SLACK = 0.001  # Postgres looks for candidates with less exact numbers than the ones that decide
FEW = 5  # confirmed faces that Postgres compares with all others by itself
SAMPLE = 100  # faces of each group to compare before joining two groups
CHUNK = 4_000_000  # similarities to calculate at once, which takes 32 MB

# The answers that count: all but the undone ones. Use it in place of the table `answers`. An
# answer about a face in a copy comes with the face that is shown instead.
STANDING = """(
    SELECT a.id, coalesce(f.copy_of, a.face_id) AS face_id, a.person_id, a.answer
    FROM answers a JOIN faces f ON f.id = a.face_id
    WHERE NOT EXISTS (SELECT FROM undone_answers u WHERE u.answer_id = a.id)
)"""

Floats = NDArray[np.float64]
Ints = NDArray[np.int64]


class Gone(Exception):  # noqa: N818  # not an error
    """The face or person no longer exists. The software may have joined two groups, for example."""


class Place(NamedTuple):
    """Where a face is: in a photo, or in a movie for some time."""

    photo_id: int
    time: tuple[int, int] | None = None  # only in movies: when the face came, and when it went

    def meets(self, other: Place) -> bool:
        """Whether both faces are in one picture, so that they are almost never the same person.

        Moments that only touch count too: both faces were found in the picture at that time.
        """
        if self.photo_id != other.photo_id:
            return False
        if self.time is None or other.time is None:
            return True
        return self.time[0] <= other.time[1] and other.time[0] <= self.time[1]


# The same in SQL, for the faces `f` and `other` of one photo. Photos have no times.
MEETS = "(f.seen_from_ms <= other.seen_to_ms AND f.seen_to_ms >= other.seen_from_ms) IS NOT FALSE"


class NewAnswer(NamedTuple):
    face_id: int
    person_id: int
    answer: AnswerKind


class Question(NamedTuple):
    """Is this face that person?"""

    face_id: int
    photo_id: int
    person_id: int
    similarity: float


class SimilarFace(NamedTuple):
    face_id: int
    photo_id: int
    similarity: float


# For other parts of the app


def record_answers(
    session: Session,
    answers: Sequence[NewAnswer],
    user_id: int | None,
) -> list[int]:
    """Stores answers, in this order, and updates the matches and questions that follow from them.

    Give all answers of one action together, such as a "yes" for every face of a group that gets a
    name. Faces that end up without a person are grouped by the scanner a moment later. Returns the
    numbers of the answers, for `undo_answer`.
    """
    wait_for_other_changes(session)
    if not answers:
        return []
    shown = to_shown_faces(session, {answer.face_id for answer in answers})
    answers = [answer._replace(face_id=shown[answer.face_id]) for answer in answers]
    faces = {answer.face_id for answer in answers}
    people = {answer.person_id for answer in answers}
    for column, ids in ((Face.id, faces), (Person.id, people)):
        if session.scalar(select(func.count()).where(column.in_(ids))) != len(ids):
            raise Gone
    with updating_matches(session, faces, people):
        return list(
            session.scalars(
                insert(Answer).returning(Answer.id, sort_by_parameter_order=True),
                [{**answer._asdict(), "user_id": user_id} for answer in answers],
            )
        )


def to_shown_faces(session: Session, face_ids: Collection[int]) -> dict[int, int]:
    """For each face the one that counts, which is another one for faces in copies.

    Someone can still have a page with the copy open. If the photo that is shown does not have the
    face yet, it gets it. Faces that do not exist lead to themselves.
    """
    bring_along(session, face_ids)
    return {face_id: face_id for face_id in face_ids} | shown_face_of(session, face_ids)


def undo_answer(session: Session, answer_id: int, user_id: int | None) -> int:
    """Makes everything as if this answer was never given, and returns the face it was about.

    The answer before it counts again, if there is one. An answer that someone gave later still
    counts. Undoing twice changes nothing more.
    """
    [answer] = undo_answers(session, [answer_id], user_id)
    return shown_face_of(session, [answer.face_id])[answer.face_id]


def undo_answers(
    session: Session, answer_ids: Collection[int], user_id: int | None
) -> Sequence[Answer]:
    """Undoes all answers of one action, or none when one of them is gone."""
    wait_for_other_changes(session)
    answers = session.scalars(select(Answer).where(Answer.id.in_(answer_ids))).all()
    if not answers or len(answers) != len(set(answer_ids)):
        raise Gone  # with its photo or person
    faces = {answer.face_id for answer in answers}
    with updating_matches(session, faces, {answer.person_id for answer in answers}):
        session.execute(
            upsert(UndoneAnswer).on_conflict_do_nothing(),
            [{"answer_id": answer.id, "user_id": user_id} for answer in answers],
        )
    return answers


@contextmanager
def updating_matches(session: Session, faces: set[int], people: set[int]) -> Generator[None]:
    """Surround a change to the answers about these faces and people with this."""
    faces = shown_faces(session, faces)
    # An answer about one person can also change whether an earlier "yes" to another one counts.
    people = people | {
        person_id for given in newest_answers(session, list(faces)).values() for person_id in given
    }
    confirmed = confirmed_faces(session, faces)
    known = people_with_confirmed_faces(session, people)
    yield
    # Only confirmed faces have an effect on other faces.
    confirmed |= {
        face_id
        for face_id, given in newest_answers(session, list(faces)).items()
        if any(answer is AnswerKind.YES for answer, _ in given.values())
    }
    photos = photos_of(session, faces) | photos_near(session, confirmed, RULES)
    update_matches(session, photos, RULES)
    # A group whose first face is confirmed becomes a person, and the other way round. That
    # changes what its other faces are compared with.
    changed = known ^ people_with_confirmed_faces(session, people)
    update_matches(session, photos_of_guesses(session, changed), RULES)
    compare_copies_again(session, faces)


def answers_changed(session: Session, face_ids: Iterable[int]) -> None:
    """Call this after copying or deleting answers, to merge or delete people.

    Needs every face whose answers changed, and every face that was in one of those people.
    """
    wait_for_other_changes(session)
    faces = shown_faces(session, face_ids)
    update_matches(session, photos_of(session, faces) | photos_near(session, faces, RULES), RULES)
    compare_copies_again(session, faces)


def compare_copies_again(session: Session, face_ids: Iterable[int]) -> None:
    """The answers about a photo and its copy may agree now, and then only one has to be shown.

    All such photos, because it does not say which one is a copy of which. There are only a few.
    """
    session.execute(
        text("""
            UPDATE photo_looks SET compared_with = NULL, disagrees = false
            WHERE disagrees AND EXISTS (
                SELECT FROM photo_looks l JOIN faces f ON f.photo_id = l.photo_id
                WHERE l.disagrees AND f.id = ANY(:faces)
            )
        """),
        {"faces": list(face_ids)},
    )


def person_changed(session: Session, person_id: int) -> None:
    """Call this after a person got a name, was hidden or was shown again.

    Only named people who are not hidden are asked about. Not needed after changing a name.
    """
    wait_for_other_changes(session)
    confirmed = session.scalars(
        text("SELECT face_id FROM face_people WHERE person_id = :person AND decided_by = 'user'"),
        {"person": person_id},
    )
    photos = photos_near(session, set(confirmed), RULES)
    update_matches(session, photos | photos_of_guesses(session, {person_id}), RULES)


def open_questions(
    session: Session, limit: int, person_id: int | None = None, first: int | None = None
) -> list[Question]:
    """What to ask the user, starting with the most similar faces.

    The question about the face `first` comes before all others, if it is still open.
    """
    rows = session.execute(
        text("""
            SELECT q.face_id, f.photo_id, q.person_id, q.similarity
            FROM questions q JOIN faces f ON f.id = q.face_id
            WHERE CAST(:person AS bigint) IS NULL OR q.person_id = :person
            ORDER BY q.face_id IS NOT DISTINCT FROM CAST(:first AS bigint) DESC,
            q.similarity DESC, q.face_id LIMIT :limit
        """),
        {"person": person_id, "limit": limit, "first": first},
    )
    return [Question(*row) for row in rows]


def similar_faces(session: Session, vector: Sequence[float]) -> list[SimilarFace]:
    """All faces that reach the lower limit, the most similar first. Changes nothing.

    The vector must come from the model in `RULES`. Takes no notice of answers.
    """
    rows = session.execute(
        text("""
            SELECT face_id, photo_id, similarity FROM (
                SELECT v.face_id, f.photo_id, f.seen_from_ms IS NOT NULL AS in_movie,
                -(v.vector <#> CAST(:vector AS vector)) AS similarity
                FROM face_vectors v JOIN faces f ON f.id = v.face_id
                WHERE v.model = :model
                AND f.photo_id NOT IN (SELECT id FROM photos WHERE copy_of IS NOT NULL)
            ) AS compared
            WHERE similarity >= :lowest  -- twice as fast, because it needs no join
            AND similarity >= CASE WHEN in_movie THEN :movie_lower ELSE :lower END
            ORDER BY similarity DESC, face_id
        """),
        {
            "vector": Vector(list(vector)).to_text(),
            "model": RULES.model,
            "lowest": RULES.lowest,
            "lower": RULES.lower,
            "movie_lower": RULES.limits(in_movie=True)[1],
        },
    )
    return [SimilarFace(*row) for row in rows]


def recognise(session: Session, vectors: Sequence[Sequence[float]]) -> list[int | None]:
    """Which people the scanner would add these faces to, if they were in one new photo.

    None when it would ask, or knows nobody like that. Changes nothing, and the vectors are not
    sent to Postgres. They must come from the model in `RULES`, and have length 1.
    """
    confirmed = load_confirmed(session, RULES)
    if not len(confirmed.people):
        return [None] * len(vectors)
    # As exact as they would be in the database.
    stored = np.array(vectors, dtype=np.float32).astype(np.float64)
    faces = {number: Place(0) for number in range(len(vectors))}
    decisions = compare_with_people(faces, stored, {}, [], confirmed, set(), RULES)
    return [decisions[number].person_id for number in faces]


def rebuild(session: Session) -> None:
    """Makes `face_people` and `questions` again from nothing but the vectors and answers.

    People and questions are complete at once. The scanner then makes the groups again, and those
    can differ. Hidden groups without a confirmed face lose their faces, because no answer says
    which ones they had.
    """
    wait_for_other_changes(session)
    session.execute(text("DELETE FROM questions"))
    groups = session.scalars(text("DELETE FROM face_people RETURNING person_id"))
    remove_needless_groups(session, set(groups))
    session.execute(update(Photo).values(matched_with=None, match_again=False))
    update_matches(session, set(session.scalars(select(Face.photo_id).distinct())), RULES)


# For the scanner


def match_waiting(
    engine: Engine,
    seconds: float = 1,
    keep_going: Callable[[], None] = lambda: None,
) -> bool:
    """Matches and groups the faces of photos that need it, for about this long.

    False when nothing is left to do. Each photo gets its own short transaction, so the website
    never waits long, and nothing is lost when the scanner stops.
    """
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        keep_going()
        with Session(engine) as session:
            photo_id = next_photo(session, RULES)
        if photo_id is None:
            return False
        with Session(engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            match_photo(session, photo_id, RULES)
    return True


def next_photo(session: Session, rules: Rules) -> int | None:
    """The newest photo whose faces have to be matched, or matched again.

    Photos without a face never wait. Neither do photos that the current model has not seen: the
    guesses of the model before are kept until it has.
    """
    return session.scalar(
        text("""
            SELECT p.id FROM photos p
            WHERE (p.match_again OR p.matched_with IS DISTINCT FROM
                CASE p.kind WHEN 'movie' THEN :movie_key ELSE :key END)
            AND p.copy_of IS NULL
            AND EXISTS (SELECT FROM faces f WHERE f.photo_id = p.id)
            AND NOT EXISTS (
                SELECT FROM faces f WHERE f.photo_id = p.id AND NOT EXISTS (
                    SELECT FROM face_vectors v WHERE v.face_id = f.id AND v.model = :model
                )
            )
            ORDER BY p.id DESC LIMIT 1
        """),
        {"key": rules.key, "movie_key": rules.movie_key, "model": rules.model},
    )


def match_photo(session: Session, photo_id: int, rules: Rules) -> None:
    before = session.execute(
        select(Photo.matched_with, Photo.kind).where(Photo.id == photo_id, Photo.copy_of.is_(None))
    ).one_or_none()
    if before is None:
        return  # deleted a moment ago, or another copy is shown now
    key = rules.movie_key if before.kind is PhotoKind.MOVIE else rules.key
    is_new = before.matched_with != key
    update_matches(session, {photo_id}, rules)
    left = session.execute(
        text("""
            SELECT f.id, fp.person_id, f.seen_from_ms, f.seen_to_ms FROM faces f
            LEFT JOIN face_people fp ON fp.face_id = f.id
            WHERE f.photo_id = :photo
            AND NOT EXISTS (SELECT FROM questions q WHERE q.face_id = f.id)
            AND NOT EXISTS (
                SELECT FROM people p WHERE p.id = fp.person_id
                AND (p.name IS NOT NULL OR EXISTS (
                    SELECT FROM face_people c WHERE c.person_id = p.id AND c.decided_by = 'user'
                ))
            )
            ORDER BY f.id
        """),
        {"photo": photo_id},
    ).all()
    for face_id, group_id, *seen in left:
        put_in_group(session, face_id, place_of(photo_id, *seen), group_id, is_new, rules)
    session.execute(
        update(Photo).where(Photo.id == photo_id).values(matched_with=key, match_again=False)
    )


def place_of(photo_id: int, came: int | None, went: int | None) -> Place:
    return Place(photo_id, None if came is None or went is None else (came, went))


def before_faces_go(session: Session, face_ids: Sequence[int]) -> set[int]:
    """Call this before deleting faces. Confirmed ones were a reason for matches elsewhere, and
    the scanner has to look at those again. Gives the people to pass to `remove_needless_groups`
    afterwards."""
    near = photos_near(session, confirmed_faces(session, face_ids), RULES)
    ask_to_match_again(session, near)
    people = session.scalars(
        text("SELECT DISTINCT person_id FROM face_people WHERE face_id = ANY(:faces)"),
        {"faces": list(face_ids)},
    )
    return set(people)


def remove_needless_groups(session: Session, people: set[int]) -> None:
    """Removes those that are groups with fewer than two faces. Their last face is on its own."""
    if people:
        session.execute(
            text("""
                DELETE FROM people p
                WHERE p.id = ANY(:people) AND p.name IS NULL AND NOT p.hidden
                AND NOT EXISTS (SELECT FROM answers a WHERE a.person_id = p.id)
                AND (SELECT count(*) FROM face_people fp WHERE fp.person_id = p.id) < 2
            """),
            {"people": sorted(people)},
        )


# Which faces and photos


def confirmed_faces(session: Session, face_ids: Iterable[int]) -> set[int]:
    return set(
        session.scalars(
            text(
                "SELECT face_id FROM face_people"
                " WHERE face_id = ANY(:faces) AND decided_by = 'user'"
            ),
            {"faces": list(face_ids)},
        )
    )


def people_with_confirmed_faces(session: Session, people: Iterable[int]) -> set[int]:
    return set(
        session.scalars(
            text(
                "SELECT DISTINCT person_id FROM face_people"
                " WHERE person_id = ANY(:people) AND decided_by = 'user'"
            ),
            {"people": list(people)},
        )
    )


def photos_of(session: Session, face_ids: Iterable[int]) -> set[int]:
    return set(
        session.scalars(
            text("SELECT photo_id FROM faces WHERE id = ANY(:faces)"), {"faces": list(face_ids)}
        )
    )


def photos_of_guesses(session: Session, people: set[int]) -> set[int]:
    if not people:
        return set()
    return set(
        session.scalars(
            text("""
                SELECT f.photo_id FROM face_people fp JOIN faces f ON f.id = fp.face_id
                WHERE fp.person_id = ANY(:people) AND fp.decided_by = 'software'
            """),
            {"people": sorted(people)},
        )
    )


def photos_near(session: Session, face_ids: set[int], rules: Rules) -> set[int]:
    """Photos with a face that can change when these faces are confirmed, or no longer are.

    A confirmed face below the lowest limit never decides anything. So these are all of them.
    """
    if not face_ids:
        return set()
    if len(face_ids) <= FEW:  # Postgres does not have to send all vectors then
        return set(
            session.scalars(
                text("""
                    SELECT DISTINCT f.photo_id FROM face_vectors c
                    JOIN face_vectors v ON v.model = c.model
                    AND -(v.vector <#> c.vector) >= :lower
                    JOIN faces f ON f.id = v.face_id
                    WHERE c.model = :model AND c.face_id = ANY(:faces)
                    AND v.face_id NOT IN (
                        SELECT face_id FROM face_people WHERE decided_by = 'user'
                    )
                """),
                {
                    "faces": list(face_ids),
                    "model": rules.model,
                    "lower": rules.lowest - SLACK,
                },
            )
        )
    faces, vectors = load_vectors(
        session, "v.face_id = ANY(:faces)", {"faces": list(face_ids)}, rules
    )
    if not len(faces):
        return set()
    others, their_vectors = load_vectors(
        session,
        # Not as a join: with outdated statistics, Postgres can choose one that takes minutes.
        "v.face_id NOT IN (SELECT face_id FROM face_people WHERE decided_by = 'user')",
        {},
        rules,
    )
    if not len(others):
        return set()
    near = np.zeros(len(others), dtype=bool)
    small = their_vectors.astype(np.float32)
    step = max(1, CHUNK // len(others))
    for start in range(0, len(faces), step):
        some = vectors[start : start + step].astype(np.float32)
        near |= (small @ some.T).max(axis=1) >= rules.lowest - SLACK
    return photos_of(session, [int(face) for face in others[near]])


def ask_to_match_again(session: Session, photo_ids: set[int]) -> None:
    if photo_ids:
        session.execute(
            text("UPDATE photos SET match_again = true WHERE id = ANY(:photos)"),
            {"photos": sorted(photo_ids)},
        )


# People


@dataclass(frozen=True)
class Confirmed:
    """Every face that people have confirmed, sorted by person."""

    person_of: dict[int, int]  # for each face, also when the model has not seen it
    people: Ints  # one for each row of the vectors
    answers: Ints  # the number of the answer that confirmed it
    vectors: Floats


@dataclass(frozen=True)
class Decision:
    """What should be stored for a face. All empty: nobody we know."""

    person_id: int | None = None
    by: DecidedBy | None = None
    ask_about: int | None = None
    similarity: float | None = None


NOBODY = Decision()


def load_vectors(
    session: Session, condition: str, values: dict[str, Any], rules: Rules
) -> tuple[Ints, Floats]:
    """Face numbers and vectors. Reads them as bytes, which is much faster than as text."""
    rows = session.execute(
        text(
            "SELECT v.face_id, vector_send(v.vector) FROM face_vectors v"  # noqa: S608
            f" WHERE v.model = :model AND {condition}"  # only fixed text from this file
        ),
        {**values, "model": rules.model},
    ).all()
    return np.array([row[0] for row in rows], dtype=np.int64), as_matrix([row[1] for row in rows])


def as_matrix(vectors: list[bytes]) -> Floats:
    """Postgres sends 4 bytes with the length of a vector, and then its numbers."""
    if not vectors:
        return np.empty((0, 0))
    raw = np.frombuffer(b"".join(vectors), dtype=np.uint8).reshape(len(vectors), -1)
    return raw[:, 4:].copy().view(">f4").astype(np.float64)


def compare(some: Floats, others: Floats) -> Floats:
    """Rounded, so that the same two faces always give the same number."""
    return np.round(some @ others.T, 6)


def load_confirmed(session: Session, rules: Rules) -> Confirmed:
    """When a face was confirmed as several people, the newest answer counts."""
    rows = session.execute(
        text(f"""
            WITH newest AS (
                SELECT DISTINCT ON (face_id, person_id) face_id, person_id, answer, id
                FROM {STANDING} AS answers ORDER BY face_id, person_id, id DESC
            ), confirmed AS (
                SELECT DISTINCT ON (face_id) face_id, person_id, id
                FROM newest WHERE answer = 'yes' ORDER BY face_id, id DESC
            )
            SELECT c.face_id, c.person_id, c.id, vector_send(v.vector) AS vector
            FROM confirmed c
            LEFT JOIN face_vectors v ON v.face_id = c.face_id AND v.model = :model
            ORDER BY c.person_id, c.face_id
        """),  # noqa: S608
        {"model": rules.model},
    ).all()
    seen = [row for row in rows if row.vector is not None]
    return Confirmed(
        person_of={row.face_id: row.person_id for row in rows},
        people=np.array([row.person_id for row in seen], dtype=np.int64),
        answers=np.array([row.id for row in seen], dtype=np.int64),
        vectors=as_matrix([row.vector for row in seen]),
    )


def decide(
    session: Session, photo_ids: set[int], confirmed: Confirmed, rules: Rules
) -> dict[int, Decision | None]:
    """Who each face in these photos is. None when the model has not seen a face."""
    faces = session.execute(
        text("""
            SELECT f.id, f.photo_id, f.seen_from_ms, f.seen_to_ms,
            vector_send(v.vector) AS vector,
            CASE WHEN v.vector IS NULL AND f.seen_from_ms IS NOT NULL THEN (
                SELECT q.person_id FROM questions q WHERE q.face_id = f.id
            ) END AS asked_about
            FROM faces f LEFT JOIN face_vectors v ON v.face_id = f.id AND v.model = :model
            WHERE f.photo_id = ANY(:photos)
            AND f.photo_id NOT IN (SELECT id FROM photos WHERE copy_of IS NOT NULL)
            ORDER BY f.id
        """),
        {"model": rules.model, "photos": sorted(photo_ids)},
    ).all()
    answers = newest_answers(session, [face.id for face in faces])
    can_ask_about = set(
        session.scalars(text("SELECT id FROM people WHERE name IS NOT NULL AND NOT hidden"))
    )

    decisions: dict[int, Decision | None] = {}
    places = {
        face.id: place_of(face.photo_id, face.seen_from_ms, face.seen_to_ms) for face in faces
    }
    taken: list[tuple[int, Place]] = []  # by a person
    asked: set[tuple[int, int]] = set()  # movie and person, in a question that stays open
    unknown: list[Row[Any]] = []
    for face in faces:
        if person_id := confirmed.person_of.get(face.id):
            decisions[face.id] = Decision(person_id, DecidedBy.USER)
            taken.append((person_id, places[face.id]))
        elif face.vector is None:
            decisions[face.id] = None
            if face.asked_about and face.asked_about not in answers.get(face.id, {}):
                asked.add((face.photo_id, face.asked_about))
        else:
            decisions[face.id] = NOBODY
            unknown.append(face)
    if unknown and len(confirmed.people):
        decisions |= compare_with_people(
            {face.id: places[face.id] for face in unknown},
            as_matrix([face.vector for face in unknown]),
            answers,
            taken,
            confirmed,
            can_ask_about,
            rules,
        )
        ask_once_in_each_movie(places, decisions, asked)
    return decisions


def ask_once_in_each_movie(
    places: dict[int, Place], decisions: dict[int, Decision | None], asked: set[tuple[int, int]]
) -> None:
    """Leaves only the most similar doubtful moment of each person and movie (M6).

    The answer often settles the other ones, which have the same light and clothes. Until it is
    their turn, they are faces like any that belong to nobody, so the scanner groups them.
    """
    doubtful = [
        (-(decision.similarity or 0), face_id, decision.ask_about)
        for face_id, decision in decisions.items()
        if decision and decision.ask_about is not None and places[face_id].time
    ]
    for _, face_id, person_id in sorted(doubtful):
        question = (places[face_id].photo_id, person_id)
        if question in asked:
            decisions[face_id] = NOBODY
        asked.add(question)


def compare_with_people(
    faces: dict[int, Place],
    vectors: Floats,
    answers: dict[int, dict[int, tuple[AnswerKind, int]]],
    taken: Iterable[tuple[int, Place]],
    confirmed: Confirmed,
    can_ask_about: set[int],
    rules: Rules,
) -> dict[int, Decision]:
    """Who these faces are, which nobody has confirmed. There has to be a confirmed one to compare.

    `faces` has the number and place of each face, and `vectors` a row for each. `taken` has each
    person and place where someone has confirmed another face.

    Two faces in one photo are almost never the same person. So only the most similar one is added
    to a person, and not even that when someone has confirmed another face there. The app asks
    about the others instead of dropping them, because of mirrors and collages. In a movie, this
    counts for moments that overlap.
    """
    decisions = dict.fromkeys(faces, NOBODY)
    used: dict[tuple[int, int], list[Place]] = {}  # of each person in each photo
    for person_id, place in taken:
        used.setdefault((person_id, place.photo_id), []).append(place)

    def ask(person_id: int, similarity: float) -> Decision:
        if person_id in can_ask_about:
            return Decision(ask_about=person_id, similarity=similarity)
        return NOBODY

    numbers = list(faces)
    clear: list[tuple[float, int, int]] = []  # similarity, face and person
    people, starts = np.unique(confirmed.people, return_index=True)
    column = {int(person_id): number for number, person_id in enumerate(people)}
    step = max(1, CHUNK // len(confirmed.people))
    for start in range(0, len(faces), step):
        similarity = compare(vectors[start : start + step], confirmed.vectors)
        # The most similar confirmed face of each person, and not an average (P6).
        per_person = np.maximum.reduceat(similarity, starts, axis=1)
        for row, face_id in enumerate(numbers[start : start + step]):
            upper, lower = rules.limits(in_movie=faces[face_id].time is not None)
            given = answers.get(face_id, {})
            for person_id, (answer, _) in given.items():
                if answer is AnswerKind.NO and person_id in column:
                    per_person[row, column[person_id]] = -np.inf
            number = int(per_person[row].argmax())
            person_id, best = int(people[number]), float(per_person[row, number])
            if best < lower:
                continue
            if person_id in given:
                # "Not sure". The software does not decide what a person left open. It asks again
                # only when a face that was confirmed later makes the match clear.
                is_later = (confirmed.people == person_id) & (
                    confirmed.answers > given[person_id][1]
                )
                if similarity[row, is_later].max(initial=-np.inf) >= upper:
                    decisions[face_id] = ask(person_id, best)
            elif best >= upper:
                clear.append((best, face_id, person_id))
            else:
                decisions[face_id] = ask(person_id, best)

    for best, face_id, person_id in sorted(clear, key=lambda match: (-match[0], match[1])):
        place = faces[face_id]
        others = used.setdefault((person_id, place.photo_id), [])
        if any(place.meets(other) for other in others):
            decisions[face_id] = ask(person_id, best)
        else:
            others.append(place)
            decisions[face_id] = Decision(person_id, DecidedBy.SOFTWARE, similarity=best)
    return decisions


def newest_answers(
    session: Session, face_ids: Sequence[int]
) -> dict[int, dict[int, tuple[AnswerKind, int]]]:
    """For each face and person, the newest answer and its number.

    With the answers about the same face in copies. For a face in a copy, the result has the face
    that is shown instead.
    """
    shown_of = copies_of_faces(session, face_ids)
    rows = session.execute(
        text("""
            SELECT face_id, person_id, answer, id FROM answers a WHERE face_id = ANY(:faces)
            AND NOT EXISTS (SELECT FROM undone_answers u WHERE u.answer_id = a.id) ORDER BY id
        """),
        {"faces": list(shown_of)},
    )
    found: dict[int, dict[int, tuple[AnswerKind, int]]] = {}
    for face_id, person_id, answer, number in rows:  # the newest last
        found.setdefault(shown_of[face_id], {})[person_id] = (AnswerKind(answer), number)
    return found


def update_matches(session: Session, photo_ids: set[int], rules: Rules) -> None:
    """Stores what `decide` says. Faces that need a group are left to the scanner."""
    if not photo_ids:
        return
    confirmed = load_confirmed(session, rules)
    decisions = decide(session, photo_ids, confirmed, rules)
    faces = list(decisions)
    answers = newest_answers(session, faces)
    with_confirmed = set(confirmed.person_of.values())
    stored = {
        row.face_id: row
        for row in session.execute(
            text("""
                SELECT fp.*, p.name IS NULL AS is_unnamed
                FROM face_people fp JOIN people p ON p.id = fp.person_id
                WHERE fp.face_id = ANY(:faces)
            """),
            {"faces": faces},
        )
    }
    asked = {
        row.face_id: row
        for row in session.execute(
            text("SELECT * FROM questions WHERE face_id = ANY(:faces)"), {"faces": faces}
        )
    }

    people: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    without_person: list[int] = []
    without_question: list[int] = []
    without_group: list[int] = []
    for face_id, decision in decisions.items():
        now, question = stored.get(face_id), asked.get(face_id)
        given = answers.get(face_id, {})
        if decision is None:
            # Keeps the guess of an older model, unless an answer says otherwise.
            if now and (now.person_id in given or now.decided_by == DecidedBy.USER):
                without_person.append(face_id)
            if question and question.person_id in given:
                without_question.append(face_id)
            continue
        if decision.person_id is not None:
            values = (decision.person_id, decision.by, decision.similarity)
            if now is None or not is_same((now.person_id, now.decided_by, now.similarity), values):
                people.append(dict(zip(PERSON_COLUMNS, (face_id, *values), strict=True)))
        elif now:
            is_group = now.is_unnamed and now.person_id not in with_confirmed
            # Its "yes" was undone or deleted. The scanner finds a group for it again.
            was_confirmed = now.decided_by == DecidedBy.USER
            if (
                decision.ask_about is not None
                or not is_group
                or was_confirmed
                or now.person_id in given
            ):
                without_person.append(face_id)
                now = None
        if decision.ask_about is not None:
            values = (decision.ask_about, None, decision.similarity)
            if question is None or not is_same(
                (question.person_id, None, question.similarity), values
            ):
                questions.append(
                    {"face_id": face_id, "person_id": values[0], "similarity": values[2]}
                )
        elif question:
            without_question.append(face_id)
        if decision == NOBODY and now is None:
            without_group.append(face_id)

    for table, some in (("face_people", without_person), ("questions", without_question)):
        if some:
            session.execute(
                text(f"DELETE FROM {table} WHERE face_id = ANY(:faces)"),  # noqa: S608
                {"faces": some},
            )
    for table, rows in ((FacePerson, people), (OpenQuestion, questions)):
        if rows:
            statement = upsert(table)
            changes = {name: statement.excluded[name] for name in rows[0] if name != "face_id"}
            session.execute(
                statement.on_conflict_do_update(index_elements=["face_id"], set_=changes), rows
            )
    moved = {*without_person, *(row["face_id"] for row in people)}
    left = {row.person_id for face_id, row in stored.items() if face_id in moved}
    remove_needless_groups(session, left)
    ask_to_match_again(session, photos_of(session, without_group))


PERSON_COLUMNS = ("face_id", "person_id", "decided_by", "similarity")


def is_same(
    stored: tuple[int, str | None, float | None], wanted: tuple[int, str | None, float | None]
) -> bool:
    """Postgres stores a similarity with about 7 digits."""
    if stored[:2] != wanted[:2] or (stored[2] is None) != (wanted[2] is None):
        return False
    return stored[2] is None or wanted[2] is None or abs(stored[2] - wanted[2]) < 1e-6


# Groups


class Neighbour(NamedTuple):
    """A group, or a face on its own, with more than half of its faces similar to a new one."""

    person_id: int | None
    faces: list[int]  # only for a face on its own, which is a list of one


def put_in_group(
    session: Session, face_id: int, place: Place, group_id: int | None, is_new: bool, rules: Rules
) -> None:
    """Finds a place for a face that belongs to nobody we know.

    A face joins a group when it is similar to more than half of the group's faces, so one face
    between two people cannot connect them. It never joins a group that has another face from the
    same photo, or in a movie from the same time, or one that a person has ruled out for it.
    """
    if group_id is not None:
        if not is_new:
            return  # leaves alone what someone may be looking at
        others = [face for face in faces_of(session, group_id) if face != face_id]
        alike, total = count_similar(session, [face_id], others, rules)
        if total and alike * 2 <= total:
            session.execute(
                text("DELETE FROM face_people WHERE face_id = :face"), {"face": face_id}
            )
            remove_needless_groups(session, {group_id})
            group_id = None
    neighbours = find_neighbours(session, face_id, place, group_id, rules)
    if group_id is None:
        if not neighbours:
            return  # on its own, until a similar face appears
        first, *neighbours = neighbours
        group_id = first.person_id
        if group_id is None:
            group_id = session.scalars(insert(Person).returning(Person.id)).one()
            add_to_group(session, group_id, first.faces)
        add_to_group(session, group_id, [face_id])
    # The new face can show that others belong together too.
    for neighbour in neighbours:
        group_id = join(session, group_id, neighbour, rules)


def find_neighbours(
    session: Session, face_id: int, place: Place, group_id: int | None, rules: Rules
) -> list[Neighbour]:
    """The one with the most similar face comes first, and groups before single faces.

    Faces of photos that are still waiting are left out, unless they are in a group already. Their
    turn comes, and they may turn out to be someone we know. In the movie of this face, the moments
    before it had their turn.
    """
    came, went = place.time or (None, None)
    given = newest_answers(session, [face_id]).get(face_id, {})
    ruled_out = [person for person, (answer, _) in given.items() if answer is not AnswerKind.YES]
    # NOT IN is not a join on purpose, as in photos_near.
    rows = session.execute(
        text(f"""
            WITH this AS MATERIALIZED (
                SELECT vector FROM face_vectors WHERE face_id = :face AND model = :model
            ), other AS MATERIALIZED (
                SELECT CAST(:came AS bigint) AS seen_from_ms, CAST(:went AS bigint) AS seen_to_ms
            ), groups AS MATERIALIZED (
                SELECT p.id FROM people p
                WHERE p.name IS NULL AND p.id IS DISTINCT FROM CAST(:group AS bigint)
                AND p.id NOT IN (SELECT person_id FROM face_people WHERE decided_by = 'user')
                AND p.id <> ALL(:ruled_out)
            ), compared AS MATERIALIZED (
                SELECT v.face_id, -(v.vector <#> (SELECT vector FROM this)) AS similarity
                FROM face_vectors v WHERE v.model = :model AND v.face_id <> :face
            ), grouped AS (
                SELECT fp.person_id, NULL::bigint AS face_id, max(c.similarity) AS best
                FROM compared c
                JOIN face_people fp ON fp.face_id = c.face_id
                JOIN groups g ON g.id = fp.person_id
                GROUP BY fp.person_id
                HAVING count(*) FILTER (WHERE c.similarity >= :limit) * 2 > count(*)
            ), alone AS (
                SELECT NULL::bigint AS person_id, c.face_id, c.similarity AS best
                FROM compared c JOIN faces f ON f.id = c.face_id JOIN photos p ON p.id = f.photo_id
                WHERE c.similarity >= :limit AND p.copy_of IS NULL
                AND CASE WHEN f.photo_id = :photo
                THEN f.id < :face AND NOT (SELECT {MEETS} FROM other)
                ELSE NOT p.match_again
                AND p.matched_with = CASE p.kind WHEN 'movie' THEN :movie_key ELSE :key END END
                AND NOT EXISTS (SELECT FROM face_people fp WHERE fp.face_id = c.face_id)
                AND NOT EXISTS (SELECT FROM questions q WHERE q.face_id = c.face_id)
            )
            SELECT person_id, face_id FROM (
                SELECT * FROM grouped WHERE NOT EXISTS (
                    SELECT FROM face_people fp JOIN faces f ON f.id = fp.face_id
                    WHERE fp.person_id = grouped.person_id AND f.photo_id = :photo
                    AND (SELECT {MEETS} FROM other)
                )
                UNION ALL SELECT * FROM alone
            ) AS found ORDER BY best DESC, person_id, face_id
        """),  # noqa: S608
        {
            "face": face_id,
            "photo": place.photo_id,
            "came": came,
            "went": went,
            "group": group_id,
            "ruled_out": ruled_out,
            "model": rules.model,
            "limit": rules.group,
            "key": rules.key,
            "movie_key": rules.movie_key,
        },
    )
    return [Neighbour(person_id, [face] if face else []) for person_id, face in rows]


def join(session: Session, group_id: int, other: Neighbour, rules: Rules) -> int:
    """Joins a group with another one, or with a single face, if they fit. Gives what is left.

    They fit when more than half of all pairs of faces are similar. The larger group stays, so that
    it keeps its number. Hidden groups and groups with answers never disappear into another one.
    """
    if other.person_id is None:
        stays, goes, faces = group_id, None, other.faces
    else:
        rows = session.execute(
            text("""
                SELECT p.id, p.hidden, EXISTS (
                    SELECT FROM answers a WHERE a.person_id = p.id
                ) AS has_answers,
                (SELECT count(*) FROM face_people fp WHERE fp.person_id = p.id) AS size
                FROM people p WHERE p.id IN (:one, :other)
            """),
            {"one": group_id, "other": other.person_id},
        ).all()
        if any(row.hidden for row in rows) or all(row.has_answers for row in rows):
            return group_id
        rows = sorted(rows, key=lambda row: (not row.has_answers, -row.size, row.id))
        stays, goes = rows[0].id, rows[1].id
        faces = faces_of(session, goes)
    alike, total = count_similar(session, faces, faces_of(session, stays), rules)
    if alike * 2 <= total or not can_join(session, stays, faces):
        return group_id
    if goes is None:
        add_to_group(session, stays, faces)
    else:
        session.execute(
            update(FacePerson).where(FacePerson.person_id == goes).values(person_id=stays)
        )
        remove_needless_groups(session, {goes})
    return stays


def can_join(session: Session, group_id: int, faces: list[int]) -> bool:
    """Not when both are in one picture, or when a person has ruled one of these faces out."""
    return not session.scalar(
        text(f"""
            SELECT EXISTS (
                SELECT FROM face_people fp JOIN faces f ON f.id = fp.face_id
                JOIN faces other ON other.photo_id = f.photo_id
                WHERE fp.person_id = :group AND other.id = ANY(:faces) AND {MEETS}
            ) OR EXISTS (
                SELECT FROM (
                    SELECT DISTINCT ON (face_id) answer FROM {STANDING} AS answers
                    WHERE person_id = :group AND face_id = ANY(:faces) ORDER BY face_id, id DESC
                ) AS newest WHERE answer <> 'yes'
            )
        """),  # noqa: S608
        {"group": group_id, "faces": faces},
    )


def faces_of(session: Session, person_id: int) -> list[int]:
    return list(
        session.scalars(
            text("SELECT face_id FROM face_people WHERE person_id = :person ORDER BY face_id"),
            {"person": person_id},
        )
    )


def count_similar(
    session: Session, some: list[int], others: list[int], rules: Rules
) -> tuple[int, int]:
    """How many pairs are similar, and how many there are. Large groups are sampled evenly."""
    _, left = load_vectors(session, "v.face_id = ANY(:faces)", {"faces": sample(some)}, rules)
    _, right = load_vectors(session, "v.face_id = ANY(:faces)", {"faces": sample(others)}, rules)
    if not len(left) or not len(right):
        return 0, 0
    similar = compare(left, right) >= rules.group
    return int(similar.sum()), similar.size


def sample(faces: list[int]) -> list[int]:
    if len(faces) <= SAMPLE:
        return faces
    return [faces[number * len(faces) // SAMPLE] for number in range(SAMPLE)]


def add_to_group(session: Session, group_id: int, faces: list[int]) -> None:
    """Without a similarity, because no face of a group is confirmed."""
    session.execute(
        insert(FacePerson),
        [
            {"face_id": face, "person_id": group_id, "decided_by": DecidedBy.SOFTWARE}
            for face in faces
        ],
    )
