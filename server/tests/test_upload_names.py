"""A12: uploads are called after the date of the photo, and no file ever takes the place of another.

What happens to them in a backup is here, too."""

import errno
import hashlib
import io
import os
import re
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from pathlib import Path

import pytest
from conftest import Databases
from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from sqlalchemy import Engine, text
from test_backup import PASSWORD, client_of, contents, create, files, restore
from test_uploads import count, run, stored_files, upload

from face import apart, backup, uploads
from face.photos import SkippedPhoto
from face.scanner import tidy
from face.storage import Storage, safe_name
from face.update_database import update
from face.upload_names import key, numbered, wish

NOON = "2026:03:12 11:22:33"
NOW = datetime(2026, 5, 6, 7, 8)


def photo(number: int = 0, taken: str | None = NOON, format: str = "JPEG") -> bytes:
    exif = Image.Exif()
    if taken:
        exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = taken
    file = io.BytesIO()
    Image.new("RGB", (32, 16), (number * 9 % 256, number // 28, 0)).save(
        file, format, exif=exif.tobytes()
    )
    return file.getvalue()


def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "storage")


@pytest.fixture
def owner(engine: Engine, storage: Storage) -> Iterator[TestClient]:
    with client_of(engine, storage) as client:
        client.post("/api/setup", json={"name": "Owner", "password": PASSWORD})
        yield client


def held(storage: Storage) -> dict[str, bytes]:
    """All files below the uploads."""
    return {
        name.removeprefix("uploads/"): (storage.root / name).read_bytes()
        for name in stored_files(storage)
        if name.startswith("uploads/")
    }


def listed(engine: Engine) -> dict[str, bytes]:
    """What the library believes to be there."""
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT path, content_hash FROM uploads JOIN photo_files ON id = photo_file_id")
        )
        return {path: content_hash for path, content_hash in rows}


def is_consistent(engine: Engine, storage: Storage) -> bool:
    return listed(engine) == {path: sha(data) for path, data in held(storage).items()}


def add_old(engine: Engine, storage: Storage, data: bytes, name: str = "old.jpg") -> int:
    """An upload as version 1 stored it, after the database was updated."""
    path = f"{sha(data).hex()}/{name}"
    file = storage.upload(path)
    file.parent.mkdir(parents=True)
    file.write_bytes(data)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO sources (kind, name) VALUES ('uploads', 'uploads')"
                " ON CONFLICT DO NOTHING"
            )
        )
        number = connection.scalar(
            text(
                "INSERT INTO photo_files (source_id, path, size, modified_ns)"
                " SELECT id, :path, :size, :time FROM sources WHERE name = 'uploads' RETURNING id"
            ),
            {"path": path, "size": len(data), "time": file.stat().st_mtime_ns},
        )
        connection.execute(
            text("INSERT INTO uploads VALUES (:id, :hash, :name)"),
            {"id": number, "hash": sha(data), "name": name},
        )
        connection.execute(
            text("INSERT INTO scan_jobs (photo_file_id, state) VALUES (:id, 'waiting')"),
            {"id": number},
        )
        connection.execute(
            text("INSERT INTO uploaders (photo_file_id, user_id) SELECT :id, id FROM users"),
            {"id": number},
        )
    assert number
    return number


# Names


@pytest.mark.parametrize(
    ("name", "taken_at", "path"),
    [
        ("IMG_1.JPG", datetime(2026, 3, 12, 11, 22, 59), "2026/03/202603121122.jpg"),
        ("a.b.HEIC", datetime(1, 1, 1), "0001/01/000101010000.heic"),
        ("a.jpg", datetime(9999, 12, 31, 23, 59, 59), "9999/12/999912312359.jpg"),
        ("Zażółć 1.JPG", None, "2026/05/Zażółć 1.jpg"),
        ("Z\u0307.jpg", None, "2026/05/\u017b.jpg"),
        ('a:b*c?"d<e>|.png', None, "2026/05/a_b_c__d_e__.png"),
        ("../../../etc/passwd.jpg", None, "2026/05/passwd.jpg"),
        ("..\\..\\a.jpg", None, "2026/05/a.jpg"),
        ("a . .jpg", None, "2026/05/a.jpg"),
        (". . .jpg", None, "2026/05/photo.jpg"),
        ("x" * 900 + ".jpg", None, "2026/05/" + "x" * 200 + ".jpg"),
        ("\u0958" * 300 + ".jpg", None, "2026/05/" + "\u0915\u093c" * 33 + ".jpg"),
    ],
)
def test_the_path_of_an_upload(name: str, taken_at: datetime | None, path: str):
    found = wish(safe_name(name), taken_at, NOW).path
    assert found == path
    assert backup.NAMES.fullmatch(f"uploads/{found}")


