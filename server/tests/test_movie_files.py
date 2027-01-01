"""What belongs to a movie in the library: its preview, and a still picture for each moment."""

import io
import os
import time
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_scan import RED, Library, picture
from test_scan import recognizer as recognizer  # used by every test

from face import backup, copies
from face.copies import Copies
from face.library import delete_needless_previews
from face.scan import look_through_previews
from face.storage import Storage
from face.uploads import clear_incoming

HASH = b"m" * 32


def jpeg(color: str) -> bytes:
    file = io.BytesIO()
    Image.new("RGB", (100, 50), color).save(file, "JPEG")
    return file.getvalue()


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    """With one movie that was scanned. Two of its three faces are in the same picture."""
    library = Library(engine, tmp_path)
    file = library.root / "movie.mov"
    file.write_bytes(b"movie")
    library.run(
        "INSERT INTO sources (kind, name) VALUES ('folder', 'photos');"
        "INSERT INTO photos (content_hash, width, height, kind, length_ms, preview_at_ms)"
        f" VALUES (decode('{HASH.hex()}', 'hex'), 100, 50, 'movie', 9000, 2000);"
        "INSERT INTO photo_files (source_id, photo_id, path, size, modified_ns)"
        f" VALUES (1, 1, 'movie.mov', 5, {file.stat().st_mtime_ns});"
        "INSERT INTO scan_jobs (photo_file_id, state) VALUES (1, 'done');"
        'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence,'
        " seen_from_ms, seen_at_ms, seen_to_ms)"
        " SELECT 1, 0.2, 0.2, 0.4, 0.6, array_fill(0.5::float8, ARRAY[10]), 1, 0, at, 9000"
        " FROM unnest(ARRAY[2000, 2000, 7000]) AS at"
    )
    add_files(library.storage)
    return library


def add_files(storage: Storage) -> None:
    storage.stills(HASH).mkdir(parents=True, exist_ok=True)
    storage.preview(HASH).write_bytes(jpeg("blue"))
    storage.still(HASH, 2000).write_bytes(jpeg("red"))
    storage.still(HASH, 7000).write_bytes(jpeg("lime"))


def test_a_face_is_cut_from_the_still_of_its_moment(library: Library):
    def colour(face: int) -> tuple[bool, ...]:
        answer = library.client.get(f"/api/faces/{face}/picture")
        assert answer.status_code == 200
        with Image.open(io.BytesIO(answer.content)) as image:
            pixel = image.getpixel((5, 5))
        assert isinstance(pixel, tuple)
        return tuple(value > 100 for value in pixel)

    assert colour(1) == colour(2) == (True, False, False)
    assert colour(3) == (False, True, False)
    library.storage.still(HASH, 7000).unlink()
    assert library.client.get("/api/faces/3/picture").status_code == 404


def test_stills_are_deleted_together_with_the_preview(library: Library):
    delete_needless_previews(library.engine, library.storage, [HASH])
    assert library.previews_fit(), "the library still holds the movie"
    library.run("DELETE FROM photos")
    delete_needless_previews(library.engine, library.storage, [HASH])
    assert not library.storage.stills(HASH).exists()
    assert library.previews_fit()


def test_stills_that_belong_to_nothing_are_tidied_up(library: Library):
    storage = library.storage
    storage.still(HASH, 4000).write_bytes(jpeg("red"))  # left by a scan that was cut off
    storage.stills(b"x" * 32).mkdir(parents=True)
    storage.still(b"x" * 32, 1).write_bytes(jpeg("red"))
    look_through_previews(library.engine, storage)
    assert library.previews_fit()
    assert not storage.stills(b"x" * 32).exists()
    assert library.jobs() == {"movie.mov": ("done", 0, None)}


def test_stills_count_as_space_for_previews(library: Library):
    """R8"""
    look_through_previews(library.engine, library.storage)
    size = sum(len(jpeg(color)) for color in ("blue", "red", "lime"))
    assert library.ask("SELECT size FROM preview_space") == [(size,)]


def test_a_lost_still_puts_the_movie_back_on_the_waiting_list(library: Library):
    library.storage.still(HASH, 7000).unlink()
    look_through_previews(library.engine, library.storage)
    assert library.jobs() == {"movie.mov": ("waiting", 0, None)}


def test_a_movie_whose_scan_was_cut_off_leaves_nothing_behind(library: Library):
    incoming = library.storage.new_previews
    old, new, foreign = (incoming / name for name in ("a" * 32, "b" * 32, "@eaDir"))
    for folder in (old, new, foreign):
        folder.mkdir(parents=True)
        (folder / "1.jpg").write_bytes(b"still")
    before = time.time() - 2 * 24 * 60 * 60
    os.utime(old, (before, before))
    os.utime(foreign, (before, before))
    clear_incoming(incoming)
    assert sorted(incoming.iterdir()) == sorted([foreign, new])


def test_backups_hold_the_stills_like_the_previews(
    library: Library, empty_database: Engine, tmp_path: Path
):
    """R3. The daily ones hold neither, and then both are made again."""
    output = io.BytesIO()
    backup.create(library.engine, library.storage, output)
    other = Storage(tmp_path / "other")
    # What another library has left there
    other.stills(b"x" * 32).mkdir(parents=True)
    other.still(b"x" * 32, 1).write_bytes(b"still")
    backup.restore(empty_database, other, io.BytesIO(output.getvalue()))
    assert not other.stills(b"x" * 32).exists()
    for at_ms in (2000, 7000):
        assert (
            other.still(HASH, at_ms).read_bytes() == library.storage.still(HASH, at_ms).read_bytes()
        )


def test_movies_are_never_taken_for_copies(library: Library):
    """A13 is only for photos, however much one looks like the first picture of a movie."""
    library.storage.preview(HASH).write_bytes(jpeg("red"))
    library.upload(picture(RED))
    library.scan_all()
    finder = Copies(library.engine, library.storage)
    while finder.join_waiting():
        pass
    with Session(library.engine) as session:
        assert not copies.are_left(session)
    assert library.ask("SELECT photo_id FROM photo_looks") == [(2,)]
    assert library.count("photos WHERE copy_of IS NOT NULL") == 0
