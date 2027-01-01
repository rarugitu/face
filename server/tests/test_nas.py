"""Photos and uploads on a NAS: another disk, which can be off, or keep everyone waiting."""

import errno
import hashlib
import io
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from io import BufferedWriter
from pathlib import Path

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from face import backup, folder, reach, scanner
from face.app import create_app
from face.backup import Refused
from face.database import wait_for_other_changes
from face.folder import list_files
from face.folders import PhotoFolders
from face.quiet import QuietHours
from face.scan import PhotoScanner
from face.settings import Settings
from face.storage import Storage
from face.times import same_time
from face.uploads import finish_deletions, save_for_good, set_time


def picture(color: str = "red") -> bytes:
    file = io.BytesIO()
    Image.new("RGB", (32, 16), color).save(file, "PNG")
    return file.getvalue()


class Nas:
    def __init__(self, engine: Engine, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.engine = engine
        self.ssd = folder / "ssd"
        self.nas = folder / "nas"
        self.ssd.mkdir()
        self.nas.mkdir()
        self.storage = Storage(self.ssd, self.nas)
        self.settings = settings_for(engine.url.render_as_string(hide_password=False)).model_copy(
            update={"storage_dir": self.ssd, "uploads_dir": self.nas}
        )
        self.rename = os.rename  # for turning it off and on
        for name in ("link", "replace", "rename"):
            monkeypatch.setattr(os, name, self.on_one_disk(getattr(os, name)))

    def on_one_disk(self, move: Callable[..., None]) -> Callable[..., None]:
        """As on Linux: a file cannot get a new name on another disk."""

        def moved(source: str | Path, target: str | Path, **options: object) -> None:
            if Path(source).is_relative_to(self.nas) != Path(target).is_relative_to(self.nas):
                raise OSError(errno.EXDEV, "another disk")
            move(source, target, **options)

        return moved

    def turn_off(self) -> None:
        """What is left is the empty folder where the NAS was, and nobody may write to it."""
        self.rename(self.nas, self.nas.with_name("away"))
        self.nas.mkdir(mode=0o500)

    def turn_on(self) -> None:
        self.nas.rmdir()
        self.rename(self.nas.with_name("away"), self.nas)

    def ask(self, question: str) -> object:
        with self.engine.connect() as connection:
            return connection.scalar(text(question))

    def files(self, folder: Path) -> list[str]:
        return sorted(str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file())


@pytest.fixture
def nas(engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Nas:
    return Nas(engine, tmp_path, monkeypatch)


@pytest.fixture
def owner(nas: Nas) -> Iterator[TestClient]:
    with TestClient(create_app(nas.settings)) as client:
        client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
        yield client


def upload(client: TestClient, data: bytes, name: str = "beach.png"):
    return client.post("/api/uploads", params={"name": name}, content=data)


# A10: the folders of the NAS itself


def test_folders_of_the_nas_are_ignored(tmp_path: Path):
    for name in ("@eaDir/one.jpg", "#recycle", "#snapshot", "trip/@eaDir/two.jpg", "trip/@home"):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "photo.jpg").touch()
    (tmp_path / "trip" / "#recycle").touch()  # a file with that name is just an odd file
    assert sorted(list_files(tmp_path).files) == ["trip/#recycle", "trip/@home/photo.jpg"]


# A11: looking for new photos without being asked


def run_scanner(settings: Settings, until: Callable[[], bool]) -> None:
    stop = threading.Event()
    thread = threading.Thread(target=scanner.run, args=(settings, stop))
    thread.start()
    deadline = time.monotonic() + 20
    try:
        while not until():
            assert time.monotonic() < deadline
            time.sleep(0.05)
    finally:
        stop.set()
        thread.join(timeout=20)


@pytest.mark.parametrize(("minutes", "found"), [(0.001, True), (0, False)])
def test_new_photos_are_noticed_without_being_asked(
    nas: Nas,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    minutes: float,
    found: bool,
):
    monkeypatch.setattr(scanner, "HEARTBEAT", tmp_path / "heartbeat")
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_ROUNDS", 0.02)
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "first.jpg").touch()
    settings = nas.settings.model_copy(
        update={"photos_dir": photos, "check_folder_minutes": minutes}
    )
    rounds: list[float] = []
    real = folder.check_if_requested

    def count(*arguments: object) -> bool:
        rounds.append(0)
        return real(*arguments)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(folder, "check_if_requested", count)

    def known() -> object:
        return nas.ask("SELECT count(*) FROM photo_files")

    def second_is_there() -> bool:
        if known() == 1 and not (photos / "second.jpg").exists():
            (photos / "second.jpg").touch()
            rounds.clear()
        return known() == 2 if found else (photos / "second.jpg").exists() and len(rounds) > 20

    run_scanner(settings, second_is_there)
    assert known() == (2 if found else 1)


