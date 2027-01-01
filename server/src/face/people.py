"""Listing people and groups, and changing them: names, faces, pictures, merging, hiding, deleting.

`matching.py` keeps the software's guesses up to date. This module only stores what a user said, as
answers, so that every action outlives a new scan, a rebuild and a change of limits. Three rules:

- **An answer about an unnamed group confirms all its faces.** The software put them together, and
  could take them apart again. A "yes" for each of them is what makes the group last.
- **The newest action wins**, also when two users act at the same moment. They take turns, because
  every action starts with `wait_for_other_changes`.
- **All or nothing.** `Gone` means that a person or face no longer exists, for example because the
  software has just joined two groups. Nothing is stored then, and the user has to look again.

Every function that changes something needs a transaction of its own around it.
"""

import unicodedata
from collections.abc import Collection, Iterable, Sequence
from enum import StrEnum
from typing import NamedTuple

from sqlalchemy import Row, insert, select, text
from sqlalchemy.orm import Session

from face import matching
from face.database import wait_for_other_changes
from face.matching import (
    Gone,
    NewAnswer,
    answers_changed,
    newest_answers,
    people_with_confirmed_faces,
    record_answers,
    to_shown_faces,
)
from face.tables import Answer, AnswerKind, DecidedBy, Person
from face.twins import shown_faces

YES, NO, NOT_SURE = AnswerKind.YES, AnswerKind.NO, AnswerKind.NOT_SURE


class Show(StrEnum):
    NAMED = "named"
    UNNAMED = "unnamed"
    HIDDEN = "hidden"  # with and without a name


class Summary(NamedTuple):
    id: int
    name: str | None
    hidden: bool
    faces: int
    photos: int  # with movies
    movies: int
    face_id: int | None  # the main picture
    face_chosen: bool  # by a user, and not by the software


class FaceOfPerson(NamedTuple):
    id: int
    photo_id: int
    confirmed: bool
    seen_from_ms: int | None  # these are only for movies
    seen_at_ms: int | None
    seen_to_ms: int | None


class NameTaken(Exception):  # noqa: N818  # a question for the user
    """Others have this name. Perhaps the user wants to merge them, or there are two Annas."""

    def __init__(self, people: list[int]) -> None:
        super().__init__("name taken")  # without the name, because this could end up in a log
        self.people = people


class NothingLeft(Exception):  # noqa: N818
    """Taking all faces away from a group says nothing. The scanner would group them again."""


class NotNamed(Exception):  # noqa: N818
    """Deleting a group would not help, because the scanner would make it again."""


# Looking


def list_people(session: Session, show: Show, offset: int, limit: int) -> tuple[int, list[Summary]]:
    """How many there are, and one page of them. Names in order, and then the largest groups.

    Those in the most photos and movies. Someone can have many faces in a single movie.
    """
    ids = session.scalars(
        text("""
            SELECT p.id FROM people p
            LEFT JOIN (
                SELECT fp.person_id, count(*) AS faces, count(DISTINCT f.photo_id) AS photos
                FROM face_people fp JOIN faces f ON f.id = fp.face_id GROUP BY fp.person_id
            ) AS c ON c.person_id = p.id
            WHERE p.hidden = (:show = 'hidden')
            AND (:show = 'hidden' OR (p.name IS NOT NULL) = (:show = 'named'))
            -- An empty group only holds old answers.
            AND (p.name IS NOT NULL OR c.faces > 0)
            ORDER BY p.name IS NULL, lower(p.name), c.photos DESC, c.faces DESC, p.id
        """),
        {"show": show.value},
    ).all()
    return len(ids), summaries(session, ids[offset : offset + limit])


def summaries(session: Session, people: Sequence[int]) -> list[Summary]:
    """In the same order, without those that no longer exist.

    The main picture is the face that a user chose, while it belongs to this person. Otherwise it is
    the one with the most pixels, if possible one that a user has confirmed.
    """
    rows = session.execute(
        text("""
            SELECT p.id, p.name, p.hidden, count(f.id), count(DISTINCT f.photo_id),
                count(DISTINCT f.photo_id) FILTER (WHERE ph.kind = 'movie'), (array_agg(
                f.id ORDER BY f.id IS NOT DISTINCT FROM p.main_face_id DESC,
                fp.decided_by = 'user' DESC,
                (f."right" - f."left") * ph.width * (f.bottom - f.top) * ph.height DESC, f.id
            ))[1], coalesce(bool_or(f.id = p.main_face_id), false)
            FROM people p
            LEFT JOIN face_people fp ON fp.person_id = p.id
            LEFT JOIN faces f ON f.id = fp.face_id
            LEFT JOIN photos ph ON ph.id = f.photo_id
            WHERE p.id = ANY(:people) GROUP BY p.id
        """),
        {"people": list(people)},
    )
    found = {row[0]: Summary(*row) for row in rows}
    return [found[person_id] for person_id in people if person_id in found]


