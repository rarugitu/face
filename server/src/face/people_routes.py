"""What the web interface shows about people, and what users can do with them."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated, Any, Self

from fastapi import APIRouter, Header, HTTPException, Path, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from face import people
from face.login import CurrentLogin, Name
from face.matching import Gone
from face.people import NameTaken, NothingLeft, NotNamed, Show, Summary
from face.photo_routes import picture_headers
from face.photos import make_face_picture
from face.storage import Storage
from face.tables import Face, Photo

LONGEST_PAGE = 200
MOST_FACES = 10_000  # in one action

Number = Annotated[int, Field(ge=1, lt=2**63)]  # what the database can hold
Id = Annotated[int, Path(ge=1, lt=2**63)]
Faces = Annotated[list[Number], Field(min_length=1, max_length=MOST_FACES)]
People = Annotated[list[Number], Field(min_length=1, max_length=1000)]
Limit = Annotated[int, Query(ge=1, le=LONGEST_PAGE)]


class PersonSummary(BaseModel):
    id: int
    name: str | None  # empty for a group that nobody has named
    hidden: bool
    faces: int
    photos: int
    face_id: int | None  # the main picture, empty when there are no faces
    face_chosen: bool  # whether a user chose the main picture

    @classmethod
    def of(cls, summary: Summary) -> Self:
        return cls.model_validate(summary._asdict())


class PeoplePage(BaseModel):
    total: int  # on all pages
    people: list[PersonSummary]


class FaceInPhoto(BaseModel):
    id: int
    photo_id: int
    confirmed: bool  # by a user, and not a guess


class FacePage(BaseModel):
    faces: list[FaceInPhoto]  # the newest in the library first
    has_older: bool


class NewName(BaseModel):
    name: Name
    same_name: bool = False  # yes, there are two people with this name


class ChosenFaces(BaseModel):
    faces: Faces


class ChosenPicture(BaseModel):
    face: Number


class NewPerson(BaseModel):
    faces: Faces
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

    def describe(session: Session, person_id: int) -> PersonSummary:
        return PersonSummary.of(people.summary(session, person_id))

    @router.get("/people")
    def list_people(  # pyright: ignore[reportUnusedFunction]
        show: Show = Show.NAMED,
        offset: Annotated[int, Query(ge=0, lt=2**63)] = 0,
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
        before: Annotated[int | None, Query(ge=1, lt=2**63)] = None,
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
    def new_person(new: NewPerson, login: CurrentLogin) -> PersonSummary:  # pyright: ignore[reportUnusedFunction]
        """Moves faces to a new person."""
        with changing(engine) as session:
            person_id = people.new_person(
                session, new.faces, new.name, new.same_name, login.user_id
            )
            return describe(session, person_id)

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
        person_id: Id, chosen: ChosenFaces, login: CurrentLogin
    ) -> PersonSummary:
        """Moves faces to this person, or confirms the ones that are there already."""
        with changing(engine) as session:
            people.move_faces(session, chosen.faces, person_id, login.user_id)
            return describe(session, person_id)

    @router.post("/people/{person_id}/faces/remove")
    def take_faces_away(  # pyright: ignore[reportUnusedFunction]
        person_id: Id, chosen: ChosenFaces, login: CurrentLogin
    ) -> PersonSummary:
        with changing(engine) as session:
            people.take_faces_away(session, chosen.faces, person_id, login.user_id)
            return describe(session, person_id)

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
        """Cut from the preview each time: quick, also when the original cannot be reached."""
        with Session(engine) as session:
            face = session.execute(
                select(Photo.content_hash, Face.left, Face.top, Face.right, Face.bottom)
                .join(Face, Face.photo_id == Photo.id)
                .where(Face.id == face_id)
            ).one_or_none()
        if face is None or storage is None or not storage.preview(face.content_hash).is_file():
            raise HTTPException(404, "no such face")
        tag = f'"{face.content_hash.hex()}-{face_id}"'
        headers = picture_headers(tag)
        if tag in if_none_match:
            return Response(status_code=304, headers=headers)
        place = (face.left, face.top, face.right, face.bottom)
        try:
            data = make_face_picture(storage.preview(face.content_hash), place)
        except FileNotFoundError as error:  # deleted a moment ago
            raise HTTPException(404, "no such face") from error
        return Response(data, media_type="image/jpeg", headers=headers)

    return router
