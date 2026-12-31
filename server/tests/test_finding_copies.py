"""A13: the scanner finds copies, in a new library and in one from before there were looks."""

import threading
import time
from pathlib import Path
from typing import Any

import pytest
import scenes
from fake_scanner import FakeRecognizer
from PIL import ExifTags, Image
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_helper import Command, app, command, owner, result  # noqa: F401  # pyright: ignore[reportUnusedImport]
from test_scan import Library, wait_until

from face import copies, look, matching, photos, recognition, scanner
from face.copies import Copies

SMALL = 1200


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    return Library(engine, tmp_path)


@pytest.fixture(autouse=True)
def fake_model(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRecognizer()
    monkeypatch.setattr(recognition, "load", lambda models: fake)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    monkeypatch.setattr(matching, "RULES", matching.Rules(fake.model, 0.7, 0.5, 0.7, size=2))


def find(library: Library) -> Copies:
    library.scan_all()
    finder = Copies(library.engine, library.storage)
    while finder.join_waiting():
        pass
    return finder


def shown(library: Library) -> dict[str, str | None]:
    """The files, each with the one that is shown instead."""
    rows = library.ask(
        "SELECT f.path, s.path FROM photo_files f JOIN photos p ON p.id = f.photo_id"
        " LEFT JOIN photo_files s ON s.photo_id = p.copy_of"
    )
    return {str(path): None if instead is None else str(instead) for path, instead in rows}


def taken(second: int) -> Image.Exif:
    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = (
        f"2023:07:01 12:30:{second:02}"
    )
    return exif


def test_the_scanner_finds_copies_in_any_order(library: Library):
    image = scenes.landscape()
    library.add("export/small.jpg", scenes.save(scenes.smaller(image, SMALL), quality=80))
    library.add("a.heic", scenes.save(image, "HEIF"))
    library.add("other.jpg", scenes.save(scenes.landscape(2)))
    library.add("moved.jpg", scenes.save(scenes.moved(image, 4)))
    library.check()
    find(library)
    before = {"export/small.jpg": "a.heic", "a.heic": None, "other.jpg": None, "moved.jpg": None}
    assert shown(library) == before

    library.add("nas/web.webp", scenes.save(scenes.smaller(image, 1600), "WEBP", 85))
    library.check()
    find(library)
    assert shown(library) == before | {"nas/web.webp": "a.heic"}
    assert library.count("photos") == library.count("photo_files") == 5
    assert library.previews_fit()


def test_two_shots_with_the_same_settings_both_stay(library: Library):
    image = scenes.landscape()
    camera = Image.Exif()
    camera[ExifTags.Base.Make] = "Camera"
    for number in (1, 2):
        shot = scenes.another_shot(image, number)
        library.add(f"{number}.jpg", scenes.save(shot))
    library.add("again.jpg", scenes.save(scenes.another_shot(image, 1), exif=camera))
    library.check()
    find(library)
    assert shown(library)["2.jpg"] is None
    # The same pixels with other details in the file are a copy.
    assert {shown(library)["1.jpg"], shown(library)["again.jpg"]} == {None, "1.jpg"}


def test_photos_from_different_moments_are_different(library: Library):
    image = scenes.landscape()
    library.add("a.heic", scenes.save(image, "HEIF", exif=taken(1)))
    library.add("b.jpg", scenes.save(scenes.smaller(image, SMALL), exif=taken(2)))
    library.add("c.jpg", scenes.save(scenes.smaller(image, 1600), exif=taken(1)))
    library.check()
    find(library)
    assert shown(library) == {"a.heic": None, "b.jpg": None, "c.jpg": "a.heic"}


@pytest.mark.parametrize("make", [scenes.snow, scenes.night])
def test_plain_pictures_are_shown_twice_rather_than_never(
    library: Library, monkeypatch: pytest.MonkeyPatch, make: Any
):
    monkeypatch.setattr(FakeRecognizer, "find", lambda *_: [])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    library.add("a.heic", scenes.save(make(), "HEIF"))
    library.add("b.jpg", scenes.save(scenes.smaller(make(), SMALL)))
    library.check()
    find(library)
    assert shown(library) == {"a.heic": None, "b.jpg": None}


def test_a_library_from_before_gets_looks_from_its_previews(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    image = scenes.landscape()
    library.add("a.heic", scenes.save(image, "HEIF"))
    library.add("b.jpg", scenes.save(scenes.smaller(image, SMALL)))
    library.check()
    library.scan_all()
    looks = "SELECT photo_id, look::text FROM photo_looks ORDER BY photo_id"
    [first, second] = library.ask(looks)
    library.run("DELETE FROM photo_looks")

    def never(_: object) -> None:
        raise AssertionError("no photo is opened again")

    monkeypatch.setattr(photos, "read", never)
    [(content_hash,)] = library.ask("SELECT content_hash FROM photos ORDER BY id LIMIT 1")
    assert isinstance(content_hash, bytes)
    here, there = library.storage.preview(content_hash), library.storage.previews / "lost"
    here.rename(there)  # lost for now, which holds nobody up
    finder = find(library)
    assert library.count("photo_looks") == 1
    there.rename(here)
    finder.look_again()
    while finder.join_waiting():
        pass
    assert shown(library) == {"a.heic": None, "b.jpg": "a.heic"}

    def numbers(row: tuple[object, ...]) -> list[float]:
        return [float(number) for number in str(row[1]).strip("[]").split(",")]

    for made, from_preview in zip((first, second), library.ask(looks), strict=True):
        pairs = zip(numbers(made), numbers(from_preview), strict=True)
        assert max(abs(one - other) for one, other in pairs) <= 2


def test_another_way_of_comparing_works_everything_out_again(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    image = scenes.landscape()
    for name, side in {"a": 2000, "b": 1600, "c": SMALL}.items():
        library.add(f"{name}.jpg", scenes.save(scenes.smaller(image, side)))
    library.check()
    find(library)
    joined = {"a.jpg": None, "b.jpg": "a.jpg", "c.jpg": "a.jpg"}
    assert shown(library) == joined
    [(b,)] = library.ask("SELECT photo_id FROM photo_files WHERE path = 'b.jpg'")
    assert library.client.post(f"/api/photos/{b}/different").status_code == 204
    monkeypatch.setattr(copies, "KEY", "2")
    find(library)
    assert (shown(library)["a.jpg"], shown(library)["b.jpg"]) == (None, None), "a person said so"
    monkeypatch.setattr(look, "SMALLEST", 5000)
    monkeypatch.setattr(copies, "KEY", "3")
    find(library)
    assert shown(library) == dict.fromkeys(joined)


def test_deleting_an_upload_shows_another_copy(library: Library):
    image = scenes.landscape()
    library.add("small.jpg", scenes.save(scenes.smaller(image, SMALL)))
    library.check()
    upload = library.upload(scenes.save(image), "large.jpg")
    find(library)
    assert shown(library)["small.jpg"] is not None
    assert library.client.delete(f"/api/uploads/{upload}").status_code == 204
    assert shown(library) == {"small.jpg": None}
    assert library.previews_fit()


def test_a_missing_file_shows_another_copy(library: Library):
    image = scenes.landscape()
    library.add("large.jpg", scenes.save(image))
    library.add("small.jpg", scenes.save(scenes.smaller(image, SMALL)))
    library.check()
    finder = find(library)
    file = library.root / "large.jpg"
    data = file.read_bytes()
    file.unlink()
    library.check()
    finder.look_again()
    while finder.join_waiting():
        pass
    assert shown(library) == {"large.jpg": "small.jpg", "small.jpg": None}
    library.add("large.jpg", data)
    library.check()
    finder.look_again()
    while finder.join_waiting():
        pass
    assert shown(library) == {"large.jpg": None, "small.jpg": "large.jpg"}


def test_the_scanner_itself_does_all_that(library: Library, monkeypatch: pytest.MonkeyPatch):
    image = scenes.landscape()
    library.add("a.heic", scenes.save(image, "HEIF"))
    library.add("b.jpg", scenes.save(scenes.smaller(image, SMALL)))
    library.check()
    stop = threading.Event()
    working = threading.Thread(target=scanner.run, args=(library.settings, stop))
    working.start()
    try:
        wait_until(lambda: shown(library) == {"a.heic": None, "b.jpg": "a.heic"})
    finally:
        stop.set()
        working.join(20)


def lend(library: Library, command: Command, **said: Any) -> None:  # noqa: F811
    """The scanner has the large copy, and a helper gets the small one."""
    image = scenes.landscape()
    library.add("a.heic", scenes.save(image, "HEIF"))
    library.check()
    find(library)
    small = scenes.smaller(image, SMALL)
    library.add("b.jpg", scenes.save(small))
    library.check()
    lent = command.take()
    assert lent
    size: dict[str, Any] = {"width": small.width, "height": small.height, "faces": []}
    assert command.send(lent[0], result(small.tobytes(), **size, **said)) in (200, 204)


@pytest.mark.parametrize("kind", ["with a look", "an older one", "a wrong look"])
def test_photos_from_a_helper_are_compared_too(
    library: Library,
    command: Command,  # noqa: F811
    kind: str,
):
    small = scenes.smaller(scenes.landscape(), SMALL)
    said = {
        "with a look": {"look": (look.make_look(small, None).numbers or b"").hex()},
        "an older one": {},
        "a wrong look": {"look": "00" * look.LOOK_SIZE},
    }[kind]
    lend(library, command, **said)
    assert library.count("photo_looks") == (1 if kind == "an older one" else 2)
    find(library)
    assert shown(library)["b.jpg"] == (None if kind == "a wrong look" else "a.heic")


@pytest.mark.parametrize("wrong", ["0", "zz" * look.LOOK_SIZE, "00" * (look.LOOK_SIZE + 1), 7])
def test_a_look_that_makes_no_sense_is_refused(
    library: Library,
    command: Command,  # noqa: F811
    wrong: object,
):
    library.add("b.jpg", scenes.save(scenes.landscape()))
    library.check()
    lent = command.take()
    assert lent
    assert command.send(lent[0], result(look=wrong)) == 422
    assert library.count("photo_looks") == 0


def test_a_failure_leaves_everything_shown(
    library: Library, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    library.add("secret.jpg", scenes.save(scenes.landscape()))
    library.check()
    library.scan_all()

    def fail(*_: object) -> None:
        raise ValueError("secret.jpg")

    monkeypatch.setattr(look, "make_look", fail)
    library.run("DELETE FROM photo_looks")
    finder = Copies(library.engine, library.storage)
    assert not scanner.find_copies(finder, lambda: None)
    assert "ValueError" in caplog.text and "secret" not in caplog.text


def test_finding_candidates_is_quick(library: Library):
    """20,000 photos are about what the largest libraries have. On a Raspberry Pi, all of this
    takes a few times longer."""
    library.run(
        "INSERT INTO photos (content_hash, width, height)"
        " SELECT sha256(n::text::bytea), 4000, 3000 FROM generate_series(1, 20000) n"
    )
    library.run(
        "INSERT INTO photo_looks (photo_id, look, compared_with)"
        " SELECT id, array_agg((random() * 255)::real)::vector, '1'"
        f" FROM photos, generate_series(1, {look.LOOK_SIZE}) GROUP BY id"
    )
    with Session(library.engine) as session:
        before = time.monotonic()
        assert copies.candidates(session, 1) == []
        assert copies.wrongly_shown(session, 1) == []
        assert copies.next_photos(session) == []
        assert time.monotonic() - before < 2
