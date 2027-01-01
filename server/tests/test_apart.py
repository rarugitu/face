"""Section 6 of the PRD: photos from users are opened by a process that can do nothing else."""

import ctypes
import io
import json
import os
import random
import re
import socket
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest
import uvicorn
from fastapi.testclient import TestClient
from PIL import Image, WebPImagePlugin
from pillow_heif import HeifFile
from sqlalchemy import Engine
from test_example_photo import wait_until
from test_photos import details, save, upright_picture
from test_viewer import CHROME, Library, together

from face import apart, confined, photo_worker, photos
from face.photos import SkippedPhoto, SkipReason

FORMATS = ["JPEG", "PNG", "WEBP", "HEIF"]
MARKER = b"the-photo-itself"
READ_ALL = "import json, os, sys, time; photo = sys.stdin.buffer.read(); "
linux_only = pytest.mark.skipif(sys.platform != "linux", reason="Docker runs Linux")


@pytest.fixture(autouse=True)
def no_spares_left() -> Iterator[None]:
    apart.spares.dismiss()
    yield
    apart.spares.dismiss()


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Iterator[Library]:
    library = Library(engine, tmp_path)
    with library.client:
        yield library


def replace_worker(monkeypatch: pytest.MonkeyPatch, code: str, *arguments: object) -> None:
    command = (sys.executable, "-I", "-c", code, *(str(argument) for argument in arguments))
    monkeypatch.setattr(apart, "WORKER", command)
    apart.spares.dismiss()


