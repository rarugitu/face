"""Photos that look alike, as people see them: the groups, what people chose, and the report.

`lookalikes.py` finds the groups, and can change them at any time. What people chose belongs to the
photos (P5), so the state of a group is worked out each time. "Similar photos" in
docs/ARCHITECTURE.md explains the rules. Nothing here deletes or changes a file.

Every question looks at all groups at once. That takes a moment even with 20,000 photos, and there
is only one place that says which photos belong together.
"""

from bisect import bisect_right
from collections.abc import Collection, Hashable, Iterable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import NamedTuple

from sqlalchemy import ARRAY, BigInteger, cast, delete, func, literal, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from face.database import wait_for_other_changes
from face.folders import UPLOADS, shown_path
from face.tables import (
    LookalikeChoice,
    LookalikeChoiceKind,
    Photo,
    PhotoFile,
    Source,
    SourceKind,
)

FAVOURITE, OTHER, KEPT = (
    LookalikeChoiceKind.FAVOURITE,
    LookalikeChoiceKind.OTHER,
    LookalikeChoiceKind.KEPT,
)
IN_UPLOADS = Source.kind == SourceKind.UPLOADS


class NotInGroup(Exception):  # noqa: N818  # normal when the library has just changed
    """The photo is gone, or nothing looks like it any more."""


class NotItsFile(Exception):  # noqa: N818  # the same
    """This file does not hold the photo, or not any more."""


class NotFavourite(Exception):  # noqa: N818  # the same
    """Somebody has chosen another one meanwhile."""


class State(StrEnum):
    OPEN = "open"
    DECIDED = "decided"
    KEPT = "kept"


class Member(NamedTuple):
    """A photo that could belong to a group."""

    id: int
    picture: int  # the same for all copies of it
    label: int | None  # the number that the scanner gave its group
    taken_at: datetime | None
    pixels: int
    choice: str | None
    ticked: int | None  # the file that a person chose, which can be gone
    beside: int | None  # the favourite that somebody saw next to this photo
    seen_files: int  # how many there were when somebody chose
    files: int  # that are there
    size: int  # of all of them together
    uploads: int  # how many of them are uploads
    # The file that stays if this is the favourite: the one that was ticked, or a suggestion.
    stays: int | None
    stays_size: int
    stays_uploaded: bool

    @property
    def has_lost_its_file(self) -> bool:
        """A person chose between several files, and now has to do that again."""
        return self.ticked is not None and self.ticked != self.stays and self.files > 1

    @property
    def has_new_files(self) -> bool:
        return self.choice is not None and self.files > self.seen_files


# Photos that are certainly alone are left out. Those without files are here because they can hold
# others together, such as two copies of a picture whose largest file is missing.
MEMBERS = text("""
    SELECT p.id, coalesce(p.copy_of, p.id), l.group_id, p.taken_at, p.width * p.height,
        c.choice, c.photo_file_id, c.favourite_id, coalesce(c.files, 0),
        coalesce(f.files, 0), coalesce(f.size, 0), coalesce(f.uploads, 0), f.stays,
        coalesce(f.stays_size, 0), coalesce(f.stays_uploaded, false)
    FROM photos p
    LEFT JOIN lookalikes l ON l.photo_id = p.id
    LEFT JOIN lookalike_choices c ON c.photo_id = p.id
    LEFT JOIN (
        SELECT photo_id, count(*) AS files, CAST(sum(size) AS bigint) AS size,
            count(*) FILTER (WHERE uploaded) AS uploads,
            (array_agg(id ORDER BY place))[1] AS stays,
            (array_agg(size ORDER BY place))[1] AS stays_size,
            (array_agg(uploaded ORDER BY place))[1] AS stays_uploaded
        FROM (
            SELECT f.photo_id, f.id, f.size, s.kind = 'uploads' AS uploaded, row_number() OVER (
                PARTITION BY f.photo_id
                ORDER BY coalesce(f.id = t.photo_file_id, false) DESC, s.kind = 'uploads', f.id
            ) AS place
            FROM photo_files f JOIN sources s ON s.id = f.source_id
            LEFT JOIN lookalike_choices t ON t.photo_id = f.photo_id
            WHERE f.missing_since IS NULL
        ) AS there GROUP BY photo_id
    ) AS f ON f.photo_id = p.id
    WHERE p.kind = 'photo' AND (
        l.group_id IS NOT NULL OR f.files > 1 OR p.copy_of IS NOT NULL
        OR p.id IN (SELECT copy_of FROM photos WHERE copy_of IS NOT NULL)
    )
""")


