"""M10 to M12: playing the original of a movie, and the still pictures of its moments."""

import asyncio
import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from starlette.types import Message
from test_viewer import JPEG, Library

from face import originals, reach, sending
from face.originals import Original
from face.sending import FileAnswer, OutsideFile, Part, find_part

MOVIE = bytes(range(256)) * 20
SIZE = len(MOVIE)


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    return Library(engine, tmp_path)


@pytest.fixture
def movie(library: Library) -> int:
    """In a folder, with one face that is best seen at 0:13."""
    photo = library.photo(MOVIE, "Trip/a.mov")
    library.run("UPDATE photos SET kind = 'movie', length_ms = 65000, preview_at_ms = 13000")
    library.face(photo, 0.25)
    library.run("UPDATE faces SET seen_from_ms = 12000, seen_at_ms = 13000, seen_to_ms = 40000")
    content_hash = hashlib.sha256(MOVIE).digest()
    for file in (library.storage.preview(content_hash), library.storage.still(content_hash, 13000)):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(JPEG)
    return photo


@pytest.fixture
def hashed(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Gets an entry for each file that is read as a whole."""
    found: list[int] = []
    digest = hashlib.file_digest

    def count(file: Any, name: str) -> Any:
        found.append(1)
        return digest(file, name)

    monkeypatch.setattr(originals, "known_contents", originals.KnownContents())
    monkeypatch.setattr(hashlib, "file_digest", count)
    return found


def change_time(library: Library) -> Path:
    file = library.folder / "Trip/a.mov"
    os.utime(file, (1, 1))
    return file


# M10: playing the original


def test_sends_a_whole_movie(library: Library, movie: int):
    answer = library.get(movie, "/movie")
    assert (answer.status_code, answer.content) == (200, MOVIE)
    assert answer.headers["accept-ranges"] == "bytes"
    assert answer.headers["content-length"] == str(SIZE)
    assert answer.headers["content-type"] == "video/mp4"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["content-disposition"] == "inline; filename*=UTF-8''a.mov"
    assert answer.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize(
    ("wanted", "start", "end"),
    [
        ("bytes=0-1", 0, 2),  # Safari asks for this first
        ("bytes=0-", 0, SIZE),
        ("bytes=500-", 500, SIZE),
        ("bytes=500-999", 500, 1000),
        ("bytes=-500", SIZE - 500, SIZE),
        ("bytes=-999999", 0, SIZE),
        (f"bytes=10-{SIZE * 9}", 10, SIZE),
        (f"bytes={SIZE - 1}-", SIZE - 1, SIZE),
        ("BYTES=7-7", 7, 8),
    ],
)
def test_sends_the_part_that_a_browser_asks_for(
    library: Library, movie: int, wanted: str, start: int, end: int
):
    answer = library.get(movie, "/movie", {"Range": wanted})
    assert (answer.status_code, answer.content) == (206, MOVIE[start:end])
    assert answer.headers["content-range"] == f"bytes {start}-{end - 1}/{SIZE}"
    assert answer.headers["content-length"] == str(end - start)


@pytest.mark.parametrize("wanted", [f"bytes={SIZE}-", f"bytes={SIZE}-{SIZE + 5}", "bytes=-0"])
def test_refuses_a_part_behind_the_end(library: Library, movie: int, wanted: str):
    answer = library.get(movie, "/movie", {"Range": wanted})
    assert (answer.status_code, answer.content) == (416, b"")
    assert answer.headers["content-range"] == f"bytes */{SIZE}"


@pytest.mark.parametrize(
    "wanted",
    ["bytes=-", "bytes=5-2", "bytes=0-1,5-9", "lines=1-2", "bytes=a-b", "bytes=" + "9" * 50],
)
def test_sends_everything_instead_of_several_parts_or_nonsense(wanted: str):
    assert find_part(wanted, SIZE) is None


def test_an_empty_file_has_no_parts():
    with pytest.raises(OutsideFile):
        find_part("bytes=0-", 0)


def test_parts_of_something_else_are_not_continued(library: Library, movie: int):
    tag = library.get(movie, "/movie").headers["etag"]
    some = {"Range": "bytes=5-9"}
    assert library.get(movie, "/movie", some | {"If-Range": tag}).status_code == 206
    assert library.get(movie, "/movie", some | {"If-Range": '"other"'}).content == MOVIE


def test_reads_a_movie_in_parts(library: Library, movie: int, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sending, "PART", 100)
    assert library.get(movie, "/movie", {"Range": "bytes=50-1049"}).content == MOVIE[50:1050]


def test_the_download_is_the_unchanged_file(library: Library, movie: int):
    answer = library.get(movie, "/original")
    assert answer.content == MOVIE
    assert answer.headers["content-disposition"] == "attachment; filename*=UTF-8''a.mov"


def test_a_movie_has_no_full_size_and_a_photo_cannot_be_played(library: Library, movie: int):
    photo = library.photo(JPEG, "a.jpg")
    for number, part, problem in (movie, "/full", "is_a_movie"), (photo, "/movie", "not_a_movie"):
        answer = library.get(number, part)
        assert (answer.status_code, answer.json()) == (422, {"detail": {"problem": problem}})
    assert library.get(99, "/movie").status_code == 404


def test_pages_may_only_play_what_the_app_sends(library: Library):
    rules = library.client.get("/api/health").headers["content-security-policy"]
    assert "media-src 'self';" in rules


# M10: a file that has changed


def test_a_movie_with_another_time_is_compared_only_once(
    library: Library, movie: int, hashed: list[int]
):
    change_time(library)
    assert library.get(movie, "/original/state").json() == {"problem": None}
    assert hashed == []  # that answer must not take minutes
    for start in range(5):
        answer = library.get(movie, "/movie", {"Range": f"bytes={start}-9"})
        assert answer.content == MOVIE[start:10]
    assert library.get(movie, "/original").content == MOVIE
    assert hashed == [1]


def test_a_changed_movie_is_never_sent(library: Library, movie: int, hashed: list[int]):
    file = change_time(library)
    assert library.get(movie, "/movie").content == MOVIE
    # As large as before, and with the same time as before.
    file.write_bytes(MOVIE[::-1])
    os.utime(file, (1, 1))
    for _ in range(3):
        answer = library.get(movie, "/movie", {"Range": "bytes=0-1"})
        assert (answer.status_code, answer.json()) == (409, {"detail": {"problem": "changed"}})
    assert hashed == [1, 1]
    # Now it is known, so the message next to the movie is right as well.
    assert library.get(movie, "/original/state").json() == {"problem": "changed"}


def test_a_movie_of_another_size_is_not_read(library: Library, movie: int, hashed: list[int]):
    (library.folder / "Trip/a.mov").write_bytes(b"something else")
    assert library.get(movie, "/original/state").json() == {"problem": "changed"}
    assert library.get(movie, "/movie").status_code == 409
    assert hashed == []


def test_remembers_only_the_newest_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    known = originals.KnownContents()
    monkeypatch.setattr(known, "MOST", 2)
    files = [tmp_path / str(number) for number in range(3)]
    for file in files:
        file.write_bytes(file.name.encode())
        with file.open("rb") as opened:
            assert known.read(opened) == hashlib.sha256(file.name.encode()).digest()
            assert opened.read() == file.name.encode()
    opened = [file.open("rb") for file in files]
    assert [known.find(file) is not None for file in opened] == [False, True, True]
    for file in opened:
        file.close()


def test_nobody_waits_for_a_movie_that_is_compared_except_for_that_movie(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """That can take minutes, or for ever when a NAS hangs. Photos have to go on."""
    digest = hashlib.file_digest
    started, go_on = threading.Event(), threading.Event()
    hashed: list[str] = []

    def slowly(file: Any, name: str) -> Any:
        hashed.append(Path(file.name).name)
        if file.name.endswith("movie"):
            started.set()
            assert go_on.wait(20)
        return digest(file, name)

    monkeypatch.setattr(hashlib, "file_digest", slowly)
    known = originals.KnownContents()
    for name in ("movie", "photo"):
        (tmp_path / name).write_bytes(name.encode())

    def read(name: str) -> bytes:
        with (tmp_path / name).open("rb") as file:
            return known.read(file)

    with ThreadPoolExecutor(3) as pool:
        movies = [pool.submit(read, "movie") for _ in range(2)]
        try:
            assert started.wait(10)
            photo = pool.submit(read, "photo").result(5)
        finally:
            go_on.set()
        assert photo == hashlib.sha256(b"photo").digest()
        assert [one.result(5) for one in movies] == [hashlib.sha256(b"movie").digest()] * 2
    assert sorted(hashed) == ["movie", "photo"]


def test_a_file_that_changes_while_it_is_sent_is_not_finished(
    library: Library, movie: int, monkeypatch: pytest.MonkeyPatch
):
    """Otherwise someone would save a mixture of two files, and not notice."""
    monkeypatch.setattr(sending, "PART", 1000)
    file = library.folder / "Trip/a.mov"

    async def watch() -> bytes:
        found = b""

        async def send(message: Message) -> None:
            nonlocal found
            found += message.get("body", b"")
            if len(found) == 2000:
                with file.open("r+b") as opened:
                    opened.write(MOVIE[::-1])

        async def receive() -> Message:
            await asyncio.Event().wait()
            raise AssertionError

        answer = FileAnswer(Original(file.open("rb"), "a.mov", SIZE), media_type="x", headers={})
        await answer({"type": "http"}, receive, send)
        return found

    assert asyncio.run(watch()) == MOVIE[:2000]


# M10: slow disks, and browsers that pause


class Listener:
    """A browser that takes some parts of an answer, and then only waits."""

    def __init__(self, takes: int) -> None:
        self.takes = takes
        self.parts = 0
        self.full = asyncio.Event()
        self.left = asyncio.Event()

    async def send(self, message: Message) -> None:
        if message["type"] != "http.response.body":
            return
        self.parts += 1
        if self.parts >= self.takes:
            self.full.set()
            await asyncio.Event().wait()

    async def receive(self) -> Message:
        await self.left.wait()
        return {"type": "http.disconnect"}


def test_a_paused_browser_holds_no_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sending, "PART", 100)
    file = tmp_path / "a.mov"
    file.write_bytes(MOVIE)

    async def pause_and_leave() -> None:
        found = [Original(file.open("rb"), "a.mov", SIZE) for _ in range(20)]
        listeners = [Listener(takes=2) for _ in found]
        answers = [
            asyncio.ensure_future(
                FileAnswer(one, media_type="video/mp4", headers={}, part=Part(0, SIZE))(
                    {"type": "http"}, listener.receive, listener.send
                )
            )
            for one, listener in zip(found, listeners, strict=True)
        ]
        # More of them than there are threads for reading.
        for listener in listeners:
            await asyncio.wait_for(listener.full.wait(), 10)
        assert sending.reading.borrowed_tokens == 0
        assert not any(one.file.closed for one in found)
        for listener in listeners:
            listener.left.set()
        await asyncio.wait_for(asyncio.gather(*answers), 10)
        assert all(one.file.closed for one in found)

    asyncio.run(pause_and_leave())


# M12: when the folder is off


def turn_off(library: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    def never(folder: Path, *_: object, **__: object) -> bool:
        return folder != library.folder

    monkeypatch.setattr(reach, "answers", never)


def test_says_that_the_folder_is_off_and_still_shows_pictures(
    library: Library, movie: int, monkeypatch: pytest.MonkeyPatch
):
    turn_off(library, monkeypatch)
    assert library.get(movie, "/original/state").json() == {"problem": "folder_off"}
    for part in ("/movie", "/original"):
        answer = library.get(movie, part)
        assert (answer.status_code, answer.json()) == (503, {"detail": {"problem": "folder_off"}})
    for part in ("", "/preview", "/stills/13000"):
        assert library.get(movie, part).status_code == 200


# M11: the still pictures


def test_the_details_say_when_a_face_is_seen(library: Library, movie: int):
    answer = library.get(movie).json()
    assert (answer["kind"], answer["length_ms"]) == ("movie", 65000)
    (face,) = answer["faces"]
    assert [face[f"seen_{when}_ms"] for when in ("from", "at", "to")] == [12000, 13000, 40000]


def test_sends_the_still_picture_of_a_moment(library: Library, movie: int):
    answer = library.get(movie, "/stills/13000")
    assert (answer.status_code, answer.content) == (200, JPEG)
    assert answer.headers["content-type"] == "image/jpeg"
    assert answer.headers["cache-control"] == "private, no-cache"
    tag = answer.headers["etag"]
    assert tag != library.get(movie, "/preview").headers["etag"]
    again = library.get(movie, "/stills/13000", {"If-None-Match": tag})
    assert (again.status_code, again.content) == (304, b"")


@pytest.mark.parametrize("at_ms", ["0", "13001", "12000"])
def test_only_moments_in_the_database_have_a_picture(library: Library, movie: int, at_ms: str):
    content_hash = hashlib.sha256(MOVIE).digest()
    library.storage.still(content_hash, int(at_ms)).write_bytes(JPEG)
    assert library.get(movie, f"/stills/{at_ms}").status_code == 404


@pytest.mark.parametrize("at_ms", ["-1", "x", "..%2F13000", str(2**70)])
def test_moments_that_make_no_sense(library: Library, movie: int, at_ms: str):
    assert library.get(movie, f"/stills/{at_ms}").status_code in {404, 422}


def test_a_still_that_is_not_there(library: Library, movie: int):
    library.storage.still(hashlib.sha256(MOVIE).digest(), 13000).unlink()
    assert library.get(movie, "/stills/13000").status_code == 404


# U2 and U10


@pytest.mark.parametrize("part", ["/movie", "/stills/13000"])
def test_movies_need_a_login_unless_visitors_may_look(library: Library, movie: int, part: str):
    visitor = TestClient(library.app)

    def look() -> int:
        return visitor.get(f"/api/photos/{movie}{part}").status_code

    assert look() == 401
    library.client.put("/api/visitors", json={"may_look": True})
    assert look() == 200