def summary(session: Session, person_id: int) -> Summary:
    found = summaries(session, [person_id])
    if not found:
        raise Gone
    return found[0]


def list_faces(
    session: Session, person_id: int, before: int | None, limit: int
) -> list[FaceOfPerson]:
    """The newest faces in the library first. `before` is the last face of the page before."""
    find(session, [person_id])
    rows = session.execute(
        text("""
            SELECT f.id, f.photo_id, fp.decided_by = 'user',
                f.seen_from_ms, f.seen_at_ms, f.seen_to_ms
            FROM face_people fp JOIN faces f ON f.id = fp.face_id
            WHERE fp.person_id = :person AND (CAST(:before AS bigint) IS NULL OR f.id < :before)
            ORDER BY f.id DESC LIMIT :limit
        """),
        {"person": person_id, "before": before, "limit": limit},
    )
    return [FaceOfPerson(*row) for row in rows]


# Changing


def name_person(
    session: Session, person_id: int, name: str, same_name: bool, user_id: int | None
) -> None:
    """Names a group, or gives a person another name."""
    wait_for_other_changes(session)
    was_group = find(session, [person_id])[person_id].name is None
    name = check_name(session, name, same_name, except_for=person_id)
    yes = yes_for_groups(session, [person_id])
    session.execute(
        text("UPDATE people SET name = :name WHERE id = :person"),
        {"name": name, "person": person_id},
    )
    if was_group:
        update_guesses(session, [person_id], yes, user_id)


def new_person(
    session: Session,
    face_ids: Collection[int],
    name: str | None,
    same_name: bool,
    user_id: int | None,
    instead_of: int | None = None,
) -> tuple[int, list[int]]:
    """Makes a person, or a group without a name, from faces that may belong to others now.

    Gives the number of the person, and otherwise does the same as `move_faces`.
    """
    wait_for_other_changes(session)
    if name is not None:
        name = check_name(session, name, same_name)
    person_id = session.scalars(insert(Person).values(name=name).returning(Person.id)).one()
    return person_id, move_faces(session, face_ids, person_id, user_id, instead_of)


def move_faces(
    session: Session,
    face_ids: Collection[int],
    person_id: int,
    user_id: int | None,
    instead_of: int | None = None,
) -> list[int]:
    """Says that these faces are this person, wherever they are now.

    For faces that the software has added to this person already, this confirms them. `instead_of`
    is someone they are not, because the software asked about that person. Returns the numbers of
    the answers, for `undo`.
    """
    wait_for_other_changes(session)
    find(session, [person_id])
    faces = set(to_shown_faces(session, set(face_ids)).values())
    now = session.execute(
        text("""
            SELECT fp.face_id, fp.person_id, fp.decided_by,
            p.name IS NOT NULL OR p.hidden OR EXISTS (
                SELECT FROM face_people c WHERE c.person_id = p.id AND c.decided_by = 'user'
            ) AS someone_we_know
            FROM face_people fp JOIN people p ON p.id = fp.person_id
            WHERE fp.face_id = ANY(:faces)
        """),
        {"faces": sorted(faces)},
    ).all()
    # Nothing is said about a group that only the software knows. An answer would keep it forever.
    answers = [
        NewAnswer(row.face_id, row.person_id, NO)
        for row in now
        if row.person_id != person_id and row.someone_we_know
    ]
    done = {
        row.face_id
        for row in now
        if row.person_id == person_id and row.decided_by == DecidedBy.USER
    }
    if instead_of not in (None, person_id) and session.get(Person, instead_of):
        said = {answer.face_id for answer in answers if answer.person_id == instead_of}
        answers += [NewAnswer(face, instead_of, NO) for face in sorted(faces - said)]
    answers += [NewAnswer(face, person_id, YES) for face in sorted(faces - done)]
    answers += [yes for yes in yes_for_groups(session, [person_id]) if yes.face_id not in faces]
    return record_answers(session, answers, user_id)


def take_faces_away(
    session: Session, face_ids: Collection[int], person_id: int, user_id: int | None
) -> list[int]:
    """Says that these faces are not this person. The software never adds them there again.

    Returns the numbers of the answers, for `undo`.
    """
    wait_for_other_changes(session)
    is_group = find(session, [person_id])[person_id].name is None
    faces = set(to_shown_faces(session, set(face_ids)).values())
    if is_group and faces_of(session, [person_id]) <= faces:
        raise NothingLeft
    answers = [NewAnswer(face, person_id, NO) for face in sorted(faces)]
    answers += [yes for yes in yes_for_groups(session, [person_id]) if yes.face_id not in faces]
    return record_answers(session, answers, user_id)