class Group:
    """At least two files that are there."""

    def __init__(self, everyone: list[Member]) -> None:
        self.everyone = everyone  # also photos whose files are all missing
        self.members = [one for one in everyone if one.files]
        in_it = [one for one in self.members if one.choice != KEPT]
        favourites = {one.id for one in in_it if one.choice == FAVOURITE}
        # Photos that nobody has seen as they are now, next to a favourite of this group.
        self.unseen = {
            one.id
            for one in in_it
            if one.choice is None
            or (
                one.choice == OTHER
                and favourites
                and (one.has_new_files or one.beside not in favourites)
            )
        }
        self.state = state_of(in_it, self.unseen, are_some_kept=len(in_it) < len(self.members))
        counted = self.members if self.state is State.KEPT else in_it
        self.photos = len(counted)
        self.files = sum(one.files for one in counted)
        self.size = sum(one.size for one in counted)
        self.uploads = sum(one.uploads for one in counted)
        self.cover = max(counted, key=lambda one: (one.choice == FAVOURITE, one.pixels, -one.id))

    @property
    def place(self) -> tuple[int, timedelta, int]:
        """In lists: the most files first, then the newest. Those without a date come last."""
        taken_at = self.cover.taken_at or datetime.min
        return -self.files, datetime.max - taken_at, -self.cover.id


def state_of(in_it: Collection[Member], unseen: Collection[int], are_some_kept: bool) -> State:
    """From the photos that are not kept."""
    if are_some_kept and sum(one.files for one in in_it) <= 1:
        return State.KEPT
    favourites = [one for one in in_it if one.choice == FAVOURITE]
    if len(favourites) != 1 or unseen:
        return State.OPEN
    [favourite] = favourites
    if favourite.has_lost_its_file or favourite.has_new_files:
        return State.OPEN
    return State.DECIDED


def find_groups(session: Session) -> list[Group]:
    """All groups, in the order of the lists."""
    members = [Member(*row) for row in session.execute(MEMBERS)]
    groups = (Group(some) for some in put_together(members) if sum(one.files for one in some) > 1)
    return sorted(groups, key=lambda group: group.place)


def put_together(members: Iterable[Member]) -> Collection[list[Member]]:
    """By the label, and copies of one picture even if the scanner has not labelled them yet."""
    leads_to: dict[Hashable, Hashable] = {}

    def first(one: Hashable) -> Hashable:
        while (following := leads_to.setdefault(one, one)) != one:
            leads_to[one] = leads_to[following]
            one = following
        return one

    members = list(members)
    for one in members:
        if one.label is not None:
            # A label can be the number of a photo that is somewhere else, so they are kept apart.
            leads_to[first(("label", one.label))] = first(one.picture)
    together: dict[Hashable, list[Member]] = {}
    for one in members:
        together.setdefault(first(one.picture), []).append(one)
    return together.values()


def group_of(groups: Iterable[Group], photo_id: int) -> Group:
    for group in groups:
        if any(one.id == photo_id for one in group.members):
            return group
    raise NotInGroup


def next_open(groups: Iterable[Group], group: Group) -> int | None:
    """The cover of the open group after this one, which starts again at the end."""
    others = [one for one in groups if one.state is State.OPEN and one is not group]
    if not others:
        return None
    after = bisect_right(others, group.place, key=lambda one: one.place)
    return others[after % len(others)].cover.id


def one_before(groups: list[Group], group: Group) -> int | None:
    """The cover of the group before this one, also if it is decided, for going back to it."""
    place = groups.index(group)
    return groups[place - 1].cover.id if place else None


# Files


class StoredFile(NamedTuple):
    id: int
    photo_id: int
    path: str
    uploaded: bool
    size: int
    width: int
    height: int
    taken_at: datetime | None


def files_of(session: Session, photo_ids: Collection[int]) -> dict[int, list[StoredFile]]:
    """The files of these photos that are there."""
    # Joined as a table, because searching a long list for each file takes many seconds.
    wanted = select(func.unnest(cast(list(photo_ids), ARRAY(BigInteger))))
    path = func.concat(literal(f"{UPLOADS}/"), PhotoFile.path)
    rows = session.execute(
        select(
            *(PhotoFile.id, Photo.id, shown_path(), path, IN_UPLOADS, PhotoFile.size),
            *(Photo.width, Photo.height, Photo.taken_at),
        )
        .join(Source, Source.id == PhotoFile.source_id)
        .join(Photo, Photo.id == PhotoFile.photo_id)
        .where(Photo.id.in_(wanted), PhotoFile.missing_since.is_(None))
        .order_by(PhotoFile.id)
    )
    files: dict[int, list[StoredFile]] = {photo_id: [] for photo_id in photo_ids}
    for number, photo_id, in_folder, in_uploads, uploaded, size, width, height, taken_at in rows:
        shown = in_uploads if uploaded else in_folder
        files[photo_id].append(
            StoredFile(number, photo_id, shown, uploaded, size, width, height, taken_at)
        )
    return files


def report(session: Session, groups: Iterable[Group]) -> list[list[StoredFile]]:
    """The files of these decided groups. The first one of each stays."""
    counted = [
        (group.cover, [one.id for one in group.members if one.choice != KEPT]) for group in groups
    ]
    files = files_of(session, [photo_id for _, photo_ids in counted for photo_id in photo_ids])
    return [
        sorted(
            (file for photo_id in photo_ids for file in files[photo_id]),
            key=lambda file: (
                *(file.id != favourite.stays, file.photo_id != favourite.id),
                *(file.photo_id, file.id),
            ),
        )
        for favourite, photo_ids in counted
    ]