def test_names_are_numbered_before_the_ending():
    names = numbered("2026/05/a.b.jpg")
    assert [next(names) for _ in range(3)] == [f"2026/05/a.b{n}.jpg" for n in ("", "-2", "-3")]


def test_names_that_some_disks_take_for_one():
    assert key("2026/05/IMG.jpg") == key("2026/05/img.JPG")
    assert key("Zażółć.jpg") == key("ZAŻO\u0301ŁC\u0301.jpg")
    assert key("a.jpg") != key("b.jpg")


# Uploading


def test_an_upload_is_called_after_its_date_and_keeps_its_own_name_in_the_app(
    owner: TestClient, engine: Engine, storage: Storage
):
    data = photo()
    number = upload(owner, data, "My Holiday.JPG").json()["id"]
    assert held(storage) == {"2026/03/202603121122.jpg": data}
    [found] = owner.get("/api/uploads").json()["uploads"]
    assert found["name"] == "My Holiday.JPG"

    run(engine, "INSERT INTO photos (content_hash, width, height) VALUES (:h, 1, 1)", h=sha(data))
    run(engine, "UPDATE photo_files SET photo_id = 1 WHERE id = :id", id=number)
    [file] = owner.get("/api/photos/1").json()["files"]
    assert file == {"name": "My Holiday.JPG", "folder": None, "missing": False}
    original = owner.get("/api/photos/1/original")
    assert original.content == data
    assert "My%20Holiday.JPG" in original.headers["content-disposition"]


@pytest.mark.parametrize("taken", ["0001:01:01 00:00:00", "9999:12:31 23:59:59"])
def test_odd_dates(owner: TestClient, engine: Engine, storage: Storage, taken: str):
    assert upload(owner, photo(taken=taken)).status_code == 201
    digits = re.sub(r"\D", "", taken)
    assert list(held(storage)) == [f"{digits[:4]}/{digits[4:6]}/{digits[:12]}.jpg"]
    assert is_consistent(engine, storage)


@pytest.mark.parametrize("taken", ["0000:00:00 00:00:00", "2026:02:30 10:00:00", "../../../../x"])
def test_what_is_no_date_counts_as_none(owner: TestClient, storage: Storage, taken: str):
    assert upload(owner, photo(taken=taken), "IMG.JPG").status_code == 201
    assert list(held(storage)) == [f"{datetime.now():%Y/%m}/IMG.jpg"]


@pytest.mark.parametrize(
    "said",
    [
        '"../../x"',
        '"2026-03-12T11:22:00Z"',
        "1700000000",
        '"1700000000"',
        '"10000-01-01T00:00:00"',
        "[]",
    ],
)
def test_the_date_from_the_other_process_is_checked(said: str):
    with pytest.raises(SkippedPhoto):
        apart.understand(b'{"taken_at": ' + said.encode() + b"}\n")


def test_many_photos_of_one_minute_at_once(owner: TestClient, engine: Engine, storage: Storage):
    data = [photo(number) for number in range(1, 25)]
    with ThreadPoolExecutor(12) as pool:
        codes = [answer.status_code for answer in pool.map(partial(upload, owner), data)]
    assert codes == [201] * len(data)
    numbers = ["", *(f"-{number}" for number in range(2, len(data) + 1))]
    assert set(held(storage)) == {f"2026/03/202603121122{n}.jpg" for n in numbers}
    assert sorted(held(storage).values()) == sorted(data)
    assert is_consistent(engine, storage)
    assert count(engine, "unfinished_deletions") == 0


