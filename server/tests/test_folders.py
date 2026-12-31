"""Several photo folders, such as those of a NAS. One that is off says nothing about the others."""

import errno
import os
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import settings_for
from fake_scanner import FakeRecognizer
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, text
from test_nas import run_scanner
from test_scan import BLUE, GREEN, RED, picture

from face import folder, reach, recognition, scan, scanner
from face.app import create_app
from face.folders import PhotoFolders
from face.helpers import Helpers, close
from face.login import hash_token
from face.scan import PhotoScanner
from face.settings import Settings
from face.storage import Storage


class Home:
    """The folders of Anna and Tom, on a NAS."""

    def __init__(self, engine: Engine, place: Path) -> None:
        self.engine = engine
        self.top = place / "nas"
        self.away = place / "away"  # what is not connected now
        self.anna = self.top / "Anna i Jurek"
        self.tom = self.top / "Zdjęcia Toma"
        for one in (self.away, self.anna, self.tom):
            one.mkdir(parents=True)
        self.storage = Storage(place / "storage")
        self.folders = PhotoFolders(several=self.top)
        self.settings = settings_for(engine.url.render_as_string(hide_password=False)).model_copy(
            update={
                "photo_folders_dir": self.top,
                "storage_dir": place / "storage",
                "models_dir": place / "models",
            }
        )
        self.owner = TestClient(create_app(self.settings))
        self.owner.post("/api/setup", json={"name": "Owner", "password": "a long password"})
        self.photos = self.scanner()
        self.add(self.anna / "2023" / "lake.png", RED)
        self.add(self.tom / "sea.png", GREEN)

    def scanner(self) -> PhotoScanner:
        models = self.settings.models_dir
        assert models
        return PhotoScanner(self.engine, self.storage, models, self.folders, lambda: None)

    def reconnect(self, one: Path) -> None:
        (self.away / one.name).rename(one)

    def add(self, path: Path, color: str, number: int = 0) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(picture(color, number))

    def turn_off(self, one: Path) -> None:
        """An empty folder on the disk of the Pi is what is left."""
        one.rename(self.away / one.name)
        one.mkdir()

    def turn_on(self, one: Path) -> None:
        one.rmdir()
        (self.away / one.name).rename(one)

    def disconnect(self, one: Path) -> None:
        """What `face-nas` does when the owner has taken it off the list."""
        one.rename(self.away / one.name)

    def check(self) -> None:
        now = self.folders.now()
        for name in now:
            folder.connect(self.engine, name)
        folder.look_again(self.engine, now)
        assert folder.check_all_requested(self.engine, now)
        self.photos.folder_was_checked()

    def scan(self) -> None:
        self.check()
        while self.photos.scan_next():
            pass

    def state(self) -> dict[str, dict[str, object]]:
        found = self.owner.get("/api/folder").json()["folders"]
        return {one["name"]: one for one in found}

    def problems(self) -> dict[str, object]:
        return {name: one["problem"] for name, one in self.state().items()}

    def files(self) -> dict[object, object]:
        """The photo and whether it is missing, for each file."""
        rows = self.ask(
            "SELECT substr(s.name, 8) || '/' || path, photo_id, missing_since IS NOT NULL"
            " FROM photo_files f JOIN sources s ON s.id = source_id WHERE s.kind = 'folder'"
        )
        return {row[0]: (row[1], row[2]) for row in rows}

    def ask(self, question: str) -> list[tuple[object, ...]]:
        with self.engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(question))]

    def name_everyone(self) -> None:
        with self.engine.begin() as connection:
            for statement in (
                "INSERT INTO people (name) SELECT 'Person ' || id FROM faces",
                "INSERT INTO answers (face_id, person_id, answer)"
                " SELECT f.id, p.id, 'yes' FROM faces f, people p WHERE p.name = 'Person ' || f.id",
            ):
                connection.execute(text(statement))


ANNA, TOM = "Anna i Jurek", "Zdjęcia Toma"
LAKE, SEA = f"{ANNA}/2023/lake.png", f"{TOM}/sea.png"


