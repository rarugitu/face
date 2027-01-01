"""What the web interface asks about photos that look alike, and what people choose there."""

import csv
import io
import re
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from face import favourites
from face.favourites import Group, NotFavourite, NotInGroup, NotItsFile, State
from face.ids import LARGEST_ID, Id
from face.login import CurrentLogin
from face.lookalikes import count_left
from face.tables import Face, LookalikeChoice, LookalikeChoiceKind, Photo, PhotoKind, User

ON_A_PAGE = 30  # groups
MOST_SEEN = 10_000  # photos in one group

Page = Annotated[int, Query(ge=1, le=LARGEST_ID)]
Seen = Annotated[list[Id], Field(max_length=MOST_SEEN)]

COLUMNS = ("group", "favourite", "path", "uploaded", "bytes", "width", "height", "taken")
# What makes a spreadsheet take a text for a formula, and run it. Also inside a path, because some
# spreadsheets split the file at another separator than the one it was written with.
FORMULA = re.compile(r'[\t\r]|[\s"]*[=+\-@]')
FORMULA_INSIDE = re.compile(r'([;,\t\r\n])(?=[\s"]*[=+\-@])')


class GroupSummary(BaseModel):
    photo_id: int  # the favourite, or the largest photo
    files: int  # without those of kept photos, unless all are kept
    photos: int
    state: State
    size: int  # of these files, in bytes
    taken_at: datetime | None  # of the photo above


class GroupPage(BaseModel):
    open: int  # how many groups there are of each kind
    decided: int
    kept: int
    left: int  # photos that still have to be compared
    page: int
    pages: int
    groups: list[GroupSummary]


class GroupFile(BaseModel):
    id: int
    path: str
    uploaded: bool
    size: int
    stays: bool


class GroupPhoto(BaseModel):
    """Starts like the photos in all lists."""

    id: int
    kind: PhotoKind
    length_ms: int | None
    taken_at: datetime | None
    width: int
    height: int
    copies: Literal[0] = 0  # because all of them are here
    faces: int
    choice: LookalikeChoiceKind | None  # empty also if somebody saw it only as it was before
    new_files: bool  # of a favourite: nobody has seen all of its files
    by: str | None  # empty once that account is removed
    files: list[GroupFile]


class GroupDetails(BaseModel):
    photo_id: int
    state: State
    size: int
    previous: int | None  # a photo of the group before this one, whatever its state
    next: int | None  # a photo of the next open group
    photos: list[GroupPhoto]


class ReportedFile(BaseModel):
    id: int
    photo_id: int
    path: str
    uploaded: bool
    size: int
    width: int
    height: int
    taken_at: datetime | None
    favourite: bool


class ReportedGroup(BaseModel):
    photo_id: int
    files: list[ReportedFile]  # the one that stays comes first


class Report(BaseModel):
    groups: int
    files: int
    others: int  # files that do not stay
    others_size: int
    uploads: int  # how many of the others are uploads
    page: int
    pages: int
    checked_at: datetime | None  # when the folders were checked, and the oldest of several
    items: list[ReportedGroup]


class SeenPhotos(BaseModel):
    seen: Seen  # those on the screen


class AllKept(SeenPhotos):
    kept: bool = True  # False takes it back


class Favourite(SeenPhotos):
    file_id: Id | None = None


