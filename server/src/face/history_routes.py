"""Who named or corrected a face, and undoing that (U8).

Everyone can look. Family members can undo what they said themselves, and the owner everything.
"""

from collections.abc import Collection
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from face import matching
from face.database import wait_for_other_changes
from face.ids import Id
from face.login import CurrentLogin, Login
from face.matching import Gone
from face.tables import Answer, AnswerKind, DecidedBy, Face, FacePerson, Person
from face.twins import copies_of_faces, shown_faces


class Someone(BaseModel):
    id: int
    name: str | None  # empty for a group that nobody has named


class Said(BaseModel):
    answer_id: int
    person: Someone
    answer: AnswerKind


class Undone(BaseModel):
    by: str | None  # empty when that account was removed
    by_you: bool
    at: datetime


class Action(BaseModel):
    """What someone said at one moment. Moving a face says "no" and "yes" at once."""

    by: str | None  # empty when that account was removed
    by_you: bool
    at: datetime
    said: list[Said]
    undone: Undone | None
    counts: bool  # not undone, and no newer answer has taken its place
    may_undo: bool  # whoever asks


class History(BaseModel):
    person: Someone | None  # who the face is now
    confirmed: bool  # by a user, and not a guess
    actions: list[Action]  # the newest first


class ToUndo(BaseModel):
    answers: Annotated[list[Id], Field(min_length=1, max_length=100)]  # of one action


def check_may_undo(session: Session, login: Login, answers: Collection[int]) -> None:
    """Answers that do not exist are left to the caller."""
    if login.is_owner:
        return
    others = select(Answer.id).where(
        Answer.id.in_(answers), Answer.user_id.is_distinct_from(login.user_id)
    )
    if session.scalar(others.limit(1)) is not None:
        raise HTTPException(403, "someone else said it")


def history(session: Session, face_id: int, login: Login) -> History:
    """What was said about the same face in copies of the photo is part of it.

    The newest answer is the one with the highest number, not the latest time. When two people
    are merged, copies of older answers with their old time become the newest."""
    if session.get(Face, face_id) is None:
        raise Gone
    [face_id] = shown_faces(session, [face_id])
    now = session.execute(
        select(Person.id, Person.name, FacePerson.decided_by)
        .join(FacePerson, FacePerson.person_id == Person.id)
        .where(FacePerson.face_id == face_id)
    ).one_or_none()
    rows = session.execute(
        text("""
            SELECT a.id, a.person_id, p.name AS person, a.answer, a.user_id, a.answered_at,
            who.shown_name AS who, u.answer_id IS NOT NULL AS is_undone, u.undone_at,
            u.user_id AS undone_by, undoer.shown_name AS undoer
            FROM answers a JOIN people p ON p.id = a.person_id
            LEFT JOIN users who ON who.id = a.user_id
            LEFT JOIN undone_answers u ON u.answer_id = a.id
            LEFT JOIN users undoer ON undoer.id = u.user_id
            WHERE a.face_id = ANY(:faces) ORDER BY a.id DESC
        """),
        {"faces": list(copies_of_faces(session, [face_id]))},
    ).all()
    counting = answers_that_count(session, face_id)
    actions: dict[object, Action] = {}
    for row in rows:
        # All answers of one action have the time of its transaction.
        key = (row.answered_at, row.user_id, row.undone_at, row.undone_by)
        if key not in actions:
            actions[key] = Action(
                by=row.who,
                by_you=row.user_id == login.user_id,
                at=row.answered_at,
                said=[],
                undone=Undone(
                    by=row.undoer, by_you=row.undone_by == login.user_id, at=row.undone_at
                )
                if row.is_undone
                else None,
                counts=False,
                may_undo=not row.is_undone and (login.is_owner or row.user_id == login.user_id),
            )
        action = actions[key]
        action.said.append(
            Said(
                answer_id=row.id,
                person=Someone(id=row.person_id, name=row.person),
                answer=row.answer,
            )
        )
        action.counts |= row.id in counting
    return History(
        person=Someone(id=now.id, name=now.name) if now else None,
        confirmed=now is not None and now.decided_by == DecidedBy.USER,
        actions=list(actions.values()),
    )


def answers_that_count(session: Session, face_id: int) -> set[int]:
    """The newest for each person. Of those that say "yes", only the newest of all."""
    given = matching.newest_answers(session, [face_id]).get(face_id, {}).values()
    yes = max((number for kind, number in given if kind is AnswerKind.YES), default=None)
    return {number for kind, number in given if kind is not AnswerKind.YES or number == yes}


def undo(session: Session, face_id: int, answers: Collection[int], login: Login) -> None:
    """Undoes all of these answers, or none."""
    wait_for_other_changes(session)
    known = session.scalars(
        select(Answer.id).where(
            Answer.id.in_(answers), Answer.face_id.in_(copies_of_faces(session, [face_id]))
        )
    )
    if set(known) != set(answers):
        raise Gone  # merging and deleting people replaces answers
    check_may_undo(session, login, answers)
    for answer_id in sorted(set(answers), reverse=True):
        matching.undo_answer(session, answer_id, login.user_id)


def history_routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/faces/{face_id}/history")
    # Everything in one answer comes from the same moment, even while others are answering.
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")

    @router.get("")
    def look(face_id: Id, login: CurrentLogin) -> History:  # pyright: ignore[reportUnusedFunction]
        with Session(snapshot) as session:
            try:
                return history(session, face_id, login)
            except Gone:
                raise HTTPException(404, "no such face") from None

    @router.post("/undo")
    def undo_action(face_id: Id, wanted: ToUndo, login: CurrentLogin) -> History:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            try:
                undo(session, face_id, wanted.answers, login)
                return history(session, face_id, login)
            except Gone:
                raise HTTPException(404, "no such answer") from None

    return router
