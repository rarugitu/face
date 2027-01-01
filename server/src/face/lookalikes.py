"""Puts photos that look alike into groups, for the page "Similar" (G1).

`alike.py` says whether two photos look alike. On top of that:

- **No chains.** A photo joins a group only if it is like more than half of the pictures in it. Two
  groups become one when more than half of the pairs between them are alike.
- **Copies of a picture** (`photos.copy_of`) are always in one group, and count as one picture.
- **What people chose** is never touched (P5). It belongs to the photos, and not to the group.
- **Movies are left out.**

All of it comes from the previews, so it needs neither the photo folder nor a new scan. As in
`copies.py`, previews are compared outside of transactions. A short one then checks that nothing has
changed, and stores the result.
"""

import time
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from pgvector import Vector
from PIL import Image
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from face import alike, confined
from face.alike import View
from face.database import limit_waiting, wait_for_other_changes
from face.look import LOOK_SIZE
from face.storage import Storage

# Stored with each photo that was compared. After changing `alike.py` or how groups are made, change
# this too: the scanner then works everything out again.
KEY = "1"

AT_ONCE = 100  # photos to ask the database for
MOST_GROUPS = 10  # to compare a photo with. Those with the most similar photo come first.
MOST_OF_GROUP = 7  # pictures of a large group to compare, spread over the time it covers
# For comparing groups with each other, where all pairs count.
MOST_OF_TWO = 5
MOST_VIEWS = 40  # to keep while comparing. Together less than 15 MB.


@dataclass(frozen=True)
class Member:
    id: int
    picture: int  # the same for all copies
    group_id: int | None
    content_hash: bytes
    taken_at: datetime | None


