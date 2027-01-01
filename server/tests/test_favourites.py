"""G2 to G8: groups of photos that look alike, what people choose in them, and the report. P5."""

import csv
import io
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import settings_for
from family import join, make_owner
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from face import backup, copies, folder
from face.app import create_app
from face.folders import PhotoFolders
from face.library import remove_gone_photos
from face.storage import Storage

FOLDER, UPLOADS = 1, 2


class Library:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.run(
            "INSERT INTO sources (kind, name) VALUES ('folder', 'photos'), ('uploads', 'uploads')"
        )
        self.app = create_app(settings_for(engine.url.render_as_string(hide_password=False)))
        self.owner = make_owner(self.app)

    def run(self, statement: str, **values: object) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(statement), values)

    def ask(self, question: str, **values: object) -> list[Any]:
        with self.engine.connect() as connection:
            return list(connection.execute(text(question), values))

    def add(
        self,
        *paths: str,
        group: int | None = None,
        width: int = 400,
        taken_at: str | None = None,
        copy_of: int | None = None,
        size: int = 10,
        source: int = FOLDER,
    ) -> int:
        """A photo that was scanned and compared, with files of these names."""
        [(photo,)] = self.write(
            "INSERT INTO photos (content_hash, width, height, taken_at, copy_of) VALUES"
            " (sha256(gen_random_uuid()::text::bytea), :width, 300, CAST(:taken_at AS timestamp),"
            " :copy_of) RETURNING id",
            width=width,
            taken_at=taken_at,
            copy_of=copy_of,
        )
        self.label(photo, group)
        for path in paths or (f"{photo}.jpg",):
            self.add_file(photo, path, source, size)
        return photo

    def write(self, statement: str, **values: object) -> list[Any]:
        with self.engine.begin() as connection:
            return list(connection.execute(text(statement), values))

    def add_file(self, photo: int, path: str, source: int = FOLDER, size: int = 10) -> int:
        [(number,)] = self.write(
            "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns)"
            " VALUES (:source, :photo, :path, :size, 1) RETURNING id",
            source=source,
            photo=photo,
            path=path,
            size=size,
        )
        return number

    def label(self, photo: int, group: int | None) -> None:
        """As the scanner does it."""
        self.run(
            "INSERT INTO lookalikes (photo_id, compared_with, group_id) VALUES (:p, '1', :g)"
            " ON CONFLICT (photo_id) DO UPDATE SET group_id = :g",
            p=photo,
            g=group,
        )

    def burst(self, count: int = 3, group: int = 1) -> list[int]:
        return [self.add(group=group) for _ in range(count)]

    def lose(self, photo: int, is_back: bool = False) -> None:
        since = "NULL" if is_back else "now()"
        self.run(f"UPDATE photo_files SET missing_since = {since} WHERE photo_id = :p", p=photo)

    def files(self, photo: int) -> list[int]:
        rows = self.ask("SELECT id FROM photo_files WHERE photo_id = :p ORDER BY id", p=photo)
        return [row.id for row in rows]

    def choices(self) -> dict[int, str]:
        return {
            row[0]: row[1] for row in self.ask("SELECT photo_id, choice FROM lookalike_choices")
        }

    def get(self, address: str = "") -> Any:
        answer = self.owner.get(f"/api/lookalikes{address}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def group(self, photo: int) -> Any:
        return self.get(f"/{photo}")

    def state(self, photo: int) -> str:
        return self.group(photo)["state"]

    def listed(self, show: str = "open", page: int = 1) -> list[int]:
        return [one["photo_id"] for one in self.get(f"?show={show}&page={page}")["groups"]]

    def staying(self, photo: int) -> list[int]:
        files = [file for one in self.group(photo)["photos"] for file in one["files"]]
        return [file["id"] for file in files if file["stays"]]

    def put(self, address: str, client: TestClient | None = None, **body: object) -> Response:
        return (client or self.owner).put(f"/api/lookalikes/{address}", json=body)

    def choose(self, photo: int, *seen: int, file_id: int | None = None) -> None:
        answer = self.put(f"{photo}/favourite", seen=[photo, *seen], file_id=file_id)
        assert answer.status_code == 204, answer.text

    def keep(self, photo: int) -> None:
        assert self.put(f"{photo}/kept").status_code == 204

    def keep_none(self, photo: int, *seen: int) -> None:
        assert self.put(f"{photo}/all-kept", seen=seen, kept=False).status_code == 204

    def take_back(self, address: str) -> None:
        assert self.owner.delete(f"/api/lookalikes/{address}").status_code == 204

    def rows(self) -> list[list[str]]:
        """Of the CSV file, without its header."""
        data = self.owner.get("/api/lookalikes/report.csv").content.decode("utf-8-sig")
        return list(csv.reader(io.StringIO(data, newline="")))[1:]


@pytest.fixture
def library(engine: Engine) -> Library:
    return Library(engine)


# G2: the list


def test_the_largest_groups_come_first(library: Library):
    old = [library.add(group=10, taken_at="2020-01-01") for _ in range(2)]
    new = [library.add(group=20, taken_at="2024-01-01") for _ in range(2)]
    undated = [library.add(group=30) for _ in range(2)]
    later = [library.add(group=40) for _ in range(2)]
    large = [library.add(group=50) for _ in range(3)]
    library.add()
    assert library.listed() == [large[0], new[0], old[0], later[0], undated[0]]
    page = library.get()
    assert page["groups"][0] == {
        "photo_id": large[0],
        "files": 3,
        "photos": 3,
        "state": "open",
        "size": 30,
        "taken_at": None,
    }
    assert page["groups"][1]["taken_at"] == "2024-01-01T00:00:00"
    del page["groups"]
    assert page == {"open": 5, "decided": 0, "kept": 0, "left": 0, "page": 1, "pages": 1}


def test_a_group_shows_its_favourite_or_its_largest_photo(library: Library):
    small, large, same = (library.add(group=1, width=width) for width in (100, 900, 900))
    assert library.listed() == [large]
    library.choose(small, large, same)
    assert library.listed("decided") == [small]


def test_pages(library: Library):
    for number in range(31):
        library.burst(2, group=number + 1)
    first, second = library.listed(), library.listed(page=2)
    assert (len(first), len(second)) == (30, 1)
    assert len({*first, *second}) == 31
    assert library.listed(page=3) == library.listed(page=2**63 - 1) == []
    assert library.get("?page=3")["pages"] == 2
    assert library.get("?show=kept")["pages"] == 0


def test_photos_that_still_have_to_be_compared_are_counted(library: Library):
    first, second, _ = library.burst(3)
    library.run("DELETE FROM lookalikes WHERE photo_id = :p", p=first)
    library.run("UPDATE lookalikes SET compared_with = NULL WHERE photo_id = :p", p=second)
    library.run(
        "INSERT INTO photos (content_hash, width, height, kind, length_ms, preview_at_ms)"
        " VALUES (sha256('movie'), 1, 1, 'movie', 1, 0)"
    )
    assert library.get()["left"] == 2


# What a group is


def test_one_photo_in_two_places_is_a_group(library: Library):
    photo = library.add("a.jpg", "b.jpg")
    library.add()
    assert library.listed() == [photo]
    assert library.state(photo) == "open"
    library.choose(photo)
    assert library.state(photo) == "decided"
    assert library.staying(photo) == library.files(photo)[:1]


def test_copies_of_one_picture_are_together_before_the_scanner_says_so(library: Library):
    shown = library.add(width=900)
    copy = library.add(copy_of=shown)
    library.run("DELETE FROM lookalikes")
    assert library.listed() == [shown]
    beside = library.add(group=7)
    library.label(copy, 7)
    assert {one["id"] for one in library.group(beside)["photos"]} == {shown, copy, beside}
    library.label(shown, 8)
    other = library.add(group=8)
    assert {one["id"] for one in library.group(other)["photos"]} == {shown, copy, beside, other}


def test_copies_belong_together_even_if_the_one_that_is_shown_is_missing(library: Library):
    shown = library.add(group=7)
    one, other, beside = (
        library.add(copy_of=shown),
        library.add(copy_of=shown),
        library.add(group=7),
    )
    library.lose(shown)
    assert [photo["id"] for photo in library.group(one)["photos"]] == [one, other, beside]
    assert library.owner.get(f"/api/lookalikes/{shown}").status_code == 404


def test_the_number_of_a_group_is_not_that_of_a_photo(library: Library):
    alone = library.add("alone.jpg", "alone too.jpg")
    first, second = library.burst(2, group=alone)
    assert [one["id"] for one in library.group(alone)["photos"]] == [alone]
    assert [one["id"] for one in library.group(first)["photos"]] == [first, second]


def test_movies_and_missing_files_are_left_out(library: Library):
    first, second = library.burst(2)
    library.run(
        "UPDATE photos SET kind = 'movie', length_ms = 1, preview_at_ms = 0 WHERE id = :p", p=first
    )
    library.add_file(first, "the movie again.mp4")
    assert library.listed() == []
    third = library.add(group=1)
    assert [one["id"] for one in library.group(third)["photos"]] == [second, third]
    library.lose(second)
    assert library.listed() == []
    assert library.owner.get(f"/api/lookalikes/{third}").status_code == 404


# G3: one group


def test_everything_about_a_group(library: Library):
    later = library.add("b/later.jpg", group=1, taken_at="2024-01-02", width=900)
    undated = library.add("undated.jpg", group=1)
    early = library.add("early.jpg", group=1, taken_at="2024-01-01")
    upload = library.add_file(early, "2024/01/early.jpg", UPLOADS, size=7)
    library.run(
        'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
        " VALUES (:p, 0, 0, 1, 1, array_fill(0.5::float8, ARRAY[10]), 1)",
        p=early,
    )
    library.choose(early, later)
    library.keep(undated)
    group = library.group(undated)
    photos = group.pop("photos")
    assert group == {
        "photo_id": early,
        "state": "decided",
        "size": 27,
        "previous": None,
        "next": None,
    }
    assert [one["id"] for one in photos] == [early, later, undated]
    assert photos[0] == {
        "id": early,
        "kind": "photo",
        "length_ms": None,
        "taken_at": "2024-01-01T00:00:00",
        "width": 400,
        "height": 300,
        "copies": 0,
        "faces": 1,
        "choice": "favourite",
        "new_files": False,
        "by": "Owner",
        "files": [
            {
                "id": library.files(early)[0],
                "path": "early.jpg",
                "uploaded": False,
                "size": 10,
                "stays": True,
            },
            {
                "id": upload,
                "path": "uploads/2024/01/early.jpg",
                "uploaded": True,
                "size": 7,
                "stays": False,
            },
        ],
    }
    assert [one["choice"] for one in photos] == ["favourite", "other", "kept"]
    assert library.staying(early) == [library.files(early)[0], *library.files(undated)]


def test_the_next_open_group(library: Library):
    first, second, third = (library.burst(size, group=size)[0] for size in (5, 4, 3))
    nexts = [library.group(one)["next"] for one in (first, second, third)]
    assert nexts == [second, third, first]
    library.choose(second, *range(second, second + 4))
    nexts = [library.group(one)["next"] for one in (first, second, third)]
    assert nexts == [third, third, first]
    library.choose(third, *range(third, third + 3))
    assert [library.group(one)["next"] for one in (first, second)] == [None, first]


def test_the_group_before(library: Library):
    first, second, third = (library.burst(size, group=size)[0] for size in (5, 4, 3))
    library.choose(second, *range(second, second + 4))
    before = [library.group(one)["previous"] for one in (first, second, third)]
    assert before == [None, first, second], "also one that is decided"


# G4: one favourite


def test_choosing_a_favourite_and_another_one(library: Library):
    first, second, third = library.burst()
    library.choose(first, second, third)
    assert library.choices() == {first: "favourite", second: "other", third: "other"}
    assert library.state(third) == "decided"
    library.choose(third, first, second)
    assert library.choices() == {first: "other", second: "other", third: "favourite"}
    assert library.owner.delete(f"/api/lookalikes/{first}/favourite").status_code == 409
    library.take_back(f"{third}/favourite")
    assert library.choices() == {}
    assert library.state(first) == "open"


def test_a_photo_that_nobody_saw_keeps_the_group_open(library: Library):
    first, second, new = library.burst()
    library.choose(first, second)
    assert library.choices() == {first: "favourite", second: "other"}
    assert library.state(first) == "open"
    assert library.get("/report")["items"] == []
    library.choose(first, second, new)
    assert library.state(first) == "decided"


def test_an_earlier_favourite_that_nobody_saw_is_replaced_and_waits(library: Library):
    first, second, new = library.burst()
    library.choose(new)
    library.choose(first, second)
    assert library.choices() == {first: "favourite", second: "other"}
    assert library.state(first) == "open"


def test_photos_of_other_groups_are_not_touched(library: Library):
    first, second = library.burst(2)
    others = library.burst(2, group=2)
    library.choose(first, second, *others, 10**12)
    assert library.choices() == {first: "favourite", second: "other"}
    assert library.put(f"{first}/all-kept", seen=others).status_code == 204
    assert library.choices() == {first: "favourite", second: "other"}


def test_which_file_of_the_favourite_stays(library: Library):
    photo = library.add("2024/a.jpg", source=UPLOADS)
    library.add_file(photo, "b.jpg")
    library.add_file(photo, "c.jpg")
    other = library.add("d.jpg", group=1)
    library.label(photo, 1)
    upload, b, c = library.files(photo)
    library.choose(photo, other)
    assert library.staying(photo) == [b], "the first one in a folder, before uploads"
    library.choose(photo, other, file_id=c)
    assert library.staying(photo) == [c]
    library.choose(photo, other)
    assert library.staying(photo) == [c], "a person chose it"
    library.choose(photo, other, file_id=upload)
    assert library.staying(photo) == [upload]
    [item] = library.get("/report")["items"]
    assert [file["id"] for file in item["files"]] == [upload, b, c, *library.files(other)]


def test_only_a_file_of_this_photo_can_stay(library: Library):
    first, second = library.burst(2)
    missing = library.add_file(first, "missing.jpg")
    library.run("UPDATE photo_files SET missing_since = now() WHERE id = :f", f=missing)
    for file_id in (*library.files(second), missing, 10**12):
        answer = library.put(f"{first}/favourite", seen=[first, second], file_id=file_id)
        assert answer.status_code == 422
    assert library.choices() == {}


# G5: keeping more


def test_kept_photos_leave_the_group(library: Library):
    first, second, third = library.burst()
    library.choose(first, second, third)
    library.keep(third)
    assert library.state(first) == "decided"
    [group] = library.get("?show=decided")["groups"]
    assert (group["files"], group["photos"], group["size"]) == (2, 2, 20)
    assert len(library.group(first)["photos"]) == 3
    assert library.get("/report")["files"] == 2
    library.keep(second)
    assert library.state(first) == "kept"
    [group] = library.get("?show=kept")["groups"]
    assert (group["photo_id"], group["files"], group["photos"]) == (first, 3, 3)
    assert library.get("/report")["files"] == 0

    library.take_back(f"{second}/kept")
    assert library.state(first) == "open", "nobody has compared it with the favourite"
    library.choose(first, second)
    assert library.choices() == {first: "favourite", second: "other", third: "kept"}
    library.take_back(f"{first}/favourite")
    assert library.choices() == {third: "kept"}


def test_taking_back_what_is_not_kept_changes_nothing(library: Library):
    first, second = library.burst(2)
    library.choose(first, second)
    library.take_back(f"{first}/kept")
    library.keep_none(second, first)
    assert library.state(first) == "decided"


def test_keeping_the_favourite_opens_the_group_again(library: Library):
    first, second, third = library.burst()
    library.choose(first, second, third)
    library.keep(first)
    assert library.choices() == {first: "kept", second: "other", third: "other"}
    assert library.state(first) == "open"
    assert library.listed() == [second], "a kept photo does not stand for the group"


def test_a_kept_photo_can_become_the_favourite(library: Library):
    first, second, third = library.burst()
    library.keep(first)
    library.choose(first, second, third)
    assert library.choices() == {first: "favourite", second: "other", third: "other"}


def test_keeping_all_that_somebody_saw(library: Library):
    first, second, new = library.burst()
    library.choose(first, second)
    assert library.put(f"{first}/all-kept", seen=[first, second]).status_code == 204
    assert library.choices() == {first: "kept", second: "kept"}
    assert library.state(new) == "kept", "only one file is left"
    library.add_file(new, "again.jpg")
    assert library.state(new) == "open"
    library.keep_none(new, first, new)
    assert library.choices() == {second: "kept"}, "nobody saw the second one"
    library.keep_none(new, first, second)
    assert library.choices() == {}


def test_all_files_of_a_kept_photo_stay(library: Library):
    photo = library.add("a.jpg", "b.jpg")
    library.keep(photo)
    assert library.state(photo) == "kept"
    assert library.staying(photo) == library.files(photo)


# G6 and P5: the software changes no choice


def test_a_new_photo_opens_the_group_and_changes_no_choice(library: Library):
    first, second = library.burst(2)
    library.choose(first, second)
    library.add(group=1)
    assert library.state(first) == "open"
    assert library.choices() == {first: "favourite", second: "other"}


def test_two_groups_with_favourites_that_join_are_open(library: Library):
    first, second = library.burst(2), library.burst(2, group=2)
    library.choose(*first)
    library.choose(*second)
    assert len(library.listed("decided")) == 2
    library.run("UPDATE lookalikes SET group_id = 1")
    assert (library.listed("decided"), library.listed()) == ([], [first[0]])
    library.run("UPDATE lookalikes SET group_id = 2 WHERE photo_id = ANY(:p)", p=second)
    assert len(library.listed("decided")) == 2
    library.run("DELETE FROM lookalikes")
    assert library.get()["decided"] == 0
    for photo in (*first, *second):
        library.label(photo, 1 if photo in first else 2)
    assert len(library.listed("decided")) == 2


def test_a_missing_favourite_opens_the_group_until_it_is_back(library: Library):
    first, second, third = library.burst()
    library.choose(first, second, third)
    library.lose(first)
    assert library.state(second) == "open"
    assert library.get("/report")["files"] == 0
    library.lose(first, is_back=True)
    assert library.state(second) == "decided"
    library.lose(first)
    library.choose(second, third)
    library.lose(first, is_back=True)
    assert library.state(second) == "open", "somebody has to compare the two"


def test_a_missing_chosen_file_is_never_replaced_by_a_guess(library: Library):
    photo = library.add("a.jpg", "b.jpg", "c.jpg")
    _, b, c = library.files(photo)
    library.choose(photo, file_id=b)
    library.run("UPDATE photo_files SET missing_since = now() WHERE id = :f", f=b)
    assert library.state(photo) == "open"
    library.run("UPDATE photo_files SET missing_since = NULL WHERE id = :f", f=b)
    assert (library.state(photo), library.staying(photo)) == ("decided", [b])
    other = library.add()
    library.run("UPDATE photo_files SET photo_id = :p WHERE id = :f", p=other, f=b)
    assert library.state(photo) == "open", "the file holds another photo now"
    library.run("DELETE FROM photo_files WHERE id = :f", f=b)
    assert library.state(photo) == "open", "as after deleting an upload, or forgetting a folder"
    assert library.get("/report")["files"] == 0
    library.choose(photo, file_id=c)
    assert library.state(photo) == "decided"


def test_a_file_that_nobody_saw_opens_the_group_again(library: Library):
    first, second = library.burst(2)
    library.choose(first, second)
    another = library.add_file(first, "for grandma.jpg")
    assert library.state(first) == "open"
    assert library.group(first)["photos"][0]["new_files"] is True
    library.choose(first, second)
    assert library.state(first) == "decided"
    library.add_file(second, "also for her.jpg")
    photos = library.group(first)["photos"]
    assert [one["choice"] for one in photos] == ["favourite", None]
    assert library.state(first) == "open"
    library.choose(first, second)
    library.run("UPDATE photo_files SET missing_since = now() WHERE id = :f", f=another)
    assert library.state(first) == "decided", "fewer files need no answer"


def test_other_means_next_to_this_favourite(library: Library):
    first, second = library.burst(2)
    best, beside = library.burst(2, group=2)
    library.choose(first, second)
    library.choose(best, beside)
    library.lose(best)
    library.label(beside, 1)
    photos = {one["id"]: one["choice"] for one in library.group(first)["photos"]}
    assert photos == {first: "favourite", second: "other", beside: None}
    assert (library.state(first), library.get("/report")["files"]) == ("open", 0)
    library.choose(first, second, beside)
    assert library.state(first) == "decided"


def test_taking_back_a_favourite_leaves_the_choices_of_another_group(library: Library):
    first, second = library.burst(2), library.burst(2, group=2)
    library.choose(*first)
    library.choose(*second)
    library.run("UPDATE lookalikes SET group_id = 1")
    library.take_back(f"{first[0]}/favourite")
    assert library.choices() == {second[0]: "favourite", second[1]: "other"}


def test_choices_after_deleting_a_copy(library: Library):
    """A13 shows another copy then, and each photo keeps its own choice."""
    shown = library.add(group=1, width=900)
    copy, kept, beside = (
        library.add(group=1, copy_of=shown),
        library.add(group=1),
        library.add(group=1),
    )
    library.choose(shown, copy, beside)
    library.keep(kept)
    library.lose(shown)
    with Session(library.engine) as session, session.begin():
        assert len(remove_gone_photos(session, [shown])) == 1
    assert library.ask("SELECT id FROM photos WHERE copy_of IS NOT NULL") == []
    assert library.choices() == {copy: "other", kept: "kept", beside: "other"}
    assert library.state(copy) == "open"


def test_choices_stay_when_copies_are_worked_out_again(library: Library):
    shown = library.add(group=1)
    copy = library.add(group=1, copy_of=shown)
    library.choose(copy, shown)
    with Session(library.engine) as session, session.begin():
        copies.work_out_again(session)
    assert library.choices() == {copy: "favourite", shown: "other"}
    assert library.state(copy) == "decided"


# The same with real files


class Files:
    """A photo folder in which the same photo is stored three times."""

    def __init__(self, library: Library, root: Path) -> None:
        self.library = library
        self.root = root
        for name in "abc":
            (root / name).mkdir(parents=True)
            (root / name / "one.jpg").write_bytes(b"the photo")
        self.check()
        library.run(
            "INSERT INTO photos (content_hash, width, height) VALUES (sha256('the photo'), 9, 9)"
        )
        library.run("UPDATE photo_files SET photo_id = 1")
        library.run("UPDATE scan_jobs SET state = 'done'")

    def check(self) -> None:
        with Session(self.library.engine) as session, session.begin():
            assert folder.request_check(session)
        assert folder.check_if_requested(self.library.engine, self.root)

    def choose(self, path: str) -> None:
        [(number,)] = self.library.ask("SELECT id FROM photo_files WHERE path = :p", p=path)
        self.library.choose(1, file_id=number)

    def staying(self) -> list[str]:
        photos = self.library.group(1)["photos"]
        return [file["path"] for photo in photos for file in photo["files"] if file["stays"]]


@pytest.fixture
def files(library: Library, tmp_path: Path) -> Files:
    return Files(library, tmp_path / "photos")


def test_a_chosen_file_that_gets_another_name_still_stays(library: Library, files: Files):
    files.choose("b/one.jpg")
    (files.root / "b").rename(files.root / "renamed")
    files.check()
    assert library.state(1) == "decided"
    assert files.staying() == ["renamed/one.jpg"]
    assert len(library.files(1)) == 3, "the old name is forgotten"


def test_the_file_that_the_page_has_ticked_still_stays_when_it_moves(
    library: Library, files: Files
):
    library.choose(1)  # without saying which file
    assert files.staying() == ["a/one.jpg"]
    (files.root / "a").rename(files.root / "renamed")
    files.check()
    assert (library.state(1), files.staying()) == ("decided", ["renamed/one.jpg"])


def test_when_several_files_move_people_choose_again(library: Library, files: Files):
    files.choose("b/one.jpg")
    for name in "bc":
        (files.root / name).rename(files.root / f"{name} renamed")
    files.check()
    assert library.state(1) == "open"
    files.choose("c renamed/one.jpg")
    files.check()
    assert (library.state(1), files.staying()) == ("decided", ["c renamed/one.jpg"])
    assert len(library.files(1)) == 3, "the old name is forgotten once nobody needs it"


def test_a_chosen_file_comes_back(library: Library, files: Files):
    files.choose("b/one.jpg")
    (files.root / "b" / "one.jpg").rename(files.root.parent / "away")
    files.check()
    files.check()
    assert library.state(1) == "open"
    (files.root.parent / "away").rename(files.root / "b" / "one.jpg")
    files.check()
    assert (library.state(1), files.staying()) == ("decided", ["b/one.jpg"])


def test_deleting_the_other_files_asks_nothing_again(library: Library, files: Files):
    """What the report is for."""
    beside = library.add("beside.jpg", group=1)
    library.label(1, 1)
    (files.root / "beside.jpg").write_bytes(b"ten bytes!")
    os.utime(files.root / "beside.jpg", ns=(1, 1))  # as the library knows it
    files.choose("b/one.jpg")
    library.choose(1, beside)
    for name in "ac":
        (files.root / name / "one.jpg").unlink()
    files.check()
    (files.root / "b").rename(files.root / "renamed")
    files.check()
    assert (library.state(1), files.staying()) == ("decided", ["renamed/one.jpg"])


def test_a_folder_with_a_chosen_file_can_still_be_forgotten(
    library: Library, files: Files, tmp_path: Path
):
    library.run("INSERT INTO sources (kind, name) VALUES ('folder', 'photos/other')")
    library.add_file(1, "one.jpg", source=3)
    library.add_file(1, "two.jpg", source=3)
    files.choose("b/one.jpg")
    (tmp_path / "nas" / "other").mkdir(parents=True)
    folders = PhotoFolders(several=tmp_path / "nas")
    library.run("UPDATE sources SET check_requested_at = NULL")
    assert folder.forget(library.engine, None, FOLDER, folders) == 0
    assert library.ask("SELECT name FROM sources WHERE id = 1") == []
    assert library.choices() == {1: "favourite"}
    library.label(1, 1)
    assert library.state(1) == "open", "people say which of the others stays"


def test_choices_come_back_with_a_backup(library: Library, empty_database: Engine, tmp_path: Path):
    photo = library.add("a.jpg", "b.jpg", group=1)
    other, kept = library.add(group=1), library.add(group=1)
    library.choose(photo, other, file_id=library.files(photo)[1])
    library.keep(kept)
    question = text("SELECT * FROM lookalike_choices ORDER BY photo_id")
    with library.engine.connect() as connection:
        before = list(connection.execute(question))
    data = io.BytesIO()
    backup.create(library.engine, Storage(tmp_path / "one"), data)
    data.seek(0)
    backup.restore(empty_database, Storage(tmp_path / "two"), data, replace=False)
    with empty_database.connect() as connection:
        assert list(connection.execute(question)) == before
    assert len(before) == 3


# G7 and G8: the report


@pytest.fixture
def decided(library: Library) -> tuple[Library, int, int]:
    favourite = library.add("summer/best.jpg", group=1, size=100, taken_at="2024-01-02 03:04:05")
    upload = library.add_file(favourite, "2024/01/best.jpg", UPLOADS, size=100)
    other, kept = library.add("other.jpg", group=1, size=30), library.add(group=1)
    library.choose(favourite, other, file_id=upload)
    library.keep(kept)
    library.burst(4, group=2)
    return library, favourite, other


def test_the_report(decided: tuple[Library, int, int]):
    library, favourite, other = decided
    library.run("UPDATE sources SET checked_at = '2026-01-01 00:00:00+00' WHERE id = 1")
    library.run(
        "INSERT INTO sources (kind, name, checked_at) VALUES ('folder', 'empty', '2020-01-01')"
    )
    report = library.get("/report")
    checked_at = report.pop("checked_at")
    assert checked_at.startswith("2026-01-01T00:00:00"), "the other folder holds nothing"
    [item] = report.pop("items")
    assert report == {
        "groups": 1,
        "files": 3,
        "others": 2,
        "others_size": 130,
        "uploads": 0,
        "page": 1,
        "pages": 1,
    }
    in_folder, upload = library.files(favourite)
    assert item["photo_id"] == favourite
    assert item["files"][0] == {
        "id": upload,
        "photo_id": favourite,
        "path": "uploads/2024/01/best.jpg",
        "uploaded": True,
        "size": 100,
        "width": 400,
        "height": 300,
        "taken_at": "2024-01-02T03:04:05",
        "favourite": True,
    }
    assert [(file["id"], file["favourite"]) for file in item["files"][1:]] == [
        (in_folder, False),
        (library.files(other)[0], False),
    ]
    library.choose(favourite, other, file_id=in_folder)
    report = library.get("/report")
    assert (report["uploads"], report["others_size"]) == (1, 130)


def test_an_empty_report(library: Library):
    report = library.get("/report")
    assert (report["groups"], report["pages"], report["items"]) == (0, 0, [])
    assert report["checked_at"] is None
    assert library.rows() == []


def test_the_report_has_pages(library: Library):
    for number in range(31):
        library.choose(*library.burst(2, group=number + 1))
    pages = [library.get(f"/report?page={page}") for page in (1, 2, 3)]
    assert [len(page["items"]) for page in pages] == [30, 1, 0]
    assert {page["files"] for page in pages} == {62}
    covers = [item["photo_id"] for page in pages for item in page["items"]]
    assert covers == [*library.listed("decided"), *library.listed("decided", page=2)]
    assert [row[0] for row in library.rows()] == [str(n) for n in range(1, 32) for _ in "ab"]


def test_the_report_as_a_file(decided: tuple[Library, int, int]):
    library, _, _ = decided
    answer = library.owner.get("/api/lookalikes/report.csv")
    assert answer.headers["content-type"] == "text/csv; charset=utf-8"
    assert answer.headers["content-disposition"] == 'attachment; filename="similar-photos.csv"'
    assert answer.headers["cache-control"] == "no-store"
    assert answer.content.decode() == (
        "\ufeffgroup,favourite,path,uploaded,bytes,width,height,taken\r\n"
        "1,yes,uploads/2024/01/best.jpg,yes,100,400,300,2024-01-02 03:04:05\r\n"
        "1,no,summer/best.jpg,no,100,400,300,2024-01-02 03:04:05\r\n"
        "1,no,other.jpg,no,30,400,300,\r\n"
    )


def test_the_file_can_have_semicolons(library: Library):
    first, second = library.burst(2)
    library.run("UPDATE photo_files SET path = 'a;b, c.jpg' WHERE photo_id = :p", p=second)
    assert library.put(f"{first}/favourite", seen=[first, second]).status_code == 204
    answer = library.owner.get("/api/lookalikes/report.csv?separator=semicolon")
    rows = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[0][:3] == ["group", "favourite", "path"]
    assert rows[2][:3] == ["1", "no", "a;b, c.jpg"]
    assert library.owner.get("/api/lookalikes/report.csv?separator=x").status_code == 422


def test_any_name_fits_in_the_file(library: Library):
    names = [
        "Łódź, lato.jpg",
        'the "best".jpg',
        "two\nlines.jpg",
        "家族/写真.jpg",
        "a\r\nb.jpg",
        " a.jpg",
    ]
    formulas = ["=1+1.jpg", "+1.jpg", "-1.jpg", "@a.jpg", "\ta.jpg", "\ra.jpg"]
    library.choose(library.add(*names, *formulas))
    assert [row[2] for row in library.rows()] == [*names, *(f"./{name}" for name in formulas)]
    assert {len(row) for row in library.rows()} == {8}
    shown = [file["path"] for file in library.get("/report")["items"][0]["files"]]
    assert shown == [*names, *formulas], "only the file for a spreadsheet needs that"


@pytest.mark.parametrize("separator", ["comma", "semicolon"])
def test_no_formula_appears_when_the_file_is_split_elsewhere(library: Library, separator: str):
    names = ["a;=1+1;b.jpg", "a,=1+1,b.jpg", "a\t@b.jpg", 'a;"=1+1".jpg', "a\n-1.jpg", ' "=1.jpg']
    library.choose(library.add(*names))
    data = library.owner.get(f"/api/lookalikes/report.csv?separator={separator}").content
    for delimiter in ",;\t":
        lines = data.decode("utf-8-sig").splitlines()
        for reader in (csv.reader(lines, delimiter=delimiter), csv.reader(lines, delimiter="|")):
            for cell in (cell for row in reader for cell in row):
                assert not cell.strip(' "').startswith(("=", "+", "-", "@")), cell


def test_several_folders_come_first_in_a_path(library: Library):
    library.run("UPDATE sources SET name = 'photos/=Anna' WHERE id = 1")
    library.run("INSERT INTO sources (kind, name) VALUES ('folder', 'photos/Tom')")
    photo = library.add("a.jpg")
    library.add_file(photo, "b.jpg", source=3)
    library.add_file(photo, "c.jpg", UPLOADS)
    library.choose(photo)
    paths = ["=Anna/a.jpg", "Tom/b.jpg", "uploads/c.jpg"]
    assert [file["path"] for file in library.group(photo)["photos"][0]["files"]] == paths
    assert [file["path"] for file in library.get("/report")["items"][0]["files"]] == paths
    assert [row[2] for row in library.rows()] == ["./=Anna/a.jpg", *paths[1:]]


# Who may do this (U5), and what others send

READ = ("", "/1", "/report", "/report.csv")
CHANGE = ("favourite", "kept", "all-kept")


def test_the_family_chooses_together(library: Library):
    first, second = library.burst(2)
    number, eve = join(library.app, library.owner, "Eve")
    assert library.put(f"{first}/favourite", eve, seen=[first, second]).status_code == 204
    for address in READ:
        theirs = eve.get(f"/api/lookalikes{address}")
        assert theirs.content == library.owner.get(f"/api/lookalikes{address}").content
    assert [one["by"] for one in library.group(first)["photos"]] == ["Eve", "Eve"]
    assert library.owner.delete(f"/api/accounts/{number}").status_code == 204
    assert [one["by"] for one in library.group(first)["photos"]] == [None, None]
    assert library.state(first) == "decided"
    library.take_back(f"{first}/favourite")


@pytest.mark.parametrize("visitors", [False, True])
def test_visitors_and_strangers_get_nothing(library: Library, visitors: bool):
    first, second = library.burst(2)
    library.choose(first, second)
    library.owner.put("/api/visitors", json={"may_look": visitors})
    stranger = TestClient(library.app)
    answers = [stranger.get(f"/api/lookalikes{address}") for address in READ]
    for name in CHANGE:
        address = f"/api/lookalikes/{first}/{name}"
        answers += [stranger.put(address, json={"seen": [first]}), stranger.delete(address)]
    assert {answer.status_code for answer in answers} == {401}
    assert library.choices() == {first: "favourite", second: "other"}


def test_photos_that_are_in_no_group(library: Library):
    alone = library.add()
    for photo in (alone, 999, 2**63 - 1):
        assert library.owner.get(f"/api/lookalikes/{photo}").status_code == 404
        for name in CHANGE:
            assert library.put(f"{photo}/{name}", seen=[photo]).status_code == 404
            if name != "all-kept":
                address = f"/api/lookalikes/{photo}/{name}"
                assert library.owner.delete(address).status_code == 404
        assert library.put(f"{photo}/all-kept", seen=[photo], kept=False).status_code == 404
    assert library.choices() == {}


@pytest.mark.parametrize("bad", [0, -1, 2**63, 10**30, "one", None, 1.5])
def test_what_no_browser_sends_is_refused(library: Library, bad: object):
    first, _ = library.burst(2)
    assert library.put(f"{first}/favourite", seen=[bad]).status_code == 422
    assert library.put(f"{first}/all-kept", seen=[bad]).status_code == 422
    assert library.put(f"{first}/favourite", seen=bad).status_code == 422
    if bad is not None:
        assert library.put(f"{first}/favourite", seen=[], file_id=bad).status_code == 422
        for address in (f"?page={bad}", f"/report?page={bad}", f"/{bad}"):
            assert library.owner.get(f"/api/lookalikes{address}").status_code == 422
    assert library.owner.get("/api/lookalikes?show=all").status_code == 422
    assert library.put(f"{first}/favourite", seen=[1] * 10_001).status_code == 422
    assert library.put(f"{first}/favourite").status_code == 422
    assert library.choices() == {}


# As large as the library can get


@pytest.fixture
def large(library: Library) -> Iterator[Library]:
    """20,000 photos in groups of four, 25,000 files, and a choice for most of them."""
    for statement in (
        "INSERT INTO photos (content_hash, width, height, taken_at)"
        " SELECT sha256(n::text::bytea), 4000, 3000, timestamp '2020-01-01' + n * interval '1 h'"
        " FROM generate_series(1, 20000) n",
        "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns)"
        " SELECT 1 + n % 2, 1 + n % 20000, 'a folder/' || n || '.jpg', 3000000, 1"
        " FROM generate_series(1, 25000) n",
        "INSERT INTO lookalikes (photo_id, compared_with, group_id)"
        " SELECT id, '1', id / 4 FROM photos",
        "INSERT INTO lookalike_choices (photo_id, choice, favourite_id, files)"
        " SELECT id, CASE id % 4 WHEN 0 THEN 'favourite' ELSE 'other' END,"
        " nullif(id - id % 4, id), 2 FROM photos WHERE id < 16000",
    ):
        library.run(statement)
    yield library


def test_a_large_library_is_quick(large: Library):
    def choose() -> Response:
        return large.put("18000/favourite", seen=[18000, 18001, 18002, 18003])

    def ask(address: str) -> Callable[[], Response]:
        return lambda: large.owner.get(f"/api/lookalikes{address}")

    actions = {
        address or "list": ask(address) for address in ("", "/18000", "/report", "/report.csv")
    }
    for name, action in {**actions, "choose": choose}.items():
        began = time.monotonic()
        answer = action()
        took = time.monotonic() - began
        print(f"{name}: {took:.3f} s")
        assert answer.status_code in {200, 204}
        assert took < 3, name  # a tenth of that, unless the computer is busy
    page = large.get()
    assert page["decided"] > 3900
    assert page["open"] > 900
