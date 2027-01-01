"""What the web interface shows about people, and what users can do with them."""

import threading
from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated, Any, Self

from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from face import people
from face.database import wait_for_other_changes
from face.history_routes import check_may_undo
from face.ids import LARGEST_ID, Id
from face.login import CurrentLogin, Name
from face.matching import Gone
from face.people import NameTaken, NothingLeft, NotNamed, Show, Summary
from face.photo_routes import picture_headers
from face.photos import make_face_picture
from face.storage import Storage
from face.tables import DecidedBy, Face, FacePerson, Person, Photo
from face.twins import shown_face_of

LONGEST_PAGE = 200
MOST_FACES = 10_000  # in one action
MOST_ANSWERS = 200_000  # one action can also confirm all faces of a group

Faces = Annotated[list[Id], Field(min_length=1, max_length=MOST_FACES)]
People = Annotated[list[Id], Field(min_length=1, max_length=1000)]
Limit = Annotated[int, Query(ge=1, le=LONGEST_PAGE)]


PICTURES_AT_ONCE = 4  # as many as the Pi has processor cores


class PersonSummary(BaseModel):
    id: int
    name: str | None  # empty for a group that nobody has named
    hidden: bool
    faces: int
    photos: int  # with movies
    movies: int  # how many of them are movies
    face_id: int | None  # the main picture, empty when there are no faces
    face_chosen: bool  # whether a user chose the main picture

    @classmethod
    def of(cls, summary: Summary) -> Self:
        return cls.model_validate(summary._asdict())


class ChangedPerson(PersonSummary):
    answers: list[int]  # what this action stored, for undoing it


class PeoplePage(BaseModel):
    total: int  # on all pages
    people: list[PersonSummary]


class FaceInPhoto(BaseModel):
    id: int
    photo_id: int
    confirmed: bool  # by a user, and not a guess
    # Only in a movie: when the face came, when its best picture was, and when it went.
    seen_from_ms: int | None
    seen_at_ms: int | None
    seen_to_ms: int | None


class NamedPerson(BaseModel):
    id: int
    name: str | None  # empty for a group that nobody has named


class OneFace(FaceInPhoto):
    person: NamedPerson | None


class FacePage(BaseModel):
    faces: list[FaceInPhoto]  # the newest in the library first
    has_older: bool


class NewName(BaseModel):
    name: Name
    same_name: bool = False  # yes, there are two people with this name


class ChosenFaces(BaseModel):
    faces: Faces


class MovedFaces(ChosenFaces):
    instead_of: Id | None = None  # the person that the software asked about


class GivenAnswers(BaseModel):
    answers: Annotated[list[Id], Field(min_length=1, max_length=MOST_ANSWERS)]


class ChosenPicture(BaseModel):
    face: Id


class NewPerson(MovedFaces):
    name: Name | None = None
    same_name: bool = False


class Others(BaseModel):
    others: People


class Hiding(BaseModel):
    people: People
    hidden: bool


@contextmanager
def changing(engine: Engine) -> Generator[Session]:
    """One transaction. When an action is refused, nothing of it is stored."""
    with Session(engine) as session:
        try:
            with session.begin():
                yield session
        except Gone as error:
            raise HTTPException(404, "no such person or face") from error
        except NothingLeft as error:
            raise HTTPException(409, "all faces of the group") from error
        except NotNamed as error:
            raise HTTPException(409, "has no name") from error
        except NameTaken as error:
            same = [
                PersonSummary.of(one).model_dump()
                for one in people.summaries(session, error.people)
            ]
            detail: dict[str, Any] = {"reason": "name taken", "people": same}
            raise HTTPException(409, detail) from error


