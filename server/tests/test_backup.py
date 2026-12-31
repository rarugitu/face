"""R3: a backup brings everything back, or changes nothing. R4: also into a newer version.

deploy/backup-test.sh tests the same with the whole app and the commands people use.
"""

import io
import os
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Databases, settings_for
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from test_update_database import SAMPLES, VERSIONS, contents, load
from test_uploads import count, picture, run, scan, stored_files, upload

from face import backup
from face.app import create_app
from face.backup import LEFT_OUT, Refused
from face.scanner import tidy
from face.storage import Storage
from face.update_database import update

PASSWORD = "a long password"


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "storage")


@pytest.fixture
def other_storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "other")


def client_of(engine: Engine, storage: Storage) -> TestClient:
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    return TestClient(create_app(settings.model_copy(update={"storage_dir": storage.root})))


@pytest.fixture
def owner(engine: Engine, storage: Storage) -> TestClient:
    """The owner of a library with one uploaded photo of Anna."""
    client = client_of(engine, storage)
    client.post("/api/setup", json={"name": "Owner", "password": PASSWORD})
    upload(client, picture("red"), "zażółć 1.jpg")
    scan(engine, storage, picture("red"))
    return client


@pytest.fixture
def packed(owner: TestClient, engine: Engine, storage: Storage) -> bytes:
    return create(engine, storage)


def create(engine: Engine, storage: Storage) -> bytes:
    output = io.BytesIO()
    backup.create(engine, storage, output)
    return output.getvalue()


def restore(engine: Engine, storage: Storage, data: bytes, replace: bool = False) -> None:
    backup.restore(engine, storage, io.BytesIO(data), replace)


def kept(engine: Engine) -> dict[str, list[dict[str, object]]]:
    return {name: rows for name, rows in contents(engine).items() if name not in LEFT_OUT}


def files(storage: Storage) -> dict[str, tuple[bytes, int]]:
    return {
        name: ((storage.root / name).read_bytes(), (storage.root / name).stat().st_mtime_ns)
        for name in stored_files(storage)
    }


def repack(data: bytes, change: Callable[[str, bytes], tuple[str, bytes] | None]) -> bytes:
    """The same backup, with some files changed or left out."""
    output = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(data)) as old,
        tarfile.open(fileobj=output, mode="w") as new,
    ):
        for entry in old:
            file = old.extractfile(entry)
            assert file
            changed = change(entry.name, file.read())
            if changed:
                name, content = changed
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                new.addfile(entry, io.BytesIO(content))
    return output.getvalue()


def replace_in(name: str, old: bytes, new: bytes) -> Callable[[str, bytes], tuple[str, bytes]]:
    def change(found: str, content: bytes) -> tuple[str, bytes]:
        if found == name:
            assert old in content
            content = content.replace(old, new)
        return found, content

    return change


# Backing up and restoring


def test_an_empty_installation_gets_everything_back(
    packed: bytes, engine: Engine, storage: Storage, empty_database: Engine, other_storage: Storage
):
    restore(empty_database, other_storage, packed)
    assert kept(empty_database) == kept(engine)
    assert files(other_storage) == files(storage)
    assert len(files(storage)) == 2  # the upload and its preview

    client = client_of(empty_database, other_storage)
    client.post("/api/login", json={"name": "Owner", "password": PASSWORD})
    [person] = client.get("/api/people").json()["people"]
    assert person["name"] == "Anna"
    assert client.get("/api/photos/1/preview").content == b"preview"
    assert client.get("/api/photos/1/original").content == picture("red")


def test_the_chosen_main_picture_is_in_a_backup(
    owner: TestClient, engine: Engine, storage: Storage, empty_database: Engine
):
    [anna] = owner.get("/api/people").json()["people"]
    address = f"/api/people/{anna['id']}"
    owner.post(f"{address}/faces", json={"faces": [1]})
    chosen = owner.put(f"{address}/picture", json={"face": 1}).json()
    assert chosen["face_chosen"]
    data = create(engine, storage)
    owner.delete(f"{address}/picture")
    restore(engine, storage, data, replace=True)
    owner.post("/api/login", json={"name": "Owner", "password": PASSWORD})
    assert owner.get(address).json() == chosen

    restore(empty_database, storage, data, replace=True)
    assert kept(empty_database)["people"] == kept(engine)["people"]