def test_many_uploads_get_their_place_at_once(engine: Engine, storage: Storage, owner: TestClient):
    """Without the check in between, which lets only one through at a time. Some are the same."""
    storage.incoming.mkdir(parents=True)
    taken = datetime(2026, 3, 12, 11, 22)
    start = threading.Barrier(8)

    def keep(number: int) -> bool:
        data = photo(number // 2)
        arrived = storage.incoming / str(number)
        arrived.write_bytes(data)
        if number < 8:
            start.wait(20)
        found = uploads.keep(engine, storage, arrived, "a.jpg", sha(data), taken, 1)
        uploads.discard(arrived)
        return found.already_there

    with ThreadPoolExecutor(8) as pool:
        there = list(pool.map(keep, range(24)))
    assert sum(there) == 12
    assert len(held(storage)) == 12
    assert is_consistent(engine, storage)
    assert count(engine, "unfinished_deletions") == 0


def test_two_kinds_of_photo_from_one_minute(owner: TestClient, storage: Storage):
    upload(owner, photo(1), "a.jpg")
    upload(owner, photo(2, format="PNG"), "a.png")
    assert set(held(storage)) == {"2026/03/202603121122.jpg", "2026/03/202603121122-2.png"}


def test_without_a_date_the_name_stays(owner: TestClient, engine: Engine, storage: Storage):
    for number, name in enumerate(["IMG.jpg", "img.JPG", "IMG-2.jpg", "IMG.png"]):
        assert upload(owner, photo(number, None), name).status_code == 201
    names = ("IMG.jpg", "img-2.jpg", "IMG-2-2.jpg", "IMG.png")
    assert set(held(storage)) == {f"{datetime.now():%Y/%m}/{name}" for name in names}
    assert is_consistent(engine, storage)


@pytest.mark.parametrize("kind", ["file", "folder", "link"])
def test_nothing_that_someone_else_put_there_is_overwritten(
    owner: TestClient, engine: Engine, storage: Storage, kind: str
):
    theirs = storage.upload("2026/03/202603121122.jpg")
    theirs.parent.mkdir(parents=True)
    if kind == "file":
        theirs.write_bytes(photo())  # even the same photo
    elif kind == "folder":
        theirs.mkdir()
    else:
        theirs.symlink_to("nowhere")
    number = upload(owner, photo()).json()["id"]
    assert list(listed(engine)) == ["2026/03/202603121122-2.jpg"]
    assert owner.delete(f"/api/uploads/{number}").status_code == 204
    tidy(engine, storage)
    assert os.path.lexists(theirs)
    assert not storage.upload("2026/03/202603121122-2.jpg").exists()


@pytest.mark.parametrize("links", [True, False])
def test_a_file_that_comes_at_the_last_moment_is_not_overwritten(
    owner: TestClient,
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
    links: bool,
):
    link = os.link
    theirs = storage.upload("2026/03/202603121122.jpg")

    def late(source: Path, target: Path) -> None:
        if target == theirs:
            theirs.write_bytes(b"theirs")
        if not links:
            raise OSError(errno.EOPNOTSUPP, "no links here")
        link(source, target)

    monkeypatch.setattr(os, "link", late)
    assert upload(owner, photo()).status_code == 201
    assert held(storage) == {
        "2026/03/202603121122.jpg": b"theirs",
        "2026/03/202603121122-2.jpg": photo(),
    }
    assert count(engine, "unfinished_deletions") == 0


def test_a_file_in_place_of_a_folder(owner: TestClient, engine: Engine, storage: Storage):
    storage.uploads.mkdir(parents=True)
    storage.upload("2026").write_bytes(b"theirs")
    with pytest.raises(NotADirectoryError):
        upload(owner, photo())
    assert held(storage) == {"2026": b"theirs"}
    assert count(engine, "photo_files") == count(engine, "unfinished_deletions") == 0


# Crashes


class Killed(BaseException):
    pass


@pytest.mark.parametrize("moment", ["before the file", "after the file"])
def test_a_server_that_dies_while_saving_leaves_nothing(
    owner: TestClient,
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
):
    storage.incoming.mkdir(parents=True)
    arrived = storage.incoming / "new"
    arrived.write_bytes(photo())

    def die(*_: object) -> None:
        raise Killed

    def keep() -> uploads.Uploaded:
        return uploads.keep(
            engine, storage, arrived, "a.jpg", sha(photo()), datetime(2026, 1, 2), 1
        )

    with monkeypatch.context() as patch:
        patch.setattr(uploads, "give_up", die)
        if moment == "before the file":
            patch.setattr(Storage, "place", die)
        else:
            patch.setattr(uploads, "add_to_library", die)
        with pytest.raises(Killed):
            keep()
    assert len(held(storage)) == (moment == "after the file")
    tidy(engine, storage)
    assert count(engine, "unfinished_deletions") == 1, "it could still be on its way"
    assert len(held(storage)) == (moment == "after the file")
    run(engine, "UPDATE unfinished_deletions SET not_before = now() - interval '1 second'")
    tidy(engine, storage)
    assert (held(storage), count(engine, "unfinished_deletions")) == ({}, 0)
    assert not keep().already_there
    assert list(held(storage)) == ["2026/01/202601020000.jpg"]


def test_an_error_while_saving_leaves_nothing(
    owner: TestClient, engine: Engine, storage: Storage, monkeypatch: pytest.MonkeyPatch
):
    def fail(*_: object, **__: object) -> None:
        raise OSError(errno.ENOSPC, "full")

    with monkeypatch.context() as patch:
        patch.setattr(uploads, "save_file", fail)
        assert upload(owner, photo()).status_code == 507
    assert held(storage) == {}
    assert count(engine, "unfinished_deletions") == count(engine, "photo_files") == 0
    assert upload(owner, photo()).status_code == 201
    assert list(held(storage)) == ["2026/03/202603121122.jpg"]


def test_a_folder_that_disappears_while_saving(
    owner: TestClient, storage: Storage, monkeypatch: pytest.MonkeyPatch
):
    """Because the last photo in it was deleted at that moment."""
    link = os.link
    gone: list[Path] = []

    def late(source: Path, target: Path) -> None:
        if not gone:
            target.parent.rmdir()
            gone.append(target)
        link(source, target)

    monkeypatch.setattr(os, "link", late)
    assert upload(owner, photo()).status_code == 201
    assert len(held(storage)) == 1


# Deleting


def test_only_empty_folders_go(owner: TestClient, engine: Engine, storage: Storage):
    first, second, other = (
        upload(owner, photo(number, taken)).json()["id"]
        for number, taken in enumerate([NOON, NOON, "2026:04:01 10:00:00"])
    )
    owner.delete(f"/api/uploads/{first}")
    assert storage.upload("2026/03").is_dir()
    owner.delete(f"/api/uploads/{second}")
    assert [folder.name for folder in storage.upload("2026").iterdir()] == ["04"]
    (storage.upload("2026/04") / "notes.txt").write_text("someone else's")
    owner.delete(f"/api/uploads/{other}")
    assert list(held(storage)) == ["2026/04/notes.txt"]
    (storage.upload("2026/04") / "notes.txt").unlink()
    last = upload(owner, photo()).json()["id"]
    owner.delete(f"/api/uploads/{last}")
    assert storage.uploads.is_dir()


def test_the_same_photo_right_after_deleting_it(
    owner: TestClient, engine: Engine, storage: Storage, monkeypatch: pytest.MonkeyPatch
):
    def later(*_: object) -> bool:
        return False

    number = upload(owner, photo()).json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(uploads, "finish_deletion", later)
        assert owner.delete(f"/api/uploads/{number}").status_code == 202
    assert count(engine, "unfinished_deletions") == 1
    assert upload(owner, photo()).status_code == 201
    assert list(held(storage)) == ["2026/03/202603121122.jpg"], "the old name is free again"
    tidy(engine, storage)
    assert is_consistent(engine, storage)


def test_a_late_deletion_never_hits_another_photo(
    owner: TestClient, engine: Engine, storage: Storage, monkeypatch: pytest.MonkeyPatch
):
    """The old name stays taken until the deletion is done, even if the file is gone already."""

    def later(*_: object) -> bool:
        return False

    number = upload(owner, photo(1)).json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(uploads, "finish_deletion", later)
        owner.delete(f"/api/uploads/{number}")
    storage.upload("2026/03/202603121122.jpg").unlink()
    upload(owner, photo(2))
    assert list(listed(engine)) == ["2026/03/202603121122-2.jpg"]
    storage.upload("2026/03/202603121122.jpg").write_bytes(b"someone else's")
    tidy(engine, storage)
    assert held(storage) == {
        "2026/03/202603121122.jpg": b"someone else's",
        "2026/03/202603121122-2.jpg": photo(2),
    }
    assert count(engine, "unfinished_deletions") == 0


def test_deleting_works_after_the_disk_changed_the_time_or_the_content(
    owner: TestClient, storage: Storage
):
    path = storage.upload("2026/03/202603121122.jpg")
    number = upload(owner, photo()).json()["id"]
    os.utime(path, ns=(1, 1))
    owner.delete(f"/api/uploads/{number}")
    assert held(storage) == {}, "a new time, but the same photo"

    number = upload(owner, photo()).json()["id"]
    times = path.stat().st_mtime_ns
    path.write_bytes(b"x" * len(photo()))
    os.utime(path, ns=(times, times))
    owner.delete(f"/api/uploads/{number}")
    assert held(storage) == {}, "damaged"


# Uploads from version 1


def test_old_uploads_stay_where_they_are(owner: TestClient, engine: Engine, storage: Storage):
    old = add_old(engine, storage, photo(1))
    assert upload(owner, photo(1)).json() == {"id": old, "already_there": True}
    upload(owner, photo(2))
    assert set(held(storage)) == {f"{sha(photo(1)).hex()}/old.jpg", "2026/03/202603121122.jpg"}
    assert owner.delete(f"/api/uploads/{old}").status_code == 204
    assert list(held(storage)) == ["2026/03/202603121122.jpg"]
    assert not storage.upload(sha(photo(1)).hex()).exists()
    assert upload(owner, photo(1)).status_code == 201
    assert is_consistent(engine, storage)


def version_1(databases: Databases, storage: Storage, *photos: bytes) -> Engine:
    """A library that was made before uploads got new names. The last photo waits to be deleted."""
    engine = databases.create()
    update(engine, to="0011")
    run(engine, "INSERT INTO users (name, password_hash, role) VALUES ('Owner', 'x', 'owner')")
    run(engine, "INSERT INTO sources (kind, name) VALUES ('uploads', 'uploads')")
    for data in photos:
        path = f"{sha(data).hex()}/Old {len(data)}.JPG"
        file = storage.upload(path)
        file.parent.mkdir(parents=True)
        file.write_bytes(data)
        if data == photos[-1]:
            run(engine, "INSERT INTO unfinished_deletions VALUES (:hash)", hash=sha(data))
            continue
        run(
            engine,
            "INSERT INTO photo_files (source_id, path, size, modified_ns)"
            " VALUES (1, :path, :size, :time)",
            **{"path": path, "size": len(data), "time": file.stat().st_mtime_ns},
        )
    return engine


def test_the_update_moves_no_file_and_forgets_no_deletion(databases: Databases, storage: Storage):
    engine = version_1(databases, storage, photo(1), photo(2))
    before = held(storage)
    update(engine)
    assert held(storage) == before
    tidy(engine, storage)
    assert list(held(storage).values()) == [photo(1)]
    assert is_consistent(engine, storage)
    with engine.connect() as connection:
        name = connection.scalar(text("SELECT name FROM uploads"))
    assert name == f"Old {len(photo(1))}.JPG"


# Backups


def test_a_backup_from_version_1_brings_its_uploads_back(
    databases: Databases, storage: Storage, owner: TestClient, engine: Engine, tmp_path: Path
):
    other = Storage(tmp_path / "other")
    data = create(version_1(databases, other, photo(1), photo(2), photo(3)), other)
    upload(owner, photo(4))
    add_old(engine, storage, photo(5))
    restore(engine, storage, data, replace=True)
    assert set(held(storage).values()) == {photo(1), photo(2)}
    assert set(held(storage)) < set(held(other)), "at the same places as before"
    assert is_consistent(engine, storage)


def test_a_backup_holds_both_kinds(
    owner: TestClient, engine: Engine, storage: Storage, empty_database: Engine, tmp_path: Path
):
    add_old(engine, storage, photo(1))
    upload(owner, photo(2))
    upload(owner, photo(3), "b.jpg")
    data = create(engine, storage)
    _, found = backup.read(io.BytesIO(data))
    assert (found.missing, found.damaged) == (0, 0)
    other = Storage(tmp_path / "other")
    restore(empty_database, other, data)
    assert files(other) == files(storage)
    assert contents(empty_database)["uploads"] == contents(engine)["uploads"]
    assert is_consistent(empty_database, other)


def test_a_damaged_upload_is_noticed(owner: TestClient, engine: Engine, storage: Storage):
    upload(owner, photo())
    storage.upload("2026/03/202603121122.jpg").write_bytes(b"broken")
    _, found = backup.read(io.BytesIO(create(engine, storage)))
    assert found.damaged == 1


@pytest.fixture
def clash(owner: TestClient, engine: Engine, storage: Storage) -> bytes:
    """A backup, and a library that holds other photos at the same paths."""
    for number in (1, 2, 3):
        upload(owner, photo(number))
    data = create(engine, storage)
    for found in owner.get("/api/uploads").json()["uploads"]:
        owner.delete(f"/api/uploads/{found['id']}")
    for number in (7, 2, 8):
        upload(owner, photo(number))
    return data


def test_restoring_where_other_photos_have_the_same_paths(
    clash: bytes, engine: Engine, storage: Storage
):
    theirs = storage.upload("2026/03/202603121122-4.jpg")
    theirs.write_bytes(b"someone else's")
    restore(engine, storage, clash, replace=True)
    found = held(storage)
    assert found.pop("2026/03/202603121122-4.jpg") == b"someone else's"
    assert found == {
        "2026/03/202603121122-5.jpg": photo(1),
        "2026/03/202603121122-2.jpg": photo(2),
        "2026/03/202603121122-6.jpg": photo(3),
    }
    assert listed(engine) == {path: sha(data) for path, data in found.items()}
    assert count(engine, "unfinished_deletions") == 0


@pytest.mark.parametrize("placed", [0, 1, 2, 3])
def test_a_restore_that_fails_halfway_leaves_the_old_photos_at_the_same_paths(
    clash: bytes,
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
    placed: int,
):
    before = (contents(engine), held(storage))
    real, left = backup.place_upload, [placed]

    def place(*arguments: object) -> None:
        if not left[0]:
            raise OSError("no more space")
        left[0] -= 1
        real(*arguments)  # pyright: ignore[reportArgumentType]

    def fail(*_: object) -> None:
        raise OSError("no more space")

    monkeypatch.setattr(backup, "place_upload", place)
    monkeypatch.setattr(backup, "note_old_uploads", fail)
    with pytest.raises(OSError, match="no more space"):
        restore(engine, storage, clash, replace=True)
    monkeypatch.undo()
    assert (contents(engine), held(storage)) == before
    assert is_consistent(engine, storage)
    restore(engine, storage, clash, replace=True)
    assert set(held(storage).values()) == {photo(1), photo(2), photo(3)}


def test_old_photos_at_the_same_paths_go_even_if_the_restore_is_killed_at_the_end(
    clash: bytes, engine: Engine, storage: Storage, monkeypatch: pytest.MonkeyPatch
):
    def die(*_: object) -> None:
        raise Killed

    monkeypatch.setattr(backup, "remove_unused", die)
    with pytest.raises(Killed):
        restore(engine, storage, clash, replace=True)
    monkeypatch.undo()
    assert len(held(storage)) == 5
    tidy(engine, storage)
    assert set(held(storage).values()) == {photo(1), photo(2), photo(3)}
    assert is_consistent(engine, storage)


def test_files_that_no_library_knows_survive_a_restore(
    owner: TestClient, engine: Engine, storage: Storage
):
    """After a lost database, they can be the only copies."""
    upload(owner, photo(1))
    data = create(engine, storage)
    lost = storage.upload("2026/04/unknown.jpg")
    lost.parent.mkdir(parents=True)
    lost.write_bytes(photo(2))
    restore(engine, storage, data, replace=True)
    assert set(held(storage)) == {"2026/03/202603121122.jpg", "2026/04/unknown.jpg"}


def test_a_restore_also_finishes_older_deletions(
    engine: Engine, storage: Storage, owner: TestClient
):
    """What was still to be deleted before a restore is not forgotten either."""
    upload(owner, photo(1))
    data = create(engine, storage)
    late = storage.upload("2026/01/202601011200.jpg")
    late.parent.mkdir(parents=True)
    late.write_bytes(photo(2))
    run(
        engine,
        "INSERT INTO unfinished_deletions (path, content_hash) VALUES (:path, :hash)",
        **{"path": "2026/01/202601011200.jpg", "hash": sha(photo(2))},
    )
    restore(engine, storage, data, replace=True)
    assert list(held(storage).values()) == [photo(1)]