def count_pages(groups: Sequence[Group]) -> int:
    return -(-len(groups) // ON_A_PAGE)


def on_page(groups: Sequence[Group], page: int) -> Sequence[Group]:
    return groups[(page - 1) * ON_A_PAGE : page * ON_A_PAGE]


def summarize(group: Group) -> GroupSummary:
    return GroupSummary(
        photo_id=group.cover.id,
        files=group.files,
        photos=group.photos,
        state=group.state,
        size=group.size,
        taken_at=group.cover.taken_at,
    )


def describe_photos(session: Session, group: Group) -> list[GroupPhoto]:
    members = {one.id: one for one in group.members}
    files = favourites.files_of(session, members)
    faces = select(func.count()).where(Face.photo_id == Photo.id).correlate(Photo).scalar_subquery()
    rows = session.execute(
        select(Photo, faces, User.shown_name)
        .outerjoin(LookalikeChoice, LookalikeChoice.photo_id == Photo.id)
        .outerjoin(User, User.id == LookalikeChoice.user_id)
        .where(Photo.id.in_(members))
        .order_by(Photo.taken_at.asc().nulls_last(), Photo.id)
    )

    def choice_of(photo: favourites.Member) -> LookalikeChoiceKind | None:
        if photo.choice is None or photo.id in group.unseen:
            return None
        return LookalikeChoiceKind(photo.choice)

    def stays(photo_id: int, file_id: int) -> bool:
        photo = members[photo_id]
        return photo.choice == LookalikeChoiceKind.KEPT or (
            photo.choice == LookalikeChoiceKind.FAVOURITE and photo.stays == file_id
        )

    return [
        GroupPhoto(
            id=photo.id,
            kind=photo.kind,
            length_ms=photo.length_ms,
            taken_at=photo.taken_at,
            width=photo.width,
            height=photo.height,
            faces=count,
            choice=choice_of(members[photo.id]),
            new_files=members[photo.id].choice == LookalikeChoiceKind.FAVOURITE
            and members[photo.id].has_new_files,
            by=name,
            files=[
                GroupFile(
                    id=file.id,
                    path=file.path,
                    uploaded=file.uploaded,
                    size=file.size,
                    stays=stays(photo.id, file.id),
                )
                for file in files[photo.id]
            ],
        )
        for photo, count, name in rows
    ]


def safe_in_spreadsheet(path: str) -> str:
    """The same path, but never a formula."""
    path = FORMULA_INSIDE.sub(r"\1'", path)
    return f"./{path}" if FORMULA.match(path) else path


def as_csv(groups: Sequence[Sequence[favourites.StoredFile]], separator: str) -> bytes:
    """With a mark at the start, without which Excel gets other letters than English ones wrong."""
    output = io.StringIO()
    writer = csv.writer(output, delimiter=separator, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for number, files in enumerate(groups, 1):
        for place, file in enumerate(files):
            writer.writerow(
                (
                    *(number, "no" if place else "yes", safe_in_spreadsheet(file.path)),
                    *("yes" if file.uploaded else "no", file.size, file.width, file.height),
                    file.taken_at.isoformat(" ", "seconds") if file.taken_at else "",
                )
            )
    return output.getvalue().encode("utf-8-sig")


def favourite_routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/lookalikes")
    # Everything in one answer comes from the same moment, even while a scan is running.
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")

    @contextmanager
    def changing() -> Generator[Session]:
        """One transaction. When a choice is refused, nothing of it is stored."""
        try:
            with Session(engine) as session, session.begin():
                yield session
        except NotInGroup:
            raise HTTPException(404, "no such group") from None
        except NotItsFile:
            raise HTTPException(422, "no such file") from None
        except NotFavourite:
            raise HTTPException(409, "not the favourite any more") from None

    def decided(session: Session) -> list[Group]:
        return [one for one in favourites.find_groups(session) if one.state is State.DECIDED]

    @router.get("")
    def list_groups(show: State = State.OPEN, page: Page = 1) -> GroupPage:  # pyright: ignore[reportUnusedFunction]
        with Session(snapshot) as session:
            groups = favourites.find_groups(session)
            left = count_left(session)
        by_state = {state: [one for one in groups if one.state is state] for state in State}
        return GroupPage(
            open=len(by_state[State.OPEN]),
            decided=len(by_state[State.DECIDED]),
            kept=len(by_state[State.KEPT]),
            left=left,
            page=page,
            pages=count_pages(by_state[show]),
            groups=[summarize(one) for one in on_page(by_state[show], page)],
        )

    # Before the routes with the number of a photo, which would take "report" for one.

    @router.get("/report")
    def report(page: Page = 1) -> Report:  # pyright: ignore[reportUnusedFunction]
        with Session(snapshot) as session:
            groups = decided(session)
            shown = on_page(groups, page)
            files = favourites.report(session, shown)
            checked_at = favourites.last_checked(session)
        return Report(
            groups=len(groups),
            files=sum(one.files for one in groups),
            others=sum(one.files - 1 for one in groups),
            others_size=sum(one.size - one.cover.stays_size for one in groups),
            uploads=sum(one.uploads - one.cover.stays_uploaded for one in groups),
            page=page,
            pages=count_pages(groups),
            checked_at=checked_at,
            items=[
                ReportedGroup(
                    photo_id=group.cover.id,
                    files=[
                        ReportedFile(**file._asdict(), favourite=place == 0)
                        for place, file in enumerate(some)
                    ],
                )
                for group, some in zip(shown, files, strict=True)
            ],
        )

    @router.get("/report.csv")
    def report_as_file(  # pyright: ignore[reportUnusedFunction]
        separator: Literal["comma", "semicolon"] = "comma",
    ) -> Response:
        """Excel needs semicolons where people write numbers with a comma, as in Poland."""
        with Session(snapshot) as session:
            files = favourites.report(session, decided(session))
        return Response(
            as_csv(files, ";" if separator == "semicolon" else ","),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="similar-photos.csv"',
                "Cache-Control": "no-store",
            },
        )

    @router.get("/{photo_id}")
    def one_group(photo_id: Id) -> GroupDetails:  # pyright: ignore[reportUnusedFunction]
        with Session(snapshot) as session:
            groups = favourites.find_groups(session)
            try:
                group = favourites.group_of(groups, photo_id)
            except NotInGroup:
                raise HTTPException(404, "no such group") from None
            photos = describe_photos(session, group)
        return GroupDetails(
            photo_id=group.cover.id,
            state=group.state,
            size=group.size,
            previous=favourites.one_before(groups, group),
            next=favourites.next_open(groups, group),
            photos=photos,
        )

    @router.put("/{photo_id}/favourite", status_code=204)
    def choose(photo_id: Id, chosen: Favourite, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        with changing() as session:
            favourites.choose(session, photo_id, set(chosen.seen), chosen.file_id, login.user_id)

    @router.delete("/{photo_id}/favourite", status_code=204)
    def choose_nothing(photo_id: Id) -> None:  # pyright: ignore[reportUnusedFunction]
        with changing() as session:
            favourites.choose_nothing(session, photo_id)

    @router.put("/{photo_id}/kept", status_code=204)
    def keep(photo_id: Id, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        with changing() as session:
            favourites.keep(session, photo_id, login.user_id)

    @router.delete("/{photo_id}/kept", status_code=204)
    def keep_no_longer(photo_id: Id) -> None:  # pyright: ignore[reportUnusedFunction]
        with changing() as session:
            favourites.keep_no_longer(session, photo_id)

    @router.put("/{photo_id}/all-kept", status_code=204)
    def keep_all(photo_id: Id, photos: AllKept, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        with changing() as session:
            if photos.kept:
                favourites.keep_all(session, photo_id, set(photos.seen), login.user_id)
            else:
                favourites.keep_none(session, photo_id, set(photos.seen))

    return router