def undo(session: Session, answer_ids: Collection[int], user_id: int | None) -> None:
    """Takes back one action, such as moving faces. A person who was only made for it goes too."""
    answers = matching.undo_answers(session, answer_ids, user_id)
    # Everything that one transaction stores has the same time.
    made = session.scalars(
        text("""
            SELECT DISTINCT p.id FROM people p
            JOIN answers a ON a.person_id = p.id AND a.answered_at = p.created_at
            WHERE a.id = ANY(:answers) AND p.name IS NOT NULL AND NOT EXISTS (
                SELECT FROM answers other WHERE other.person_id = p.id
                AND other.id NOT IN (SELECT answer_id FROM undone_answers)
            )
        """),
        {"answers": [answer.id for answer in answers]},
    ).all()
    for person_id in made:
        delete_person(session, person_id)


def choose_picture(session: Session, person_id: int, face_id: int, user_id: int | None) -> None:
    """Makes one of their faces the main picture, and confirms that it is this person.

    Someone who picks a face to stand for Anna says that it is Anna. Without that "yes", a later
    guess could take the face away, and the choice with it.
    """
    wait_for_other_changes(session)
    find(session, [person_id])
    face_id = to_shown_faces(session, [face_id])[face_id]
    if face_id not in faces_of(session, [person_id]):
        raise Gone  # to someone else a moment ago, and choosing a picture must not undo that
    session.execute(
        text("UPDATE people SET main_face_id = :face WHERE id = :person"),
        {"face": face_id, "person": person_id},
    )
    move_faces(session, [face_id], person_id, user_id)


def forget_picture(session: Session, person_id: int) -> None:
    """Lets the software pick the main picture again. The face stays confirmed."""
    wait_for_other_changes(session)
    find(session, [person_id])
    session.execute(
        text("UPDATE people SET main_face_id = NULL WHERE id = :person"), {"person": person_id}
    )


def hide(session: Session, people: Collection[int], hidden: bool, user_id: int | None) -> None:
    """Hides people and groups, or shows them again. Hidden ones still collect their new faces."""
    wait_for_other_changes(session)
    change = [person.id for person in find(session, people).values() if person.hidden != hidden]
    if change:
        yes = yes_for_groups(session, change)
        session.execute(
            text("UPDATE people SET hidden = :hidden WHERE id = ANY(:people)"),
            {"hidden": hidden, "people": change},
        )
        update_guesses(session, change, yes, user_id)


def merge(session: Session, person_id: int, others: Iterable[int], user_id: int | None) -> None:
    """Says that all of these are one person, who keeps the number `person_id`.

    A name is never lost to a group: when `person_id` has none, the first other one with a name
    gives its name, and decides whether the result is hidden. The main picture that was chosen for
    whoever gives the name wins too, then the one of `person_id`, and then those of the others.

    The others disappear, so their answers have to move. A copy becomes the newest answer, so only
    those are copied that should win:

    - Faces that are one of these people now stay with them, whatever was said about the others.
    - A "no" counts for the merged person too, and so does "not sure" if nothing else is known.
    - An old "yes" for a face that was given to someone else later is left out.
    """
    wait_for_other_changes(session)
    goes = [other for other in dict.fromkeys(others) if other != person_id]
    people = find(session, [person_id, *goes])
    if not goes:
        return
    stays = people[person_id]
    if stays.name is None:
        stays = next((people[other] for other in goes if people[other].name is not None), stays)

    pictures = chosen_pictures(session, people)
    picture = next((pictures[one] for one in (stays.id, person_id, *goes) if one in pictures), None)

    confirm = {yes.face_id for yes in yes_for_groups(session, people)}
    confirmed = {
        row.face_id: row.person_id
        for row in session.execute(
            text("""
                SELECT face_id, person_id FROM face_people
                WHERE person_id = ANY(:people) AND decided_by = 'user'
            """),
            {"people": list(people)},
        )
    }
    answered = faces_with_answers(session, goes)
    copy: list[int] = []
    settled = confirmed.keys() | confirm
    for face, given in newest_answers(session, sorted(answered)).items():
        if face in settled:
            if confirmed.get(face, person_id) != person_id:
                copy.append(given[confirmed[face]][1])
            continue
        known = given[person_id][0] if person_id in given else None
        theirs = [given[other] for other in goes if other in given]
        no = [number for kind, number in theirs if kind is NO]
        not_sure = [number for kind, number in theirs if kind is NOT_SURE]
        if no and known is not NO:
            copy.append(max(no))
        elif not_sure and not no and known is None:
            copy.append(max(not_sure))

    # Everyone whose guesses can change: also in this person, if it was a group until now.
    faces = answered | faces_of(session, people if people[person_id].name is None else goes)
    values = {"person": person_id, "goes": goes}
    session.execute(
        text("""
            INSERT INTO answers (face_id, person_id, answer, user_id, answered_at)
            SELECT face_id, :person, answer, user_id, answered_at
            FROM answers WHERE id = ANY(:copy) ORDER BY id
        """),
        {"person": person_id, "copy": copy},
    )
    if confirm:
        yes = {"person_id": person_id, "answer": YES, "user_id": user_id}
        session.execute(insert(Answer), [{"face_id": face, **yes} for face in sorted(confirm)])
    session.execute(text("DELETE FROM answers WHERE person_id = ANY(:goes)"), values)
    # Keeps guesses that cannot be made again now, because the model has not seen the face yet.
    session.execute(
        text("UPDATE face_people SET person_id = :person WHERE person_id = ANY(:goes)"), values
    )
    session.execute(text("DELETE FROM people WHERE id = ANY(:goes)"), values)
    session.execute(
        text("""
            UPDATE people SET name = :name, hidden = :hidden,
            main_face_id = coalesce(:picture, main_face_id) WHERE id = :person
        """),
        {"name": stays.name, "hidden": stays.hidden, "picture": picture, "person": person_id},
    )
    answers_changed(session, faces)