def last_checked(session: Session) -> datetime | None:
    """How old the news about the folders is: the oldest check of one whose files are here."""
    holds_any = (
        select(PhotoFile.id)
        .where(PhotoFile.source_id == Source.id, PhotoFile.missing_since.is_(None))
        .exists()
    )
    return session.scalar(
        select(func.min(Source.checked_at)).where(Source.kind == SourceKind.FOLDER, holds_any)
    )


# What people choose


def choose(
    session: Session, photo_id: int, seen: Collection[int], file_id: int | None, user_id: int
) -> None:
    """Makes this photo the favourite of its group, instead of any earlier one.

    Photos that were not on the screen get no answer, so the group stays open because of them.
    """
    group = lock_group(session, photo_id)
    [photo] = [one for one in group.members if one.id == photo_id]
    if file_id is not None:
        if all(file.id != file_id for file in files_of(session, [photo_id])[photo_id]):
            raise NotItsFile
    else:
        file_id = photo.stays  # the page shows it with a tick, so from now on it is chosen
    if photo.files == 1:
        file_id = None  # nobody had a choice, so it does not matter when the file moves
    others = [
        one for one in group.members if one.choice != KEPT and one.id in seen and one.id != photo_id
    ]
    replaced = [one.id for one in group.everyone if one.choice == FAVOURITE]
    forget(session, replaced)
    store(session, others, OTHER, user_id, favourite_id=photo_id)
    store(session, [photo], FAVOURITE, user_id, photo_file_id=file_id)


def choose_nothing(session: Session, photo_id: int) -> None:
    """This photo is no favourite any more. Kept photos stay kept, and so does what somebody chose
    in another group that has joined this one meanwhile."""
    group = lock_group(session, photo_id)
    if not any(one.id == photo_id and one.choice == FAVOURITE for one in group.members):
        raise NotFavourite
    others = [one.id for one in group.everyone if one.choice == OTHER and one.beside == photo_id]
    forget(session, [photo_id, *others])


def keep(session: Session, photo_id: int, user_id: int) -> None:
    group = lock_group(session, photo_id)
    store(session, [one for one in group.members if one.id == photo_id], KEPT, user_id)


def keep_no_longer(session: Session, photo_id: int) -> None:
    group = lock_group(session, photo_id)
    forget(session, [one.id for one in group.members if one.id == photo_id and one.choice == KEPT])


def keep_all(session: Session, photo_id: int, seen: Collection[int], user_id: int) -> None:
    """All photos of the group that were on the screen."""
    group = lock_group(session, photo_id)
    new = [one for one in group.members if one.id in seen and one.choice != KEPT]
    store(session, new, KEPT, user_id)


def keep_none(session: Session, photo_id: int, seen: Collection[int]) -> None:
    """Takes that back, also only for those on the screen."""
    group = lock_group(session, photo_id)
    forget(session, [one.id for one in group.members if one.id in seen and one.choice == KEPT])


def lock_group(session: Session, photo_id: int) -> Group:
    """As it is now, and stays until this transaction ends."""
    wait_for_other_changes(session)
    return group_of(find_groups(session), photo_id)


def store(
    session: Session,
    photos: Collection[Member],
    choice: LookalikeChoiceKind,
    user_id: int,
    photo_file_id: int | None = None,
    favourite_id: int | None = None,
) -> None:
    if not photos:
        return
    shared = {
        "choice": choice,
        "photo_file_id": photo_file_id,
        "favourite_id": favourite_id,
        "user_id": user_id,
    }
    rows = insert(LookalikeChoice).values(
        [
            {"photo_id": one.id, "files": one.files, "chosen_at": func.now(), **shared}
            for one in photos
        ]
    )
    session.execute(
        rows.on_conflict_do_update(
            index_elements=[LookalikeChoice.photo_id],
            set_={name: rows.excluded[name] for name in ("files", "chosen_at", *shared)},
        )
    )


def forget(session: Session, photo_ids: Collection[int]) -> None:
    session.execute(delete(LookalikeChoice).where(LookalikeChoice.photo_id.in_(photo_ids)))


# When files move


def follow_moved_files(
    session: Session, source_id: int, missing: Collection[int], new: Collection[str]
) -> None:
    """For the check of a folder: a file that somebody chose can have a new name or place.

    Only when it is certain which one it is now. Otherwise the group is open again.
    """
    session.execute(
        text("""
            UPDATE lookalike_choices c SET photo_file_id = moved.id FROM (
                SELECT photo_id, min(id) AS id FROM photo_files
                WHERE source_id = :source AND path = ANY(:new) AND photo_id IS NOT NULL
                GROUP BY photo_id HAVING count(*) = 1
            ) AS moved WHERE c.photo_id = moved.photo_id AND c.photo_file_id = ANY(:missing)
        """),
        {"source": source_id, "new": list(new), "missing": list(missing)},
    )
