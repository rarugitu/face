"""Shows a picture once when the library holds it in several sizes or formats (A13).

One photo of each picture is shown, and `photos.copy_of` of the others leads to it. Copies keep
everything they have: files, faces and answers. They only stay out of lists, and the software does
not guess who their faces are. So all of this can be undone and worked out again.

`look.py` says when two photos are the same picture. On top of that:

- **A photo has to fit every copy** of a picture, and never joins two pictures with each other.
- **Answers win** (P5). When a person says that a photo is not the same picture, it stays apart for
  good. When people said different things about the same face in two photos, both are shown until
  the answers agree.
- **Movies are left out.** They never get a look, so a movie is not hidden behind a photo that looks
  like its first picture.
- **Nothing gets harder to find.** A photo with a date or place is never hidden behind one without.

The scanner does the comparing, because that means opening previews. Everything that changes
something calls `wait_for_other_changes` first.
"""

import time
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from pgvector import Vector
from PIL import Image
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from face import look, matching
from face.database import limit_waiting, wait_for_other_changes
from face.look import Look
from face.matching import Gone
from face.storage import Storage
from face.tables import AnswerKind, DifferentPicture, Photo
from face.twins import bring_along, pair, shown_faces

# Stored with each photo that was compared. After changing how looks are made or compared, change
# this too: the scanner then works everything out again.
KEY = "1"

AT_ONCE = 100  # photos to ask the database for
MOST_CANDIDATES = 20  # pictures to compare a photo with. The most similar come first.

# The formats that the names of a photo's files stand for. The first ones are more likely to be what
# the camera made.
FORMATS = r"""(
    SELECT array_agg(DISTINCT CASE lower(substring(f.path FROM '\.([^.]*)$'))
        WHEN 'heic' THEN 1 WHEN 'heif' THEN 1 WHEN 'jpg' THEN 2 WHEN 'jpeg' THEN 2
        WHEN 'png' THEN 3 WHEN 'webp' THEN 4 ELSE 5 END)
    FROM photo_files f WHERE f.photo_id = p.id
)"""
# Which copy of a picture to show: one with a file, the largest, the format of the original, and
# then the one that was there first.
BEST_FIRST = f"""NOT EXISTS (
    SELECT FROM photo_files f WHERE f.photo_id = p.id AND f.missing_since IS NULL
), p.width * p.height DESC, {FORMATS}, p.id"""


@dataclass(frozen=True)
class Copy:
    id: int
    content_hash: bytes
    width: int
    height: int
    taken_at: datetime | None
    has_location: bool
    formats: list[int] | None  # empty when no file holds it any more