@pytest.mark.parametrize("version", VERSIONS)
def test_a_backup_from_any_version_is_updated(
    databases: Databases, empty_database: Engine, storage: Storage, version: str
):
    old = databases.create()
    update(old, to=version)
    load(old, SAMPLES / f"{version}.sql")
    before = kept(old)

    restore(empty_database, storage, create(old, storage))

    after = kept(empty_database)
    for table, rows in before.items():
        assert len(after[table]) == len(rows)
        for was, now in zip(rows, after[table], strict=True):
            assert {column: now[column] for column in was} == was
    with empty_database.connect() as connection:
        found = connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert found == VERSIONS[-1]


def test_new_photos_get_new_numbers_after_a_restore(
    packed: bytes, empty_database: Engine, other_storage: Storage
):
    restore(empty_database, other_storage, packed)
    client = client_of(empty_database, other_storage)
    client.post("/api/login", json={"name": "Owner", "password": PASSWORD})
    assert upload(client, picture("blue")).status_code == 201
    assert upload(client, picture("red")).json()["already_there"]


def test_restoring_ends_all_logins(owner: TestClient, engine: Engine, storage: Storage):
    data = create(engine, storage)
    assert owner.get("/api/people").status_code == 200
    restore(engine, storage, data, replace=True)
    assert owner.get("/api/people").status_code == 401


def test_helpers_are_not_in_a_backup(engine: Engine, storage: Storage):
    """S6: neither who may help, nor what they work on."""
    load(engine, max(SAMPLES.glob("*.sql")))
    of_helpers = ("helper_attempts", "helper_logins", "leases")
    assert all(contents(engine)[name] for name in of_helpers)
    data = create(engine, storage)
    with tarfile.open(fileobj=io.BytesIO(data)) as file:
        assert not [name for name in file.getnames() if any(one in name for one in of_helpers)]
    restore(engine, storage, data, replace=True)
    assert not any(contents(engine)[name] for name in of_helpers)


def test_a_backup_shows_one_moment_while_the_app_goes_on(
    owner: TestClient,
    engine: Engine,
    storage: Storage,
    empty_database: Engine,
    other_storage: Storage,
):
    expected = (kept(engine), files(storage))

    class Output(io.BytesIO):
        """The first part of the backup arrives, and then someone changes the library."""

        def write(self, data: object) -> int:
            if not self.tell():
                assert owner.delete("/api/uploads/1").status_code == 204
                assert upload(owner, picture("blue")).status_code == 201
            return super().write(data)  # pyright: ignore[reportArgumentType]

    output = Output()
    backup.create(engine, storage, output)
    assert count(engine, "photos") == 0
    restore(empty_database, other_storage, output.getvalue())
    assert (kept(empty_database), files(other_storage)) == expected


def test_a_library_with_lost_files_can_still_be_backed_up(
    owner: TestClient, engine: Engine, storage: Storage
):
    upload(owner, picture("blue"), "b.jpg")
    lost, broken = [storage.root / name for name in stored_files(storage) if "uploads" in name]
    lost.unlink()
    broken.write_bytes(b"broken")
    about, found = backup.read(io.BytesIO(create(engine, storage)))
    assert (found.missing, found.damaged) == (1, 1)
    assert "Missing: 1, damaged: 1" in backup.describe(about, found)


def test_there_is_no_backup_of_nothing(engine: Engine, empty_database: Engine, storage: Storage):
    for nothing in (engine, empty_database):
        with pytest.raises(Refused, match="no library"):
            create(nothing, storage)


# Replacing a library


def test_a_library_is_replaced_only_on_request(
    packed: bytes, owner: TestClient, engine: Engine, storage: Storage
):
    expected = (kept(engine), files(storage))
    owner.delete("/api/uploads/1")
    upload(owner, picture("blue"), "later.jpg")
    run(engine, "INSERT INTO people (name) VALUES ('Tom')")
    before = (contents(engine), files(storage))

    with pytest.raises(Refused, match="a library already"):
        restore(engine, storage, packed)
    assert (contents(engine), files(storage)) == before

    restore(engine, storage, packed, replace=True)
    assert (kept(engine), files(storage)) == expected


