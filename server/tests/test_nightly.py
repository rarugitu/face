"""R7: a backup of the database each night, deleting old ones, and warnings. R8: the space used."""

import errno
import io
import os
import shutil
import tarfile
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_backup import PASSWORD, files, kept
from test_uploads import count, picture, run, scan, upload

from face import backup, nightly
from face.app import create_app
from face.backup import Refused
from face.nightly import Failed, back_up, choose_old, moment_of
from face.scan import look_through_previews
from face.scanner import tidy
from face.storage import Storage

is_connected = nightly.is_connected  # before any test replaces it


class Home:
    """A library with one uploaded photo of Anna, and the folder for backups."""

    def __init__(self, engine: Engine, folder: Path) -> None:
        self.engine = engine
        self.storage = Storage(folder / "storage")
        self.place = folder / "backups" / "nas"
        self.place.mkdir(parents=True)
        settings = settings_for(engine.url.render_as_string(hide_password=False))
        self.settings = settings.model_copy(
            update={"storage_dir": self.storage.root, "nightly_backups": True}
        )
        self.client = TestClient(create_app(self.settings))
        self.client.post("/api/setup", json={"name": "Owner", "password": PASSWORD})
        upload(self.client, picture("red"), "zażółć 1.jpg")
        scan(engine, self.storage, picture("red"))

    def back_up(self) -> str:
        """Gives the name of the new one."""
        before = set(self.names())
        assert back_up(self.engine, self.place)
        [name] = set(self.names()) - before
        return name

    def names(self) -> list[str]:
        return sorted(file.name for file in self.place.iterdir())

    def state(self) -> dict[str, object]:
        return self.client.get("/api/backup").json()

    def restore(self, name: str) -> None:
        with (self.place / name).open("rb") as file:
            backup.restore(self.engine, self.storage, file, replace=True)
        self.client.post("/api/login", json={"name": "Owner", "password": PASSWORD})