class Copies:
    """For the scanner."""

    def __init__(self, engine: Engine, storage: Storage) -> None:
        self.engine = engine
        self.storage = storage
        self.waiting: list[int] = []
        self.later: set[int] = set()  # photos whose preview is missing now
        self.may_be_wrong = True  # which copy is shown

    def look_again(self) -> None:
        """After files came or went, and from time to time."""
        self.later.clear()
        self.may_be_wrong = True

    def join_waiting(
        self, seconds: float = 1, keep_going: Callable[[], None] = lambda: None
    ) -> bool:
        """Compares photos that nobody has compared yet, for about this long.

        False when nothing is left to do for now. As with matching faces, each photo gets short
        transactions of its own.
        """
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            keep_going()
            if self.may_be_wrong:
                self.may_be_wrong = self.show_best()
                continue
            if not self.waiting:
                with Session(self.engine) as session:
                    self.waiting = next_photos(session, self.later)
            if not self.waiting:
                return False
            photo_id = self.waiting.pop(0)
            if not self.compare(photo_id):
                self.later.add(photo_id)
        return True

    def show_best(self) -> bool:
        """Changes some pictures where another copy should be shown now. False if there is none."""
        with Session(self.engine) as session:
            if not wrongly_shown(session, limit=1):
                return False
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            for picture, best in wrongly_shown(session, limit=20):
                show(session, best, copies_of(session, picture))
        return True

    def compare(self, photo_id: int) -> bool:
        """Looks for the picture of this photo. False when a preview is missing."""
        with Session(self.engine) as session:
            key = session.scalar(
                text("SELECT compared_with FROM photo_looks WHERE photo_id = :photo"),
                {"photo": photo_id},
            )
        if key not in (None, KEY):  # an older version of this file did it
            with Session(self.engine) as session, session.begin():
                limit_waiting(session)
                work_out_again(session)
            return True
        if not self.make_look(photo_id):
            return False
        with Session(self.engine) as session:
            this = copies_by_id(session, [photo_id]).get(photo_id)
            found = candidates(session, photo_id) if this else []
        joins: list[int] = []
        for others in found:
            if this and all(may_be_same(this, other) for other in others):
                is_same = self.are_same(this, others)
                if is_same is None:
                    return False
                if is_same:
                    joins = [other.id for other in others]
                    break
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            if joins and not join(session, photo_id, joins):
                return True  # something has changed since then, so its turn comes again
            session.execute(
                text("UPDATE photo_looks SET compared_with = :key WHERE photo_id = :photo"),
                {"key": KEY, "photo": photo_id},
            )
        return True

    def make_look(self, photo_id: int) -> bool:
        """For photos that were scanned before there were looks. False without a preview."""
        with Session(self.engine) as session:
            content_hash = session.scalar(
                text("""
                    SELECT content_hash FROM photos p WHERE id = :photo
                    AND NOT EXISTS (SELECT FROM photo_looks l WHERE l.photo_id = p.id)
                """),
                {"photo": photo_id},
            )
        if content_hash is None:
            return True
        preview = self.open(content_hash)
        if preview is None:
            return False
        made = look.make_look(preview, preview.info.get("icc_profile"))
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            store_look(session, photo_id, made)
        return True

    def are_same(self, photo: Copy, others: Sequence[Copy]) -> bool | None:
        """None when that cannot be said now."""
        preview = self.open(photo.content_hash)
        if preview is None:
            return None
        for other in others:
            theirs = self.open(other.content_hash)
            if theirs is None:
                return None
            difference = look.compare(preview, theirs)
            if not difference.is_small():
                return False
            if could_be_two_shots(photo, other) and not difference.is_nothing():
                return False
        return True

    def open(self, content_hash: bytes) -> Image.Image | None:
        try:
            with Image.open(self.storage.preview(content_hash), formats=("JPEG",)) as image:
                image.load()
                return image
        except OSError:  # lost or damaged. Making it again is up to `look_through_previews`.
            return None


def store_look(session: Session, photo_id: int, made: Look) -> None:
    numbers = None
    if made.numbers is not None:
        numbers = Vector(list(map(float, made.numbers))).to_text()
    session.execute(
        text("""
            INSERT INTO photo_looks (photo_id, look)
            SELECT id, CAST(:look AS vector) FROM photos WHERE id = :photo ON CONFLICT DO NOTHING
        """),
        {"photo": photo_id, "look": numbers},
    )


# Finding


def next_photos(session: Session, leave: Collection[int] = ()) -> list[int]:
    return list(
        session.scalars(
            text("""
                SELECT p.id FROM photos p
                WHERE p.id <> ALL(:leave) AND p.kind = 'photo' AND NOT EXISTS (
                    SELECT FROM photo_looks l WHERE l.photo_id = p.id AND l.compared_with = :key
                ) ORDER BY p.id LIMIT :limit
            """),
            {"leave": list(leave), "key": KEY, "limit": AT_ONCE},
        )
    )


def are_left(session: Session) -> bool:
    """Whether some photos have not been compared yet. The page then goes on looking for news."""
    return bool(next_photos(session))


