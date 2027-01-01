import errno
import hashlib
import io
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import settings_for
from fake_scanner import FakeRecognizer
from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from face import folder, recognition, scan, scanner
from face.app import create_app
from face.copies import Copies
from face.database import wait_for_other_changes
from face.folders import PhotoFolders
from face.recognition import FoundFace
from face.scan import PhotoScanner, Stopping, Stuck, look_through_previews
from face.settings import Settings
from face.storage import Storage

load_real_models = recognition.load  # before any test replaces it
RED, GREEN, BLUE, WHITE, BLACK = "red", "lime", "blue", "white", "black"


def picture(color: str, number: int = 0, exif: Image.Exif | None = None) -> bytes:
    """The number makes photos of one colour different."""
    file = io.BytesIO()
    image = Image.new("RGB", (64, 32 + number), color)
    image.save(file, "PNG", exif=b"" if exif is None else exif.tobytes())
    return file.getvalue()


class Library:
    """The folder, the storage and the database behind one app."""

    def __init__(self, engine: Engine, folder: Path) -> None:
        self.engine = engine
        self.root = folder / "photos"
        self.root.mkdir()
        self.storage = Storage(folder / "storage")
        self.settings = settings_for(engine.url.render_as_string(hide_password=False)).model_copy(
            update={
                "photos_dir": self.root,
                "storage_dir": self.storage.uploads.parent,
                "models_dir": folder / "models",
            }
        )
        self.client = TestClient(create_app(self.settings))
        self.client.post("/api/setup", json={"name": "Owner", "password": "a long password"})

    def scanner(self, keep_going: Callable[[], None] = lambda: None) -> PhotoScanner:
        models = self.settings.models_dir
        assert models
        return PhotoScanner(self.engine, self.storage, models, PhotoFolders(self.root), keep_going)

    def add(self, name: str, data: bytes) -> None:
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)

    def check(self) -> None:
        folder.connect(self.engine)
        with Session(self.engine) as session, session.begin():
            folder.request_check(session)
        assert folder.check_if_requested(self.engine, self.root)

    def upload(self, data: bytes, name: str = "a.png") -> int:
        answer = self.client.post("/api/uploads", params={"name": name}, content=data)
        return answer.json()["id"]

    def scan_all(self) -> PhotoScanner:
        photos = self.scanner()
        while photos.scan_next():
            pass
        return photos

    def ask(self, question: str) -> list[tuple[object, ...]]:
        with self.engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(question))]

    def run(self, statement: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(statement))

    def count(self, table: str) -> int:
        [(number,)] = self.ask(f"SELECT count(*) FROM {table}")
        assert isinstance(number, int)
        return number

    def jobs(self) -> dict[object, object]:
        """State, attempts and reason for each path."""
        rows = self.ask(
            "SELECT path, state, attempts, reason FROM photo_files f"
            " JOIN scan_jobs ON photo_file_id = f.id"
        )
        return {row[0]: row[1:] for row in rows}

    def stored(self) -> list[tuple[object, ...]]:
        """Everything about the photos, in a way that can be compared between two databases."""
        return self.ask(
            "SELECT f.path, encode(p.content_hash, 'hex'), p.width, p.height,"
            " (SELECT count(*) FROM faces WHERE photo_id = p.id),"
            " (SELECT string_agg(model || vector::text, ' ') FROM face_vectors v"
            "  JOIN faces ON faces.id = face_id WHERE photo_id = p.id)"
            " FROM photo_files f JOIN photos p ON p.id = photo_id ORDER BY f.path"
        )

    def previews_fit(self) -> bool:
        """Every photo has a preview, every preview has a photo, and nothing else was left. The same
        for the stills of movies."""
        hashes = [bytes(row[0]) for row in self.ask("SELECT content_hash FROM photos")]  # type: ignore[arg-type]
        moments = "SELECT content_hash, seen_at_ms FROM faces JOIN photos p ON p.id = photo_id"
        expected = {self.storage.preview(content_hash) for content_hash in hashes} | {
            self.storage.still(bytes(content_hash), at_ms)  # type: ignore[arg-type]
            for content_hash, at_ms in self.ask(f"{moments} WHERE seen_at_ms IS NOT NULL")
        }
        files = {path for path in self.storage.previews.rglob("*") if path.is_file()}
        incoming = self.storage.incoming
        return files == expected and (not incoming.exists() or not any(incoming.iterdir()))


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    return Library(engine, tmp_path)