@pytest.fixture(autouse=True)
def connected(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """The tests have no second disk. `deploy/k3s/test.sh` has one."""
    answers = [True]
    monkeypatch.setattr(nightly, "is_connected", lambda *_: answers[0])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    return answers


@pytest.fixture
def home(engine: Engine, tmp_path: Path) -> Iterator[Home]:
    home = Home(engine, tmp_path)
    yield home
    home.client.close()


def fail_with(error: BaseException) -> Callable[..., None]:
    def fail(*_: object, **__: object) -> None:
        raise error

    return fail


# Making one


def test_a_backup_holds_the_database_and_no_photos(home: Home):
    name = home.back_up()
    assert home.names() == [name]
    assert moment_of(name)
    assert name == name.lower() and ":" not in name, "for network shares"
    with tarfile.open(home.place / name) as file:
        names = file.getnames()
    assert "database/people.gz" in names and "database/answers.gz" in names
    assert not [one for one in names if one.startswith(("uploads/", "previews/"))]
    assert not [one for one in names if "nightly" in one or "sessions" in one]
    state = home.state()
    assert (state["warning"], state["problem"]) == (None, None)
    assert state["good_size"] == (home.place / name).stat().st_size


def test_it_works_without_links_rights_and_folders_that_can_be_saved(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    """What a network share may refuse."""
    real = os.fsync

    def only_files(number: int) -> None:
        assert Path(f"/proc/self/fd/{number}").readlink().name.endswith(".tar.part")
        real(number)

    for name in ("link", "chmod", "chown", "utime"):
        monkeypatch.setattr(os, name, fail_with(OSError(errno.EPERM, name)))
    monkeypatch.setattr(os, "fsync", only_files)
    home.back_up()


def test_no_file_is_ever_replaced(home: Home, monkeypatch: pytest.MonkeyPatch):
    name = home.back_up()
    before = (home.place / name).read_bytes()
    with (
        nightly.open_folder(home.place) as folder,
        backup.only_one(home.engine),
        pytest.raises(FileExistsError),
    ):
        nightly.save(home.engine, folder, name)
    assert home.names() == [name]
    assert (home.place / name).read_bytes() == before


def test_nothing_is_written_when_the_nas_is_not_connected(home: Home, connected: list[bool]):
    connected[0] = False
    with pytest.raises(Failed):
        back_up(home.engine, home.place)
    assert home.names() == []
    assert (home.state()["warning"], home.state()["problem"]) == ("failed", "folder")
    connected[0] = True
    home.back_up()
    assert home.state()["warning"] is None


def test_a_folder_on_the_same_disk_is_not_the_nas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(nightly, "is_connected", is_connected)
    (tmp_path / "nas").mkdir()
    assert not nightly.folder_answers(tmp_path / "nas")
    assert not nightly.folder_answers(tmp_path / "gone")
    assert nightly.folder_answers(Path("/proc"))  # a disk of its own


@pytest.mark.parametrize(
    ("moment", "problem"),
    [("no space", "no space"), ("damaged", "damaged"), ("nas goes", "folder"), ("bug", "failed")],
)
def test_a_backup_that_fails_leaves_nothing_and_deletes_nothing(
    home: Home, monkeypatch: pytest.MonkeyPatch, moment: str, problem: str
):
    good = home.back_up()
    good_at = home.state()["good_at"]
    old = [f"face-nightly-2020-01-{day:02}-013000-utc.tar" for day in range(1, 21)]
    for name in old:
        (home.place / name).touch()

    def damage(_: object, output: io.BufferedWriter, *__: object) -> None:
        output.write(b"half a backup")

    error = {
        "no space": OSError(errno.ENOSPC, "full"),
        "nas goes": OSError(errno.EHOSTDOWN, "off"),
        "bug": RuntimeError("Anna"),
    }.get(moment)
    monkeypatch.setattr(nightly, "pack", fail_with(error) if error else damage)
    with pytest.raises(Exception) as caught:
        back_up(home.engine, home.place)
    assert "Anna" not in nightly.explain(caught.value)
    assert home.names() == sorted([good, *old])
    state = home.state()
    assert (state["warning"], state["problem"], state["good_at"]) == ("failed", problem, good_at)


def test_a_backup_that_is_stopped_counts_as_failed(home: Home, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(nightly, "pack", fail_with(SystemExit("Stopped.")))
    with pytest.raises(SystemExit):
        back_up(home.engine, home.place)
    assert home.names() == []
    assert home.state()["problem"] == "failed"


def test_what_a_killed_backup_left_is_deleted(home: Home):
    left = "face-nightly-2026-01-01-013000-utc.tar.part"
    others = ["face-nightly-notes.tar.part", "holiday.part"]
    for name in [left, *others]:
        (home.place / name).touch()
    assert back_up(home.engine, home.place)
    assert left not in home.names()
    assert set(others) < set(home.names())


def test_two_backups_never_run_at_once(home: Home):
    with backup.only_one(home.engine), pytest.raises(Refused, match="still running"):
        back_up(home.engine, home.place)
    assert home.state()["problem"] is None, "the other one says how it went"
    assert home.names() == []


def test_before_the_first_account_there_is_nothing_to_do(engine: Engine, tmp_path: Path):
    assert not back_up(engine, tmp_path)
    assert count(engine, "nightly_backup") == 0
    assert list(tmp_path.iterdir()) == []


# Deleting old ones


def name_of(moment: datetime) -> str:
    return f"face-nightly-{moment:%Y-%m-%d-%H%M%S}-utc.tar"


def test_a_year_of_nights_leaves_7_days_4_weeks_and_6_months():
    left: list[str] = []
    first = datetime(2026, 1, 1, 1, 30, tzinfo=UTC)
    for night in range(365):
        newest = name_of(first + timedelta(days=night))
        left.append(newest)
        left = sorted(set(left) - set(choose_old(left, newest)))
    assert [name.removeprefix("face-nightly-")[:10] for name in left] == [
        *("2026-07-31", "2026-08-31", "2026-09-30", "2026-10-31", "2026-11-30"),
        *("2026-12-13", "2026-12-20"),
        *(f"2026-12-{day}" for day in range(25, 32)),
    ]


def test_backups_from_before_a_long_break_stay():
    names = [name_of(datetime(2020, 1, day, tzinfo=UTC)) for day in range(1, 7)]
    newest = name_of(datetime(2026, 1, 1, tzinfo=UTC))
    assert choose_old([*names, newest], newest) == []


def test_the_newest_stays_even_if_the_clock_was_wrong():
    names = [name_of(datetime(2026, month, 1, tzinfo=UTC)) for month in range(1, 13)]
    newest = name_of(datetime(1970, 1, 1, tzinfo=UTC))
    assert newest not in choose_old([*names, newest], newest)


def test_only_our_own_files_are_deleted(home: Home):
    ours = [name_of(datetime(2020, 1, day, tzinfo=UTC)) for day in range(1, 29)]
    others = [
        "face-backup-2020-01-01-013000.tar",
        "face-nightly-2020-01-01-013000-utc.tar.txt",
        "copy of face-nightly-2020-01-01-013000-utc.tar",
        "face-nightly-2020-02-31-013000-utc.tar",
        "holiday.jpg",
    ]
    for name in [*ours, *others]:
        (home.place / name).touch()
    assert back_up(home.engine, home.place)
    left = set(home.names())
    assert set(others) <= left
    assert len(left - set(ours) - set(others)) == 1, "the new one"
    assert 0 < len(left & set(ours)) < len(ours)


def test_old_ones_that_cannot_be_deleted_do_not_spoil_the_new_one(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    for day in range(1, 21):
        (home.place / name_of(datetime(2020, 1, day, tzinfo=UTC))).touch()
    monkeypatch.setattr(os, "unlink", fail_with(PermissionError()))
    home.back_up()
    assert home.state()["warning"] is None


# Warning the owner


def test_an_old_backup_warns_even_if_nobody_reports_anything(home: Home):
    home.back_up()
    run(home.engine, "UPDATE nightly_backup SET good_at = now() - interval '35 hours'")
    assert home.state()["warning"] is None
    run(home.engine, "UPDATE nightly_backup SET good_at = now() - interval '37 hours'")
    state = home.state()
    assert (state["warning"], state["problem"]) == ("old", None)
    assert state["good_at"]


def test_a_library_without_any_backup_warns_after_the_first_night(home: Home):
    assert home.state()["warning"] is None
    run(home.engine, "UPDATE users SET created_at = now() - interval '37 hours'")
    assert home.state()["warning"] == "never"


def test_no_warning_where_there_are_no_nightly_backups(home: Home):
    run(home.engine, "UPDATE users SET created_at = now() - interval '1 year'")
    settings = home.settings.model_copy(update={"nightly_backups": False})
    client = TestClient(create_app(settings), cookies=dict(home.client.cookies))
    state = client.get("/api/backup").json()
    assert (state["nightly"], state["warning"]) == (False, None)


# Restoring


def test_restoring_leaves_photos_and_previews_alone(home: Home):
    name = home.back_up()
    before = (kept(home.engine), files(home.storage))
    run(home.engine, "UPDATE people SET name = 'Tom'")
    home.restore(name)
    assert (kept(home.engine), files(home.storage)) == before
    state = home.state()
    assert (state["warning"], state["good_size"]) == (None, None)
    assert state["good_at"], "the restored file is a good backup"
    tidy(home.engine, home.storage)
    assert files(home.storage) == before[1]


def test_restoring_to_a_new_computer(home: Home, empty_database: Engine):
    """The SSD is lost, and the NAS is still there."""
    name = home.back_up()
    shutil.rmtree(home.storage.previews)
    with (home.place / name).open("rb") as file:
        backup.restore(empty_database, home.storage, file)  # without a question
    assert kept(empty_database) == kept(home.engine)
    look_through_previews(empty_database, home.storage)
    assert count(empty_database, "scan_jobs WHERE state = 'waiting'") == 1


def test_uploads_from_after_the_backup_are_not_lost(home: Home):
    first = home.client.get("/api/uploads").json()["uploads"][0]
    run(home.engine, "UPDATE scan_jobs SET state = 'done'")
    name = home.back_up()
    upload(home.client, picture("blue"), "later.jpg")
    # Deleted after the backup, and another photo with the same name takes its place.
    [path] = [file for file in home.storage.uploads.rglob("*.jpg") if "later" not in file.name]
    assert home.client.delete(f"/api/uploads/{first['id']}").status_code == 204
    upload(home.client, picture("green"), "zażółć 1.jpg")
    assert path.read_bytes() == picture("green")
    later = path.stat().st_mtime + 60  # as after a real night, and not in the same second
    os.utime(path, (later, later))
    odd = home.storage.uploads / "notes.jpg"
    odd.write_bytes(b"not one of ours")

    home.restore(name)
    tidy(home.engine, home.storage)
    listed = [one["name"] for one in home.client.get("/api/uploads").json()["uploads"]]
    assert sorted(listed) == ["later.jpg", "zażółć 1.jpg", "zażółć 1.jpg"]
    assert odd.exists()
    found = {file.read_bytes() for file in home.storage.uploads.rglob("*.jpg")}
    assert {picture("blue"), picture("green")} <= found
    assert count(home.engine, "scan_jobs WHERE state = 'waiting'") == 2


def test_what_was_deleted_before_the_restore_stays_deleted(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    """The NAS was off while someone deleted a photo that the backup does not know."""
    name = home.back_up()
    later = upload(home.client, picture("blue"), "later.jpg").json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(Storage, "delete_upload", fail_with(OSError()))
        assert home.client.delete(f"/api/uploads/{later}").status_code == 202
    home.restore(name)
    tidy(home.engine, home.storage)
    assert home.client.get("/api/uploads").json()["count"] == 1
    assert not list(home.storage.uploads.rglob("later.jpg"))


def test_no_restore_while_the_uploads_are_off(home: Home, tmp_path: Path):
    name = home.back_up()
    away = Storage(home.storage.root, tmp_path / "off")
    away.uploads_disk.mkdir(mode=0o500)
    before = kept(home.engine)
    with (home.place / name).open("rb") as file, pytest.raises(Refused, match="disk for uploads"):
        backup.restore(home.engine, away, file, replace=True)
    assert kept(home.engine) == before


# The command


def test_the_command(
    home: Home, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("FACE_DATABASE_URL", home.engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("FACE_BACKUPS_DIR", str(home.place))

    def command(*arguments: str) -> None:
        monkeypatch.setattr("sys.argv", ["face-nightly-backup", *arguments])
        nightly.main()

    command()
    [name] = home.names()
    (home.place / "notes.txt").touch()
    command("--list")
    assert capsys.readouterr().out == f"{name}\n"
    shutil.rmtree(home.place)
    with pytest.raises(SystemExit) as failed:
        command("--wait", "0.1")
    assert "folder for backups" in str(failed.value)
    monkeypatch.setenv("FACE_DATABASE_URL", "postgresql+psycopg://face:secret@127.0.0.1:1/face")
    with pytest.raises(SystemExit) as failed:
        command()
    assert str(failed.value) == "The database does not answer."


# R8


def test_the_space_that_everything_takes(home: Home):
    space = home.client.get("/api/space").json()
    assert space["folder"] == 0
    assert space["uploads"] == len(picture("red"))
    assert space["previews"] is None
    assert space["database"] > 1_000_000
    look_through_previews(home.engine, home.storage)
    assert home.client.get("/api/space").json()["previews"] == len(b"preview")