def candidates(session: Session, photo_id: int) -> list[list[Copy]]:
    """The pictures that look like this photo, each with all of its copies.

    None for a photo that already belongs to a picture. Those with several copies come first, so
    that the copies of one picture do not end up as two.
    """
    pictures = session.scalars(
        text("""
            WITH this AS MATERIALIZED (
                SELECT l.look FROM photos p JOIN photo_looks l ON l.photo_id = p.id
                WHERE p.id = :photo AND l.look IS NOT NULL AND p.copy_of IS NULL
                AND NOT EXISTS (SELECT FROM photos c WHERE c.copy_of = p.id)
            ), near AS MATERIALIZED (
                SELECT l.photo_id, l.look <-> (SELECT look FROM this) AS distance
                FROM photo_looks l WHERE l.photo_id <> :photo
                AND l.look <-> (SELECT look FROM this) <= :furthest
            )
            SELECT coalesce(p.copy_of, p.id) FROM near JOIN photos p ON p.id = near.photo_id
            GROUP BY 1 ORDER BY bool_or(p.copy_of IS NOT NULL) DESC, min(near.distance), 1
            LIMIT :limit
        """),
        {
            "photo": photo_id,
            "furthest": look.FURTHEST * look.LOOK_SIZE**0.5,
            "limit": MOST_CANDIDATES,
        },
    ).all()
    found: list[list[Copy]] = []
    for picture in pictures:
        numbers = copies_of(session, picture)
        if not are_said_to_differ(session, photo_id, numbers):
            found.append(list(copies_by_id(session, numbers).values()))
    return found


def copies_by_id(session: Session, photo_ids: Iterable[int]) -> dict[int, Copy]:
    rows = session.execute(
        text(f"""
            SELECT p.id, p.content_hash, p.width, p.height, p.taken_at,
            p.latitude IS NOT NULL AS has_location, {FORMATS} AS formats
            FROM photos p WHERE p.id = ANY(:photos)
        """),  # noqa: S608  # only fixed text from this file
        {"photos": list(photo_ids)},
    )
    return {row.id: Copy(**row) for row in rows.mappings()}


def may_be_same(one: Copy, other: Copy) -> bool:
    """What can be said without looking at the pictures."""
    if one.taken_at and other.taken_at and one.taken_at != other.taken_at:
        return False
    # Making a photo smaller rounds its sides to whole pixels.
    difference = abs(one.width * other.height - other.width * one.height)
    return difference <= max(one.width, one.height, other.width, other.height)


def could_be_two_shots(one: Copy, other: Copy) -> bool:
    """Photos of a burst come from one camera, with the same size and format. So do two exports
    of the same photo, but those look exactly the same."""
    if (one.width, one.height) != (other.width, other.height):
        return False
    return not one.formats or not other.formats or bool(set(one.formats) & set(other.formats))


# Joining


def join(session: Session, photo_id: int, others: Sequence[int]) -> bool:
    """Makes this photo one more copy of a picture, unless answers or details speak against it.

    `others` are all copies that it was compared with. False when they are not the same any more.
    """
    [picture, *more] = pictures_of(session, others) or [0]
    if (
        more
        or set(copies_of(session, picture)) != set(others)
        or copies_of(session, photo_id) != [photo_id]
        or pictures_of(session, [photo_id]) != [photo_id]
        or are_said_to_differ(session, photo_id, others)
    ):
        return False
    everyone = [photo_id, *others]
    best, *rest = best_first(session, everyone)
    known = copies_by_id(session, everyone)
    # Otherwise a search for that day or town would not find the picture any more.
    if any(
        (known[one].taken_at and not known[best].taken_at)
        or (known[one].has_location and not known[best].has_location)
        for one in rest
    ):
        return True
    if disagree(session, photo_id, picture):
        session.execute(
            text("UPDATE photo_looks SET disagrees = true WHERE photo_id = ANY(:photos)"),
            {"photos": everyone},
        )
        return True
    show(session, best, everyone)
    return True


def best_first(session: Session, photo_ids: Collection[int]) -> list[int]:
    return list(
        session.scalars(
            text(f"SELECT p.id FROM photos p WHERE p.id = ANY(:photos) ORDER BY {BEST_FIRST}"),  # noqa: S608
            {"photos": list(photo_ids)},
        )
    )