@pytest.fixture
def home(engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Home:
    fake = FakeRecognizer()
    monkeypatch.setattr(recognition, "load", lambda _models: fake)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    return Home(engine, tmp_path)


# A1: each folder with its subfolders


def test_every_folder_is_scanned_under_its_name(home: Home):
    home.add(home.top / ".hidden" / "no.png", BLUE)
    home.scan()
    assert set(home.files()) == {LAKE, SEA}
    state = home.owner.get("/api/folder").json()
    assert (state["connected"], state["several"], state["files"]) == (True, True, 2)
    assert {name: one["files"] for name, one in home.state().items()} == {ANNA: 1, TOM: 1}
    assert home.owner.get("/api/scan").json()["photos"] == 2
    folders = {
        home.owner.get(f"/api/photos/{number}").json()["files"][0]["folder"]
        for (number,) in home.ask("SELECT id FROM photos")
    }
    assert folders == {f"{ANNA}/2023", TOM}


def test_before_the_first_check_every_folder_is_waiting(home: Home):
    assert all(one["checking"] and one["id"] is None for one in home.state().values())
    assert home.owner.get("/api/scan").json()["checking"] is True


def test_only_one_way_to_connect_folders_counts(tmp_path: Path):
    with pytest.raises(ValidationError, match="only one of"):
        Settings(
            database_url=SecretStr("postgresql://"),
            photos_dir=tmp_path,
            photo_folders_dir=tmp_path,
        )


# A8 and D6: a folder that is off


def refuse(home: Home, monkeypatch: pytest.MonkeyPatch, broken: Path, error: OSError) -> None:
    """Looking into this folder, or opening anything in it, fails."""

    def fail[**P, T](real: Callable[P, T]) -> Callable[P, T]:
        def ask(*arguments: P.args, **options: P.kwargs) -> T:
            if str(arguments[0]).startswith(str(broken)):
                raise error
            return real(*arguments, **options)

        return ask

    for name in ("scandir", "open", "statvfs"):
        monkeypatch.setattr(os, name, fail(getattr(os, name)))


@pytest.mark.parametrize("how", ["not connected", "no rights", "no answer"])
def test_a_folder_that_is_off_changes_nothing_and_does_not_stop_the_others(
    home: Home, monkeypatch: pytest.MonkeyPatch, how: str
):
    home.scan()
    before = home.files()
    if how == "not connected":
        home.turn_off(home.anna)
    else:
        number = errno.EACCES if how == "no rights" else errno.EHOSTDOWN
        refuse(home, monkeypatch, home.anna, OSError(number, "off"))
    home.add(home.tom / "new.png", BLUE)
    (home.tom / "sea.png").unlink()
    home.scan()

    after = home.files()
    assert after[LAKE] == before[LAKE], "not missing"
    assert after[SEA] == (before[SEA][0], True), "really missing"  # type: ignore[index]
    assert after[f"{TOM}/new.png"][0], "found and scanned"  # type: ignore[index]
    problem = "empty" if how == "not connected" else "unavailable"
    assert home.problems() == {ANNA: problem, TOM: None}
    assert home.state()[ANNA]["files"] == 1


def test_a_folder_that_was_never_connected_is_reported(home: Home):
    (home.top / "Never").mkdir()
    home.scan()
    assert home.problems() == {ANNA: None, TOM: None, "Never": "empty"}
    assert home.owner.get("/api/scan").json()["problem"] is None, "no photo waits for it"


def test_waiting_photos_of_a_folder_that_is_off_wait_and_the_others_do_not(home: Home):
    home.check()
    home.turn_off(home.anna)
    while home.photos.scan_next():
        pass
    files = home.files()
    assert (files[LAKE], files[SEA][0] is None) == ((None, False), False)  # type: ignore[index]
    home.check()
    progress = home.owner.get("/api/scan").json()
    assert (progress["waiting"], progress["problem"]) == (1, "empty")
    assert progress["problem_folders"] == [ANNA]
    assert home.ask("SELECT attempts FROM scan_jobs WHERE state = 'waiting'") == [(0,)]
    home.turn_on(home.anna)
    home.scan()
    assert home.files()[LAKE][0]  # type: ignore[index]


def test_originals_of_the_other_folders_still_open(home: Home):
    home.scan()
    home.turn_off(home.anna)
    files = home.files()

    def problem(path: str) -> object:
        number = files[path][0]  # type: ignore[index]
        return home.owner.get(f"/api/photos/{number}/original/state").json()["problem"]

    assert (problem(LAKE), problem(SEA)) == ("folder_off", None)
    home.anna.rmdir()  # disconnected on purpose
    assert problem(LAKE) == "folder_off"


def test_a_helper_gets_the_photos_of_the_other_folders(home: Home):
    home.check()
    home.turn_off(home.anna)
    with home.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO helper_logins (token_hash, user_id, expires_at)"
                " SELECT :hash, id, now() + interval '1 day' FROM users"
            ),
            {"hash": hash_token("a")},
        )
    helpers = Helpers(home.engine, home.storage, home.folders)
    lent = helpers.lend(hash_token("a"))
    assert lent and lent.job.path == "sea.png"
    close(lent)
    assert helpers.lend(hash_token("a")) is None
    assert helpers.is_waiting_for_folder()


