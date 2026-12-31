"""The same face in two copies of one picture (A13).

`faces.copy_of` leads from a face in a photo that is not shown to the same face in the photo that
is shown instead. Answers stay with the face that somebody saw, and count for the one it leads to.
"""

from collections.abc import Collection, Iterable
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

OVERLAP = 0.5  # of both faces together. Both pictures are the same, so their faces nearly match.


def shown_face_of(session: Session, face_ids: Iterable[int]) -> dict[int, int]:
    """For each face the one that counts instead. Most stand for themselves."""
    rows = session.execute(
        text("SELECT id, coalesce(copy_of, id) AS shown FROM faces WHERE id = ANY(:faces)"),
        {"faces": list(face_ids)},
    )
    return {row.id: row.shown for row in rows}


def shown_faces(session: Session, face_ids: Iterable[int]) -> set[int]:
    return set(shown_face_of(session, face_ids).values())


def copies_of_faces(session: Session, face_ids: Iterable[int]) -> dict[int, int]:
    """The faces that count instead of these, together with all their copies, as above."""
    shown = shown_face_of(session, face_ids)
    rows = session.execute(
        text("SELECT id, copy_of FROM faces WHERE copy_of = ANY(:faces)"),
        {"faces": list(set(shown.values()))},
    )
    return {face: face for face in shown.values()} | {row.id: row.copy_of for row in rows}


def pair(session: Session, photo_id: int, shown_id: int) -> dict[int, int]:
    """For each face in the first photo that is in the other one too, which one that is."""
    rows = session.execute(
        text("""
            SELECT id, photo_id, "left", top, "right", bottom FROM faces
            WHERE photo_id IN (:one, :other) ORDER BY id
        """),
        {"one": photo_id, "other": shown_id},
    ).all()
    ours = [row for row in rows if row.photo_id == photo_id]
    theirs = [row for row in rows if row.photo_id == shown_id]
    fitting = sorted(
        ((-overlap(one, other), one.id, other.id) for one in ours for other in theirs),
    )
    pairs: dict[int, int] = {}
    for negative, one, other in fitting:
        if -negative >= OVERLAP and one not in pairs and other not in pairs.values():
            pairs[one] = other
    return pairs


def overlap(one: Row[Any], other: Row[Any]) -> float:
    """1 for the same place, and 0 for faces that do not touch."""
    width = min(one.right, other.right) - max(one.left, other.left)
    height = min(one.bottom, other.bottom) - max(one.top, other.top)
    if width <= 0 or height <= 0:
        return 0
    both = width * height
    areas = [(face.right - face.left) * (face.bottom - face.top) for face in (one, other)]
    return both / (sum(areas) - both)


def bring_along(session: Session, face_ids: Collection[int]) -> None:
    """Faces that the software found in a copy, but not in the photo that is shown.

    Somebody said something about them, so the shown photo gets them as well: it is the same
    picture.
    """
    lonely = session.execute(
        text("""
            SELECT f.id, p.copy_of AS shown FROM faces f JOIN photos p ON p.id = f.photo_id
            WHERE f.id = ANY(:faces) AND f.copy_of IS NULL AND p.copy_of IS NOT NULL ORDER BY f.id
        """),
        {"faces": list(face_ids)},
    ).all()
    for face in lonely:
        values = {"face": face.id, "shown": face.shown}
        values["new"] = session.scalar(
            text("""
                INSERT INTO faces
                    (photo_id, "left", top, "right", bottom, landmarks, confidence)
                SELECT :shown, "left", top, "right", bottom, landmarks, confidence
                FROM faces WHERE id = :face RETURNING id
            """),
            values,
        )
        for statement in (
            "INSERT INTO face_vectors (face_id, model, vector)"
            " SELECT :new, model, vector FROM face_vectors WHERE face_id = :face",
            "UPDATE faces SET copy_of = :new WHERE id = :face",
        ):
            session.execute(text(statement), values)