def disagree(session: Session, one: int, other: int) -> bool:
    """Whether people said something else about a face in one photo than in the other.

    Also when one person was confirmed as two different faces.
    """
    pairs = pair(session, one, other)
    here = matching.newest_answers(session, faces_in(session, [one]))
    there = matching.newest_answers(session, faces_in(session, [other]))
    for face, given in here.items():
        theirs = there.get(pairs.get(face, 0), {})
        if any(given[person][0] is not theirs[person][0] for person in given.keys() & theirs):
            return True
        if None not in (who_is(given), who_is(theirs)) and who_is(given) != who_is(theirs):
            return True
    confirmed = {who_is(given): pairs.get(face) for face, given in here.items()}
    confirmed.pop(None, None)
    return any(confirmed.get(who_is(given), face) != face for face, given in there.items())


def who_is(given: dict[int, tuple[AnswerKind, int]]) -> int | None:
    """The person that a user has confirmed. Of several, the newest answer counts."""
    yes = [(number, person) for person, (kind, number) in given.items() if kind is AnswerKind.YES]
    return max(yes)[1] if yes else None


# Showing


def show(session: Session, shown: int, photo_ids: Collection[int]) -> None:
    """Shows one of these photos, and makes all others its copies.

    Who its faces are moves along: answers count through `faces.copy_of`, and guesses and groups
    are handed over, so that a group that somebody may be looking at stays as it is.
    """
    others = sorted(set(photo_ids) - {shown})
    answered = answered_faces(session, photo_ids)
    changed = answered | shown_faces(session, answered)
    values = {"shown": shown, "all": list(photo_ids)}
    for statement in (
        "UPDATE faces SET copy_of = NULL WHERE photo_id = ANY(:all) AND copy_of IS NOT NULL",
        "UPDATE photos SET copy_of = NULLIF(CAST(:shown AS bigint), id) WHERE id = ANY(:all)",
    ):
        session.execute(text(statement), values)
    for other in others:
        pairs = pair(session, other, shown)
        if pairs:
            session.execute(
                text("UPDATE faces SET copy_of = :twin WHERE id = :face"),
                [{"face": face, "twin": twin} for face, twin in pairs.items()],
            )
        bring_along(session, answered_faces(session, [other]))
    hand_over_people(session, others)
    matching.ask_to_match_again(session, {shown})
    if changed:
        matching.answers_changed(session, changed | shown_faces(session, answered))


def hand_over_people(session: Session, photo_ids: list[int]) -> None:
    """Gives the people of faces in copies to the faces that are shown instead."""
    values = {"photos": photo_ids}
    in_copies = "SELECT id FROM faces WHERE photo_id = ANY(:photos)"
    session.execute(
        text("""
            INSERT INTO face_people (face_id, person_id, decided_by, similarity)
            SELECT DISTINCT ON (f.copy_of) f.copy_of, fp.person_id, fp.decided_by, fp.similarity
            FROM face_people fp JOIN faces f ON f.id = fp.face_id
            WHERE f.photo_id = ANY(:photos) AND f.copy_of IS NOT NULL
            AND NOT EXISTS (
                SELECT FROM faces shown JOIN faces beside ON beside.photo_id = shown.photo_id
                JOIN face_people known ON known.face_id = beside.id
                WHERE shown.id = f.copy_of AND known.person_id = fp.person_id
            )
            ORDER BY f.copy_of, fp.decided_by = 'user' DESC, f.id
            ON CONFLICT DO NOTHING
        """),
        values,
    )
    session.execute(
        text("""
            UPDATE people SET main_face_id = f.copy_of FROM faces f
            WHERE f.id = people.main_face_id AND f.photo_id = ANY(:photos)
            AND f.copy_of IS NOT NULL
        """),
        values,
    )
    session.execute(text(f"DELETE FROM questions WHERE face_id IN ({in_copies})"), values)  # noqa: S608
    left = session.scalars(
        text(f"DELETE FROM face_people WHERE face_id IN ({in_copies}) RETURNING person_id"),  # noqa: S608
        values,
    )
    matching.remove_needless_groups(session, set(left))