def test_quiet_hours_only_stop_what_nobody_asked_for(
    nas: Nas, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(scanner, "HEARTBEAT", tmp_path / "heartbeat")
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_ROUNDS", 0.02)
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_TIDYING", 0)
    left = [nas.nas / "incoming" / "left", nas.nas / "backup" / "left"]
    left_on_ssd = nas.ssd / "backup" / "left"
    for file in [*left, left_on_ssd]:
        file.parent.mkdir()
        file.touch()
        os.utime(file, (0, 0))
    tidied: list[float] = []
    tidy_nas = scanner.tidy_nas

    def count_tidying(engine: Engine, storage: Storage) -> None:
        tidied.append(0)
        tidy_nas(engine, storage)

    monkeypatch.setattr(scanner, "tidy_nas", count_tidying)
    touched: list[str] = []

    def watch(event: str, arguments: tuple[object, ...]) -> None:
        if event in {"open", "os.listdir", "os.scandir", "os.mkdir", "shutil.rmtree"}:
            place = str(arguments[0])
            if watching and place.startswith(str(nas.nas)):
                touched.append(f"{event} {place}")

    watching = True
    sys.addaudithook(watch)  # which stays until Python ends
    rounds: list[float] = []
    reachable = scanner.database.is_reachable

    def count(engine: Engine) -> bool:
        rounds.append(0)
        return reachable(engine)

    monkeypatch.setattr(scanner.database, "is_reachable", count)
    is_quiet = True

    def include(_hours: QuietHours, _moment: datetime) -> bool:
        return is_quiet

    monkeypatch.setattr(QuietHours, "include", include)
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "first.jpg").touch()
    settings = nas.settings.model_copy(
        update={
            "photos_dir": photos,
            "check_folder_minutes": 0.0001,
            "quiet_hours": "21:00-7:00",
            "time_zone": "Europe/Berlin",
            "models_dir": tmp_path,  # nothing is scanned here, but it tidies up
        }
    )
    monkeypatch.setattr(scanner, "PhotoScanner", NothingToScan)

    def known(number: int) -> bool:
        return nas.ask("SELECT count(*) FROM photo_files") == number

    step = 0

    def done() -> bool:
        nonlocal step, is_quiet
        if step == 0 and known(1):  # a new folder is still looked through
            (photos / "second.jpg").touch()
            rounds.clear()
            step = 1
        elif step == 1 and len(rounds) > 20:
            assert known(1)
            assert not left_on_ssd.exists()
            assert all(file.exists() for file in left)
            # Nobody has looked into the NAS, whatever it is that would wake its disks
            assert touched == []
            with Session(nas.engine) as session, session.begin():
                folder.request_check(session)  # as the button does
            step = 2
        elif step == 2 and known(2):
            (photos / "third.jpg").touch()
            is_quiet = False
            step = 3
        elif step == 3 and known(3) and tidied:  # which comes later in the same round
            rounds.clear()
            step = 4
        return step == 4 and len(rounds) > 5

    try:
        run_scanner(settings, done)
    finally:
        watching = False
    assert len(tidied) == 1  # and not at every tidying
    assert not any(file.exists() for file in left)


class NothingToScan:
    def __init__(self, *_: object, **__: object) -> None:
        pass

    def scan_next(self) -> bool:
        return False

    def folder_was_checked(self) -> None:
        pass


# A12: uploads on the NAS


def test_uploads_are_ordinary_files_on_the_nas(owner: TestClient, nas: Nas):
    answer = upload(owner, picture())
    assert answer.status_code == 201
    name = f"uploads/{datetime.now():%Y/%m}/beach.png"
    assert nas.files(nas.nas) == [name]
    assert (nas.nas / name).read_bytes() == picture()
    assert nas.files(nas.ssd) == []
    assert owner.delete(f"/api/uploads/{answer.json()['id']}").status_code == 204
    assert nas.files(nas.nas) == []
    assert list(nas.storage.uploads.iterdir()) == [], "nor empty folders"