# A folder that hangs


@pytest.fixture
def hanging(home: Home, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    """From then on, this call waits when it is about the folder of Anna."""
    back = threading.Event()

    def hang(name: str) -> None:
        real = getattr(os, name)

        def wait(path: object, *arguments: object, **options: object) -> object:
            if str(path).startswith(str(home.anna)):
                back.wait(30)
                raise OSError(errno.EHOSTDOWN, "off")
            return real(path, *arguments, **options)

        monkeypatch.setattr(os, name, wait)

    monkeypatch.setattr(reach, "PATIENCE", 0.2)
    monkeypatch.setattr(reach, "LONG_PATIENCE", 0.5)
    monkeypatch.setattr(reach, "ASK_AGAIN", 0.1)
    yield hang
    back.set()


@pytest.mark.parametrize("calls", [("open",), ("scandir", "statvfs")])
def test_a_folder_that_hangs_does_not_hold_up_the_others(
    home: Home, hanging: Callable[[str], None], calls: tuple[str, ...]
):
    """Also when it answered at first, and hangs while the scanner looks through it."""
    home.scan()
    before = home.files()
    for call in calls:
        hanging(call)
    home.add(home.tom / "new.png", BLUE)
    start = time.monotonic()
    home.scan()
    assert time.monotonic() - start < 10
    assert home.files()[LAKE] == before[LAKE]
    assert home.files()[f"{TOM}/new.png"][0]  # type: ignore[index]
    assert home.problems() == {ANNA: "unavailable", TOM: None}


def test_reading_a_photo_that_hangs_does_not_hold_up_the_others(
    home: Home, hanging: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
):
    home.check()
    real = scan.read_file
    back = threading.Event()

    def read(root: Path, path: str) -> tuple[bytes, bytes]:
        if root == home.anna:
            hanging("statvfs")  # it answered until now
            back.wait(30)
        return real(root, path)

    monkeypatch.setattr(scan, "read_file", read)
    start = time.monotonic()
    while home.photos.scan_next():
        pass
    back.set()
    assert time.monotonic() - start < 10
    files = home.files()
    assert (files[LAKE][0], bool(files[SEA][0])) == (None, True)  # type: ignore[index]


def test_a_folder_that_goes_away_during_a_check_ends_it(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    """Trying each of thousands of subfolders would take hours."""
    for number in range(50):
        home.add(home.anna / f"trip {number}" / "one.png", RED, number)
    home.check()
    asked: list[object] = []
    real = os.scandir

    def off(path: Path):
        if home.anna in Path(path).parents:
            asked.append(path)
            raise OSError(errno.EHOSTDOWN, "off")
        return real(path)

    monkeypatch.setattr(os, "scandir", off)
    monkeypatch.setattr(reach, "answers", lambda one, *_: one == home.tom or not asked)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    home.check()
    assert len(asked) == 1
    assert home.problems() == {ANNA: "unavailable", TOM: None}
    assert not any(missing for _, missing in home.files().values())  # type: ignore[misc]


def test_work_left_behind_ends_by_itself(tmp_path: Path):
    ended = threading.Event()

    def work(go_on: Callable[[], None]) -> None:
        try:
            while True:
                go_on()
                time.sleep(0.01)
        finally:
            ended.set()

    tries: list[None] = []

    def stop() -> None:
        tries.append(None)
        if len(tries) > 1:
            raise scanner.Stopping

    with pytest.raises(scanner.Stopping):
        reach.work_on(tmp_path, work, stop)
    assert ended.wait(5)


def test_an_error_of_the_work_arrives(tmp_path: Path):
    """Also one that Python takes for a time limit, as a NAS can report it."""

    def fail(_: Callable[[], None]) -> None:
        raise OSError(errno.ETIMEDOUT, "too late")

    with pytest.raises(TimeoutError, match="too late"):
        reach.work_on(tmp_path, fail, lambda: None)


# A7: photos that move from one folder to another


@pytest.mark.parametrize("to_tom", [True, False])  # one folder is checked before the other
def test_a_photo_that_moves_to_another_folder_keeps_its_faces(home: Home, to_tom: bool):
    home.scan()
    home.name_everyone()
    before = home.files()
    source, target = home.anna / "2023" / "lake.png", home.tom / "lake.png"
    old, new = LAKE, f"{TOM}/lake.png"
    if not to_tom:
        source, target = home.tom / "sea.png", home.anna / "sea.png"
        old, new = SEA, f"{ANNA}/sea.png"
    home.add(source.parent / "stays.png", BLUE)
    source.rename(target)
    home.scan()
    after = home.files()
    assert after[new] == before[old]
    assert old not in after, "forgotten, because the photo is elsewhere"
    assert home.owner.get("/api/folder").json()["gone_count"] == 0
    assert home.ask("SELECT count(*) FROM answers") == [(2,)]


def test_missing_photos_cannot_be_removed_before_all_folders_are_checked(home: Home):
    home.scan()
    (home.anna / "2023" / "lake.png").rename(home.tom / "lake.png")
    now = home.folders.now()
    folder.look_again(home.engine, now)
    assert folder.check_if_requested(
        home.engine, home.anna, name=next(name for name in now if ANNA in name)
    )
    number = int(str(home.files()[LAKE][0]))  # type: ignore[index]
    assert home.owner.post("/api/folder/remove", json={"ids": [number]}).status_code == 409
    assert folder.check_all_requested(home.engine, now)
    answer = home.owner.post("/api/folder/remove", json={"ids": [number]})
    assert answer.json() == {"removed": 0}
    assert home.files()[f"{TOM}/lake.png"] == (number, False)


# A8: taking a folder away on purpose


def test_a_disconnected_folder_keeps_its_photos_until_the_owner_removes_them(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(folder, "AT_ONCE", 2)  # so that it takes several steps
    for number in range(1, 6):
        home.add(home.anna / f"{number}.png", RED, number)
    shutil.copy(home.anna / "1.png", home.tom / "copy.png")
    home.scan()
    home.name_everyone()
    home.add(home.anna / "waiting.png", BLUE)
    (home.anna / "2.png").unlink()  # and this one was missing before
    home.check()
    number = home.state()[ANNA]["id"]

    forget = {"id": number}
    assert home.owner.post("/api/folder/forget", json=forget).status_code == 409
    home.turn_off(home.anna)
    assert home.owner.post("/api/folder/forget", json=forget).status_code == 409, "only off"
    home.anna.rmdir()

    before = home.files()
    home.scan()
    assert home.files() == before
    state = home.state()
    assert (state[ANNA]["connected"], state[ANNA]["only_here"]) == (False, 5)
    assert state[ANNA]["checking"] is False
    assert home.owner.get("/api/folder").json()["waiting"] == 0, "nobody works on it"
    assert home.owner.get("/api/scan").json()["waiting"] == 0

    assert home.owner.post("/api/folder/forget", json=forget).json() == {"removed": 5}
    assert set(home.files()) == {SEA, f"{TOM}/copy.png"}
    assert set(home.state()) == {TOM}
    assert home.ask("SELECT count(*) FROM photos") == [(2,)]
    assert home.ask("SELECT count(*) FROM answers") == [(2,)]
    assert len(list(home.storage.previews.rglob("*.jpg"))) == 2
    assert home.owner.post("/api/folder/forget", json=forget).json() == {"removed": 0}


def test_a_folder_is_not_forgotten_before_the_others_are_checked(home: Home):
    """Its photos may have moved to one of them."""
    home.scan()
    home.name_everyone()
    number = home.state()[ANNA]["id"]
    (home.anna / "2023" / "lake.png").rename(home.tom / "lake.png")
    home.disconnect(home.anna)
    now = home.folders.now()
    folder.look_again(home.engine, now)
    forget = {"id": number}
    assert home.owner.post("/api/folder/forget", json=forget).status_code == 423
    assert folder.check_all_requested(home.engine, now)
    assert home.owner.post("/api/folder/forget", json=forget).json() == {"removed": 0}
    assert home.ask("SELECT count(*) FROM answers") == [(2,)]


def test_a_folder_that_never_held_a_photo_just_goes_away(home: Home):
    """Such as a mistake in the list of folders."""
    mistake = home.top / "Mistake"
    mistake.mkdir()
    home.scan()
    assert home.problems()["Mistake"] == "empty"
    mistake.rmdir()
    assert set(home.state()) == {ANNA, TOM}


def test_only_folders_can_be_forgotten(home: Home):
    home.scan()
    upload = home.owner.post("/api/uploads", params={"name": "a.png"}, content=picture(BLUE))
    assert upload.status_code == 201
    [(number,)] = home.ask("SELECT id FROM sources WHERE kind = 'uploads'")
    assert home.owner.post("/api/folder/forget", json={"id": number}).json() == {"removed": 0}
    assert home.ask("SELECT count(*) FROM uploads") == [(1,)]


def test_when_nobody_knows_the_folders_nothing_is_forgotten(home: Home):
    home.scan()
    number = home.state()[ANNA]["id"]
    home.top.rename(home.top.with_name("gone"))
    assert home.owner.post("/api/folder/forget", json={"id": number}).status_code == 503
    assert home.ask("SELECT count(*) FROM photos") == [(2,)]


# Connecting folders while Face runs


def test_a_folder_that_is_connected_later_is_noticed(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Also one that comes back under its old name."""
    monkeypatch.setattr(scanner, "HEARTBEAT", tmp_path / "heartbeat")
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_ROUNDS", 0.02)
    home.disconnect(home.tom)
    settings = home.settings.model_copy(update={"check_folder_minutes": 0})

    def come_back_with_another() -> None:
        home.add(home.away / TOM / "new.png", BLUE)
        home.reconnect(home.tom)

    both = {LAKE, SEA}
    steps: list[tuple[set[str], Callable[[], None]]] = [
        ({LAKE}, lambda: home.reconnect(home.tom)),
        (both, lambda: home.disconnect(home.tom)),
        (both, come_back_with_another),
        ({*both, f"{TOM}/new.png"}, lambda: None),
    ]
    rounds = 0

    def done() -> bool:
        nonlocal rounds
        busy = home.ask("SELECT 1 FROM sources WHERE check_requested_at IS NOT NULL")
        rounds = rounds + 1 if set(home.files()) == steps[0][0] and not busy else 0
        if rounds < 5:  # a moment, so that the scanner has seen this state
            return False
        rounds = 0
        steps.pop(0)[1]()
        return not steps

    run_scanner(settings, done)