def faces_in(session: Session, photo_ids: Collection[int]) -> list[int]:
    return list(
        session.scalars(
            text("SELECT id FROM faces WHERE photo_id = ANY(:photos)"), {"photos": list(photo_ids)}
        )
    )


def answered_faces(session: Session, photo_ids: Collection[int]) -> set[int]:
    """Faces in these photos that somebody said something about, if it still counts."""
    return set(
        session.scalars(
            text("""
                SELECT DISTINCT a.face_id FROM answers a WHERE a.face_id = ANY(:faces)
                AND NOT EXISTS (SELECT FROM undone_answers u WHERE u.answer_id = a.id)
            """),
            {"faces": faces_in(session, photo_ids)},
        )
    )


def wrongly_shown(session: Session, limit: int) -> list[tuple[int, int]]:
    """Pictures where another copy is better now: the photo that is shown, and the better one."""
    rows = session.execute(
        text(f"""
            SELECT picture, id FROM (
                SELECT DISTINCT ON (picture) picture, p.id FROM (
                    SELECT id, coalesce(copy_of, id) AS picture, width, height FROM photos
                    WHERE copy_of IS NOT NULL
                    OR id IN (SELECT copy_of FROM photos WHERE copy_of IS NOT NULL)
                ) AS p ORDER BY picture, {BEST_FIRST}
            ) AS best WHERE id <> picture ORDER BY picture LIMIT :limit
        """),  # noqa: S608
        {"limit": limit},
    )
    return [(row.picture, row.id) for row in rows]


def pictures_of(session: Session, photo_ids: Collection[int]) -> list[int]:
    """The photos that are shown for these."""
    return list(
        session.scalars(
            text("SELECT DISTINCT coalesce(copy_of, id) FROM photos WHERE id = ANY(:photos)"),
            {"photos": list(photo_ids)},
        )
    )


def copies_of(session: Session, picture: int) -> list[int]:
    """With the photo that is shown."""
    return list(
        session.scalars(
            text("SELECT id FROM photos WHERE id = :one OR copy_of = :one ORDER BY id"),
            {"one": picture},
        )
    )


# What people say


def are_said_to_differ(session: Session, photo_id: int, others: Collection[int]) -> bool:
    return bool(
        session.scalar(
            text("""
                SELECT EXISTS (
                    SELECT FROM different_pictures
                    WHERE (photo_id = :photo AND other_id = ANY(:others))
                    OR (other_id = :photo AND photo_id = ANY(:others))
                )
            """),
            {"photo": photo_id, "others": list(others)},
        )
    )


def set_apart(session: Session, photo_id: int, user_id: int) -> None:
    """A person says that this copy is not the same picture as the photo that is shown instead.

    From now on both are shown, whatever the software thinks. What people said about the faces in
    this photo itself comes with it, and the rest stays with the other one.
    """
    wait_for_other_changes(session)
    shown = session.scalar(select(Photo.copy_of).where(Photo.id == photo_id))
    if shown is None:
        raise Gone  # someone else has done it, or another copy is shown by now
    session.add(DifferentPicture(photo_id=photo_id, other_id=shown, user_id=user_id))
    session.flush()
    let_go(session, [photo_id])


def put_together_again(session: Session, said: DifferentPicture) -> None:
    """Undoes the function above. The software then decides as if nobody had said anything."""
    wait_for_other_changes(session)
    photo_id, other_id = said.photo_id, said.other_id
    session.delete(said)
    session.flush()
    copies = copies_of(session, pictures_of(session, [photo_id])[0])
    if copies == [photo_id]:
        # At once, because they were compared before.
        others = copies_of(session, pictures_of(session, [other_id])[0])
        if join(session, photo_id, others):
            return
    # It got copies of its own meanwhile. The scanner has to compare them with the others.
    let_go(session, copies)
    session.execute(
        text("UPDATE photo_looks SET compared_with = NULL WHERE photo_id = ANY(:photos)"),
        {"photos": copies},
    )


