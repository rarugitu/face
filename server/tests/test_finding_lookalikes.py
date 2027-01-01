"""G1: the scanner puts photos that look alike into groups, after everything else."""

import threading
import time
from collections.abc import Callable, Collection
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import bursts
import numpy as np
import pytest
import scenes
from bursts import Shot
from fake_scanner import FakeRecognizer
from PIL import ExifTags, Image
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_scan import Library, wait_until

from face import alike, confined, lookalikes, matching, photos, recognition, scanner
from face.copies import Copies
from face.look import LOOK_SIZE
from face.lookalikes import Lookalikes, count_left

type Groups = set[frozenset[str]]


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    return Library(engine, tmp_path)


@pytest.fixture(autouse=True)
def fake_model(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRecognizer()
    monkeypatch.setattr(fake, "find", lambda image: [])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    monkeypatch.setattr(recognition, "load", lambda models: fake)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    monkeypatch.setattr(matching, "RULES", matching.Rules(fake.model, 0.7, 0.5, 0.7, size=2))


def taken(time: str) -> Image.Exif:
    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = f"2026:07:{time}"
    return exif


def finish(finder: Lookalikes) -> None:
    while finder.join_waiting():
        pass


def find(library: Library) -> Lookalikes:
    library.check()
    library.scan_all()
    copies = Copies(library.engine, library.storage)
    while copies.join_waiting():
        pass
    finder = Lookalikes(library.engine, library.storage)
    finish(finder)
    return finder


def groups(library: Library) -> Groups:
    """The names of the files in each. Photos that stand alone are left out."""
    rows = library.ask(
        "SELECT string_agg(f.path, ' ') FROM lookalikes l JOIN photo_files f USING (photo_id)"
        " WHERE group_id IS NOT NULL GROUP BY group_id"
    )
    return {frozenset(str(names).split()) for (names,) in rows}


def left(library: Library) -> int:
    with Session(library.engine) as session:
        return count_left(session)


def add_shots(library: Library, *names: str, kind: str = "street", number: int = 1) -> None:
    shot = Shot(kind, number)
    for index, name in enumerate(names):
        image = bursts.take(bursts.next_shot(shot, index) if index else shot)
        library.add(name, scenes.save(image, exif=taken(f"01 12:00:{index:02}")))


# From files to groups


def test_bursts_and_copies_become_groups(library: Library):
    add_shots(library, "a1.jpg", "a2.jpg", "a3.jpg")
    first = bursts.take(Shot("street", 1))
    library.add("small.jpg", scenes.save(scenes.smaller(first, 1000)))
    library.add("tiny.webp", scenes.save(scenes.smaller(first, 300), "WEBP"))
    later = bursts.another_day(Shot("street", 1), 1)
    library.add("later.jpg", scenes.save(bursts.take(later), exif=taken("05 15:00:00")))
    library.add("other.jpg", scenes.save(bursts.take(Shot("street", 2)), exif=taken("01 12:00:01")))
    finder = find(library)
    assert groups(library) == {frozenset({"a1.jpg", "a2.jpg", "a3.jpg", "small.jpg", "tiny.webp"})}
    assert left(library) == 0
    assert library.count("lookalikes") == 7, "every photo has a look"

    shots = bursts.next_shot(later, 3)
    library.add("later2.jpg", scenes.save(bursts.take(shots), exif=taken("05 15:00:02")))
    library.check()
    library.scan_all()
    assert left(library) == 1
    finish(finder)
    assert frozenset({"later.jpg", "later2.jpg"}) in groups(library)
    assert len(groups(library)) == 2


def test_plain_and_small_photos_get_groups_too(library: Library):
    library.add("snow.jpg", scenes.save(scenes.snow()))
    library.add("snow-small.jpg", scenes.save(scenes.smaller(scenes.snow(), 300)))
    library.add("night.jpg", scenes.save(scenes.night()))
    find(library)
    assert groups(library) == {frozenset({"snow.jpg", "snow-small.jpg"})}


def test_a_library_from_before_needs_no_scan_and_no_folder(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    add_shots(library, "a.jpg", "b.jpg")
    library.check()
    library.scan_all()

    def never(_: object) -> None:
        raise AssertionError("no photo is opened again")

    monkeypatch.setattr(photos, "read", never)
    library.root.rename(library.root.with_name("off"))
    assert left(library) == 2
    finish(Lookalikes(library.engine, library.storage))
    assert groups(library) == {frozenset({"a.jpg", "b.jpg"})}


def test_a_lost_preview_is_tried_later(library: Library):
    add_shots(library, "a.jpg", "b.jpg", "c.jpg")
    library.check()
    library.scan_all()
    finder = Lookalikes(library.engine, library.storage)
    [(content_hash,)] = library.ask(
        "SELECT content_hash FROM photos p JOIN photo_files f ON f.photo_id = p.id"
        " WHERE path = 'b.jpg'"
    )
    assert isinstance(content_hash, bytes)
    here, there = library.storage.preview(content_hash), library.storage.previews / "lost"
    here.rename(there)
    finish(finder)
    assert groups(library) == {frozenset({"a.jpg", "c.jpg"})}
    assert left(library) == 1
    there.rename(here)
    assert not finder.join_waiting(), "not before the next look"
    finder.look_again()
    finish(finder)
    assert groups(library) == {frozenset({"a.jpg", "b.jpg", "c.jpg"})}


def test_photos_that_lose_their_preview_later_are_compared_again(library: Library):
    add_shots(library, "a.jpg")
    finder = find(library)
    [(content_hash,)] = library.ask("SELECT content_hash FROM photos")
    assert isinstance(content_hash, bytes)
    here, there = library.storage.preview(content_hash), library.storage.previews / "lost"
    here.rename(there)
    add_shots(library, "a.jpg", "b.jpg")
    library.check()
    library.scan_all()
    finish(finder)
    assert groups(library) == set()
    assert left(library) == 1, "only the one without a preview"
    there.rename(here)
    finder.look_again()
    finish(finder)
    assert groups(library) == {frozenset({"a.jpg", "b.jpg"})}


def test_photos_whose_files_are_gone_are_not_waited_for(library: Library):
    add_shots(library, "a.jpg")
    library.check()
    library.scan_all()
    assert left(library) == 1
    library.run("UPDATE photo_files SET missing_since = now()")
    assert left(library) == 0


def test_movies_are_left_out(library: Library):
    library.run(
        "INSERT INTO photos (content_hash, width, height, kind, length_ms, preview_at_ms)"
        " VALUES (sha256('movie'), 100, 100, 'movie', 1000, 0)"
    )
    finish(Lookalikes(library.engine, library.storage))
    assert library.count("lookalikes") == left(library) == 0


def test_another_way_of_comparing_keeps_what_people_chose(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    add_shots(library, "a.jpg", "b.jpg", "c.jpg")
    find(library)
    library.run(
        "INSERT INTO lookalike_choices (photo_id, choice, favourite_id, files)"
        " SELECT p.id, CASE WHEN p.id = best.id THEN 'favourite' ELSE 'other' END,"
        " nullif(best.id, p.id), 1 FROM photos p, (SELECT min(id) AS id FROM photos) best"
    )
    choices = library.ask("SELECT * FROM lookalike_choices ORDER BY photo_id")
    monkeypatch.setattr(lookalikes, "KEY", "another")
    monkeypatch.setattr(alike, "are_alike", lambda *_: False)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    assert left(library) == 3
    finish(Lookalikes(library.engine, library.storage))
    assert groups(library) == set()
    assert left(library) == 0
    monkeypatch.undo()
    finish(Lookalikes(library.engine, library.storage))
    assert groups(library) == {frozenset({"a.jpg", "b.jpg", "c.jpg"})}
    assert library.ask("SELECT * FROM lookalike_choices ORDER BY photo_id") == choices


# How groups grow. Here, a table says which photos are alike, and no preview is opened.


class Made:
    """Photos with the numbers 1 and up. They all have the same look."""

    def __init__(self, library: Library, monkeypatch: pytest.MonkeyPatch) -> None:
        self.library = library
        self.alike: set[frozenset[int]] = set()
        self.compared = 0
        self.during: Callable[[], None] = lambda: None
        monkeypatch.setattr(lookalikes.Views, "of", lambda _, photo: self.view(photo))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
        monkeypatch.setattr(alike, "are_alike", self.are_alike)
        self.finder = Lookalikes(library.engine, library.storage)

    def view(self, photo: lookalikes.Member) -> Any:
        return SimpleNamespace(id=photo.id, look=np.ones(LOOK_SIZE, np.float32))

    def are_alike(self, one: Any, other: Any, _: object) -> bool:
        self.compared += 1
        during, self.during = self.during, lambda: None
        during()
        return frozenset({one.id, other.id}) in self.alike

    def add(self, photo: int, like: Collection[int] = (), copy_of: int | None = None) -> None:
        """Adds a photo, and compares it with those that are there."""
        self.alike |= {frozenset({photo, other}) for other in like}
        self.library.run(
            "INSERT INTO photos (id, content_hash, width, height, copy_of) OVERRIDING SYSTEM VALUE"
            f" VALUES ({photo}, sha256('{photo}'), 1, 1, {copy_of or 'NULL'})"
        )
        self.library.run(f"SELECT setval(pg_get_serial_sequence('photos', 'id'), {photo})")
        finish(self.finder)

    def groups(self) -> list[list[int]]:
        rows = self.library.ask(
            "SELECT array_agg(photo_id ORDER BY photo_id) FROM lookalikes"
            " WHERE group_id IS NOT NULL GROUP BY group_id ORDER BY min(photo_id)"
        )
        return [list(row[0]) for row in rows]  # type: ignore[call-overload]


@pytest.fixture
def made(library: Library, monkeypatch: pytest.MonkeyPatch) -> Made:
    return Made(library, monkeypatch)


def test_no_chains(made: Made):
    for photo in range(1, 9):
        made.add(photo, like=[photo - 1])
    assert made.groups() == [[1, 2], [3, 4], [5, 6], [7, 8]]


def test_a_photo_joins_when_it_is_like_more_than_half(made: Made):
    made.add(1)
    made.add(2, like=[1])
    made.add(3, like=[1, 2])
    made.add(4, like=[1, 2])
    assert made.groups() == [[1, 2, 3, 4]]
    made.add(5, like=[1, 2])
    assert made.groups() == [[1, 2, 3, 4]], "only half"
    made.add(6, like=[1, 2, 3])
    assert made.groups() == [[1, 2, 3, 4, 6]]


def test_two_groups_become_one(made: Made):
    made.add(1)
    made.add(2, like=[1])
    made.add(3)
    made.add(4, like=[3])
    assert made.groups() == [[1, 2], [3, 4]]
    made.alike |= {frozenset(pair) for pair in ((1, 3), (2, 4))}
    made.add(5, like=[1, 2, 3, 4])
    assert made.groups() == [[1, 2, 3, 4, 5]], "4 of 6 pairs"


def test_two_groups_stay_apart_when_only_one_photo_is_like_both(made: Made):
    made.add(1)
    made.add(2, like=[1])
    made.add(3)
    made.add(4, like=[3])
    made.add(5, like=[1, 2, 3, 4])
    assert made.groups() == [[1, 2, 5], [3, 4]], "2 of 6 pairs"


def test_a_large_group_is_not_compared_as_a_whole(made: Made):
    for photo in range(1, 31):
        made.add(photo, like=range(1, photo))
    assert made.groups() == [list(range(1, 31))]
    made.compared = 0
    made.add(31, like=range(1, 31))
    assert made.compared == lookalikes.MOST_OF_GROUP
    assert len(made.groups()[0]) == 31


def test_copies_are_always_together_and_count_once(made: Made):
    made.add(1)
    made.add(2, copy_of=1)
    made.add(3, copy_of=1)
    assert made.groups() == [[1, 2, 3]]
    made.add(4)
    assert made.groups() == [[1, 2, 3]]
    made.add(5, like=[1])
    assert made.groups() == [[1, 2, 3, 5]], "like the only picture in it"


def test_the_photo_that_is_shown_is_compared_even_if_its_copy_was_there_first(made: Made):
    made.add(1)
    made.add(2)
    made.alike.add(frozenset({1, 3}))
    made.library.run(
        "INSERT INTO photos (id, content_hash, width, height) OVERRIDING SYSTEM VALUE"
        " VALUES (3, sha256('3'), 1, 1); UPDATE photos SET copy_of = 3 WHERE id = 2"
    )
    finish(made.finder)
    assert made.groups() == [[1, 2, 3]]


def test_copies_that_are_found_later(made: Made):
    for photo in (1, 2, 3, 4):
        made.add(photo, like=[photo - 1] if photo in (2, 4) else [])
    assert made.groups() == [[1, 2], [3, 4]]
    made.add(5)
    made.library.run("UPDATE photos SET copy_of = 5 WHERE id = 1")
    finish(made.finder)
    assert made.groups() == [[1, 2, 5], [3, 4]], "a lone photo joins the group of its copy"
    made.library.run("UPDATE photos SET copy_of = 5 WHERE id = 3")
    finish(made.finder)
    assert made.groups() == [[1, 2, 3, 5]], "4 is like no other picture there, and stands alone"
    assert made.library.ask("SELECT group_id FROM lookalikes WHERE photo_id = 4") == [(None,)]


def test_numbers_of_groups_are_never_used_twice(made: Made):
    made.add(1)
    made.add(2, like=[1])
    made.add(3)
    made.add(4, like=[3])
    numbers = "SELECT DISTINCT group_id FROM lookalikes WHERE group_id IS NOT NULL"
    before = {number for (number,) in made.library.ask(numbers)}
    made.library.run("DELETE FROM photos")
    made.add(100)
    made.add(101, like=[100])
    after = {number for (number,) in made.library.ask(numbers)}
    assert (len(before), len(after)) == (2, 1)
    assert not before & after


def test_a_change_during_the_comparison_makes_it_start_again(made: Made):
    made.add(1)
    made.add(2, like=[1])
    # The photo that the group would get is gone before it is stored.
    made.during = lambda: made.library.run("DELETE FROM photos WHERE id = 2")
    made.add(3, like=[1, 2])
    assert made.groups() == [[1, 3]]
    made.during = lambda: made.library.run("DELETE FROM photos WHERE id = 4")
    made.add(4, like=[1, 3])
    assert made.groups() == [[1, 3]]
    assert made.library.count("lookalikes") == 2


def test_new_photos_come_first(made: Made):
    with Session(made.library.engine) as session:
        made.library.run(
            "INSERT INTO photos (content_hash, width, height)"
            " SELECT sha256(n::text::bytea), 1, 1 FROM generate_series(1, 5) n"
        )
        found = lookalikes.next_photos(session, leave=[4])
    assert found == [5, 3, 2, 1]


# In the scanner


def scan(library: Library, until: Callable[[], bool]) -> None:
    stop = threading.Event()
    working = threading.Thread(target=scanner.run, args=(library.settings, stop))
    working.start()
    try:
        wait_until(until)
    finally:
        stop.set()
        working.join(20)
    assert not working.is_alive()


def test_the_scanner_does_it_after_everything_else(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    add_shots(library, "a.jpg", "b.jpg")
    library.check()
    done: list[str] = []
    find_similar, match = Lookalikes.join_waiting, matching.match_waiting

    def watch_similar(self: Lookalikes, *arguments: Any, **options: Any) -> bool:
        assert library.ask("SELECT FROM scan_jobs WHERE state = 'waiting'") == []
        done.append("similar")
        return find_similar(self, *arguments, **options)

    def watch_matching(*arguments: Any, **options: Any) -> bool:
        is_busy = match(*arguments, **options)
        done.append("busy" if is_busy else "matched")
        return is_busy

    monkeypatch.setattr(Lookalikes, "join_waiting", watch_similar)
    monkeypatch.setattr(matching, "match_waiting", watch_matching)
    scan(library, lambda: groups(library) == {frozenset({"a.jpg", "b.jpg"})})
    before = [done[index - 1] for index, what in enumerate(done) if what == "similar"]
    assert before and set(before) == {"matched"}
    assert done[0] != "similar"


@pytest.mark.parametrize("unfinished", [True, False])
def test_never_beside_a_movie(library: Library, monkeypatch: pytest.MonkeyPatch, unfinished: bool):
    """A movie can also be unfinished while there is nothing to do for it."""
    called: list[bool] = []
    rounds: list[bool] = []

    def go_on(self: Any, seconds: float = 1) -> bool:
        self.steps = iter(()) if unfinished else None
        rounds.append(True)
        return False

    def join_waiting(*_: object, **__: object) -> bool:
        called.append(True)
        return False

    monkeypatch.setattr(scanner.MovieScanner, "go_on", go_on)
    monkeypatch.setattr(scanner.MovieScanner, "stop", lambda self: False)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_ROUNDS", 0.01)
    monkeypatch.setattr(Lookalikes, "join_waiting", join_waiting)
    scan(library, lambda: len(rounds) > 5)
    assert bool(called) is not unfinished


def test_memory_is_given_back_once_everything_is_done(
    library: Library, monkeypatch: pytest.MonkeyPatch
):
    given_back: list[bool] = []
    monkeypatch.setattr(confined, "give_back_memory", lambda: given_back.append(True))
    add_shots(library, "a.jpg", "b.jpg")
    finder = find(library)
    assert given_back == [True]
    assert not finder.join_waiting()
    assert given_back == [True], "not in every round"


def test_a_failure_is_logged_without_names_and_holds_nobody_up(
    library: Library, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    add_shots(library, "secret.jpg", "secret2.jpg", "secret3.jpg")
    library.check()
    library.scan_all()
    real, failures = alike.make_view, [ValueError("secret.jpg")]

    def fail_once(preview: Image.Image) -> alike.View:
        if failures:
            raise failures.pop()
        return real(preview)

    monkeypatch.setattr(alike, "make_view", fail_once)
    finder = Lookalikes(library.engine, library.storage)
    assert not scanner.find_lookalikes(finder, lambda: None)
    assert "ValueError" in caplog.text and "secret" not in caplog.text
    while scanner.find_lookalikes(finder, lambda: None):
        pass
    assert left(library) == 1, "the others go on"
    finder.look_again()
    finish(finder)
    assert left(library) == 0


def test_finding_candidates_is_quick(library: Library):
    """With 20,000 photos, as in the largest libraries."""
    library.run(
        "INSERT INTO photos (content_hash, width, height, taken_at)"
        " SELECT sha256(n::text::bytea), 4000, 3000, timestamp '2020-01-01' + n * interval '1 hour'"
        " FROM generate_series(1, 20000) n"
    )
    library.run(
        "INSERT INTO lookalikes (photo_id, look, compared_with)"
        f" SELECT id, array_agg((random() * 255)::real)::vector, '{lookalikes.KEY}'"
        f" FROM photos, generate_series(1, {LOOK_SIZE}) GROUP BY id"
    )
    library.run("UPDATE photos SET copy_of = id - 1 WHERE id % 5 = 0")
    library.run("UPDATE lookalikes SET group_id = photo_id - photo_id % 5 WHERE photo_id % 5 = 0")
    library.run("UPDATE lookalikes SET group_id = photo_id + 1 WHERE photo_id % 5 = 4")
    library.run("ANALYZE")
    spent: dict[str, float] = {}

    def measured[T](name: str, work: Callable[[], T]) -> T:
        before = time.monotonic()
        result = work()
        spent[name] = round((time.monotonic() - before) * 1000, 1)
        return result

    with Session(library.engine) as session:
        this = lookalikes.find_photo(session, 1)
        assert this
        mine = lookalikes.group_of(session, this)
        found = measured("near", lambda: lookalikes.near_groups(session, this, mine))
        assert found == []
        assert measured("next", lambda: lookalikes.next_photos(session)) == []
        assert measured("apart", lambda: lookalikes.pictures_apart(session)) == []
        assert measured("left", lambda: count_left(session)) == 0
    print(spent)
    assert sum(spent.values()) < 2000