@pytest.mark.parametrize("code", [errno.EOPNOTSUPP, errno.EACCES, errno.EPERM])
def test_a_nas_that_refuses_links_still_overwrites_nothing(
    owner: TestClient, nas: Nas, monkeypatch: pytest.MonkeyPatch, code: int
):
    def refuse(*_: object, **_more: object) -> None:
        raise OSError(code, "no links")

    monkeypatch.setattr(os, "link", refuse)
    month = nas.nas / "uploads" / f"{datetime.now():%Y/%m}"
    month.mkdir(parents=True)
    (month / "beach.png").write_bytes(b"not one of ours")
    assert upload(owner, picture()).status_code == 201
    assert (month / "beach.png").read_bytes() == b"not one of ours"
    assert (month / "beach-2.png").read_bytes() == picture()
    assert len(nas.files(nas.nas)) == 2


def test_the_time_of_an_upload_is_one_that_a_nas_does_not_round(owner: TestClient, nas: Nas):
    upload(owner, picture())
    [name] = nas.files(nas.nas)
    changed = (nas.nas / name).stat().st_mtime_ns
    assert changed % 10**9 == 0
    assert nas.ask("SELECT modified_ns FROM photo_files") == changed


def test_the_time_of_an_upload_is_set_after_closing_it(
    owner: TestClient, nas: Nas, monkeypatch: pytest.MonkeyPatch
):
    """A NAS puts its own time there when a file is closed."""
    files: list[BufferedWriter] = []
    closed: list[bool] = []

    def save(file: BufferedWriter) -> None:
        files.append(file)
        save_for_good(file)

    def look(file: Path) -> None:
        closed.append(files[0].closed)
        set_time(file)

    monkeypatch.setattr("face.uploads.save_for_good", save)
    monkeypatch.setattr("face.uploads.set_time", look)
    assert upload(owner, picture()).status_code == 201
    assert closed == [True]