def test_the_old_uploads_go_even_if_the_restore_is_killed_at_the_end(
    packed: bytes,
    owner: TestClient,
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
):
    expected = files(storage)
    owner.delete("/api/uploads/1")
    upload(owner, picture("blue"), "later.jpg")

    def die(*_: object) -> None:
        raise SystemExit

    monkeypatch.setattr(backup, "remove_unused", die)
    with pytest.raises(SystemExit):
        restore(engine, storage, packed, replace=True)
    monkeypatch.undo()
    assert len(files(storage)) == len(expected) + 1
    tidy(engine, storage)
    assert files(storage) == expected


def test_uploads_without_a_database_count_as_a_library(
    packed: bytes, empty_database: Engine, storage: Storage
):
    with pytest.raises(Refused, match="a library already"):
        restore(empty_database, storage, packed)


# Refusing


def bad_backups(good: bytes) -> dict[str, tuple[bytes, str]]:
    def without(name: str) -> bytes:
        return repack(good, lambda found, content: None if name in found else (found, content))

    def renamed(new: str) -> bytes:
        return repack(good, lambda name, data: (new if "previews/" in name else name, data))

    other_tar = io.BytesIO()
    with tarfile.open(fileobj=other_tar, mode="w") as tar:
        tar.addfile(tarfile.TarInfo("holiday.txt"))
    version = VERSIONS[-1].encode()
    flipped = bytearray(good)
    flipped[good.index(picture("red")) + 100] ^= 1
    damaged, foreign, newer = "damaged or incomplete", "not a backup of Face", "newer version"
    return {
        "empty": (b"", foreign),
        "a photo": (picture(), foreign),
        "another tar file": (other_tar.getvalue(), foreign),
        "only the start": (good[:3000], damaged),
        "half": (good[: len(good) // 2], damaged),
        "without the end": (without("contents.json"), damaged),
        "one wrong bit": (bytes(flipped), damaged),
        "without an upload": (without("uploads/"), damaged),
        "without people": (without("database/people"), damaged),
        "a file that leads out": (renamed("previews/../../../outside.jpg"), damaged),
        "an absolute path": (renamed("/outside.jpg"), damaged),
        "newer database": (
            repack(good, replace_in("about.json", b'"' + version + b'"', b'"9999"')),
            newer,
        ),
        "newer layout": (
            repack(good, replace_in("about.json", b'"layout":1', b'"layout":2')),
            newer,
        ),
    }


BAD = [
    "empty",
    "a photo",
    "another tar file",
    "only the start",
    "half",
    "without the end",
    "one wrong bit",
    "without an upload",
    "without people",
    "a file that leads out",
    "an absolute path",
    "newer database",
    "newer layout",
]


@pytest.mark.parametrize("name", BAD)
def test_bad_files_are_refused_before_anything_changes(
    packed: bytes, engine: Engine, storage: Storage, name: str
):
    data, reason = bad_backups(packed)[name]
    before = (contents(engine), files(storage))
    with pytest.raises(Refused, match=reason):
        backup.read(io.BytesIO(data))
    with pytest.raises(Refused, match=reason):
        restore(engine, storage, data, replace=True)
    assert (contents(engine), files(storage)) == before


@pytest.mark.parametrize("moment", ["filling the database", "placing files", "at the very end"])
def test_a_failed_restore_leaves_the_old_library(
    packed: bytes,
    owner: TestClient,
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
):
    owner.delete("/api/uploads/1")
    upload(owner, picture("blue"), "later.jpg")
    before = (contents(engine), files(storage))

    def fail(*_: object, **__: object) -> None:
        raise OSError("no more space")

    if moment == "filling the database":
        monkeypatch.setattr(backup, "place_files", fail)
    elif moment == "placing files":
        utime = os.utime

        def place_one(*arguments: object, **options: object) -> None:
            monkeypatch.setattr(backup.os, "utime", fail)
            utime(*arguments, **options)  # pyright: ignore[reportArgumentType, reportCallIssue]

        monkeypatch.setattr(backup.os, "utime", place_one)
    else:
        monkeypatch.setattr(backup.os, "sync", fail)
    with pytest.raises(OSError, match="no more space"):
        restore(engine, storage, packed, replace=True)
    monkeypatch.undo()
    assert (contents(engine), files(storage)) == before
    assert owner.get("/api/uploads").json()["count"] == 1


def test_rows_that_do_not_fit_change_nothing_and_are_not_shown(
    packed: bytes, engine: Engine, storage: Storage, monkeypatch: pytest.MonkeyPatch
):
    """For example a backup whose tables refer to rows that are not there."""
    fill = backup.fill_database

    def fill_wrongly(connection: object, about: object, found: backup.Contents, folder: Path):
        found.tables.reverse()
        fill(connection, about, found, folder)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(backup, "fill_database", fill_wrongly)
    before = (contents(engine), files(storage))
    with pytest.raises(Exception) as caught:
        restore(engine, storage, packed, replace=True)
    assert (contents(engine), files(storage)) == before
    assert backup.explain(caught.value) == f"It failed: {type(caught.value).__name__}"


# Side by side


def test_the_next_backup_can_start_at_once(engine: Engine):
    is_free = text(
        "SELECT NOT EXISTS (SELECT FROM pg_locks WHERE locktype = 'advisory' AND objid = :lock"
        " AND database = (SELECT oid FROM pg_database WHERE datname = current_database()))"
    )
    # Connected already, because connecting takes longer than Postgres needs to notice the end.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        for _ in range(20):
            with backup.only_one(engine):
                assert not connection.scalar(is_free, {"lock": backup.BACKUP_LOCK})
            assert connection.scalar(is_free, {"lock": backup.BACKUP_LOCK})


def test_only_one_backup_or_restore_runs_at_a_time(packed: bytes, engine: Engine, storage: Storage):
    with backup.only_one(engine):
        with pytest.raises(Refused, match="still running"):
            create(engine, storage)
        with pytest.raises(Refused, match="still running"):
            restore(engine, storage, packed, replace=True)


def test_what_a_killed_backup_left_is_deleted(engine: Engine, storage: Storage):
    for folder in (storage.root / "backup", storage.root / "restoring"):
        folder.mkdir(parents=True)
        (folder / "photo.jpg").write_bytes(b"photo")
    with backup.only_one(engine):  # not while one is running
        backup.forget_interrupted(engine, storage)
    assert len(stored_files(storage)) == 2
    backup.forget_interrupted(engine, storage)
    assert stored_files(storage) == []


def test_restoring_notices_that_the_app_is_running(engine: Engine, databases: Databases):
    fresh = databases.create()
    assert not backup.is_in_use(fresh)
    settings = settings_for(fresh.url.render_as_string(hide_password=False))
    app = backup.database.connect(settings)
    with app.connect():
        assert backup.is_in_use(fresh, patience=0.3)
    app.dispose()


# The command


class Pipe:
    def __init__(self, data: bytes = b"") -> None:
        self.buffer = io.BytesIO(data)


def test_the_command_says_no_names(
    packed: bytes,
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setenv("FACE_DATABASE_URL", engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("FACE_STORAGE_DIR", str(storage.root))

    def face_backup(*arguments: str) -> None:
        monkeypatch.setattr("sys.argv", ["face-backup", *arguments])
        monkeypatch.setattr("sys.stdin", Pipe(packed))
        backup.main()

    totals = "photos: 1, uploads: 1, people with a name: 1, answers: 1, accounts: 1"
    face_backup("library")
    face_backup("check")
    said = capsys.readouterr()
    assert said.out.startswith(totals)
    assert said.out.count(totals) == 2
    with pytest.raises(SystemExit) as refused:
        face_backup("restore", "--replace")
    assert "still running" in str(refused.value)
    assert not any(name in said.out + said.err for name in ("Anna", "Owner", ".jpg"))


def test_an_empty_library_has_nothing_to_lose(
    engine: Engine,
    storage: Storage,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setenv("FACE_DATABASE_URL", engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("FACE_STORAGE_DIR", str(storage.root))
    monkeypatch.setattr("sys.argv", ["face-backup", "library"])
    backup.main()
    assert capsys.readouterr().out == ""