def delete_person(session: Session, person_id: int) -> None:
    """Forgets a person and all answers about them. Photos and faces stay.

    The faces go to other people if they are similar enough. The scanner groups the rest.
    """
    wait_for_other_changes(session)
    if find(session, [person_id])[person_id].name is None:
        raise NotNamed
    faces = faces_of(session, [person_id]) | faces_with_answers(session, [person_id])
    for statement in (
        "DELETE FROM answers WHERE person_id = :person",
        "DELETE FROM people WHERE id = :person",
    ):
        session.execute(text(statement), {"person": person_id})
    answers_changed(session, faces)


# Shared by several actions


def find(session: Session, people: Collection[int]) -> dict[int, Row[int, str | None, bool]]:
    rows = session.execute(
        select(Person.id, Person.name, Person.hidden).where(Person.id.in_(people))
    )
    found = {row.id: row for row in rows}
    if len(found) != len(set(people)):
        raise Gone
    return found


def check_name(session: Session, name: str, same_name: bool, except_for: int | None = None) -> str:
    """Gives the name as it should be stored. Capitals and spaces do not make another name."""
    name = tidy(name)
    if not same_name:
        rows = session.execute(
            text("SELECT id, name FROM people WHERE name IS NOT NULL ORDER BY id")
        )
        key = name.casefold()
        same = [row.id for row in rows if tidy(row.name).casefold() == key and row.id != except_for]
        if same:
            raise NameTaken(same)
    return name


def tidy(name: str) -> str:
    """One space between words, and one way to write each accented letter."""
    return " ".join(unicodedata.normalize("NFC", name).split())


def faces_of(session: Session, people: Iterable[int]) -> set[int]:
    return set(
        session.scalars(
            text("SELECT face_id FROM face_people WHERE person_id = ANY(:people)"),
            {"people": list(people)},
        )
    )


def chosen_pictures(session: Session, people: Iterable[int]) -> dict[int, int]:
    """The face that a user chose for each person, leaving out those that belong to others now."""
    rows = session.execute(
        text("""
            SELECT p.id, p.main_face_id FROM people p
            JOIN face_people fp ON fp.face_id = p.main_face_id AND fp.person_id = p.id
            WHERE p.id = ANY(:people)
        """),
        {"people": list(people)},
    )
    return {row.id: row.main_face_id for row in rows}


def faces_with_answers(session: Session, people: Iterable[int]) -> set[int]:
    faces = session.scalars(
        text("SELECT DISTINCT face_id FROM answers WHERE person_id = ANY(:people)"),
        {"people": list(people)},
    )
    return shown_faces(session, faces.all())


def yes_for_groups(session: Session, people: Iterable[int]) -> list[NewAnswer]:
    """For each face that only the software has put into one of these, if it has no name."""
    rows = session.execute(
        text("""
            SELECT fp.face_id, fp.person_id FROM face_people fp JOIN people p ON p.id = fp.person_id
            WHERE p.id = ANY(:people) AND p.name IS NULL AND fp.decided_by = 'software'
            ORDER BY fp.face_id
        """),
        {"people": list(people)},
    )
    return [NewAnswer(row.face_id, row.person_id, YES) for row in rows]


def update_guesses(
    session: Session, people: list[int], yes: list[NewAnswer], user_id: int | None
) -> None:
    """After these people got a name, were hidden or were shown again."""
    known = people_with_confirmed_faces(session, people)
    record_answers(session, yes, user_id)
    if known:  # their confirmed faces are not part of the answers above
        answers_changed(session, faces_of(session, known))