@dataclass(frozen=True)
class Group:
    """Photos that belong together already: a group, a picture with its copies, or one photo."""

    members: tuple[Member, ...]

    @property
    def number(self) -> int | None:
        return self.members[0].group_id

    def pictures(self, most: int) -> list[Member]:
        """One photo of each picture, and only some of a large group."""
        shown: dict[int, Member] = {}
        for member in self.members:
            if member.id == member.picture or member.picture not in shown:
                shown[member.picture] = member
        every = sorted(shown.values(), key=lambda one: (one.taken_at or datetime.min, one.id))
        if len(every) <= most:
            return every
        return [every[index * (len(every) - 1) // (most - 1)] for index in range(most)]


@dataclass
class Views:
    """Previews that are open. Only for a moment, because they take memory."""

    storage: Storage
    found: dict[int, View] = field(default_factory=dict[int, View])
    lost: set[int] = field(default_factory=set[int])  # photos without a preview

    def of(self, photo: Member) -> View | None:
        if photo.id not in self.found and photo.id not in self.lost:
            try:
                file = self.storage.preview(photo.content_hash)
                with Image.open(file, formats=("JPEG",)) as image:
                    image.load()
                    made = alike.make_view(image)
            except OSError:  # lost or damaged. Making it again is up to `look_through_previews`.
                self.lost.add(photo.id)
                return None
            if len(self.found) >= MOST_VIEWS:
                del self.found[next(iter(self.found))]
            self.found[photo.id] = made
        return self.found.get(photo.id)


class Lookalikes:
    """For the scanner."""

    def __init__(self, engine: Engine, storage: Storage) -> None:
        self.engine = engine
        self.storage = storage
        self.waiting: list[int] = []
        self.later: set[int] = set()  # photos that could not be compared now
        self.is_working = False
        self.may_be_old = True  # whether another version of this file may have made the groups

    def look_again(self) -> None:
        """After files came or went, and from time to time."""
        self.later.clear()

    def join_waiting(
        self, seconds: float = 1, keep_going: Callable[[], None] = lambda: None
    ) -> bool:
        """Compares photos that nobody has compared yet, for about this long. New ones come first.

        False when nothing is left to do for now. No movie may be open at the same time, because
        on the Pi there is no room for both.
        """
        until = time.monotonic() + seconds
        views = Views(self.storage)
        while time.monotonic() < until:
            keep_going()
            if not self.waiting:
                # Also finds copies that were found, or separated and joined again, since then.
                if self.join_copies():
                    continue
                if self.may_be_old:
                    self.start_again_if_old()
                    self.may_be_old = False
                with Session(self.engine) as session:
                    self.waiting = next_photos(session, self.later)
            if not self.waiting:
                if self.is_working:
                    self.is_working = False
                    views.found.clear()
                    confined.give_back_memory()
                return False
            if not self.is_working:
                self.is_working = True
                confined.limit_scanner()  # the last movie may have left less
            photo_id = self.waiting.pop(0)
            # Also if this raises an error. Otherwise, the same photo would fail again and again.
            self.later.add(photo_id)
            if self.compare(photo_id, views, keep_going):
                self.later.discard(photo_id)
        return True

    def start_again_if_old(self) -> None:
        """After a change of KEY. What people chose stays as it is."""
        with Session(self.engine) as session:
            if not has_old_key(session):
                return
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            session.execute(text("DELETE FROM lookalikes"))

    def join_copies(self) -> bool:
        """Brings copies together that are not in one group. False if there are none."""
        with Session(self.engine) as session:
            if not pictures_apart(session):
                return False
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            for picture in pictures_apart(session):
                bring_together(session, picture)
        return True

    def compare(self, photo_id: int, views: Views, keep_going: Callable[[], None]) -> bool:
        """Looks for the group of this photo. False when its preview is missing."""
        with Session(self.engine) as session:
            this = find_photo(session, photo_id)
        if this is None:
            return True
        view = views.of(this)
        if view is None:
            return False
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            store_look(session, photo_id, view)
            if this.picture in pictures_apart(session, [this.picture]):
                bring_together(session, this.picture)
                if this.picture != photo_id:
                    # The photo that is shown stands for its copies, and has a turn of its own.
                    mark_compared(session, photo_id)
                    return True
        with Session(self.engine) as session:
            mine = group_of(session, this)
            near = near_groups(session, this, mine)
        joined, parts = mine, [mine]
        alike_to_some: list[Group] = []
        for group in near:
            found, all_in_all = count_alike(
                [this], group.pictures(MOST_OF_GROUP), views, keep_going
            )
            if 2 * found > all_in_all and len(parts) == 1 and mine.members == (this,):
                parts.append(group)
                joined = Group((*joined.members, *group.members))
            elif found:
                alike_to_some.append(group)
        for group in alike_to_some:
            # The photo can also be the one that shows that two groups belong together.
            pairs = joined.pictures(MOST_OF_TWO), group.pictures(MOST_OF_TWO)
            found, all_in_all = count_alike(*pairs, views, keep_going)
            if 2 * found > all_in_all:
                parts.append(group)
                joined = Group((*joined.members, *group.members))
        with Session(self.engine) as session, session.begin():
            limit_waiting(session)
            wait_for_other_changes(session)
            if any(group_of(session, part.members[0]) != part for part in parts):
                return True  # something has changed since then, so its turn comes again
            if len(parts) > 1:
                put_in_one(session, parts)
            mark_compared(session, photo_id)
            # They could not be compared with this one, so they are once their previews are back.
            session.execute(
                text("UPDATE lookalikes SET compared_with = NULL WHERE photo_id = ANY(:lost)"),
                {"lost": list(views.lost - {photo_id})},
            )
        return True


def count_alike(
    some: Sequence[Member],
    others: Sequence[Member],
    views: Views,
    keep_going: Callable[[], None],
) -> tuple[int, int]:
    """How many pairs are alike, and how many could be compared."""
    found = total = 0
    for one in some:
        for other in others:
            keep_going()
            # Always in the same order, so that the answer does not depend on who came first.
            first, second = sorted((one, other), key=lambda member: member.id)
            here, there = views.of(first), views.of(second)
            if here and there:
                total += 1
                limits = alike.limits(first.taken_at, second.taken_at)
                found += alike.are_alike(here, there, limits)
    return found, total


# Asking the database


def count_left(session: Session) -> int:
    """How many photos still have to be compared. Without those whose files are all gone, because
    they may have lost their preview for good, and no page lists them."""
    return session.scalars(
        text("""
            SELECT count(*) FROM photos p
            LEFT JOIN lookalikes l ON l.photo_id = p.id AND l.compared_with = :key
            WHERE p.kind = 'photo' AND l.photo_id IS NULL AND EXISTS (
                SELECT FROM photo_files f WHERE f.photo_id = p.id AND f.missing_since IS NULL
            )
        """),
        {"key": KEY},
    ).one()


def has_old_key(session: Session) -> bool:
    found = session.scalar(
        text("SELECT EXISTS (SELECT FROM lookalikes WHERE compared_with <> :key)"), {"key": KEY}
    )
    return bool(found)


def next_photos(session: Session, leave: Collection[int] = ()) -> list[int]:
    return list(
        session.scalars(
            text("""
                SELECT p.id FROM photos p
                WHERE p.id <> ALL(:leave) AND p.kind = 'photo' AND NOT EXISTS (
                    SELECT FROM lookalikes l WHERE l.photo_id = p.id AND l.compared_with = :key
                ) ORDER BY p.id DESC LIMIT :limit
            """),
            {"leave": list(leave), "key": KEY, "limit": AT_ONCE},
        )
    )


MEMBER = """
    SELECT p.id, coalesce(p.copy_of, p.id) AS picture, l.group_id, p.content_hash, p.taken_at
    FROM photos p LEFT JOIN lookalikes l ON l.photo_id = p.id
"""


def find_photo(session: Session, photo_id: int) -> Member | None:
    row = session.execute(text(f"{MEMBER} WHERE p.id = :photo"), {"photo": photo_id}).first()
    return Member(*row) if row else None


def group_of(session: Session, photo: Member) -> Group:
    """Everything that is together with this photo now. Empty if the photo is gone."""
    now = find_photo(session, photo.id)
    if now is None:
        return Group(())
    if now.group_id is None:
        return Group((now,))
    rows = session.execute(
        text(f"{MEMBER} WHERE l.group_id = :number ORDER BY p.id"), {"number": now.group_id}
    )
    return Group(tuple(Member(*row) for row in rows))


def near_groups(session: Session, this: Member, mine: Group) -> list[Group]:
    """Groups and single photos with a look like this one. Only photos that were compared already:
    the others look for this one when it is their turn."""
    near = session.scalars(
        text("""
            WITH this AS MATERIALIZED (
                SELECT p.taken_at, l.look FROM photos p JOIN lookalikes l ON l.photo_id = p.id
                WHERE p.id = :photo
            ), near AS MATERIALIZED (
                SELECT l.photo_id, l.group_id, l.look <-> (SELECT look FROM this) AS distance
                FROM lookalikes l
                WHERE l.photo_id <> ALL(:mine) AND l.compared_with = :key
                AND l.look <-> (SELECT look FROM this) <= :right_after
            )
            SELECT (array_agg(p.id ORDER BY near.distance, p.id))[1]
            FROM near JOIN photos p ON p.id = near.photo_id CROSS JOIN this
            WHERE near.distance <= CASE
                WHEN p.taken_at IS NULL OR this.taken_at IS NULL THEN :no_time
                WHEN p.taken_at BETWEEN this.taken_at - CAST(:shortly AS interval)
                    AND this.taken_at + CAST(:shortly AS interval) THEN :right_after
                ELSE :far_apart END
            GROUP BY coalesce(near.group_id, -p.id) ORDER BY min(near.distance), 1 LIMIT :limit
        """),
        {
            "photo": this.id,
            "mine": [member.id for member in mine.members],
            "key": KEY,
            "right_after": alike.RIGHT_AFTER.look * LOOK_SIZE**0.5,
            "no_time": alike.NO_TIME.look * LOOK_SIZE**0.5,
            "far_apart": alike.FAR_APART.look * LOOK_SIZE**0.5,
            "shortly": alike.SHORTLY,
            "limit": MOST_GROUPS,
        },
    ).all()
    photos = (find_photo(session, photo_id) for photo_id in near)
    return [group_of(session, photo) for photo in photos if photo]


def pictures_apart(session: Session, among: Collection[int] | None = None) -> list[int]:
    """Pictures with copies that are not all in one group. Only among photos that have a look."""
    return list(
        session.scalars(
            text("""
                SELECT DISTINCT p.copy_of FROM photos p
                JOIN lookalikes l ON l.photo_id = p.id
                JOIN lookalikes shown ON shown.photo_id = p.copy_of
                WHERE p.copy_of IS NOT NULL
                AND (CAST(:among AS bigint[]) IS NULL OR p.copy_of = ANY(:among))
                AND (l.group_id IS NULL OR l.group_id IS DISTINCT FROM shown.group_id)
                ORDER BY p.copy_of LIMIT 50
            """),
            {"among": None if among is None else list(among)},
        )
    )


# Changing. Each of these needs `wait_for_other_changes` first.


def store_look(session: Session, photo_id: int, view: View) -> None:
    session.execute(
        text("""
            INSERT INTO lookalikes (photo_id, look)
            SELECT id, CAST(:look AS vector) FROM photos WHERE id = :photo ON CONFLICT DO NOTHING
        """),
        {"photo": photo_id, "look": Vector(view.look).to_text()},
    )


def mark_compared(session: Session, photo_id: int) -> None:
    session.execute(
        text("UPDATE lookalikes SET compared_with = :key WHERE photo_id = :photo"),
        {"key": KEY, "photo": photo_id},
    )


def new_number(session: Session) -> int:
    """For a group. It comes from the same row of numbers as those of photos, so no other group ever
    gets it, whatever happens to the photos."""
    return session.scalars(text("SELECT nextval(pg_get_serial_sequence('photos', 'id'))")).one()


def put_in_one(session: Session, groups: Sequence[Group]) -> None:
    """Under the number of the largest one."""
    largest = max(groups, key=lambda group: (group.number is not None, len(group.members)))
    move(
        session,
        (member.id for group in groups for member in group.members),
        largest.number or new_number(session),
    )


def bring_together(session: Session, picture: int) -> None:
    """Puts all copies of a picture into the group of the one that is shown."""
    rows = session.execute(
        text("""
            SELECT p.id, l.group_id FROM photos p JOIN lookalikes l ON l.photo_id = p.id
            WHERE p.id = :picture OR p.copy_of = :picture ORDER BY p.copy_of NULLS FIRST, p.id
        """),
        {"picture": picture},
    ).all()
    before = [row.group_id for row in rows if row.group_id is not None]
    move(session, [row.id for row in rows], before[0] if before else new_number(session))
    if left := set(before[1:]) - {before[0]} if before else set[int]():
        # A group that has only one photo left is none.
        session.execute(
            text("""
                UPDATE lookalikes SET group_id = NULL WHERE group_id IN (
                    SELECT group_id FROM lookalikes WHERE group_id = ANY(:left)
                    GROUP BY group_id HAVING count(*) = 1
                )
            """),
            {"left": list(left)},
        )
        # Maybe both groups belong together now.
        session.execute(
            text("UPDATE lookalikes SET compared_with = NULL WHERE photo_id = :picture"),
            {"picture": picture},
        )


def move(session: Session, photo_ids: Iterable[int], number: int) -> None:
    session.execute(
        text("UPDATE lookalikes SET group_id = :number WHERE photo_id = ANY(:photos)"),
        {"number": number, "photos": list(photo_ids)},
    )
