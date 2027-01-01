"""Finds photos and movies with faces like an example, and the names of faces from outside.

Similar faces are not decisions about who someone is: that is what `matching.py` does.
A person's answer still wins. If someone said that two faces are different people, one does not
find the other (P5).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from sqlalchemy import any_, select, text
from sqlalchemy.orm import Session

from face import matching
from face.matching import SimilarFace, load_vectors, newest_answers, similar_faces
from face.shown import IS_MOVIE, LISTED, ListedPhoto, listed_photos
from face.tables import AnswerKind, DecidedBy, Face, FacePerson, Person, Photo
from face.twins import shown_face_of


@dataclass(frozen=True)
class Position:
    """Where a page ended. Still works after that photo was deleted."""

    similarity: float
    photo_id: int


@dataclass(frozen=True)
class KnownPerson:
    id: int
    name: str


@dataclass(frozen=True)
class SimilarPhoto(ListedPhoto):
    face_id: int  # the most similar one in this photo
    # Only in a movie: when this face can be seen there, and when its picture is from.
    seen_from_ms: int | None
    seen_at_ms: int | None
    seen_to_ms: int | None
    person: KnownPerson | None  # empty for a face that nobody has named


@dataclass(frozen=True)
class FoundSimilar:
    photos: list[SimilarPhoto]
    end: Position | None  # empty on the last page
    total: int
    movies: int  # how many of them are movies
    ruled_out: int  # photos that only have similar faces of someone else, as a person said
    ruled_out_movies: int


@dataclass(frozen=True)
class ExampleFace:
    id: int
    photo_id: int
    seen_from_ms: int | None  # only in a movie, as above
    seen_at_ms: int | None
    seen_to_ms: int | None
    vector: list[float] | None  # empty until the scanner has seen it with the current model


def find_face(session: Session, face_id: int) -> ExampleFace | None:
    face_id = shown_face_of(session, [face_id]).get(face_id, face_id)
    face = session.execute(
        select(Face.photo_id, Face.seen_from_ms, Face.seen_at_ms, Face.seen_to_ms).where(
            Face.id == face_id
        )
    ).one_or_none()
    if face is None:
        return None
    _, vectors = load_vectors(session, "v.face_id = :face", {"face": face_id}, matching.RULES)
    return ExampleFace(
        id=face_id,
        photo_id=face.photo_id,
        seen_from_ms=face.seen_from_ms,
        seen_at_ms=face.seen_at_ms,
        seen_to_ms=face.seen_to_ms,
        vector=vectors[0].tolist() if len(vectors) else None,
    )


def is_direction(vector: Sequence[float]) -> bool:
    """Whether this can be the vector of a face, which has length 1. It may come from anywhere."""
    return abs(float(np.linalg.norm(np.array(vector, dtype=np.float64))) - 1) < 0.001


def has_other_size(session: Session, vector: Sequence[float]) -> bool:
    size = session.scalar(
        text("SELECT vector_dims(vector) FROM face_vectors WHERE model = :model LIMIT 1"),
        {"model": matching.RULES.model},
    )
    return size is not None and size != len(vector)


def name_faces(
    session: Session, model: str, vectors: Sequence[Sequence[float]]
) -> list[KnownPerson | None]:
    """Who the faces in a photo from outside probably are, as the scanner would decide it.

    None for faces that it would not be sure about, and for groups without a name. The vectors may
    come from anywhere. Those that cannot be compared get no name.
    """
    unnamed: list[KnownPerson | None] = [None] * len(vectors)
    if not vectors or model != matching.RULES.model:
        return unnamed
    if any(has_other_size(session, one) or not is_direction(one) for one in vectors):
        return unnamed
    found = matching.recognise(session, vectors)
    names = {
        row.id: KnownPerson(row.id, row.name)
        for row in session.execute(
            select(Person.id, Person.name).where(Person.id.in_(found), Person.name.is_not(None))
        )
    }
    return [names.get(person_id) if person_id else None for person_id in found]


def find_similar(
    session: Session,
    vector: Sequence[float],
    face: ExampleFace | None,
    after: Position | None,
    limit: int,
) -> FoundSimilar:
    """A page of photos, those with the most similar face first.

    `face` is the example if it is in the library. The photo it is in is not a result.
    """
    alike = similar_faces(session, vector)
    out: set[int] = set()
    if face:
        alike = [one for one in alike if one.photo_id != face.photo_id]
        out = said_to_be_different(session, face.id, [one.face_id for one in alike])
    best: dict[int, SimilarFace] = {}
    for one in alike:  # the most similar first
        if one.face_id not in out:
            best.setdefault(one.photo_id, one)
    ruled_out = {one.photo_id for one in alike} - set(best)

    def place(similarity: float, photo_id: int) -> tuple[float, int]:
        return -similarity, -photo_id

    order = sorted(place(one.similarity, one.photo_id) for one in best.values())
    if after:
        order = [one for one in order if one > place(after.similarity, after.photo_id)]
    page = [Position(-similarity, -photo_id) for similarity, photo_id in order[:limit]]
    numbers = [one.photo_id for one in page]
    rows = session.execute(select(*LISTED).where(Photo.id.in_(numbers))).all()
    photos = {photo.id: photo for photo in listed_photos(session, rows)}
    faces = [best[number].face_id for number in numbers]
    moments = {
        row.id: row
        for row in session.execute(
            select(Face.id, Face.seen_from_ms, Face.seen_at_ms, Face.seen_to_ms).where(
                Face.id.in_(faces)
            )
        )
    }
    movies = set(
        session.scalars(
            select(Photo.id).where(IS_MOVIE, Photo.id == any_([*best, *ruled_out]))  # type: ignore[arg-type]
        )
    )
    people = {
        row.face_id: KnownPerson(row.id, row.name)
        for row in session.execute(
            select(FacePerson.face_id, Person.id, Person.name)
            .join(Person, Person.id == FacePerson.person_id)
            .where(FacePerson.face_id.in_(faces), Person.name.is_not(None))
        )
    }
    return FoundSimilar(
        photos=[
            SimilarPhoto(
                **vars(photos[number]),
                face_id=face,
                seen_from_ms=moments[face].seen_from_ms,
                seen_at_ms=moments[face].seen_at_ms,
                seen_to_ms=moments[face].seen_to_ms,
                person=people.get(face),
            )
            for number, face in zip(numbers, faces, strict=True)
        ],
        end=page[-1] if len(order) > limit else None,
        total=len(best),
        movies=len(movies & set(best)),
        ruled_out=len(ruled_out),
        ruled_out_movies=len(movies & ruled_out),
    )


def said_to_be_different(session: Session, face_id: int, others: list[int]) -> set[int]:
    """Which of the others are not the person of this face, because a person said so.

    That is when one of the two was rejected as the person of the other, or when both are confirmed
    as people with different names. Groups without a name do not count there: confirming one says
    that its faces belong together, but not that nobody else is the same person.
    """
    answers = newest_answers(session, [face_id, *others])
    people = {
        row.face_id: row
        for row in session.execute(
            select(FacePerson.face_id, FacePerson.person_id, FacePerson.decided_by, Person.name)
            .join(Person, Person.id == FacePerson.person_id)
            .where(FacePerson.face_id.in_([face_id, *others]))
        )
    }

    def was_rejected(face: int, person: int) -> bool:
        answer, _ = answers.get(face, {}).get(person, (None, 0))
        return answer is AnswerKind.NO

    def is_different(other: int) -> bool:
        this, that = people.get(face_id), people.get(other)
        if this and was_rejected(other, this.person_id):
            return True
        if that is None or that.decided_by != DecidedBy.USER:
            return False
        if was_rejected(face_id, that.person_id):
            return True
        if this is None or this.decided_by != DecidedBy.USER:
            return False
        return this.person_id != that.person_id and bool(this.name and that.name)

    return {other for other in others if is_different(other)}