def test_times_that_a_nas_rounds_are_no_change():
    """SMB counts in steps of 100 nanoseconds."""
    exact = 1_700_000_000_123_456_789
    assert same_time(exact, exact // 100 * 100)
    assert not same_time(exact, exact + 100)
    assert not same_time(exact, exact - 100)


def test_nothing_is_uploaded_while_the_nas_is_off(owner: TestClient, nas: Nas):
    nas.turn_off()
    answer = upload(owner, picture())
    assert answer.status_code == 503
    assert nas.files(nas.ssd) == nas.files(nas.nas) == []
    assert nas.ask("SELECT count(*) FROM photo_files") == 0
    nas.turn_on()
    assert upload(owner, picture()).status_code == 201


def test_what_was_deleted_while_the_nas_was_off_is_deleted_later(owner: TestClient, nas: Nas):
    number = upload(owner, picture()).json()["id"]
    nas.turn_off()
    assert owner.delete(f"/api/uploads/{number}").status_code == 202
    finish_deletions(nas.engine, nas.storage)
    nas.turn_on()
    assert len(nas.files(nas.nas)) == 1
    finish_deletions(nas.engine, nas.storage)
    assert nas.files(nas.nas) == []
    assert nas.ask("SELECT count(*) FROM unfinished_deletions") == 0


def test_a_nas_that_hangs_while_saving_holds_up_nobody_else(
    owner: TestClient, nas: Nas, monkeypatch: pytest.MonkeyPatch
):
    """Nor one that hangs while deleting. Everything that changes the library goes on."""
    number = upload(owner, picture("blue"), "blue.png").json()["id"]
    hanging, back = threading.Event(), threading.Event()

    def hang(real: Callable[..., None]) -> Callable[..., None]:
        def wait(path: object, *arguments: object, **options: object) -> None:
            if f"{nas.nas}/" in str(path):
                hanging.set()
                back.wait(30)
            real(path, *arguments, **options)

        return wait

    def change_something() -> None:
        with Session(nas.engine) as session, session.begin():
            session.execute(text("SET LOCAL lock_timeout = '2s'"))
            wait_for_other_changes(session)

    answers: list[int] = []

    def save() -> None:
        answers.append(upload(owner, picture()).status_code)

    def remove() -> None:
        answers.append(owner.delete(f"/api/uploads/{number}").status_code)

    for name, ask in {"link": save, "unlink": remove}.items():
        with monkeypatch.context() as patch:
            patch.setattr(os, name, hang(getattr(os, name)))
            hanging.clear()
            back.clear()
            someone = threading.Thread(target=ask)
            someone.start()
            try:
                assert hanging.wait(20)
                change_something()
                assert owner.get("/api/uploads").status_code == 200
            finally:
                back.set()
                someone.join()
    assert answers == [201, 204]


def add_photo(nas: Nas) -> int:
    """What the scanner makes of the only upload."""
    digest = hashlib.sha256(picture()).digest()
    with nas.engine.begin() as connection:
        number = connection.scalar(
            text(
                "INSERT INTO photos (content_hash, width, height) VALUES (:hash, 32, 16)"
                " RETURNING id"
            ),
            {"hash": digest},
        )
        connection.execute(text("UPDATE photo_files SET photo_id = :id"), {"id": number})
    nas.storage.preview(digest).parent.mkdir(parents=True)
    nas.storage.preview(digest).write_bytes(b"preview")
    assert number
    return number


# D6: the NAS is off


def test_the_app_says_that_originals_are_unavailable(owner: TestClient, nas: Nas):
    upload(owner, picture())
    number = add_photo(nas)
    state = f"/api/photos/{number}/original/state"
    assert owner.get(state).json() == {"problem": None}
    nas.turn_off()
    assert owner.get(state).json() == {"problem": "folder_off"}
    assert owner.get(f"/api/photos/{number}").status_code == 200
    assert owner.get(f"/api/photos/{number}/preview").content == b"preview"
    assert owner.get("/api/search").status_code == 200


def test_a_nas_that_never_answers_holds_up_nobody(
    owner: TestClient, nas: Nas, monkeypatch: pytest.MonkeyPatch
):
    """More people than the server has threads."""
    upload(owner, picture())
    number = add_photo(nas)
    monkeypatch.setattr(reach, "PATIENCE", 0.3)
    back = threading.Event()
    real = os.open
    waiting: list[object] = []

    def wait(path: object, *arguments: object, **options: object) -> int:
        if str(path).startswith(str(nas.nas)):
            waiting.append(path)
            back.wait(30)
        return real(path, *arguments, **options)  # pyright: ignore[reportArgumentType, reportCallIssue]

    monkeypatch.setattr(os, "open", wait)
    problems: list[object] = []

    def look() -> None:
        problems.append(owner.get(f"/api/photos/{number}/original/state").json()["problem"])

    try:
        people = [threading.Thread(target=look) for _ in range(60)]
        start = time.monotonic()
        for person in people:
            person.start()
        assert upload(owner, picture("blue")).status_code == 503
        assert owner.get(f"/api/photos/{number}/preview").status_code == 200
        for person in people:
            person.join()
        assert time.monotonic() - start < 10
        assert problems == ["folder_off"] * 60
        assert len(waiting) <= 2, "one for each folder, however many people ask"
    finally:
        back.set()


# Backups of both disks


def test_a_backup_holds_both_disks_and_goes_back_to_both(
    owner: TestClient, nas: Nas, tmp_path: Path
):
    upload(owner, picture())
    number = add_photo(nas)
    before = (nas.files(nas.ssd), nas.files(nas.nas))
    packed = io.BytesIO()
    backup.create(nas.engine, nas.storage, packed)
    assert (nas.files(nas.ssd), nas.files(nas.nas)) == before

    [uploaded] = [nas.nas / name for name in before[1]]
    uploaded.unlink()
    packed.seek(0)
    backup.restore(nas.engine, nas.storage, packed, replace=True)
    assert (nas.files(nas.ssd), nas.files(nas.nas)) == before
    assert uploaded.read_bytes() == picture()
    assert nas.ask("SELECT id FROM photos") == number

    # And from there to a computer with a single disk.
    packed.seek(0)
    one = Storage(tmp_path / "one")
    backup.restore(nas.engine, one, packed, replace=True)
    assert nas.files(one.root) == sorted(before[0] + before[1])


def test_no_backup_without_the_uploads(owner: TestClient, nas: Nas):
    upload(owner, picture())
    nas.rename(nas.nas, nas.nas.with_name("away"))
    nas.nas.mkdir()
    with pytest.raises(Refused, match="disk for uploads"):
        backup.create(nas.engine, nas.storage, io.BytesIO())


def test_uploads_wait_until_the_nas_is_back(owner: TestClient, nas: Nas, tmp_path: Path):
    upload(owner, picture())
    nas.turn_off()
    photos = PhotoScanner(nas.engine, nas.storage, tmp_path, PhotoFolders(), lambda: None)
    photos.recognizer = object()  # pyright: ignore[reportAttributeAccessIssue]  # never used
    photos.scan_next()
    assert photos.later.sources, "the whole disk is left alone for a while"
    with Session(nas.engine) as session:
        row = session.execute(text("SELECT state, attempts FROM scan_jobs")).one()
    assert tuple(row) == ("waiting", 0)
