"""D1, D2, D3 and D6: the details of a photo, its full size, and the original file."""

import asyncio
import hashlib
import io
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx2
import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import Engine, text
from test_photos import STORED, details, is_upright, save, upright_picture

from face import originals
from face.app import create_app
from face.storage import Storage

CHROME = {"Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"}
SAFARI = {"Accept": "image/webp,image/avif,image/jxl,image/heic,image/heic-sequence,*/*;q=0.5"}


class Library:
    def __init__(self, engine: Engine, root: Path) -> None:
        self.engine = engine
        self.folder = root / "photos"
        self.folder.mkdir()
        (self.folder / "other.txt").touch()  # so that it never looks like a disk that is off
        self.storage = Storage(root / "storage")
        settings = settings_for(engine.url.render_as_string(hide_password=False))
        self.app = create_app(
            settings.model_copy(update={"photos_dir": self.folder, "storage_dir": root / "storage"})
        )
        self.client = TestClient(self.app)
        owner = {"name": "Owner", "password": "a long password"}
        assert self.client.post("/api/setup", json=owner).status_code == 200
        self.run("INSERT INTO sources (kind, name) VALUES ('folder', 'photos')")
        self.run("INSERT INTO sources (kind, name) VALUES ('uploads', 'uploads')")

    def run(self, statement: str, **values: object) -> Any:
        with self.engine.begin() as connection:
            result = connection.execute(text(statement), values)
            return result.scalar() if result.returns_rows else None

    def photo(self, data: bytes, *paths: str, **values: object) -> int:
        """A scanned photo, and the files in the connected folder that hold it."""
        photo_id = self.run(
            "INSERT INTO photos (content_hash, width, height, taken_at, latitude, longitude,"
            " place_id) VALUES (:hash, 128, 64, :taken, :degrees, :degrees, :place) RETURNING id",
            **{"taken": None, "degrees": None, "place": None} | values,
            hash=hashlib.sha256(data).digest(),
        )
        for path in paths:
            self.file(photo_id, data, path)
        return photo_id

    def file(self, photo_id: int, data: bytes, path: str, source: str = "folder") -> Path:
        root = self.folder if source == "folder" else self.storage.uploads
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        self.run(
            "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns) SELECT id,"
            " :photo, :path, :size, :modified FROM sources WHERE kind = :source",
            photo=photo_id,
            path=path,
            size=len(data),
            modified=file.stat().st_mtime_ns,
            source=source,
        )
        return file

    def face(self, photo_id: int, left: float, person: int | None = None) -> int:
        face = self.run(
            'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
            " VALUES (:photo, :left, 0.25, :left + 0.125, 0.5, array_fill(0.5, ARRAY[10]), 1)"
            " RETURNING id",
            photo=photo_id,
            left=left,
        )
        if person:
            self.run(
                "INSERT INTO face_people (face_id, person_id, decided_by)"
                " VALUES (:face, :person, 'software')",
                face=face,
                person=person,
            )
        return face

    def get(self, photo_id: int, part: str = "", headers: dict[str, str] | None = None):
        return self.client.get(f"/api/photos/{photo_id}{part}", headers=headers)

    def expect_problem(self, photo_id: int, status: int, problem: str) -> None:
        assert self.get(photo_id, "/original/state").json() == {"problem": problem}
        for part in ("/original", "/full"):
            response = self.get(photo_id, part)
            assert (response.status_code, response.json()) == (
                status,
                {"detail": {"problem": problem}},
            )


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    return Library(engine, tmp_path)


def turned(rotation: int) -> Image.Image:
    """The picture as a file with this rotation holds it."""
    turn = STORED[rotation]
    assert turn is not None
    return upright_picture().transpose(turn)