@pytest.fixture(autouse=True)
def recognizer(monkeypatch: pytest.MonkeyPatch) -> FakeRecognizer:
    fake = FakeRecognizer()
    monkeypatch.setattr(recognition, "load", lambda models: fake)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    return fake


def during_find(
    monkeypatch: pytest.MonkeyPatch, recognizer: FakeRecognizer, action: Callable[[], object]
) -> None:
    """Does something once, while the faces of the first photo are being looked for."""
    real = recognizer.find
    waiting = [action]

    def find(image: Image.Image) -> list[FoundFace]:
        if waiting:
            waiting.pop()()
        return real(image)

    monkeypatch.setattr(recognizer, "find", find)


# S1, S4: from a waiting file to a photo


def test_a_waiting_file_becomes_a_photo_with_everything(library: Library):
    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = "2023:07:01 12:30:05"
    exif.get_ifd(ExifTags.IFD.GPSInfo).update({1: "N", 2: (50.0, 3.0, 0), 3: "E", 4: (19.0, 56, 0)})
    library.run("INSERT INTO places VALUES (7, 'Kraków', 'PL', 50.06, 19.94, NULL)")
    data = picture(WHITE, exif=exif)
    library.add("summer/one.png", data)
    library.check()
    library.scan_all()

    assert library.jobs() == {"summer/one.png": ("done", 1, None)}
    assert library.ask(
        "SELECT content_hash, width, height, taken_at::text, latitude, place_id FROM photos"
    ) == [(hashlib.sha256(data).digest(), 64, 32, "2023-07-01 12:30:05", 50.05, 7)]
    assert library.ask('SELECT "left", top, cardinality(landmarks) FROM faces ORDER BY id') == [
        (0.0, 0.1, 10),
        (0.1, 0.1, 10),
    ]
    assert library.ask("SELECT model, vector::text FROM face_vectors") == [("fake 1", "[1,0]")] * 2
    assert (library.count("people"), library.count("face_people")) == (0, 0)
    assert library.previews_fit()


def test_uploads_are_scanned_first(library: Library):
    library.add("one.png", picture(RED))
    library.check()
    library.upload(picture(BLUE), "new.png")
    assert library.scanner().scan_next()
    states = {str(path).split("/")[-1]: job for path, job in library.jobs().items()}
    assert states == {"new.png": ("done", 1, None), "one.png": ("waiting", 0, None)}
    assert library.count("faces") == 0