def people_routes(engine: Engine, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api")
    # A page asks for dozens at once, and each needs the memory for a whole preview.
    few_pictures = threading.Semaphore(PICTURES_AT_ONCE)

    def describe(session: Session, person_id: int) -> PersonSummary:
        return PersonSummary.of(people.summary(session, person_id))

    def describe_change(session: Session, person_id: int, answers: list[int]) -> ChangedPerson:
        return ChangedPerson(**dict(describe(session, person_id)), answers=answers)

    @router.get("/people")
    def list_people(  # pyright: ignore[reportUnusedFunction]
        show: Show = Show.NAMED,
        offset: Annotated[int, Query(ge=0, le=LARGEST_ID)] = 0,
        limit: Limit = 60,
    ) -> PeoplePage:
        """Named people in the order of their names, or groups with the largest first."""
        with Session(engine) as session:
            total, page = people.list_people(session, show, offset, limit)
        return PeoplePage(total=total, people=[PersonSummary.of(one) for one in page])

    @router.get("/people/{person_id}")
    def one_person(person_id: Id) -> PersonSummary:  # pyright: ignore[reportUnusedFunction]
        with changing(engine) as session:
            return describe(session, person_id)

    @router.get("/people/{person_id}/faces")
    def list_faces(  # pyright: ignore[reportUnusedFunction]
        person_id: Id,
        before: Id | None = None,
        limit: Limit = 60,
    ) -> FacePage:
        """A page of faces. `before` is the last face of the page before it."""
        with changing(engine) as session:
            faces = people.list_faces(session, person_id, before, limit + 1)
        return FacePage(
            faces=[FaceInPhoto.model_validate(face._asdict()) for face in faces[:limit]],
            has_older=len(faces) > limit,
        )

    @router.post("/people", status_code=201)
    def new_person(new: NewPerson, login: CurrentLogin) -> ChangedPerson:  # pyright: ignore[reportUnusedFunction]
        """Moves faces to a new person."""
        with changing(engine) as session:
            person_id, answers = people.new_person(
                session, new.faces, new.name, new.same_name, login.user_id, new.instead_of
            )
            return describe_change(session, person_id, answers)

    @router.post("/people/hide", status_code=204)
    def hide(hiding: Hiding, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        """Hides people and groups, or shows them again."""
        with changing(engine) as session:
            people.hide(session, hiding.people, hiding.hidden, login.user_id)

    @router.put("/people/{person_id}/name")
    def name_person(  # pyright: ignore[reportUnusedFunction]
        person_id: Id, new: NewName, login: CurrentLogin
    ) -> PersonSummary:
        with changing(engine) as session:
            people.name_person(session, person_id, new.name, new.same_name, login.user_id)
            return describe(session, person_id)

    @router.post("/people/{person_id}/merge")
    def merge(person_id: Id, merging: Others, login: CurrentLogin) -> PersonSummary:  # pyright: ignore[reportUnusedFunction]
        """Joins the others into this person."""
        with changing(engine) as session:
            people.merge(session, person_id, merging.others, login.user_id)
            return describe(session, person_id)

    @router.post("/people/{person_id}/faces")
    def move_faces(  # pyright: ignore[reportUnusedFunction]
        person_id: Id, chosen: MovedFaces, login: CurrentLogin
    ) -> ChangedPerson:
        """Moves faces to this person, or confirms the ones that are there already."""
        with changing(engine) as session:
            answers = people.move_faces(
                session, chosen.faces, person_id, login.user_id, chosen.instead_of
            )
            return describe_change(session, person_id, answers)

    @router.post("/people/{person_id}/faces/remove")
    def take_faces_away(  # pyright: ignore[reportUnusedFunction]
        person_id: Id, chosen: ChosenFaces, login: CurrentLogin
    ) -> ChangedPerson:
        with changing(engine) as session:
            answers = people.take_faces_away(session, chosen.faces, person_id, login.user_id)
            return describe_change(session, person_id, answers)

    @router.post("/faces/undo", status_code=204)
    def undo(given: GivenAnswers, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        """Takes back what one of the actions above has stored."""
        with changing(engine) as session:
            wait_for_other_changes(session)
            check_may_undo(session, login, given.answers)
            people.undo(session, given.answers, login.user_id)

    @router.get("/faces/{face_id}")
    def one_face(face_id: Id) -> OneFace:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            face_id = shown_face_of(session, [face_id]).get(face_id, face_id)
            face = session.execute(
                select(
                    *(Face.id, Face.photo_id, FacePerson.decided_by, Person.id, Person.name),
                    *(Face.seen_from_ms, Face.seen_at_ms, Face.seen_to_ms),
                )
                .outerjoin(FacePerson, FacePerson.face_id == Face.id)
                .outerjoin(Person, Person.id == FacePerson.person_id)
                .where(Face.id == face_id)
            ).one_or_none()
        if face is None:
            raise HTTPException(404, "no such face")
        number, photo_id, decided_by, person_id, name, seen_from, seen_at, seen_to = face
        return OneFace(
            id=number,
            photo_id=photo_id,
            confirmed=decided_by == DecidedBy.USER,
            seen_from_ms=seen_from,
            seen_at_ms=seen_at,
            seen_to_ms=seen_to,
            person=NamedPerson(id=person_id, name=name) if person_id else None,
        )

    @router.put("/people/{person_id}/picture")
    def choose_picture(  # pyright: ignore[reportUnusedFunction]
        person_id: Id, chosen: ChosenPicture, login: CurrentLogin
    ) -> PersonSummary:
        """Makes one of their faces the main picture, and confirms it."""
        with changing(engine) as session:
            people.choose_picture(session, person_id, chosen.face, login.user_id)
            return describe(session, person_id)

    @router.delete("/people/{person_id}/picture")
    def forget_picture(person_id: Id) -> PersonSummary:  # pyright: ignore[reportUnusedFunction]
        """Goes back to the main picture that the software picks."""
        with changing(engine) as session:
            people.forget_picture(session, person_id)
            return describe(session, person_id)

    @router.delete("/people/{person_id}", status_code=204)
    def delete_person(person_id: Id) -> None:  # pyright: ignore[reportUnusedFunction]
        """Forgets a person. Their photos and faces stay."""
        with changing(engine) as session:
            people.delete_person(session, person_id)

    @router.get("/faces/{face_id}/picture")
    def picture(  # pyright: ignore[reportUnusedFunction]
        face_id: Id, if_none_match: Annotated[str, Header()] = ""
    ) -> Response:
        """Cut from the preview each time: quick, also when the original cannot be reached.

        In a movie, from the still picture of its moment.
        """
        with Session(engine) as session:
            face = session.execute(
                select(
                    *(Photo.content_hash, Face.seen_at_ms),
                    *(Face.left, Face.top, Face.right, Face.bottom),
                )
                .join(Face, Face.photo_id == Photo.id)
                .where(Face.id == face_id)
            ).one_or_none()
        if face is None or storage is None:
            raise HTTPException(404, "no such face")
        shown_in = storage.picture_with_face(face.content_hash, face.seen_at_ms)
        if not shown_in.is_file():
            raise HTTPException(404, "no such face")
        tag = f'"{face.content_hash.hex()}-{face_id}"'
        headers = picture_headers(tag)
        if tag in if_none_match:
            return Response(status_code=304, headers=headers)
        place = (face.left, face.top, face.right, face.bottom)
        try:
            with few_pictures:
                data = make_face_picture(shown_in, place)
        except FileNotFoundError as error:  # deleted a moment ago
            raise HTTPException(404, "no such face") from error
        return Response(data, media_type="image/jpeg", headers=headers)

    return router