def picture_in(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return image


JPEG = save(upright_picture(), "JPEG")
PARTS = ("", "/neighbours", "/original/state", "/original", "/full")


@pytest.mark.parametrize("part", PARTS)
def test_the_viewer_needs_a_login(library: Library, part: str):
    photo = library.photo(JPEG, "a.jpg")
    response = TestClient(library.app).get(f"/api/photos/{photo}{part}")
    assert (response.status_code, response.json()) == (401, {"detail": "not logged in"})


@pytest.mark.parametrize("part", ["", "/original/state", "/original", "/full"])
def test_unknown_photos(library: Library, part: str):
    assert library.get(12, part).status_code == 404
    assert library.get(2**70, part).status_code == 422


# D1 and D2: the details


def test_details_of_a_photo(library: Library):
    library.run(
        "INSERT INTO places (id, name, country_code, latitude, longitude, city_id) VALUES"
        " (1, 'Kraków', 'PL', 50, 20, NULL), (2, 'Old Town', 'PL', 50, 20, 1)"
    )
    photo = library.photo(
        JPEG, "2023/Trip/a.jpg", "b.jpg", taken="2023-07-01T12:30:05", degrees=50, place=2
    )
    library.file(photo, JPEG, "ab/c.jpg", source="uploads")
    library.run("UPDATE photo_files SET missing_since = now() WHERE path = '2023/Trip/a.jpg'")
    anna = library.run("INSERT INTO people (name) VALUES ('Anna') RETURNING id")
    group = library.run("INSERT INTO people (name) VALUES (NULL) RETURNING id")
    right, left = library.face(photo, 0.75, anna), library.face(photo, 0.125, group)
    middle = library.face(photo, 0.5)
    position = {"top": 0.25, "bottom": 0.5}
    assert library.get(photo).json() == {
        "id": photo,
        "width": 128,
        "height": 64,
        "taken_at": "2023-07-01T12:30:05",
        "has_location": True,
        "place": {"town": "Old Town", "city": "Kraków", "country": "PL"},
        "files": [
            {"name": "b.jpg", "folder": "", "missing": False},
            {"name": "c.jpg", "folder": None, "missing": False},
            {"name": "a.jpg", "folder": "2023/Trip", "missing": True},
        ],
        "faces": [
            {"id": left, "left": 0.125, "right": 0.25, **position}
            | {"person": {"id": group, "name": None}},
            {"id": middle, "left": 0.5, "right": 0.625, **position, "person": None},
            {"id": right, "left": 0.75, "right": 0.875, **position}
            | {"person": {"id": anna, "name": "Anna"}},
        ],
    }


def test_nothing_is_guessed(library: Library):
    answer = library.get(library.photo(JPEG)).json()
    assert (answer["taken_at"], answer["place"], answer["has_location"]) == (None, None, False)
    at_sea = library.get(library.photo(b"other", degrees=1)).json()
    assert (at_sea["place"], at_sea["has_location"]) == (None, True)


def test_neighbours_in_the_list_of_all_photos(library: Library):
    first, second, third = (library.photo(bytes([number])) for number in range(3))
    assert library.get(second, "/neighbours").json() == {"newer": third, "older": first}
    assert library.get(third, "/neighbours").json() == {"newer": None, "older": second}
    assert library.get(first, "/neighbours").json() == {"newer": second, "older": None}


# D3: the original


NAMES = [
    "a.jpg",
    'quote".jpg',
    "semi;colon.jpg",
    "back\\slash.jpg",
    "new\r\nSet-Cookie: a=b.jpg",
    "Zdjęcie ż 🎂.jpg",
    "<img onerror=alert(1)>.jpg",
    "100%41.jpg",
]


@pytest.mark.parametrize("name", NAMES)
def test_downloads_the_unchanged_file_with_its_own_name(library: Library, name: str):
    data = save(upright_picture(), "JPEG", details(rotation=6, taken="2023:07:01 12:30:05"))
    response = library.get(library.photo(data, f"Trip/{name}"), "/original")
    assert response.content == data
    assert response.headers["content-length"] == str(len(data))
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "set-cookie" not in response.headers
    start, _, encoded = response.headers["content-disposition"].partition("''")
    assert start == "attachment; filename*=UTF-8"
    assert not set(encoded) & set("\"\\;\r\n <>'")
    assert unquote(encoded) == name


def test_downloads_an_upload(library: Library):
    photo = library.photo(JPEG)
    library.file(photo, JPEG, "ab/holiday.jpg", source="uploads")
    response = library.get(photo, "/original")
    assert response.content == JPEG
    assert response.headers["content-disposition"].endswith("''holiday.jpg")


def test_sends_a_large_file_in_parts(library: Library, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(originals, "PART", 100)
    assert library.get(library.photo(JPEG, "a.jpg"), "/original").content == JPEG


# D3: full size


@pytest.mark.parametrize("format", ["JPEG", "PNG", "WEBP"])
def test_full_size_sends_what_browsers_can_show_unchanged(library: Library, format: str):
    data = save(upright_picture(), format, details(taken="2023:07:01 12:30:05"))
    response = library.get(library.photo(data, "a"), "/full", CHROME)
    assert response.content == data
    assert response.headers["content-type"] == f"image/{format.lower()}"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_browsers_turn_jpegs_themselves(library: Library):
    data = save(turned(6), "JPEG", details(rotation=6))
    assert library.get(library.photo(data, "a.jpg"), "/full", CHROME).content == data


@pytest.mark.parametrize("rotation", [2, 3, 6, 8])
@pytest.mark.parametrize("format", ["PNG", "WEBP", "HEIF"])
def test_other_rotated_photos_come_out_upright(library: Library, format: str, rotation: int):
    stored = turned(rotation)
    data = save(stored, format, details(rotation=rotation))
    response = library.get(library.photo(data, "a"), "/full", CHROME)
    assert response.headers["content-type"] == "image/jpeg"
    shown = picture_in(response.content)
    assert is_upright(shown)
    assert dict(shown.getexif()) == {}  # otherwise the browser would turn it once more


def test_a_rotation_that_browsers_do_not_see_is_applied(library: Library):
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><a tiff:Orientation="6"/></x:xmpmeta>'
    data = save(turned(6), "JPEG", xmp=xmp)
    response = library.get(library.photo(data, "a.jpg"), "/full", CHROME)
    assert response.content != data
    assert is_upright(picture_in(response.content))


def test_print_colors_are_converted(library: Library):
    data = save(upright_picture().convert("CMYK"), "JPEG")
    response = library.get(library.photo(data, "a.jpg"), "/full", CHROME)
    assert is_upright(picture_in(response.content))


def test_heic_stays_heic_only_where_the_browser_shows_it(library: Library):
    data = (Path(__file__).parent / "fixtures" / "rotated.heic").read_bytes()
    photo = library.photo(data, "a.heic")
    chrome = library.get(photo, "/full", CHROME)
    assert picture_in(chrome.content).format == "JPEG"
    assert picture_in(chrome.content).size == (64, 128)
    safari = library.get(photo, "/full", SAFARI)
    assert (safari.content, safari.headers["content-type"]) == (data, "image/heic")
    # So that a browser never shows what was kept for another one.
    assert chrome.headers["vary"] == "Accept"
    assert chrome.headers["etag"] != safari.headers["etag"]


@pytest.mark.parametrize(
    "data", [b"<html><script>alert(1)</script>", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b""]
)
def test_only_photos_are_ever_shown(library: Library, data: bytes):
    response = library.get(library.photo(data, "a.jpg"), "/full", CHROME)
    assert response.status_code == 422
    assert response.json() == {"detail": {"problem": "cannot_be_shown"}}


def test_the_browser_asks_again_but_loads_only_once(library: Library):
    photo = library.photo(JPEG, "a.jpg")
    first = library.get(photo, "/full", CHROME)
    assert first.headers["cache-control"] == "private, no-cache"
    again = library.get(photo, "/full", CHROME | {"If-None-Match": first.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")


def together(library: Library, addresses: list[str]) -> list[int]:
    """Asks for all addresses at the same moment, and gives the answers in the order of arrival."""

    async def ask() -> list[int]:
        transport = httpx2.ASGITransport(app=library.app)
        cookies = dict(library.client.cookies)
        arrived: list[int] = []
        async with httpx2.AsyncClient(
            transport=transport, base_url="http://testserver", cookies=cookies
        ) as client:

            async def get(number: int, address: str) -> None:
                assert (await client.get(address, headers=CHROME)).status_code == 200
                arrived.append(number)

            await asyncio.gather(*(get(*item) for item in enumerate(addresses)))
        return arrived

    return asyncio.run(ask())


def test_converts_one_photo_at_a_time_without_holding_up_others(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    data = save(upright_picture(), "HEIF")
    photo, simple = library.photo(data, "a.heic"), library.photo(JPEG, "a.jpg")
    busy = threading.Lock()
    convert: Callable[..., str | bytes] = originals.convert

    def slowly(*arguments: Any) -> str | bytes:
        assert busy.acquire(blocking=False), "two at the same time"
        try:
            time.sleep(0.05)
            return convert(*arguments)
        finally:
            busy.release()

    monkeypatch.setattr(originals, "convert", slowly)
    # More than there are threads for requests.
    many = [f"/api/photos/{photo}/full"] * 50
    arrived = together(library, [*many, f"/api/photos/{simple}/full"])
    assert arrived.index(50) < 25


# D6 and safety: files that are not what they were


def test_a_file_that_is_gone(library: Library):
    photo = library.photo(JPEG, "a.jpg")
    (library.folder / "a.jpg").unlink()
    library.expect_problem(photo, 410, "gone")
    library.expect_problem(library.photo(b"no files"), 410, "gone")
    assert library.get(photo).status_code == 200


def test_another_file_with_the_same_photo_takes_over(library: Library):
    photo = library.photo(JPEG, "a.jpg", "b.jpg")
    (library.folder / "a.jpg").unlink()
    response = library.get(photo, "/original")
    assert response.headers["content-disposition"].endswith("''b.jpg")


@pytest.mark.parametrize("other", [b"short", bytes(len(JPEG))])
def test_a_file_that_was_changed_is_never_sent(library: Library, other: bytes):
    photo = library.photo(JPEG, "a.jpg")
    (library.folder / "a.jpg").write_bytes(other)
    os.utime(library.folder / "a.jpg", ns=(1, 1))
    library.expect_problem(photo, 409, "changed")


def test_a_file_with_only_a_new_time_is_still_the_same(library: Library):
    photo = library.photo(JPEG, "a.jpg")
    os.utime(library.folder / "a.jpg", ns=(1, 1))
    assert library.get(photo, "/original").content == JPEG
    assert library.get(photo, "/full").content == JPEG
    assert library.get(photo, "/original/state").json() == {"problem": None}


def test_when_the_folder_is_off_the_preview_still_works(library: Library):
    photo = library.photo(JPEG, "a.jpg")
    preview = library.storage.preview(hashlib.sha256(JPEG).digest())
    preview.parent.mkdir(parents=True)
    preview.write_bytes(b"preview")
    for file in library.folder.iterdir():
        file.unlink()  # what a folder looks like when its disk is not connected
    library.expect_problem(photo, 503, "folder_off")
    library.folder.rmdir()
    library.expect_problem(photo, 503, "folder_off")
    assert library.get(photo, "/preview").content == b"preview"
    assert library.get(photo).json()["files"][0]["name"] == "a.jpg"


def test_a_file_that_may_not_be_opened(library: Library):
    photo = library.photo(JPEG, "a.jpg")
    (library.folder / "a.jpg").chmod(0)
    library.expect_problem(photo, 503, "no_access")


def test_links_are_never_followed(library: Library, tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.jpg").write_bytes(JPEG)
    photo = library.photo(JPEG, "a.jpg", "Trip/a.jpg")
    for link, target in (("a.jpg", outside / "a.jpg"), ("Trip", outside)):
        path = library.folder / link
        if path.is_dir():
            (path / "a.jpg").unlink()
            path.rmdir()
        else:
            path.unlink()
        path.symlink_to(target)
    library.expect_problem(photo, 410, "gone")


@pytest.mark.parametrize("path", ["../secret.jpg", "Trip/../../secret.jpg", "{root}/secret.jpg"])
def test_a_path_never_leads_out_of_the_folder(library: Library, tmp_path: Path, path: str):
    (tmp_path / "secret.jpg").write_bytes(JPEG)
    (library.folder / "Trip").mkdir()
    photo = library.photo(JPEG, "a.jpg")
    path = path.format(root=tmp_path)
    library.run("UPDATE photo_files SET path = :path", path=path)
    library.expect_problem(photo, 410, "gone")


def test_something_that_is_not_a_file_does_not_block(library: Library):
    photo = library.photo(JPEG, "a.jpg", "b.jpg")
    (library.folder / "a.jpg").unlink()
    os.mkfifo(library.folder / "a.jpg")
    (library.folder / "b.jpg").unlink()
    (library.folder / "b.jpg").mkdir()
    library.expect_problem(photo, 410, "gone")


def test_nothing_is_written_to_the_folder(library: Library):
    photo = library.photo(save(upright_picture(), "HEIF"), "Trip/a.heic")

    def state() -> list[tuple[str, int, int]]:
        return sorted(
            (str(file), file.stat().st_mtime_ns, file.stat().st_size)
            for file in library.folder.rglob("*")
        )

    before = state()
    for part in PARTS:
        assert library.get(photo, part).status_code == 200
    assert state() == before