def test_the_models_are_opened_once_and_only_for_work(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    opened: list[Path] = []

    def load(models: Path) -> FakeRecognizer:
        opened.append(models)
        return FakeRecognizer()

    monkeypatch.setattr(recognition, "load", load)
    photos = library.scanner()
    assert not photos.scan_next()
    assert opened == []
    for number in range(3):
        library.upload(picture(RED, number))
        assert photos.scan_next()
    assert opened == [library.settings.models_dir]


def test_models_that_cannot_be_opened_cost_no_attempt(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    def fail(models: Path) -> FakeRecognizer:
        raise FileNotFoundError

    monkeypatch.setattr(recognition, "load", fail)
    library.upload(picture(RED))
    photos = library.scanner()
    assert not photos.scan_next()
    assert not photos.scan_next(), "waits before it tries again"
    assert list(library.jobs().values()) == [("waiting", 0, None)]


def test_with_the_real_models(library: Library, monkeypatch: pytest.MonkeyPatch):
    """`make face-models` downloads them."""
    server = Path(__file__).parents[1]
    monkeypatch.setattr(recognition, "load", load_real_models)
    library.settings.models_dir = server / ".models"
    library.add("astronaut.jpg", (server / "tests/fixtures/astronaut.jpg").read_bytes())
    library.upload((server / "tests/fixtures/rotated.heic").read_bytes(), "rotated.heic")
    library.check()
    library.scan_all()
    progress = library.client.get("/api/scan").json()
    assert (progress["done"], progress["photos"], progress["faces"]) == (2, 2, 1)
    assert library.ask("SELECT path FROM photo_files f JOIN faces USING (photo_id)") == [
        ("astronaut.jpg",)
    ]
    assert library.ask("SELECT model, vector_dims(vector) FROM face_vectors") == [
        ("sface_2021dec", 128)
    ]
    assert library.previews_fit()


# A7: the same photo twice


def test_two_files_with_the_same_new_photo_become_one(library: Library):
    for name in ("one.png", "copy.png"):
        library.add(name, picture(RED))
    library.check()
    library.scan_all()
    assert library.count("photos") == library.count("faces") == 1
    assert library.count("photo_files WHERE photo_id IS NOT NULL") == 2


def test_a_known_photo_is_only_linked(library: Library, recognizer: FakeRecognizer, tmp_path: Path):
    recognizer.seen = tmp_path / "seen"
    library.add("one.png", picture(RED))
    library.add("copy.png", picture(RED))
    library.check()
    library.scan_all()
    assert recognizer.seen.read_text() == "photo\n"


def test_a_lost_preview_is_made_again(library: Library):
    library.add("one.png", picture(RED))
    library.check()
    library.scan_all()
    library.storage.preview(hashlib.sha256(picture(RED)).digest()).unlink()
    library.upload(picture(RED))
    library.run("UPDATE scan_jobs SET state = 'waiting'")
    library.scan_all()
    assert library.count("faces") == 1
    assert library.previews_fit()


def test_lost_previews_come_back_without_a_new_scan(
    library: Library, recognizer: FakeRecognizer, tmp_path: Path
):
    """R7: nightly backups do not hold previews. Names, answers and faces stay (P5)."""
    library.add("one.png", picture(WHITE))
    library.add("copy.png", picture(WHITE))
    library.check()
    library.upload(picture(WHITE, 1))
    library.scan_all()
    library.run("INSERT INTO people (name) VALUES ('Anna')")
    library.run(
        "INSERT INTO answers (face_id, person_id, answer) SELECT f.id, p.id, 'yes'"
        " FROM faces f, people p"
    )
    tables = ("photos", "photo_files", "faces", "face_vectors", "people", "answers")
    before = {name: library.ask(f"SELECT * FROM {name} ORDER BY 1") for name in tables}
    look_through_previews(library.engine, library.storage)
    assert {job[0] for job in library.jobs().values()} == {"done"}, "nothing was missing"  # type: ignore[index]

    shutil.rmtree(library.storage.previews)
    recognizer.seen = tmp_path / "seen"
    look_through_previews(library.engine, library.storage)
    assert {job[0] for job in library.jobs().values()} == {"waiting"}  # type: ignore[index]
    (library.root / "copy.png").unlink()  # as if it was in a folder that is off now
    library.scan_all()
    assert library.previews_fit()
    assert not recognizer.seen.exists(), "faces were looked for again"
    assert {name: library.ask(f"SELECT * FROM {name} ORDER BY 1") for name in tables} == before


def test_an_upload_without_its_file_does_not_wait_for_ever(library: Library):
    library.upload(picture(RED))
    library.scan_all()
    shutil.rmtree(library.storage.previews)
    shutil.rmtree(library.storage.uploads)
    look_through_previews(library.engine, library.storage)
    assert [job[0] for job in library.jobs().values()] == ["done"]  # type: ignore[index]
    assert library.count("photos") == 1


def test_the_space_for_previews_is_added_up(library: Library):
    """R8"""
    library.add("one.png", picture(RED))
    library.check()
    library.scan_all()
    look_through_previews(library.engine, library.storage)
    [preview] = [file for file in library.storage.previews.rglob("*") if file.is_file()]
    assert library.ask("SELECT size FROM preview_space") == [(preview.stat().st_size,)]


# A5: photos that cannot be scanned


def test_damaged_photos_are_skipped_with_the_reason(library: Library):
    library.add("damaged.png", picture(RED)[:60])
    library.add("good.png", picture(RED))
    library.check()
    library.scan_all()
    assert library.jobs() == {
        "damaged.png": ("skipped", 1, "damaged"),
        "good.png": ("done", 1, None),
    }


@pytest.mark.parametrize("error", [MemoryError(), RuntimeError("private.jpg")])
def test_a_photo_that_keeps_failing_is_skipped_after_the_others(
    library: Library,
    recognizer: FakeRecognizer,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
):
    real = recognizer.find

    def find(image: Image.Image) -> list[FoundFace]:
        if image.height == 32:
            raise error
        return real(image)

    monkeypatch.setattr(recognizer, "find", find)
    monkeypatch.setattr(scan, "RETRY_AFTER", 0)
    library.add("bad.png", picture(RED))
    library.check()
    library.add("good.png", picture(RED, 1))
    library.check()
    photos = library.scanner()
    assert photos.scan_next()
    assert library.jobs()["bad.png"] == ("waiting", 1, None)
    assert photos.scan_next()
    assert library.jobs()["good.png"] == ("done", 1, None)
    while photos.scan_next():
        pass
    assert library.jobs()["bad.png"] == ("skipped", 3, "failed")
    assert "private" not in caplog.text
    assert library.previews_fit()


def test_faces_that_cannot_be_stored_leave_no_half_photo(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    good = FoundFace(0, 0, 1, 1, (0.5,) * 10, 1, (1.0,))
    outside = FoundFace(0, 0, 1.5, 1, (0.5,) * 10, 1, (1.0,))

    def find(image: Image.Image) -> list[FoundFace]:
        return [good, outside]

    monkeypatch.setattr(recognizer, "find", find)
    monkeypatch.setattr(scan, "RETRY_AFTER", 0)
    library.upload(picture(RED))
    library.scan_all()
    assert list(library.jobs().values()) == [("skipped", 3, "failed")]
    assert library.count("photos") == library.count("faces") == 0
    assert library.previews_fit()


# Not the photo's fault


def test_a_folder_that_is_off_stops_only_its_own_photos(library: Library):
    library.add("one.png", picture(RED))
    library.add("two.png", picture(RED, 1))
    library.check()
    library.root.rename(library.root.parent / "elsewhere")
    library.upload(picture(BLUE), "new.png")
    photos = library.scan_all()
    jobs = library.jobs()
    assert (jobs["one.png"], jobs["two.png"]) == (("waiting", 0, None), ("waiting", 0, None))
    assert library.count("photos") == 1

    assert folder.check_if_requested(library.engine, library.root), "to tell the owner"
    photos.folder_was_checked()
    assert library.client.get("/api/scan").json()["problem"] == "unavailable"
    assert not photos.scan_next(), "still put off, so it does not spin"

    (library.root.parent / "elsewhere").rename(library.root)
    library.check()
    photos.folder_was_checked()
    assert photos.scan_next(), "a person asked, so it tries again at once"
    assert library.client.get("/api/scan").json()["problem"] is None


def test_a_file_that_vanished_does_not_stop_the_others(library: Library):
    library.add("gone.png", picture(RED))
    library.add("stays.png", picture(RED, 1))
    library.check()
    (library.root / "gone.png").unlink()
    library.scan_all()
    assert library.jobs() == {"gone.png": ("waiting", 0, None), "stays.png": ("done", 1, None)}
    assert folder.check_if_requested(library.engine, library.root), "asked for by the scanner"
    assert set(library.jobs()) == {"stays.png"}


def test_a_link_out_of_the_folder_is_not_followed(library: Library, tmp_path: Path):
    library.add("summer/one.png", picture(RED))
    library.add("two.png", picture(BLUE))
    library.check()
    (library.root / "summer").rename(tmp_path / "private")
    (library.root / "summer").symlink_to(tmp_path / "private")
    library.scan_all()
    assert library.jobs()["summer/one.png"] == ("waiting", 0, None)


def test_a_file_that_is_still_being_written_waits(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    library.add("one.png", picture(RED))
    library.check()
    real = scan.photos.load

    def load(path: Path) -> bytes:
        data = real(path)
        with path.open("ab") as file:
            file.write(b"more")
        return data

    monkeypatch.setattr(scan.photos, "load", load)
    library.scan_all()
    assert library.jobs() == {"one.png": ("waiting", 0, None)}


def test_a_full_disk_costs_no_attempt(library: Library, monkeypatch: pytest.MonkeyPatch):
    def full(_photos: PhotoScanner, data: bytes) -> Path:
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(PhotoScanner, "write_preview", full)
    library.upload(picture(RED))
    library.scan_all()
    assert list(library.jobs().values()) == [("waiting", 0, None)]


# Races


def test_deleting_an_upload_during_its_scan(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    file_id = library.upload(picture(RED))
    during_find(monkeypatch, recognizer, lambda: library.client.delete(f"/api/uploads/{file_id}"))
    library.scan_all()
    for table in ("photos", "faces", "photo_files", "scan_jobs"):
        assert library.count(table) == 0, table
    assert library.previews_fit()
    assert not any(library.storage.uploads.iterdir())


def test_a_file_that_changes_during_its_scan_is_scanned_again(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    library.add("one.png", picture(RED))
    library.check()

    def edit() -> None:
        library.add("one.png", picture(WHITE, 5))
        library.check()

    during_find(monkeypatch, recognizer, edit)
    photos = library.scanner()
    assert photos.scan_next()
    assert library.jobs() == {"one.png": ("waiting", 0, None)}
    assert library.count("photos") == 0
    assert photos.scan_next()
    assert [row[1] for row in library.stored()] == [hashlib.sha256(picture(WHITE, 5)).hexdigest()]


def test_a_known_photo_that_is_removed_meanwhile_is_scanned_after_all(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    library.add("one.png", picture(RED))
    library.check()
    library.scan_all()
    library.upload(picture(RED))
    library.run("UPDATE photo_files SET photo_id = NULL WHERE path <> 'one.png'")
    library.run("UPDATE scan_jobs SET state = 'waiting', attempts = 0 WHERE id > 1")
    library.run("UPDATE photo_files SET missing_since = now() WHERE path = 'one.png'")
    photo = library.client.get("/api/folder").json()["gone"][0]["id"]
    real = PhotoScanner.finish
    removals = [photo]

    def finish(self: PhotoScanner, job: scan.Job, result: scan.Scanned | scan.SkipReason) -> None:
        if removals:
            answer = library.client.post("/api/folder/remove", json={"ids": [removals.pop()]})
            assert answer.json() == {"removed": 1}
        real(self, job, result)

    monkeypatch.setattr(PhotoScanner, "finish", finish)
    library.scan_all()
    assert library.count("photos") == library.count("faces") == 1
    assert library.previews_fit()


def test_two_scanners_share_the_work(library: Library, tmp_path: Path):
    for number in range(12):
        library.add(f"{number}.png", picture(RED, number // 2))  # each photo twice
    library.check()
    errors: list[BaseException] = []

    def work() -> None:
        try:
            library.scan_all()
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=work) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert set(library.jobs().values()) == {("done", 1, None)}
    assert library.count("photos") == library.count("faces") == 6
    assert library.previews_fit()


def test_a_photo_in_work_is_not_taken_by_another_scanner(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    library.upload(picture(RED))
    others: list[bool] = []
    during_find(monkeypatch, recognizer, lambda: others.append(library.scanner().scan_next()))
    library.scan_all()
    assert others == [False]
    assert list(library.jobs().values()) == [("done", 1, None)]


def test_the_lock_on_a_job_is_free_as_soon_as_the_work_ends(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    """Postgres notices a closed connection only a moment later. A photo that is tried again at once
    would then look as if another scanner had it."""

    def fail(image: Image.Image) -> list[FoundFace]:
        raise RuntimeError

    monkeypatch.setattr(recognizer, "find", fail)
    monkeypatch.setattr(scan, "RETRY_AFTER", 0)
    monkeypatch.setattr(scan, "MAX_ATTEMPTS", 1000)
    library.upload(picture(RED))
    photos = library.scanner()
    held = "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND database ="
    held += " (SELECT oid FROM pg_database WHERE datname = current_database())"
    # Already open, because opening one takes long enough to hide the gap.
    with library.engine.connect() as connection:
        connection.execute(text(held))
        for _ in range(50):
            assert photos.scan_next()
            assert connection.scalar(text(held)) == 0


def test_the_website_can_change_things_during_slow_work(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    """No lock on the tables or on the job is held while faces are looked for."""

    def change() -> None:
        with Session(library.engine) as session, session.begin():
            session.execute(text("SET LOCAL lock_timeout = '1s'"))
            wait_for_other_changes(session)
            session.execute(text("UPDATE scan_jobs SET updated_at = now()"))

    library.upload(picture(RED))
    during_find(monkeypatch, recognizer, change)
    library.scan_all()
    assert list(library.jobs().values()) == [("done", 1, None)]


def test_a_busy_database_costs_no_attempt(library: Library, monkeypatch: pytest.MonkeyPatch):
    def limit(session: Session) -> None:
        session.execute(text("SET LOCAL lock_timeout = '100ms'"))

    monkeypatch.setattr(scan, "limit_waiting", limit)
    library.upload(picture(RED))
    photos = library.scanner()
    with library.engine.connect() as connection, connection.begin():
        connection.execute(text("LOCK TABLE photo_files IN SHARE ROW EXCLUSIVE MODE"))
        with pytest.raises(OperationalError):
            photos.scan_next()
    assert list(library.jobs().values()) == [("waiting", 0, None)]
    photos.later.clear()
    assert photos.scan_next()
    assert library.previews_fit()


def test_a_database_that_dies_each_time_does_not_cause_an_endless_loop(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    """A huge photo can use up the memory of the database instead of the scanner's."""

    def die(session: Session, content_hash: bytes, picture: scan.Picture) -> int:
        raise OperationalError("", None, ConnectionError())

    monkeypatch.setattr(scan, "store_photo", die)
    monkeypatch.setattr(scan, "RETRY_AFTER", 0)
    library.upload(picture(RED))
    photos = library.scanner()
    for _ in range(3):
        with pytest.raises(OperationalError):
            photos.scan_next()
    assert photos.scan_next()
    assert list(library.jobs().values()) == [("skipped", 3, "failed")]
    assert library.previews_fit()


def test_previews_without_a_photo_are_removed(library: Library):
    library.upload(picture(RED))
    library.scan_all()
    left = library.storage.preview(b"x" * 32)
    left.parent.mkdir(exist_ok=True)
    left.write_bytes(b"left behind")
    look_through_previews(library.engine, library.storage)
    assert not left.exists()
    assert library.previews_fit()


# S3: stopping and starting again


def test_stopping_abandons_the_photo_at_once_without_counting_it(
    library: Library, recognizer: FakeRecognizer
):
    library.upload(picture(RED))
    recognizer.seconds = 5
    stopping: list[bool] = []

    def keep_going() -> None:
        if library.count("scan_jobs WHERE attempts = 1"):
            stopping.append(True)
            raise Stopping

    started = time.monotonic()
    with pytest.raises(Stopping):
        library.scanner(keep_going).scan_next()
    assert time.monotonic() - started < 4
    assert stopping == [True]
    assert list(library.jobs().values()) == [("waiting", 0, None)]


def test_a_photo_that_never_ends_is_noticed(
    library: Library, recognizer: FakeRecognizer, monkeypatch: pytest.MonkeyPatch
):
    library.upload(picture(RED))
    recognizer.seconds = 5
    monkeypatch.setattr(scan, "LONGEST_SCAN", 0.1)
    with pytest.raises(Stuck):
        library.scanner().scan_next()
    assert list(library.jobs().values()) == [("waiting", 1, None)], "the attempt counts"


class Program:
    """The real scanner in its own process, with the fake face model."""

    def __init__(self, library: Library, folder: Path) -> None:
        self.seen = folder / "seen"
        settings: Settings = library.settings
        self.environment = os.environ | {
            "FACE_DATABASE_URL": settings.database_url.get_secret_value(),
            "FACE_PHOTOS_DIR": str(settings.photos_dir),
            "FACE_STORAGE_DIR": str(settings.storage_dir),
            "FACE_MODELS_DIR": str(settings.models_dir),
            "FAKE_SEEN": str(self.seen),
            "FAKE_SECONDS": "0.3",
            "TMPDIR": str(folder),
        }
        self.process: subprocess.Popen[bytes] | None = None

    def start(self) -> subprocess.Popen[bytes]:
        script = Path(__file__).parent / "fake_scanner.py"
        self.process = subprocess.Popen([sys.executable, script], env=self.environment)
        return self.process

    def examined(self) -> int:
        return len(self.seen.read_text().splitlines()) if self.seen.exists() else 0


@pytest.fixture
def program(library: Library, tmp_path: Path) -> Iterator[Program]:
    program = Program(library, tmp_path)
    yield program
    if program.process and program.process.poll() is None:
        program.process.kill()
        program.process.wait()


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 40
    while not condition():
        assert time.monotonic() < deadline, "took too long"
        time.sleep(0.02)


COLORS = [RED, GREEN, WHITE, BLUE, RED, GREEN, WHITE, RED]


def fill(library: Library) -> list[tuple[object, ...]]:
    """Adds photos, and gives what has to be stored in the end."""
    expected: list[tuple[object, ...]] = []
    vectors = {RED: "fake 1[1,0]", GREEN: "fake 1[0,1]", WHITE: "fake 1[1,0] fake 1[1,0]"}
    for number, color in enumerate(COLORS):
        data = picture(color, number)
        library.add(f"{number}.png", data)
        faces = {BLUE: 0, WHITE: 2}.get(color, 1)
        content_hash = hashlib.sha256(data).hexdigest()
        row = (f"{number}.png", content_hash, 64, 32 + number, faces, vectors.get(color))
        expected.append(row)
    return expected


@pytest.mark.parametrize("politely", [False, True])
def test_stopping_halfway_and_starting_again_repeats_and_loses_nothing(
    library: Library, program: Program, politely: bool
):
    expected = fill(library)
    process = program.start()
    wait_until(lambda: library.count("photos") >= 3 and program.examined() >= 4)
    if politely:
        asked = time.monotonic()
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
        assert time.monotonic() - asked < 5
        assert set(library.ask("SELECT attempts FROM scan_jobs WHERE state = 'waiting'")) == {(0,)}
    else:
        process.send_signal(signal.SIGKILL)
        assert process.wait(timeout=5) == -signal.SIGKILL
        # It may have died between saving a preview and giving it its name. The next one deletes
        # such a file, but only once it is so old that no other program can still be writing it.
        for left in library.storage.incoming.iterdir():
            os.utime(left, (0, 0))

    finished = library.ask("SELECT id, content_hash FROM photos ORDER BY id")
    faces = library.ask("SELECT id, photo_id FROM faces ORDER BY id")
    assert 3 <= len(finished) < len(COLORS), "stopped halfway"
    stored = library.stored()  # once, because the database may still be saving the last photo
    assert stored == [row for row in expected if row in stored]

    process = program.start()
    wait_until(lambda: library.count("scan_jobs WHERE state = 'waiting'") == 0)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=5) == 0

    assert library.stored() == expected
    assert library.ask("SELECT id, content_hash FROM photos ORDER BY id")[: len(finished)] == (
        finished
    )
    assert library.ask("SELECT id, photo_id FROM faces ORDER BY id")[: len(faces)] == faces
    assert len(COLORS) <= program.examined() <= len(COLORS) + 1, "only the interrupted one again"
    assert library.previews_fit()


def test_a_photo_that_kills_the_scanner_ends_up_skipped(library: Library, program: Program):
    library.add("deadly.png", picture(BLACK))
    library.check()
    library.add("good.png", picture(RED))
    library.check()
    program.environment["FAKE_SECONDS"] = "0"
    deaths = 0
    while library.jobs()["deadly.png"] != ("skipped", 3, "failed"):
        process = program.start()

        def has_ended(process: subprocess.Popen[bytes] = process) -> bool:
            waiting = library.count("scan_jobs WHERE state = 'waiting'")
            return process.poll() is not None or waiting == 0

        wait_until(has_ended)
        if process.poll() is not None:
            deaths += 1
            assert deaths <= 3
        process.kill()
        process.wait()
    assert deaths == 3
    assert library.jobs()["good.png"] == ("done", 1, None)
    assert library.previews_fit()


def test_checks_are_done_and_the_heartbeat_goes_on_during_a_long_scan(
    library: Library, program: Program, tmp_path: Path
):
    fill(library)
    program.environment["FAKE_SECONDS"] = "1.5"
    program.start()
    wait_until(lambda: program.examined() >= 1)
    heartbeat = tmp_path / scanner.HEARTBEAT.name
    before = heartbeat.stat().st_mtime
    library.add("late.png", picture(BLUE, 50))
    assert library.client.post("/api/folder/check").status_code == 202
    wait_until(lambda: "late.png" in library.jobs())
    assert library.count("scan_jobs WHERE state = 'waiting'") > 2, "between two photos"
    assert heartbeat.stat().st_mtime > before


def test_groups_appear_while_the_scan_is_still_running(library: Library, program: Program):
    """S5"""
    fill(library)
    program.environment["FAKE_SECONDS"] = "1"
    program.start()
    wait_until(lambda: library.count("people") > 0)
    assert library.count("scan_jobs WHERE state = 'waiting'") > 0

    wait_until(
        lambda: (
            library.count("scan_jobs WHERE state = 'waiting'") == 0
            and library.count("photos WHERE matched_with IS NULL") == 1  # the one without a face
        )
    )
    # One group is red or white and one is green. The second face in each white photo cannot be the
    # same person as the first. Those two are alike, but may form a group of their own.
    colors = "SELECT DISTINCT person_id, vector::text FROM face_people JOIN face_vectors v"
    colors += " USING (face_id)"
    assert sorted(str(row[1]) for row in library.ask(colors)) == ["[0,1]", "[1,0]", "[1,0]"]


# S2: progress and previews for the web interface


def test_progress_counts_the_folder_and_uploads(library: Library):
    library.add("one.png", picture(WHITE))
    library.add("damaged.png", picture(RED)[:60])
    library.add("notes.txt", b"not a photo, so not counted")
    assert library.client.get("/api/scan").json()["checking"] is True
    library.check()
    library.upload(picture(RED, 1))
    progress = library.client.get("/api/scan").json()
    assert progress == {
        "total": 3,
        "done": 0,
        "waiting": 3,
        "movies_waiting": 0,
        "skipped": 0,
        "per_minute": None,
        "checking": False,
        "comparing": False,
        "problem": None,
        "problem_folders": [],
        "photos": 0,
        "movies": 0,
        "faces": 0,
    }
    library.scan_all()
    progress = library.client.get("/api/scan").json()
    assert (progress["total"], progress["done"], progress["waiting"]) == (3, 2, 0)
    assert (progress["skipped"], progress["photos"], progress["faces"]) == (1, 2, 3)

    # The page has to know that lists can still change, although every photo is scanned.
    assert progress["comparing"] is True
    while Copies(library.engine, library.storage).join_waiting():
        pass
    assert library.client.get("/api/scan").json()["comparing"] is False


def test_the_speed_comes_from_the_last_photos(library: Library):
    for number in range(50):
        library.add(f"{number}.png", picture(RED, number))
    library.check()

    def speeds() -> list[float | None]:
        return [library.client.get(f"/api/{of}").json()["per_minute"] for of in ("scan", "folder")]

    def finish(photos: str, ago: str) -> None:
        library.run(
            f"UPDATE scan_jobs SET state = 'done', updated_at = now() - {ago} WHERE id IN"
            f" (SELECT id FROM scan_jobs ORDER BY id {photos})"
        )

    assert speeds() == [None, None]
    finish("LIMIT 1", "interval '2 hours'")
    finish("OFFSET 1 LIMIT 8", "interval '20 seconds'")  # all at once, so nobody scanned them
    assert speeds() == [None, None]
    finish("OFFSET 9 LIMIT 5", "id * interval '1 second'")
    library.run("UPDATE scan_jobs SET updated_at = updated_at + interval '9 seconds'")
    for speed in speeds():
        assert speed
        assert 20 < speed < 30, "5 photos in about 11 seconds"

    # Only the last 30 count, and only while something is waiting.
    finish("OFFSET 9 LIMIT 40", "((SELECT max(id) FROM scan_jobs) - id) * interval '0.1 seconds'")
    for speed in speeds():
        assert speed
        assert 300 < speed <= 600
    finish("OFFSET 49", "interval '0'")
    assert speeds() == [None, None]


def test_photos_of_a_folder_that_was_disconnected_are_not_waited_for(library: Library):
    library.add("one.png", picture(RED))
    library.check()
    client = TestClient(create_app(library.settings.model_copy(update={"photos_dir": None})))
    client.post("/api/login", json={"name": "Owner", "password": "a long password"})
    progress = client.get("/api/scan").json()
    assert (progress["total"], progress["checking"]) == (0, False)


def test_photos_are_listed_in_pages_with_the_newest_first(library: Library):
    for number in range(5):
        library.upload(picture(BLUE, number))
    library.scan_all()

    def page(**options: int) -> tuple[list[int], bool]:
        answer = library.client.get("/api/photos", params={"limit": 2, **options}).json()
        return [photo["id"] for photo in answer["photos"]], answer["has_older"]

    first, _ = page()
    assert first == sorted(first, reverse=True)
    pages = [first]
    has_older = True
    while has_older:
        ids, has_older = page(before=pages[-1][-1])
        pages.append(ids)
    assert [len(ids) for ids in pages] == [2, 2, 1]
    assert len({number for ids in pages for number in ids}) == 5


def test_previews_are_private_and_checked_every_time(library: Library):
    file_id = library.upload(picture(RED))
    library.scan_all()
    address = f"/api/photos/{library.client.get('/api/photos').json()['photos'][0]['id']}/preview"
    answer = library.client.get(address)
    assert (answer.status_code, answer.headers["content-type"]) == (200, "image/jpeg")
    assert answer.headers["cache-control"] == "private, no-cache"
    assert answer.content.startswith(b"\xff\xd8")
    known = {"If-None-Match": answer.headers["etag"]}
    assert library.client.get(address, headers=known).status_code == 304

    stranger = TestClient(create_app(library.settings))
    assert stranger.get(address, headers=known).status_code == 401
    assert library.client.delete(f"/api/uploads/{file_id}").status_code == 204
    assert library.client.get(address, headers=known).status_code == 404


def test_the_reason_for_a_skipped_upload_is_listed(library: Library):
    library.upload(picture(RED))
    library.run("UPDATE scan_jobs SET state = 'skipped', reason = 'failed'")
    [listed] = library.client.get("/api/uploads").json()["uploads"]
    assert (listed["state"], listed["reason"]) == ("skipped", "failed")