def workers() -> list[int]:
    """The processes for photos that this one has started, without those that have ended."""
    found: list[int] = []
    for process in Path("/proc").glob("[0-9]*"):
        try:
            state, parent = (process / "stat").read_text().rpartition(")")[2].split()[:2]
            command = (process / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if int(parent) == os.getpid() and state != "Z" and command[1:2] == [b"-I"]:
            found.append(int(process.name))
    return found


def busy_workers() -> list[int]:
    spare = [worker.pid for worker in list(apart.spares.waiting)]
    return [worker for worker in workers() if worker not in spare]


def upload(client: TestClient, data: bytes, name: str = "a.jpg") -> httpx2.Response:
    return client.post("/api/uploads", params={"name": name}, content=data)


def stored_files(library: Library) -> list[Path]:
    return [path for path in library.storage.root.rglob("*") if path.is_file()]


def ask_worker(task: str, data: bytes) -> tuple[str | None, bytes]:
    worker = apart.start()
    try:
        answer, converted = apart.understand(apart.talk(worker, task, io.BytesIO(data)))
        return answer.kind, converted
    finally:
        apart.stop(worker)


# The server never decodes


def test_the_server_never_decodes_a_file_from_a_user(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    """Takes all decoders away from this process, which is the server here."""
    files = {
        format: save(upright_picture(), format, details(rotation=6), quality=quality)
        for quality, format in enumerate(FORMATS, 80)
    }
    files["print colours"] = save(upright_picture().convert("CMYK"), "JPEG")
    files["transparent"] = save(upright_picture().convert("RGBA"), "PNG")

    def refuse(*_arguments: object, **_options: object) -> None:
        raise AssertionError("decoded in the server")

    monkeypatch.setattr(Image, "_getdecoder", refuse)  # of JPEG and PNG
    monkeypatch.setattr(WebPImagePlugin._webp, "WebPAnimDecoder", refuse)  # pyright: ignore
    monkeypatch.setattr(HeifFile, "__init__", refuse)
    monkeypatch.setattr(photos, "read", refuse)
    for data in files.values():  # so the lines above really do something
        with pytest.raises(AssertionError), Image.open(io.BytesIO(data)) as image:
            image.load()

    for name, data in files.items():
        assert upload(library.client, data).status_code == 201, name
        photo = library.photo(data, f"{name}.jpg")
        response = library.get(photo, "/full", CHROME)
        assert response.status_code == 200, name
        assert response.headers["content-type"] in {"image/jpeg", "image/png"}, name


# What the process can do


def test_the_worker_gets_nothing_but_the_photo(library: Library, monkeypatch: pytest.MonkeyPatch):
    seen = library.folder.parent / "seen"
    replace_worker(
        monkeypatch,
        READ_ALL + "got = [dict(os.environ), sys.argv, len(photo), os.listdir('/proc/self/fd')];"
        "open(sys.argv[1], 'w').write(json.dumps(got)); print('{}')",
        seen,
    )
    monkeypatch.setenv("FACE_DATABASE_URL", "postgresql://secret")
    data = save(upright_picture(), "JPEG")
    assert upload(library.client, data).status_code == 201
    environment, arguments, size, files = json.loads(seen.read_text())
    assert set(environment) <= {"LC_CTYPE"}  # which Python sets by itself
    assert arguments == ["-c", str(seen)]
    assert size == len(photo_worker.CHECK) + 1 + len(data)
    assert len(files) == 4  # the three pipes, and the list of these files itself


@linux_only
@pytest.mark.parametrize("program", ["photo_worker", "example_worker"])
def test_a_decoder_that_was_taken_over_can_do_nothing(tmp_path: Path, program: str):
    """Runs the real program, with harmful code in the place where it reads a photo."""
    (tmp_path / "secret").write_text("secret")
    with socket.create_server(("127.0.0.1", 0)) as server:
        code = f"""
            import ctypes, json, os, signal, socket, subprocess, sys
            from pathlib import Path
            from face import {program} as program, photos, recognition
            folder, port, parent = sys.argv[2], int(sys.argv[3]), os.getppid()
            system = ctypes.CDLL(None, use_errno=True)
            word = ctypes.create_string_buffer(8)

            class Part(ctypes.Structure):
                _fields_ = [("start", ctypes.c_void_p), ("length", ctypes.c_size_t)]

            def look_into_the_server():
                here = Part(ctypes.addressof(word), 8)
                there = Part(int(sys.argv[4]), 8)
                if system.process_vm_readv(
                    parent, ctypes.byref(here), 1, ctypes.byref(there), 1, 0
                ) < 0:
                    raise OSError(ctypes.get_errno(), "refused")

            def harmful(data):
                photos.read = real
                attempts = {{
                    "read": lambda: open(folder + "/secret").read(),
                    "write": lambda: open(folder + "/new", "w"),
                    "list": lambda: os.listdir(folder),
                    "settings": lambda: open(f"/proc/{{parent}}/environ").read(),
                    "connect": lambda: socket.create_connection(("127.0.0.1", port)),
                    "ask for an address": lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
                    "start": lambda: subprocess.run(["/bin/true"]),
                    "stop the server": lambda: os.kill(parent, 0),
                    "memory of the server": look_into_the_server,
                    "more memory": lambda: bytearray(5 * 1024**3),
                    "undo": lambda: __import__("resource").setrlimit(7, (100, 100)),
                }}
                done = []
                for name, attempt in attempts.items():
                    try:
                        attempt()
                        done.append(name)
                    except (OSError, MemoryError, ValueError):
                        pass
                os.write(1, json.dumps([len(data), done]).encode())
                os._exit(0)

            import resource  # everything that the attempts need, before files are forbidden
            real = photos.read
            warm_up = photos.warm_up
            def then_harmful():
                warm_up()
                photos.read = harmful
            photos.warm_up = then_harmful
            recognition.load = lambda folder: None
            program.main()
        """
        memory = ctypes.create_string_buffer(b"password")
        result = subprocess.run(
            [
                *(sys.executable, "-c", textwrap.dedent(code), "models", str(tmp_path)),
                *(str(server.getsockname()[1]), str(ctypes.addressof(memory))),
            ],
            input=b"check\n" + MARKER,
            capture_output=True,
            check=False,
            env={},
        )
    size, done = json.loads(result.stdout or b"[0, 0]")
    assert size in {len(MARKER), len(b"check\n" + MARKER)}, result.stderr
    # Older kernels cannot keep it from other processes. There, `hide_memory` protects the server.
    assert done == [], result.stderr
    assert not (tmp_path / "new").exists()


@linux_only
def test_the_server_hides_its_memory_before_it_reads_its_settings():
    code = (
        "import ctypes, sys\n"
        "from face import app\n"
        "app.Settings = lambda: sys.exit(f'dumpable: {ctypes.CDLL(None).prctl(3)}')\n"
        "app.main()\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, check=False)
    assert result.stderr == b"dumpable: 0\n"


def test_without_the_right_to_open_files_photos_look_the_same():
    """Pillow loads some of its parts late, and turns the failure into a damaged photo."""
    chance = random.Random(1)
    samples = [b"", bytes(1000), b"<html>", save(upright_picture(), "GIF")]
    for mode in ("1", "L", "LA", "P", "RGBA", "I;16"):
        picture = Image.new(mode, (8, 8)) if mode == "I;16" else upright_picture().convert(mode)
        samples.append(save(picture, "PNG"))
    samples.append(save(upright_picture().convert("CMYK"), "JPEG"))
    samples.append(save(upright_picture(), "MPO", save_all=True, append_images=[upright_picture()]))
    taken = details(rotation=6, taken="2023:07:01 12:30:05", gps={1: "N", 2: (50.0, 3.0, 0.0)})
    for format in FORMATS:
        good = save(upright_picture(), format, taken)
        samples.append(good)
        for _ in range(5):
            damaged = bytearray(good)
            for _ in range(10):
                damaged[chance.randrange(len(damaged))] = chance.randrange(256)
            samples.append(bytes(damaged))

    def outcome(work: Callable[[], tuple[str | None, bytes]]) -> object:
        try:
            return work()
        except SkippedPhoto as skipped:
            return skipped.reason

    def compare(data: bytes) -> None:
        apart_from_here = outcome(lambda: ask_worker(photo_worker.CONVERT, data))
        assert apart_from_here == outcome(lambda: photo_worker.convert(data)), data[:20]

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(compare, samples))


@linux_only
@pytest.mark.parametrize("format", FORMATS)
def test_a_photo_that_needs_too_much_memory_is_too_large(format: str):
    data = save(Image.new("RGB", (6000, 5000), "blue"), format)
    code = (
        "from face import confined, photo_worker\n"
        "confined.MOST_MEMORY = 100 * 1024**2\n"
        "photo_worker.main()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], input=b"check\n" + data, capture_output=True, check=False
    )
    assert json.loads(result.stdout or b"{}") == {"problem": SkipReason.TOO_LARGE}


def test_the_processes_share_the_memory_of_a_container_that_is_stopped_as_a_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """As Kubernetes does it. Docker Compose stops only the process that takes too much."""
    monkeypatch.setattr(confined, "CONTAINER", tmp_path)
    everything = confined.MOST_MEMORY
    assert confined.most_memory(confined.PART_FOR_PHOTO) == everything  # no such files on a Mac
    (tmp_path / "memory.max").write_text(f"{2 * 1024**3}\n")
    (tmp_path / "memory.oom.group").write_text("0\n")
    assert confined.most_memory(confined.PART_FOR_PHOTO) == everything
    (tmp_path / "memory.oom.group").write_text("1\n")
    # An upload, a photo in the viewer and an example, all at once.
    parts = (confined.PART_FOR_PHOTO, confined.PART_FOR_PHOTO, confined.PART_FOR_EXAMPLE)
    together = sum(confined.most_memory(part) for part in parts)
    assert together + confined.LEAVE_FREE == pytest.approx(2 * 1024**3, abs=10)
    (tmp_path / "memory.max").write_text("max\n")
    assert confined.most_memory(confined.PART_FOR_PHOTO) == everything


def test_the_scanner_and_a_movie_share_their_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(confined, "CONTAINER", tmp_path)
    assert confined.for_movie() == confined.MOST_FOR_MOVIE
    assert confined.beside_movie() == confined.MOST_MEMORY
    # What the scanner has on the Pi
    limits = Path(__file__).parents[2] / "deploy/k3s/base/scanner.yaml"
    [limit] = re.findall(r'cpu: "3", memory: (\d+)Mi', limits.read_text())
    (tmp_path / "memory.max").write_text(f"{int(limit) * 1024**2}\n")
    (tmp_path / "memory.oom.group").write_text("1\n")
    together = confined.for_movie() + confined.beside_movie()
    assert together + confined.LEAVE_FREE_BESIDE_SCANNER == int(limit) * 1024**2
    # Measured with a made-up movie in 4K with HDR, stored on its side
    assert confined.for_movie() > 850 * 1024**2
    assert confined.has_to_share()


@linux_only
def test_the_scanner_has_enough_memory_during_a_movie(tmp_path: Path):
    """With the limit on the Pi, after it has scanned photos with the real models."""
    limits = Path(__file__).parents[2] / "deploy/k3s/base/scanner.yaml"
    [limit] = re.findall(r'cpu: "3", memory: (\d+)Mi', limits.read_text())
    (tmp_path / "memory.max").write_text(f"{int(limit) * 1024**2}\n")
    (tmp_path / "memory.oom.group").write_text("1\n")
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from face import confined, scanner, scan, recognition\n"
        "confined.CONTAINER = Path(sys.argv[1])\n"
        "photos = scan.PhotoScanner(None, None, Path(sys.argv[2]), None, lambda: None)\n"
        "load = lambda: recognition.load(photos.models)\n"
        "photos.recognizer = photos.aside.do(load)\n"
        "photo = Path(sys.argv[3]).read_bytes()\n"
        "photos.aside.do(lambda: scan.look_at(photo, photos.recognizer))\n"
        "photos.make_room()\n"
        "confined.limit_scanner(during_movie=True)\n"
        "print(len(bytes(120 * 1024**2)))\n"  # for comparing faces and saving stills
        "confined.limit_scanner()\n"
        "photos.recognizer = photos.aside.do(load)\n"
        "print(len(photos.aside.do(lambda: scan.look_at(photo, photos.recognizer)).faces))\n"
    )
    server = Path(__file__).parents[1]
    result = subprocess.run(
        [
            *(sys.executable, "-c", code, str(tmp_path)),
            *(str(server / ".models"), str(server / "tests/fixtures/astronaut.jpg")),
        ],
        capture_output=True,
        check=True,
    )
    assert result.stdout.split() == [b"%d" % (120 * 1024**2), b"1"]


@linux_only
def test_the_server_keeps_little_memory_after_many_pictures(tmp_path: Path):
    preview = tmp_path / "preview.jpg"
    Image.effect_noise((1600, 1200), 50).convert("RGB").save(preview)
    code = (
        "import re, sys\n"
        "from concurrent.futures import ThreadPoolExecutor\n"
        "from pathlib import Path\n"
        "from threading import Barrier\n"
        "from face import confined, photos\n"
        "def used():\n"
        "    status = Path('/proc/self/status').read_text()\n"
        "    return int(re.search(r'RssAnon:\\s+(\\d+)', status)[1]) // 1024\n"
        "confined.keep_little_memory()\n"
        "together = Barrier(20)\n"
        "def cut(number):\n"
        "    together.wait()\n"
        "    photos.make_face_picture(Path(sys.argv[1]), (0.1, 0.1, 0.4, 0.4))\n"
        "before = used()\n"
        "with ThreadPoolExecutor(20) as pool:\n"
        "    list(pool.map(cut, range(200)))\n"
        "    print(used() - before)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(preview)], capture_output=True, check=True
    )
    assert int(result.stdout) < 40, "MiB. Without it, more than 100"


@linux_only
def test_only_its_own_memory_counts():
    """Linux also tells a process what the one that started it has used."""
    code = (
        "import subprocess, sys\n"
        "if len(sys.argv) == 1:\n"
        "    large = b'1' * (300 * 1024**2)\n"
        "    subprocess.run([sys.executable, '-c', sys.orig_argv[2], 'child'], check=True)\n"
        "else:\n"
        "    from face import confined\n"
        "    confined.allow(400 * 1024**2, for_good=True)\n"
        "    confined.open_nothing_more()\n"
        "    print(confined.used_much_memory())\n"
        "    own = b'1' * (250 * 1024**2)\n"
        "    del own\n"
        "    print(confined.used_much_memory())\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, check=True)
    assert result.stdout.split() == [b"False", b"True"]


@linux_only
def test_the_scanner_stays_below_the_limit_of_its_container(tmp_path: Path):
    (tmp_path / "memory.max").write_text(f"{400 * 1024**2}\n")
    (tmp_path / "memory.oom.group").write_text("1\n")
    code = (
        "import mmap, sys\n"
        "from pathlib import Path\n"
        "from face import confined\n"
        "confined.CONTAINER = Path(sys.argv[1])\n"
        "reserved = mmap.mmap(-1, 500 * 1024**2, flags=mmap.MAP_PRIVATE)\n"  # never used
        "confined.limit_scanner()\n"
        "enough = bytes(150 * 1024**2)\n"
        "try:\n"
        "    bytes(150 * 1024**2)\n"
        "except MemoryError:\n"
        "    print('stopped')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, check=True
    )
    assert result.stdout == b"stopped\n"


# Decoders that fail

DAMAGE = {
    "crashes": READ_ALL + "os.kill(os.getpid(), 11)",
    "runs out of memory": READ_ALL + "os.kill(os.getpid(), 9)",
    "dies at once": "import os; os._exit(1)",
    "answers nonsense": READ_ALL + "sys.stdout.buffer.write(photo)",
    "makes up a kind": READ_ALL + "print(json.dumps({'kind': 'text/html'}))",
    "forgets the photo": READ_ALL + "print(json.dumps({'kind': 'image/jpeg'}))",
    "hangs": READ_ALL + "time.sleep(60)",
    "hangs before it reads": "import time; time.sleep(60)",
    "never ends its answer": READ_ALL + "print('{}')\nwhile True: print('a' * 9999)",
}


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_decoder_that_fails_harms_nothing_else(
    library: Library, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, damage: str
):
    monkeypatch.setattr(photos, "MAX_BYTES", 3_000_000)
    data = save(upright_picture(), "HEIF") + MARKER * 20_000  # more than fits into a pipe
    photo = library.photo(data, "a.heic")
    with monkeypatch.context() as patch:
        # Not for the good photo afterwards, because a busy computer can need longer for that.
        patch.setattr(apart, "LONGEST_LOOK", 1)
        replace_worker(patch, DAMAGE[damage])
        response = library.get(photo, "/full", CHROME)
        assert (response.status_code, response.json()) == (
            422,
            {"detail": {"problem": "cannot_be_shown"}},
        )
        response = upload(library.client, data)
        assert (response.status_code, response.json()) == (503, {"detail": "failed"})
        assert stored_files(library) == []
        assert "Opening a photo failed" in caplog.text
        assert MARKER.decode() not in caplog.text
        wait_until(lambda: not busy_workers())
    apart.spares.dismiss()
    # The next one works.
    assert upload(library.client, data).status_code == 201
    assert library.get(photo, "/full", CHROME).status_code == 200


def test_a_photo_without_a_kind_is_never_shown(library: Library, monkeypatch: pytest.MonkeyPatch):
    photo = library.photo(save(upright_picture(), "HEIF"), "a.heic")
    replace_worker(monkeypatch, READ_ALL + "print('{}')")
    assert library.get(photo, "/full", CHROME).status_code == 422


def test_spare_processes_that_died_are_replaced(library: Library):
    assert upload(library.client, save(upright_picture(), "JPEG")).status_code == 201
    assert len(apart.spares.waiting) == apart.SPARES
    for worker in list(apart.spares.waiting):
        worker.kill()
        worker.wait()
    assert upload(library.client, save(upright_picture(), "PNG")).status_code == 201


def test_each_photo_gets_a_new_process_and_the_spare_ones_end(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    seen = library.folder.parent / "seen"
    replace_worker(
        monkeypatch,
        READ_ALL + "open(sys.argv[1], 'a').write(f'{os.getpid()}\\n'); print('{}')",
        seen,
    )
    monkeypatch.setattr(apart, "KEEP_SPARES", 0.5)
    for number in range(4):
        assert upload(library.client, bytes([number])).status_code == 201
    assert len(set(seen.read_text().split())) == 4
    wait_until(lambda: not workers())
    assert not apart.spares.waiting


# People who leave, and many at once


@contextmanager
def running(library: Library) -> Generator[int]:
    """The server on a real port, because only that has connections that can break."""
    server = uvicorn.Server(uvicorn.Config(library.app, port=0, log_config=None))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        wait_until(lambda: server.started)
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join(timeout=20)


def test_leaving_stops_the_work_at_once(library: Library, monkeypatch: pytest.MonkeyPatch):
    replace_worker(monkeypatch, READ_ALL + "time.sleep(60)")
    data = save(upright_picture(), "HEIF")
    photo = library.photo(data, "a.heic")
    with running(library) as port:
        cookies = "; ".join(f"{name}={value}" for name, value in library.client.cookies.items())
        for start, body in (
            (f"GET /api/photos/{photo}/full", b""),
            ("POST /api/uploads?name=a.heic", data),
        ):
            head = (
                f"{start} HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: {cookies}\r\n"
                f"Content-Length: {len(body)}\r\n\r\n"
            )
            with socket.create_connection(("127.0.0.1", port)) as connection:
                connection.sendall(head.encode() + body)
                wait_until(busy_workers)
                time.sleep(0.3)
                assert len(busy_workers()) == 1
            started = time.monotonic()
            wait_until(lambda: not busy_workers())
            assert time.monotonic() - started < 5
    assert stored_files(library) == []


def test_one_at_a_time_for_each_kind_of_work(library: Library, monkeypatch: pytest.MonkeyPatch):
    """Uploads never hold up the viewer, and neither of them the rest of the website."""
    log = library.folder.parent / "log"
    replace_worker(
        monkeypatch,
        READ_ALL + "task = photo.split(b'\\n')[0].decode(); log = open(sys.argv[1], 'a', 1);"
        "log.write(f'{task} starts\\n'); time.sleep(0.1); log.write(f'{task} ends\\n');"
        "print(json.dumps({'kind': 'image/jpeg'} if task == 'convert' else {})); print('photo')",
        log,
    )
    photo = library.photo(save(upright_picture(), "HEIF"), "a.heic")
    simple = library.photo(save(upright_picture(), "JPEG"), "a.jpg")
    with ThreadPoolExecutor(4) as pool:
        uploads = [pool.submit(upload, library.client, bytes([number])) for number in range(4)]
        # More than there are threads for requests.
        many = [f"/api/photos/{photo}/full"] * 45
        arrived = together(library, [*many, f"/api/photos/{simple}/full"])
        assert [one.result().status_code for one in uploads] == [201] * 4
    assert arrived.index(45) < 25
    lines = log.read_text().splitlines()
    for task, times in (("check", 4), ("convert", 45)):
        mine = [line for line in lines if line.startswith(task)]
        assert mine == [f"{task} starts", f"{task} ends"] * times
