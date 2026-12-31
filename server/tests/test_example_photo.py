"""F3: the photo from outside. Finds its faces with the real models, and keeps nothing of it."""

import hashlib
import io
import json
import logging
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from sqlalchemy import Engine, event, text
from sqlalchemy.pool import Pool
from test_matching import Album

from face import example_photo, matching, photos
from face.app import create_app, make_server
from face.photos import SkipReason

SERVER = Path(__file__).parents[1]
MODELS = SERVER / ".models"
MARKER = "Taken-in-the-secret-garden"
NAME = "Grandmother-of-the-secret-garden"
ADDRESS = "/api/search/example"

written: list[str] | None = None  # files that this process opens to write, while a test watches


def watch(event: str, arguments: tuple[Any, ...]) -> None:
    if written is None or event != "open":
        return
    path, mode, flags = arguments
    is_for_writing = (isinstance(mode, str) and set(mode) & set("wax+")) or (
        isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
    )
    # A number is a pipe to another process.
    if is_for_writing and not isinstance(path, int) and path != os.devnull:
        written.append(str(path))


sys.addaudithook(watch)  # cannot be removed, but does nothing outside these tests


def portrait() -> Image.Image:
    with Image.open(SERVER / "tests/fixtures/astronaut.jpg") as image:
        return image.convert("RGB")


def save(image: Image.Image, format: str = "JPEG") -> bytes:
    exif = Image.Exif()
    exif[ExifTags.Base.ImageDescription] = MARKER
    file = io.BytesIO()
    image.save(file, format, exif=exif)
    return file.getvalue()


def mirrored_portrait() -> bytes:
    return save(portrait().transpose(Image.Transpose.FLIP_LEFT_RIGHT))


def two_faces() -> Image.Image:
    group = Image.new("RGB", (1100, 512), "white")
    group.paste(portrait(), (0, 0))
    group.paste(portrait().transpose(Image.Transpose.FLIP_LEFT_RIGHT), (588, 0))
    return group


