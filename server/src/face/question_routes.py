"""The "Is this Anna?" screen: which doubtful faces to ask about, the answers, and undoing them.

Every user may answer, because families correct people together (U6). Family members can undo only
their own answers.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from face import matching
from face.history_routes import check_may_undo
from face.ids import Id
from face.login import CurrentLogin
from face.matching import Gone, NewAnswer
from face.tables import AnswerKind, OpenQuestion, Person

LONGEST_LIST = 50
AT_ONCE = 10  # enough for the web interface to load a few pictures ahead
EXAMPLES = 4  # confirmed faces to show next to the doubtful one


class AskedAbout(BaseModel):
    id: int
    name: str


class AskedQuestion(BaseModel):
    face_id: int
    person: AskedAbout
    examples: list[int]  # confirmed faces of that person, the most similar first


class Questions(BaseModel):
    open: int  # all of them, also those that are not in the list
    questions: list[AskedQuestion]


class GivenAnswer(BaseModel):
    face_id: Id
    person_id: Id
    answer: AnswerKind
    first: Id | None = None  # the face to ask about next, if its question is still open


class AnswerStored(Questions):
    answer_id: int  # for undoing it


class Undo(BaseModel):
    first: Id | None = None  # as above. Without it, the question that comes back is the first.


def list_questions(session: Session, limit: int, first: int | None = None) -> Questions:
    count = session.scalar(select(func.count()).select_from(OpenQuestion)) or 0
    questions = matching.open_questions(session, limit, first=first)
    names = {
        person_id: name
        for person_id, name in session.execute(
            select(Person.id, Person.name).where(Person.id.in_({q.person_id for q in questions}))
        )
    }
    return Questions(
        open=count,
        questions=[
            AskedQuestion(
                face_id=question.face_id,
                person=AskedAbout(id=question.person_id, name=names[question.person_id] or ""),
                examples=examples(session, question.face_id, question.person_id),
            )
            for question in questions
        ],
    )


def examples(session: Session, face_id: int, person_id: int) -> list[int]:
    """The most similar ones, because they are the reason for asking. They also tend to show the
    person at about the same age."""
    return list(
        session.scalars(
            text("""
                SELECT fp.face_id FROM face_people fp
                LEFT JOIN face_vectors v ON v.face_id = fp.face_id AND v.model = :model
                WHERE fp.person_id = :person AND fp.decided_by = 'user'
                ORDER BY v.vector <#> (
                    SELECT vector FROM face_vectors WHERE face_id = :face AND model = :model
                ) NULLS LAST, fp.face_id
                LIMIT :limit
            """),
            {
                "model": matching.RULES.model,
                "person": person_id,
                "face": face_id,
                "limit": EXAMPLES,
            },
        )
    )


def same_moment(engine: Engine) -> Session:
    """For reading several things that have to fit together while the scanner is working."""
    return Session(engine.execution_options(isolation_level="REPEATABLE READ"))


def question_routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/questions")

    @router.get("")
    def questions(  # pyright: ignore[reportUnusedFunction]
        limit: Annotated[int, Query(ge=0, le=LONGEST_LIST)] = AT_ONCE, first: Id | None = None
    ) -> Questions:
        """The next questions. With `limit=0` it only counts them."""
        with same_moment(engine) as session:
            return list_questions(session, limit, first)

    @router.post("/answers")
    def answer(given: GivenAnswer, login: CurrentLogin) -> AnswerStored:  # pyright: ignore[reportUnusedFunction]
        """Stores an answer and gives the next questions, because it can change them.

        Also when the question is no longer open: what a person says about a face always counts.
        """
        with Session(engine) as session, session.begin():
            try:
                [answer_id] = matching.record_answers(
                    session,
                    [NewAnswer(given.face_id, given.person_id, given.answer)],
                    login.user_id,
                )
            except Gone:
                raise HTTPException(404, "no such face or person") from None
            following = list_questions(session, AT_ONCE, given.first)
        return AnswerStored(answer_id=answer_id, **following.model_dump())

    @router.post("/answers/{answer_id}/undo")
    def undo(answer_id: Id, wanted: Undo, login: CurrentLogin) -> Questions:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            check_may_undo(session, login, [answer_id])
            try:
                face_id = matching.undo_answer(session, answer_id, login.user_id)
            except Gone:
                raise HTTPException(404, "no such answer") from None
            return list_questions(session, AT_ONCE, wanted.first or face_id)

    return router