def let_go(session: Session, photo_ids: Collection[int]) -> None:
    """Shows each of these photos by itself. Copies of them have to be among them."""
    answered = answered_faces(session, photo_ids)
    changed = answered | shown_faces(session, answered)
    pictures = set(pictures_of(session, photo_ids))
    for statement in (
        "UPDATE faces SET copy_of = NULL WHERE photo_id = ANY(:photos) AND copy_of IS NOT NULL",
        "UPDATE photos SET copy_of = NULL WHERE id = ANY(:photos)",
    ):
        session.execute(text(statement), {"photos": list(photo_ids)})
    matching.ask_to_match_again(session, {*photo_ids, *pictures})
    matching.answers_changed(session, changed)


# Leaving


def before_photos_go(session: Session, photo_ids: Collection[int]) -> None:
    """Call this before deleting photos. If a copy stays, it is shown from now on, and gets what
    people said about the others (P5)."""
    goes = set(photo_ids)
    pictures = session.scalars(
        text("""
            SELECT DISTINCT coalesce(copy_of, id) FROM photos p WHERE id = ANY(:photos)
            AND (copy_of IS NOT NULL OR id IN (
                SELECT copy_of FROM photos WHERE copy_of IS NOT NULL
            ))
        """),
        {"photos": sorted(goes)},
    ).all()
    for picture in pictures:
        copies = copies_of(session, picture)
        stays = [copy for copy in copies if copy not in goes]
        if not stays:
            continue
        shown = picture
        if picture in goes:
            shown = best_first(session, stays)[0]
            show(session, shown, copies)
        gone = [copy for copy in copies if copy in goes]
        copy_answers(session, gone)
        # What was not the same picture as one of them is not the same as the others either.
        session.execute(
            text("""
                INSERT INTO different_pictures (photo_id, other_id, user_id, said_at)
                SELECT photo_id, :shown, user_id, said_at FROM different_pictures
                WHERE other_id = ANY(:gone) AND photo_id <> ALL(:copies)
                UNION ALL SELECT :shown, other_id, user_id, said_at FROM different_pictures
                WHERE photo_id = ANY(:gone) AND other_id <> ALL(:copies)
                ON CONFLICT DO NOTHING
            """),
            {"shown": shown, "gone": gone, "copies": copies},
        )


def copy_answers(session: Session, photo_ids: Collection[int]) -> None:
    """Repeats answers for the faces that are shown instead.

    A repeated answer becomes the newest, so only those are repeated that count now, as when people
    are merged.
    """
    faces = answered_faces(session, photo_ids)
    repeat: list[int] = []
    for given in matching.newest_answers(session, sorted(faces)).values():
        person = who_is(given)
        repeat += [
            number
            for one, (kind, number) in given.items()
            if kind is not AnswerKind.YES or one == person
        ]
    session.execute(
        text("""
            INSERT INTO answers (face_id, person_id, answer, user_id, answered_at)
            SELECT f.copy_of, a.person_id, a.answer, a.user_id, a.answered_at
            FROM answers a JOIN faces f ON f.id = a.face_id
            WHERE a.id = ANY(:repeat) AND a.face_id = ANY(:faces) ORDER BY a.id
        """),
        {"repeat": repeat, "faces": sorted(faces)},
    )


def work_out_again(session: Session) -> None:
    """Every photo stands for itself, with its own answers, until the scanner has compared it.

    What people said about pictures that are not the same stays, as all other answers.
    """
    wait_for_other_changes(session)
    joined = session.scalars(
        text("""
            SELECT id FROM photos WHERE copy_of IS NOT NULL
            UNION SELECT copy_of FROM photos WHERE copy_of IS NOT NULL
        """)
    ).all()
    let_go(session, joined)
    session.execute(text("DELETE FROM photo_looks"))