class Log(logging.Handler):
    """All that this process logs, in full. pytest's own log is empty again after each test, when
    `keeps_nothing` looks at it."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if not record.name.startswith("httpx2"):  # the client of the tests
            self.lines.append(self.format(record))  # with the traceback, if there is one

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


class Site:
    """The whole server on a real port, because only that has connections that can break."""

    def __init__(self, engine: Engine, root: Path, log: Log) -> None:
        self.engine, self.root, self.log = engine, root, log
        settings = settings_for(engine.url.render_as_string(hide_password=False))
        app = create_app(
            settings.model_copy(update={"storage_dir": root / "storage", "models_dir": MODELS})
        )
        self.server = make_server(app, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.run)
        self.thread.start()
        wait_until(lambda: self.server.started)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]
        self.client = httpx2.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=60)
        owner = {"name": "Owner", "password": "a long password"}
        assert self.client.post("/api/setup", json=owner).status_code == 200

    def stop(self) -> None:
        self.client.close()
        self.server.should_exit = True
        self.thread.join(timeout=20)
        assert not self.thread.is_alive()

    def look(self, photo: bytes):
        return self.client.post(ADDRESS, content=photo)

    def leave_after(self, photo: bytes, sent: int) -> socket.socket:
        """Sends only a part of the photo. The caller closes the connection."""
        connection = socket.create_connection(("127.0.0.1", self.port))
        cookies = "; ".join(f"{name}={value}" for name, value in self.client.cookies.items())
        head = (
            f"POST {ADDRESS} HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: {cookies}\r\n"
            f"Content-Length: {len(photo)}\r\n\r\n"
        )
        connection.sendall(head.encode() + photo[:sent])
        return connection

    def content(self) -> dict[str, list[str]]:
        """Every row of every table, and every file, as text."""
        with self.engine.connect() as connection:
            names = connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            found = {
                name: sorted(connection.scalars(text(f'SELECT t::text FROM "{name}" t')))
                for name in names
            }
        found["files"] = sorted(
            f"{file.relative_to(self.root)} {hashlib.sha256(file.read_bytes()).hexdigest()}"
            for file in self.root.rglob("*")
            if file.is_file()
        )
        return found


def wait_until(is_so: Callable[[], object]) -> None:
    deadline = time.monotonic() + 30
    while not is_so():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.02)


def workers() -> list[int]:
    """The processes that this one has started to look at photos."""
    found: list[int] = []
    for process in Path("/proc").glob("[0-9]*"):
        with suppress(OSError):
            parent = (process / "stat").read_text().rpartition(")")[2].split()[1]
            command = (process / "cmdline").read_bytes().split(b"\0")
            if int(parent) == os.getpid() and str(MODELS).encode() in command:
                found.append(int(process.name))
    return found


@pytest.fixture
def site(
    engine: Engine,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Site]:
    assert MODELS.exists(), 'The face models are missing. Run "make face-models" first.'
    caplog.set_level("INFO")
    log = Log()
    logging.getLogger().addHandler(log)
    for name in ("storage", "temporary"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "temporary"))
    monkeypatch.setattr(tempfile, "tempdir", None)  # so that it reads TMPDIR again
    # In a new environment, Python would write compiled modules while a test watches for files.
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    try:
        site = Site(engine, tmp_path, log)
        yield site
        site.stop()
    finally:
        logging.getLogger().removeHandler(log)


@contextmanager
def nothing_is_kept(site: Site) -> Generator[dict[str, list[str]]]:
    """Whatever happens, nothing may be different afterwards. The worker has its own test."""
    global written
    before = site.content()
    written = []
    try:
        yield before
        wait_until(lambda: not workers())
        assert written == []
        assert site.content() == before
        assert MARKER not in site.log.text
        assert "Traceback" not in site.log.text
        # Only the address and the status, and they say nothing about the photo.
        lines = [line for line in site.log.lines if ADDRESS in line]
        assert all(re.fullmatch(f"POST {ADDRESS}: [a-z0-9 ]+", line) for line in lines), lines
    finally:
        written = None


@pytest.fixture
def keeps_nothing(site: Site) -> Iterator[Site]:
    with nothing_is_kept(site) as before:
        assert before["photos"] == before["faces"] == before["photo_files"] == before["files"] == []
        yield site


def replace_worker(monkeypatch: pytest.MonkeyPatch, code: str, *arguments: object) -> None:
    command = (sys.executable, "-I", "-c", code, *(str(argument) for argument in arguments))
    monkeypatch.setattr(example_photo, "WORKER", command)


# Finding faces


@pytest.mark.parametrize("format", ["JPEG", "PNG", "WEBP", "HEIF"])
def test_finds_the_face_and_forgets_the_photo(keeps_nothing: Site, format: str):
    response = keeps_nothing.look(save(portrait(), format))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    answer = response.json()
    assert (answer["model"], answer["width"], answer["height"]) == (matching.RULES.model, 512, 512)
    (face,) = answer["faces"]
    assert 0.3 < face["left"] < face["right"] < 0.6
    assert set(face) == {"left", "top", "right", "bottom", "vector", "person"}
    assert face["person"] is None
    assert len(face["vector"]) == 128
    # Its numbers are in no log either.
    assert not any(str(value)[:9] in keeps_nothing.log.text for value in face["vector"])

    similar = keeps_nothing.client.post(
        "/api/search/similar", json={"model": answer["model"], "vector": face["vector"]}
    )
    assert (similar.status_code, similar.json()["total"]) == (200, 0)


def test_finds_several_faces_or_none(keeps_nothing: Site):
    left, right = keeps_nothing.look(save(two_faces())).json()["faces"]
    assert left["right"] < right["left"]
    empty = keeps_nothing.look(save(Image.new("RGB", (300, 200), "gray")))
    assert (empty.status_code, empty.json()["faces"]) == (200, [])


def test_the_preview_says_nothing_about_the_place(keeps_nothing: Site):
    response = keeps_nothing.look(save(portrait().resize((2000, 1000))))  # pyright: ignore[reportUnknownMemberType]
    preview = example_photo.ExamplePhoto.model_validate_json(response.content).preview
    with Image.open(io.BytesIO(preview)) as image:
        assert (image.format, image.size, dict(image.getexif())) == ("JPEG", (1280, 640), {})
    assert MARKER.encode() not in preview


def add_person(site: Site, name: str) -> int:
    """Puts the portrait into the library, as a confirmed face of someone with this name."""
    (face,) = site.look(save(portrait())).json()["faces"]
    album = Album(site.engine)
    return album.person(name, tuple(face["vector"]), model=matching.RULES.model)


def test_the_vector_finds_the_same_face_in_the_library(site: Site):
    add_person(site, NAME)
    answer = site.look(mirrored_portrait()).json()
    found = site.client.post(
        "/api/search/similar",
        json={"model": answer["model"], "vector": answer["faces"][0]["vector"]},
    )
    assert found.json()["total"] == 1


def test_a_recognised_face_gets_a_name_and_nothing_is_kept(site: Site):
    person = add_person(site, NAME)
    with nothing_is_kept(site) as before:
        assert (len(before["photos"]), len(before["people"]), len(before["answers"])) == (1, 1, 1)
        # A photo with someone else, as far as the software is concerned.
        both = Image.new("RGB", (1536, 512), "white")
        both.paste(portrait().resize((1024, 512)), (0, 0))  # pyright: ignore[reportUnknownMemberType]
        both.paste(portrait().transpose(Image.Transpose.FLIP_LEFT_RIGHT), (1024, 0))
        response = site.look(save(both))
        assert response.headers["cache-control"] == "no-store"
        assert NAME not in str(response.headers)
        stranger, known = response.json()["faces"]
        assert stranger["person"] is None
        assert known["person"] == {"id": person, "name": NAME}
        similar = {"model": matching.RULES.model, "vector": known["vector"]}
        assert site.client.post("/api/search/similar", json=similar).json()["total"] == 1
    # Neither the name nor the numbers of a face are in the log, and nobody is mentioned.
    assert NAME not in site.log.text
    for face in (stranger, known):
        assert not any(str(value)[:9] in site.log.text for value in face["vector"])
    assert "/api/people" not in site.log.text


def test_the_worker_gets_nothing_but_the_photo(site: Site, monkeypatch: pytest.MonkeyPatch):
    """Neither the address and password of the database, nor the people who are in it."""
    add_person(site, NAME)
    replace_worker(
        monkeypatch,
        "import json, os, sys\n"
        "photo = sys.stdin.buffer.read()\n"
        "got = [dict(os.environ), sys.argv, len(photo), os.listdir('/proc/self/fd')]\n"
        "print(json.dumps({'model': json.dumps(got), 'width': 1, 'height': 1, 'preview': '',"
        " 'faces': []}))",
    )
    monkeypatch.setenv("FACE_DATABASE_URL", "postgresql://secret")
    photo = save(portrait())
    environment, arguments, size, files = json.loads(site.look(photo).json()["model"])
    assert set(environment) <= {"LC_CTYPE"}  # which Python sets by itself
    assert arguments == ["-c", str(MODELS)]
    assert size == len(photo)
    assert len(files) == 4  # the three pipes, and the list of these files itself


def test_a_worker_cannot_make_up_a_name(site: Site, monkeypatch: pytest.MonkeyPatch):
    """A harmful photo could have taken it over."""
    person = add_person(site, NAME)
    (real,) = site.look(save(portrait())).json()["faces"]
    assert real["person"] == {"id": person, "name": NAME}
    unlike = [1.0] + [0.0] * 127
    for vector in (unlike, [1.0], [0.0] * 128, [math.nan] * 128):
        face = {**real, "vector": vector}
        answer = {
            **{"model": matching.RULES.model, "width": 1, "height": 1, "preview": ""},
            "faces": [face],
        }
        with monkeypatch.context() as patch:
            replace_worker(patch, "import sys; print(sys.argv[1])", json.dumps(answer))
            response = site.look(b"photo")
        assert response.status_code == 200, response.text
        assert [face["person"] for face in response.json()["faces"]] == [None]


def test_no_connection_to_the_database_is_held_while_waiting(
    site: Site, monkeypatch: pytest.MonkeyPatch
):
    add_person(site, NAME)
    out: set[int] = set()
    uses = 0

    def taken(_connection: object, record: object, _proxy: object) -> None:
        nonlocal uses
        uses += 1
        out.add(id(record))

    def returned(_connection: object, record: object) -> None:
        out.discard(id(record))

    replace_worker(monkeypatch, "import sys, time; sys.stdin.buffer.read(); time.sleep(60)")
    monkeypatch.setattr(example_photo, "LONGEST_LOOK", 1)
    photo = save(portrait())
    event.listen(Pool, "checkout", taken)
    event.listen(Pool, "checkin", returned)
    try:
        for sent in (len(photo) // 2, len(photo)):  # while it arrives, and while it is looked at
            before = uses
            with site.leave_after(photo, sent):
                wait_until(workers)
                assert uses > before  # to check the login
                time.sleep(0.3)
                assert workers()
                assert not out
            wait_until(lambda: not workers())
    finally:
        event.remove(Pool, "checkout", taken)
        event.remove(Pool, "checkin", returned)


# Photos that cannot be used


def test_unreadable_photos_are_refused_and_forgotten(keeps_nothing: Site):
    picture = save(portrait())
    enormous = io.BytesIO()
    Image.new("1", (20_000, 15_000)).save(enormous, "PNG")
    for data, status, reason in [
        (f"{MARKER}, not a photo".encode(), 415, SkipReason.UNSUPPORTED),
        (picture[: len(picture) // 2], 422, SkipReason.DAMAGED),
        (b"", 422, SkipReason.DAMAGED),
        (enormous.getvalue(), 413, SkipReason.TOO_LARGE),
    ]:
        response = keeps_nothing.look(data)
        assert (response.status_code, response.json()) == (status, {"detail": reason.value})


def test_files_that_are_too_large_are_refused(keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(photos, "MAX_BYTES", 1000)
    picture = save(portrait())
    assert keeps_nothing.look(picture).status_code == 413
    unannounced = keeps_nothing.client.post(ADDRESS, content=iter([picture[:900], picture[900:]]))
    assert (unannounced.status_code, unannounced.json()) == (413, {"detail": "too large"})


@pytest.mark.parametrize(
    "code",
    [
        "import os, sys; sys.stdin.buffer.read(); os.kill(os.getpid(), 9)",  # as without memory
        "import os; os._exit(1)",
        "print('{\"faces\": 1}')",
        "import sys; print(sys.stdin.buffer.read())",
        "import sys; sys.stdin.buffer.read()\nwhile True: print('a' * 99999)",
    ],
)
def test_a_worker_that_fails_says_nothing_about_the_photo(
    keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch, code: str
):
    replace_worker(monkeypatch, code)
    response = keeps_nothing.look(save(portrait().resize((2000, 2000))))  # pyright: ignore[reportUnknownMemberType]
    assert (response.status_code, response.json()) == (503, {"detail": "failed"})
    assert "Looking for faces in an example photo failed" in keeps_nothing.log.lines


def test_a_worker_that_dies_during_the_upload_is_noticed(
    keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch
):
    replace_worker(monkeypatch, "import os; os._exit(1)")
    picture = save(portrait())
    with keeps_nothing.leave_after(picture, 1000) as connection:
        wait_until(lambda: not workers())
        time.sleep(0.3)  # so that the pipe is surely broken when the rest arrives
        connection.sendall(picture[1000:])
        assert connection.recv(1000).startswith(b"HTTP/1.1 503")
    assert "Looking for faces in an example photo failed" in keeps_nothing.log.lines


def test_a_worker_that_takes_too_long_is_stopped(
    keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch
):
    replace_worker(monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(example_photo, "LONGEST_LOOK", 0.2)
    assert keeps_nothing.look(save(portrait())).status_code == 503


# People who leave


def test_nothing_stays_when_the_upload_is_cut_off(keeps_nothing: Site):
    picture = save(portrait())
    with keeps_nothing.leave_after(picture, len(picture) // 2):
        wait_until(workers)
    wait_until(lambda: not workers())
    # The next one gets its turn.
    assert keeps_nothing.look(picture).status_code == 200


def test_a_stalled_upload_does_not_block_others(
    keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(example_photo, "LONGEST_PAUSE", 0.5)
    picture = save(portrait())
    with keeps_nothing.leave_after(picture, len(picture) // 2):
        wait_until(workers)
        assert keeps_nothing.look(picture).status_code == 200


def test_leaving_stops_the_work_at_once(keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch):
    replace_worker(monkeypatch, "import sys, time; sys.stdin.buffer.read(); time.sleep(60)")
    picture = save(portrait())
    with keeps_nothing.leave_after(picture, len(picture)):
        wait_until(workers)
        time.sleep(0.5)
        assert workers()
    started = time.monotonic()
    wait_until(lambda: not workers())
    assert time.monotonic() - started < 5


def test_one_at_a_time_while_the_website_goes_on(
    keeps_nothing: Site, monkeypatch: pytest.MonkeyPatch
):
    answer: dict[str, object] = {"model": "m", "width": 1, "height": 1, "preview": "", "faces": []}
    replace_worker(
        monkeypatch,
        "import sys, time; sys.stdin.buffer.read(); time.sleep(0.7); print(sys.argv[1])",
        json.dumps(answer),
    )
    most = 0
    with ThreadPoolExecutor(3) as pool:
        waiting = [pool.submit(keeps_nothing.look, save(portrait())) for _ in range(3)]
        while not all(one.done() for one in waiting):
            most = max(most, len(workers()))
            started = time.monotonic()
            assert keeps_nothing.client.get("/api/scan").status_code == 200
            assert time.monotonic() - started < 0.5
        assert [one.result().status_code for one in waiting] == [200, 200, 200]
    assert most == 1


# The worker


@pytest.mark.skipif(sys.platform != "linux", reason="Docker runs Linux")
def test_the_worker_cannot_write_to_files_or_leave_its_memory(tmp_path: Path):
    code = (
        "import ctypes, pathlib, sys\n"
        "from face.example_worker import leave_no_trace\n"
        "leave_no_trace()\n"
        "assert ctypes.CDLL(None).prctl(3) == 0\n"  # PR_GET_DUMPABLE
        "try:\n"
        "    pathlib.Path(sys.argv[1]).write_text('photo')\n"
        "except OSError:\n"
        "    print('refused')\n"
    )
    file = tmp_path / "file"
    result = subprocess.run(
        [sys.executable, "-c", code, str(file)], capture_output=True, text=True, check=True
    )
    assert result.stdout == "refused\n"
    assert file.read_bytes() == b""


def test_the_worker_protects_itself_before_it_reads(tmp_path: Path):
    """In the order of the calls, because a harmful photo could do anything afterwards."""
    code = (
        "import sys\n"
        "from face import example_worker as worker\n"
        "worker.leave_no_trace = lambda: sys.exit('protected')\n"
        "worker.main()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        input=b"not read",
        capture_output=True,
        check=False,
    )
    assert (result.stderr, result.stdout) == (b"protected\n", b"")


@pytest.mark.skipif(sys.platform != "linux", reason="Docker runs Linux")
@pytest.mark.parametrize("format", ["JPEG", "WEBP"])
def test_a_photo_that_needs_too_much_memory_is_too_large(format: str):
    """Not counting what the libraries for the face models reserve and never use."""
    small, large = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (600, 500), "blue").save(small, format)
    Image.new("RGB", (9000, 8000), "blue").save(large, format)
    code = (
        "from face import confined, example_worker\n"
        "confined.MOST_MEMORY = 400 * 1024**2\n"
        "example_worker.main()\n"
    )
    answers = [
        json.loads(
            subprocess.run(
                [sys.executable, "-c", code, str(MODELS)],
                input=photo.getvalue(),
                capture_output=True,
                check=True,
            ).stdout
        )
        for photo in (small, large)
    ]
    assert answers[0]["faces"] == []
    assert answers[1] == {"problem": SkipReason.TOO_LARGE}


def test_without_models_it_says_so(engine: Engine):
    client = TestClient(create_app(settings_for(engine.url.render_as_string(hide_password=False))))
    client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
    assert client.post(ADDRESS, content=b"photo").status_code == 503
