"""M1, M3, M4 and M5: from a movie in a folder to its moments in the library."""

import hashlib
import json
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from fake_scanner import FakeRecognizer, movie_worker
from made_movies import make_movie
from PIL import Image
from sqlalchemy import Engine
from test_scan import (
    BLACK,
    BLUE,
    GREEN,
    RED,
    WHITE,
    Library,
    Program,
    during_find,
    picture,
    wait_until,
)
from test_scan import program as program  # these are used by the tests below
from test_scan import recognizer as recognizer

from face import confined, folder, matching, movie_scan, reach, scanner
from face.folders import PhotoFolders
from face.helpers import Helpers, Refused
from face.movie_scan import MOST_PIXELS, MOST_TOO_LONG, Found, Message, MovieScanner, understand
from face.scan import PhotoScanner, Stopping, look_through_previews

SIZE = (64, 48)


def movie(*colors: str, number: int = 0, **options: Any) -> bytes:
    """One second for each colour. The number makes movies of the same colours different."""
    images = [Image.new("RGB", SIZE, color) for color in colors]
    metadata = {"comment": str(number), **options.pop("metadata", {})}
    seconds = options.pop("seconds", len(colors))
    return make_movie(images, seconds=seconds, fps=10, metadata=metadata, **options)


class Movies(Library):
    """A library whose scanner also knows movies."""

    def __init__(self, engine: Engine, folder: Path) -> None:
        super().__init__(engine, folder)
        self.seen = folder / "seen"
        self.open: list[MovieScanner] = []

    def movie_scanner(self, keep_going: Callable[[], None] = lambda: None) -> MovieScanner:
        models = self.settings.models_dir
        assert models
        folders = PhotoFolders(self.root)
        made = MovieScanner(
            *(self.engine, self.storage, models, folders, keep_going), time_zone="Europe/Warsaw"
        )
        self.open.append(made)
        return made

    def scan_all(self) -> PhotoScanner:
        """In the order of the scanner."""
        done = super().scan_all()
        movies = self.movie_scanner()
        while movies.go_on():
            pass
        return done

    def looked_at(self) -> list[str]:
        return self.seen.read_text().splitlines() if self.seen.exists() else []

    def moments(self) -> list[tuple[object, ...]]:
        return self.ask(
            "SELECT seen_from_ms, seen_at_ms, seen_to_ms, vector::text FROM faces"
            " JOIN face_vectors ON face_id = id ORDER BY seen_from_ms, id"
        )


@pytest.fixture
def library(engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    library = Movies(engine, tmp_path)
    use_worker(monkeypatch, movie_worker(0, library.seen))
    monkeypatch.setattr(
        matching, "RULES", matching.Rules(FakeRecognizer.model, 0.7, 0.5, 0.7, size=2)
    )
    yield library
    for one in library.open:
        one.stop()


def use_worker(monkeypatch: pytest.MonkeyPatch, command: Sequence[str]) -> None:
    monkeypatch.setattr(movie_scan, "WORKER", tuple(command))


def is_colour(file: Path, color: str) -> bool:
    expected = Image.new("RGB", (1, 1), color).getpixel((0, 0))
    with Image.open(file) as image:
        found = image.getpixel((5, 5))
    assert isinstance(found, tuple)
    assert isinstance(expected, tuple)
    return all(abs(one - other) < 40 for one, other in zip(found, expected, strict=True))


# M1, M4, M5: from a waiting file to a movie


def test_a_movie_becomes_its_moments_with_everything(library: Movies):
    library.run("INSERT INTO places VALUES (7, 'Kraków', 'PL', 50.06, 19.94, NULL)")
    data = movie(
        *(BLUE, RED, RED, BLUE, GREEN, GREEN),
        metadata={"creation_time": "2023-07-01T10:30:05Z", "location": "+50.0500+019.9400/"},
    )
    library.add("summer/one.MOV", data)
    library.check()
    library.scan_all()

    assert library.jobs() == {"summer/one.MOV": ("done", 1, None)}
    content_hash = hashlib.sha256(data).digest()
    assert library.ask(
        "SELECT content_hash, kind, width, height, taken_at::text, latitude, place_id FROM photos"
    ) == [(content_hash, "movie", *SIZE, "2023-07-01 12:30:05", 50.05, 7)]
    [(length, preview_at)] = library.ask("SELECT length_ms, preview_at_ms FROM photos")
    assert length == 6000
    red, green = library.moments()
    assert (red[0], red[2], red[3]) == (1000, 2000, "[1,0]")
    assert (green[0], green[2], green[3]) == (4000, 5000, "[0,1]")
    assert preview_at in (red[1], green[1])
    assert is_colour(library.storage.still(content_hash, int(str(red[1]))), RED)
    assert is_colour(library.storage.still(content_hash, int(str(green[1]))), GREEN)
    assert not is_colour(library.storage.preview(content_hash), BLUE)
    assert library.count("photo_looks") == 0
    assert library.previews_fit()


def test_faces_in_one_picture_share_its_still(library: Movies):
    data = movie(WHITE)
    library.add("two.mp4", data)
    library.check()
    library.scan_all()
    assert library.count("faces") == 2
    assert len(list(library.storage.stills(hashlib.sha256(data).digest()).iterdir())) == 1
    assert library.previews_fit()


def test_a_movie_without_faces_shows_its_first_picture_that_is_not_black(
    library: Movies, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    # The model with colours would end at a black picture. This one finds nothing in any.
    script = tmp_path / "worker.py"
    script.write_text(
        "from face import movie_worker, recognition\n"
        "class Nobody:\n    model = 'fake 1'\n    def find(self, image): return []\n"
        "recognition.load = lambda models: Nobody()\nmovie_worker.main()\n"
    )
    use_worker(monkeypatch, (sys.executable, str(script)))
    data = movie(BLACK, BLACK, BLUE, RED)
    library.add("one.m4v", data)
    library.add("black.mov", movie(BLACK, BLACK))
    library.check()
    library.scan_all()
    assert library.count("faces") == 0
    assert is_colour(library.storage.preview(hashlib.sha256(data).digest()), BLUE)
    assert library.ask("SELECT preview_at_ms FROM photos ORDER BY preview_at_ms") == [(0,), (2000,)]
    assert library.previews_fit()


def test_with_the_real_models(library: Movies, monkeypatch: pytest.MonkeyPatch):
    """`make face-models` downloads them."""
    server = Path(__file__).parents[1]
    monkeypatch.undo()
    library.settings.models_dir = server / ".models"
    with Image.open(server / "tests/fixtures/astronaut.jpg") as image:
        person = image.convert("RGB").resize((512, 512))
    images: list[Image.Image] = []
    for number in range(5):  # walks to the right, and is out of view in the last picture
        images.append(Image.new("RGB", (1280, 720), "gray"))
        if number < 4:
            images[-1].paste(person, (100 + 100 * number, 100))
    library.add("walk.mov", make_movie(images, seconds=5, fps=10))
    library.check()
    library.scan_all()
    assert library.jobs() == {"walk.mov": ("done", 1, None)}
    [(start, end, left, right, size)] = library.ask(
        'SELECT seen_from_ms, seen_to_ms, "left", "right", vector_dims(vector)'
        " FROM faces JOIN face_vectors ON face_id = id"
    )
    assert (start, end, size) == (0, 3000, 128)
    assert 0 < float(str(left)) < float(str(right)) < 0.7
    assert library.previews_fit()


# M1: new, changed, moved and missing movies, and Live Photos


def test_the_movie_half_of_a_live_photo_is_left_out(library: Movies):
    library.add("IMG_1.png", picture(RED))
    library.add("IMG_1.MOV", movie(GREEN))
    library.check()
    library.scan_all()
    assert library.jobs() == {"IMG_1.png": ("done", 1, None)}
    assert library.ask("SELECT kind FROM photos") == [("photo",)]


def test_a_live_photo_that_arrives_in_two_parts(library: Movies):
    library.add("IMG_1.MOV", movie(GREEN))
    library.check()
    library.add("IMG_1.png", picture(RED))
    assert library.movie_scanner().go_on(), "notices the photo before it reads the movie"
    assert library.jobs() == {"IMG_1.MOV": ("waiting", 0, None)}
    assert folder.check_if_requested(library.engine, library.root), "and asks for a check"
    assert list(library.jobs()) == ["IMG_1.png"]


@pytest.mark.parametrize("answered", [False, True])
def test_a_photo_that_comes_after_its_movie_was_scanned(library: Movies, answered: bool):
    """What the software alone had found goes. What people have said stays (P5)."""
    data = movie(GREEN)
    library.add("IMG_1.MOV", data)
    library.check()
    library.scan_all()
    if answered:
        library.run("INSERT INTO people (name) VALUES ('Anna')")
        library.run(
            "INSERT INTO answers (face_id, person_id, answer) SELECT f.id, p.id, 'yes'"
            " FROM faces f, people p"
        )
    library.add("IMG_1.png", picture(RED))
    for _ in range(2):
        library.check()
        library.scan_all()
        look_through_previews(library.engine, library.storage)
        kinds = {str(row[0]) for row in library.ask("SELECT kind FROM photos")}
        assert kinds == ({"photo", "movie"} if answered else {"photo"})
        assert library.count("photo_files WHERE missing_since IS NOT NULL") == 0
        assert library.count("answers") == int(answered)
        assert library.previews_fit()


def test_a_long_movie_with_the_name_of_a_photo_stays(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    """Cameras start counting again, so a photo can get the name of a movie that is not its half."""
    library.add("IMG_1.MOV", movie(*[GREEN] * 6))
    library.check()
    library.scan_all()
    faces = library.ask("SELECT * FROM faces")
    library.add("IMG_1.png", picture(RED))
    for _ in range(2):
        library.check()
        library.scan_all()
    assert library.jobs() == {"IMG_1.MOV": ("done", 1, None), "IMG_1.png": ("done", 1, None)}
    assert library.ask("SELECT * FROM faces WHERE seen_at_ms IS NOT NULL") == faces

    # One that nobody has scanned yet is told apart by its size.
    large = movie(*[RED] * 3, number=1)
    for module in (folder, movie_scan):
        monkeypatch.setattr(module, "LARGEST_HALF", len(large) - 1)
    library.add("IMG_2.png", picture(BLUE))
    library.add("IMG_2.MOV", large)
    library.check()
    library.scan_all()
    assert library.jobs()["IMG_2.MOV"] == ("done", 1, None)


def test_lost_stills_of_a_movie_with_the_name_of_a_photo_come_back(library: Movies):
    """Otherwise the scanner would ask for a check of the folder again and again."""
    library.add("IMG_1.MOV", movie(*[GREEN] * 6))
    library.check()
    library.scan_all()
    library.add("IMG_1.png", picture(RED))
    library.check()
    library.scan_all()
    shutil.rmtree(library.storage.previews)
    look_through_previews(library.engine, library.storage)
    library.scan_all()
    assert library.count("sources WHERE check_requested_at IS NOT NULL") == 0
    assert library.count("scan_jobs WHERE state = 'waiting'") == 0
    assert library.previews_fit()


def test_a_moved_movie_is_recognised_without_a_scan(library: Movies):
    library.add("one.mov", movie(RED, RED))
    library.check()
    library.scan_all()
    before = library.ask("SELECT * FROM faces"), library.looked_at()
    (library.root / "one.mov").rename(library.root / "other.mp4")
    library.check()
    library.scan_all()
    assert (library.ask("SELECT * FROM faces"), library.looked_at()) == before
    assert list(library.jobs()) == ["other.mp4"]


def test_the_same_movie_in_two_files_is_scanned_once(library: Movies):
    """A7"""
    for name in ("one.mov", "copy.mov"):
        library.add(name, movie(RED))
    library.check()
    library.scan_all()
    assert (library.count("photos"), library.count("faces")) == (1, 1)
    assert library.count("photo_files WHERE photo_id = 1") == 2
    assert library.looked_at() == ["movie picture"]


def test_a_changed_movie_is_scanned_again_and_a_missing_one_stays(library: Movies):
    library.add("one.mov", movie(RED))
    library.check()
    library.scan_all()
    library.add("one.mov", movie(GREEN, GREEN))
    library.check()
    library.scan_all()
    assert library.count("photos") == 2
    (library.root / "one.mov").unlink()
    library.add("photo.png", picture(BLUE))
    library.check()
    assert library.count("photos WHERE kind = 'movie'") == 2, "until the owner removes them (A8)"


def test_uploads_refuse_movies(library: Movies):
    answer = library.client.post("/api/uploads", params={"name": "a.mov"}, content=movie(RED))
    assert (answer.status_code, answer.json()["detail"]) == (415, "unsupported")
    # Also when it has the name of a photo
    answer = library.client.post("/api/uploads", params={"name": "a.jpg"}, content=movie(RED))
    assert answer.status_code == 415
    assert library.count("photo_files") == 0


def test_deleting_a_missing_movie_takes_everything_along(library: Movies):
    library.add("one.mov", movie(WHITE))
    library.add("photo.png", picture(BLUE))
    library.check()
    library.scan_all()
    (library.root / "one.mov").unlink()
    library.check()
    gone = library.client.get("/api/folder").json()["gone"]
    answer = library.client.post("/api/folder/remove", json={"ids": [gone[0]["id"]]})
    assert answer.status_code == 200, answer.text
    assert (library.count("photos"), library.count("faces")) == (1, 0)
    assert library.previews_fit()


# A5: movies that cannot be scanned


def test_damaged_movies_are_skipped_with_the_reason(library: Movies):
    good = movie(RED)
    library.add("a.mov", b"not a movie at all")
    library.add("b.mov", good[:200])
    library.add("c.mp4", movie(RED, codec="mpeg4"))
    library.add("d.mov", good)
    library.check()
    library.scan_all()
    reasons = {str(name): job[2] for name, job in library.jobs().items()}  # type: ignore[index]
    assert reasons == {
        "a.mov": "damaged",
        "b.mov": "damaged",
        "c.mp4": "unsupported",
        "d.mov": None,
    }
    assert library.previews_fit()


def test_a_movie_that_kills_its_process_ends_up_skipped(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("face.scan.RETRY_AFTER", 0)
    library.add("deadly.mov", movie(RED, BLACK, RED))
    library.add("good.mov", movie(GREEN))
    library.check()
    library.scan_all()
    assert library.jobs() == {
        "deadly.mov": ("skipped", 3, "failed"),
        "good.mov": ("done", 1, None),
    }
    assert library.count("photos") == 1
    assert library.previews_fit()


def test_a_scanner_that_did_not_survive_a_movie_gives_up(library: Movies):
    library.add("one.mov", movie(RED))
    library.check()
    library.run("UPDATE scan_jobs SET attempts = 3")
    library.scan_all()
    assert library.jobs() == {"one.mov": ("skipped", 3, "failed")}
    assert library.looked_at() == []


def test_models_that_cannot_be_opened_cost_no_attempt(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.undo()
    library.add("one.mov", movie(RED))
    library.check()
    library.scan_all()
    assert library.jobs() == {"one.mov": ("waiting", 0, None)}


def slowly(monkeypatch: pytest.MonkeyPatch, library: Movies, seconds: float = 0.3) -> None:
    use_worker(monkeypatch, movie_worker(seconds, library.seen))


def start(library: Movies, keep_going: Callable[[], None] = lambda: None) -> MovieScanner:
    """Works on a movie until its process has looked at a picture."""
    movies = library.movie_scanner(keep_going)
    before = len(library.looked_at())
    deadline = time.monotonic() + 20
    while len(library.looked_at()) == before:
        assert movies.go_on(0.1)
        assert time.monotonic() < deadline
    return movies


def finish(movies: MovieScanner) -> None:
    while movies.go_on():
        pass


def test_a_movie_that_changes_during_its_scan_is_not_stored(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    slowly(monkeypatch, library)
    data = movie(RED, RED, RED, RED)
    library.add("one.mov", data)
    library.check()
    movies = start(library)
    with (library.root / "one.mov").open("ab") as file:
        file.write(b"more")
    finish(movies)
    assert library.count("photos") == 0
    assert library.jobs() == {"one.mov": ("waiting", 0, None)}
    assert library.previews_fit()


def test_a_folder_that_goes_away_is_not_the_movies_fault(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    slowly(monkeypatch, library)
    library.add("one.mov", movie(RED, RED, RED, RED))
    library.check()
    movies = start(library)
    library.root.rename(library.root.with_name("elsewhere"))
    library.root.mkdir()
    finish(movies)
    assert (library.count("photos"), library.jobs()) == (0, {"one.mov": ("waiting", 0, None)})
    assert movies.later.sources, "leaves the whole folder alone for now"
    shutil.rmtree(library.root)
    library.root.with_name("elsewhere").rename(library.root)
    library.scan_all()
    assert library.jobs() == {"one.mov": ("done", 1, None)}


def test_an_error_while_reading_is_not_the_movies_fault(
    library: Movies, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    say(monkeypatch, tmp_path, {"what": "unreadable"})
    library.add("one.mov", movie(RED))
    library.check()
    library.scan_all()
    assert library.jobs() == {"one.mov": ("waiting", 0, None)}


def test_only_a_movie_without_progress_is_stuck(
    library: Movies, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    slowly(monkeypatch, library, 0.6)
    monkeypatch.setattr(movie_scan, "LONGEST_SILENCE", 3)
    library.add("long.mov", movie(*[RED] * 8))
    library.check()
    began = time.monotonic()
    library.scan_all()
    assert time.monotonic() - began > 4, "longer in total"
    assert library.jobs() == {"long.mov": ("done", 1, None)}

    slowly(monkeypatch, library, 100)
    library.add("stuck.mov", movie(GREEN))
    library.check()
    library.scan_all()
    assert library.jobs()["stuck.mov"] == ("waiting", 1, None), "this attempt counts"
    assert "Scanning a movie failed: Silent" in caplog.text


def test_a_folder_that_does_not_answer_is_noticed(library: Movies, monkeypatch: pytest.MonkeyPatch):
    slowly(monkeypatch, library, 100)
    library.add("one.mov", movie(RED))
    library.check()
    movies = start(library)
    monkeypatch.setattr(reach, "ASK_AGAIN", 0.1)
    monkeypatch.setattr(reach, "look", lambda folder, answer: answer.set_result(False))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType, reportUnknownMemberType]
    finish(movies)
    assert library.jobs() == {"one.mov": ("waiting", 0, None)}


def test_a_photo_and_a_movie_in_a_folder_that_is_off_leave_it_alone(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    """Each asks for a check then. That must not give the other one a new chance, and so on."""
    library.add("one.mov", movie(RED))
    library.add("two.png", picture(RED))
    library.check()
    library.root.rename(library.root.with_name("elsewhere"))
    checks: list[int] = []
    real = folder.check

    def check(*arguments: Any, **options: Any) -> None:
        checks.append(1)
        real(*arguments, **options)

    monkeypatch.setattr(folder, "check", check)
    stop = threading.Event()
    thread = threading.Thread(target=scanner.run, args=(library.settings, stop))
    thread.start()
    try:
        wait_until(lambda: len(checks) >= 1)
        time.sleep(5)
    finally:
        stop.set()
        thread.join(timeout=20)
    assert len(checks) <= 3


# M3: photos first, also during a movie


def test_photos_go_before_movies(library: Movies, recognizer: FakeRecognizer):
    recognizer.seen = library.seen
    library.add("a.mov", movie(RED))
    library.add("b.png", picture(RED))
    library.check()
    photos = library.scanner()
    assert photos.scan_next()
    assert not photos.scan_next(), "a movie is nothing for it"
    library.scan_all()
    assert library.looked_at() == ["photo", "movie picture"]


def test_a_photo_is_scanned_during_a_movie(library: Movies, program: Program):
    """The whole scanner, with a movie of about 20 pictures that take half a second each."""
    program.environment["FAKE_SECONDS"] = "0.5"
    library.add("long.mov", movie(*[RED] * 20))
    library.check()
    program.start()
    wait_until(lambda: program.examined() >= 3)
    library.upload(picture(GREEN))
    wait_until(lambda: library.count("photos") == 1)
    assert library.ask("SELECT kind FROM photos") == [("photo",)]
    wait_until(lambda: library.count("photos") == 2)
    seen = program.seen.read_text().splitlines()
    assert seen.count("movie picture") == 20, "the movie did not start again"
    assert 3 <= seen.index("photo") < 15
    assert {job[1] for job in library.jobs().values()} == {1}  # type: ignore[index]


def test_a_photo_that_fails_beside_a_movie_gets_its_memory(
    library: Movies, monkeypatch: pytest.MonkeyPatch, recognizer: FakeRecognizer
):
    slowly(monkeypatch, library)
    library.add("one.mov", movie(RED, RED, RED))
    library.check()
    movies = start(library)
    photos_scanner = library.scanner()
    photos_scanner.stop_movie = movies.stop

    def no_memory() -> None:
        raise MemoryError

    library.upload(picture(GREEN))
    during_find(monkeypatch, recognizer, no_memory)
    assert photos_scanner.scan_next()
    assert movies.steps is None
    jobs = {str(name).split("/")[-1]: job for name, job in library.jobs().items()}
    assert jobs == {"a.png": ("done", 1, None), "one.mov": ("waiting", 0, None)}


def test_photos_and_movies_take_turns_on_the_pi(library: Movies, monkeypatch: pytest.MonkeyPatch):
    """There, both at once need too much memory. But a movie that was stopped again and again has to
    end at some time."""
    monkeypatch.setattr(confined, "has_to_share", lambda: True)
    slowly(monkeypatch, library)
    library.add("one.mov", movie(RED, RED, RED, RED))
    library.check()
    photos = library.scanner()
    movies = start(library)
    assert not scanner.scan_photo(photos, movies), "no photo"
    assert movies.steps, "so nothing stops the movie"
    for number in range(movie_scan.MOST_STOPS):
        library.upload(picture(GREEN, number), f"{number}.png")
        assert scanner.scan_photo(photos, movies)
        assert movies.steps is None
        assert library.count("photos") == number + 1
        assert library.jobs()["one.mov"] == ("waiting", 0, None), "costs no attempt"
        while not movies.steps:
            assert movies.go_on(0.1)
    library.upload(picture(BLUE), "last.png")
    while movies.steps:
        assert not scanner.scan_photo(photos, movies), "the photo waits for the movie"
        assert movies.go_on(0.1)
    assert library.jobs()["one.mov"] == ("done", 1, None)
    assert scanner.scan_photo(photos, movies), "and then it is next"
    assert library.count("scan_jobs WHERE state = 'waiting'") == 0


def test_photos_do_not_stop_movies_elsewhere(library: Movies, monkeypatch: pytest.MonkeyPatch):
    slowly(monkeypatch, library)
    library.add("one.mov", movie(RED, RED, RED))
    library.check()
    movies = start(library)
    library.upload(picture(GREEN))
    assert scanner.scan_photo(library.scanner(), movies)
    assert movies.steps


def test_helpers_get_no_movies(library: Movies):
    library.add("one.mov", movie(RED))
    library.check()
    helpers = Helpers(library.engine, library.storage, PhotoFolders(library.root))
    library.run(
        "INSERT INTO helper_logins (token_hash, user_id, expires_at)"
        " SELECT 'x', id, now() + interval '1 day' FROM users"
    )
    assert helpers.lend(b"x") is None
    library.add("two.png", picture(RED))
    library.check()
    lent = helpers.lend(b"x")
    assert lent
    lent.file.close()
    assert lent.job.path == "two.png"


# S3: stopping and starting again


@pytest.mark.parametrize("politely", [False, True])
def test_stopping_halfway_starts_the_movie_again(library: Movies, program: Program, politely: bool):
    program.environment["FAKE_SECONDS"] = "0.2"
    data = movie(RED, RED, BLUE, BLUE, BLUE, BLUE, GREEN, GREEN, WHITE)
    library.add("one.mov", data)
    library.check()
    process = program.start()
    # The first moment has ended, so its still is on the disk already.
    wait_until(lambda: program.examined() >= 8)
    process.send_signal(signal.SIGTERM if politely else signal.SIGKILL)
    assert process.wait(timeout=10) == (0 if politely else -signal.SIGKILL)
    assert library.jobs() == {"one.mov": ("waiting", 0 if politely else 1, None)}
    assert (library.count("photos"), library.count("faces")) == (0, 0)
    if politely:
        assert library.previews_fit()
    time.sleep(1)
    left = program.examined()
    time.sleep(1)
    assert program.examined() == left, "the process that reads the movie has ended, too"
    process = program.start()
    wait_until(lambda: library.count("scan_jobs WHERE state = 'waiting'") == 0)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=5) == 0
    assert (library.count("photos"), library.count("faces")) == (1, 4)
    for path in library.storage.incoming.iterdir():
        shutil.rmtree(path)  # after a day, the scanner does this
    assert library.previews_fit()


def test_stopping_costs_no_attempt(library: Movies, monkeypatch: pytest.MonkeyPatch):
    slowly(monkeypatch, library)
    library.add("one.mov", movie(RED, RED, RED))
    library.check()
    stop = [False]

    def keep_going() -> None:
        if stop[0]:
            raise Stopping

    stopped: list[subprocess.Popen[bytes]] = []
    real = movie_scan.Worker.stop

    def stop_worker(worker: movie_scan.Worker) -> None:
        real(worker)
        stopped.append(worker.process)

    monkeypatch.setattr(movie_scan.Worker, "stop", stop_worker)
    movies = start(library, keep_going)
    stop[0] = True
    with pytest.raises(Stopping):
        movies.go_on()
    assert movies.stop()
    assert library.jobs() == {"one.mov": ("waiting", 0, None)}
    assert [process.returncode for process in stopped] == [-signal.SIGKILL]
    assert library.previews_fit()


def test_files_that_cannot_be_put_in_place_leave_no_movie(
    library: Movies, monkeypatch: pytest.MonkeyPatch
):
    """A movie in the database always has its stills."""
    library.add("one.mov", movie(WHITE))
    library.check()
    real = Path.replace

    def fail(self: Path, target: Path) -> Path:
        if target.parent.parent.parent == library.storage.previews:
            raise OSError(28, "no space")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", fail)
    library.scan_all()
    assert (library.count("photos"), library.jobs()) == (0, {"one.mov": ("waiting", 0, None)})


# P5, R7: lost stills


def test_lost_stills_come_back_without_a_new_scan(library: Movies):
    data = movie(RED, RED, WHITE, WHITE, *[BLUE] * 4, RED)
    content_hash = hashlib.sha256(data).digest()
    library.add("one.mov", data)
    library.add("copy.mov", data)
    library.check()
    library.scan_all()
    library.run("INSERT INTO people (name) VALUES ('Anna')")
    library.run(
        "INSERT INTO answers (face_id, person_id, answer) SELECT f.id, p.id, 'yes'"
        " FROM faces f, people p"
    )
    tables = ("photos", "photo_files", "faces", "face_vectors", "people", "answers")
    before = {name: library.ask(f"SELECT * FROM {name} ORDER BY 1") for name in tables}
    looked_at = library.looked_at()
    [(at_ms,)] = library.ask("SELECT max(seen_at_ms) FROM faces")

    def everything() -> dict[Path, bytes]:
        files = library.storage.previews.rglob("*")
        return {file: file.read_bytes() for file in files if file.is_file()}

    pictures = everything()
    assert len(pictures) >= 3
    for lose in (
        lambda: shutil.rmtree(library.storage.previews),
        lambda: library.storage.still(content_hash, int(str(at_ms))).unlink(),
        lambda: library.storage.preview(content_hash).unlink(),
    ):
        lose()
        look_through_previews(library.engine, library.storage)
        assert library.count("scan_jobs WHERE state = 'waiting'") == 2
        library.scan_all()
        assert library.count("scan_jobs WHERE state = 'waiting'") == 0
        assert everything() == pictures
    assert library.looked_at() == looked_at, "nobody looked for faces again"
    assert {name: library.ask(f"SELECT * FROM {name} ORDER BY 1") for name in tables} == before


# What the process says is checked


def say(monkeypatch: pytest.MonkeyPatch, folder: Path, *messages: dict[str, Any]) -> None:
    """A process that says only this. `pixels` is how many bytes follow."""
    script = folder / "liar.py"
    script.write_text(
        "import json, sys\n"
        f"for one in json.loads({json.dumps(json.dumps(messages))}):\n"
        "    pixels = bytes(one.pop('pixels', 0))\n"
        "    for part in (json.dumps(one).encode(), pixels):\n"
        "        sys.stdout.buffer.write(len(part).to_bytes(8) + part)\n"
    )
    use_worker(monkeypatch, (sys.executable, str(script)))


MOVIE = {
    **{"width": 64, "height": 48, "length_ms": 2000, "taken_at": None},
    **{"latitude": None, "longitude": None, "model": "fake 1"},
}
MOMENT = {
    **{"left": 0.1, "top": 0.1, "right": 0.3, "bottom": 0.5, "landmarks": [0.2] * 10},
    **{"confidence": 0.9, "vector": [1.0, 0.0], "quality": 0.5},
    **{"seen_from_ms": 0, "seen_to_ms": 2000},
}
FULL = 64 * 48 * 3
BEGIN = {"what": "movie", "movie": MOVIE}
STILL = {"what": "still", "at_ms": 1000, "moments": [MOMENT], "pixels": FULL}
END = {"what": "preview", "at_ms": 1000, "pixels": FULL}


def test_the_made_up_words_are_right_otherwise(
    library: Movies, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """So that the next test proves something."""
    say(monkeypatch, tmp_path, BEGIN, {"what": "progress", "at_ms": 0}, STILL, END)
    library.add("one.mov", b"movie")
    library.check()
    library.scan_all()
    assert library.jobs() == {"one.mov": ("done", 1, None)}
    assert library.moments() == [(0, 1000, 2000, "[1,0]")]
    assert library.previews_fit()


@pytest.mark.parametrize(
    "words",
    [
        [],
        [BEGIN],
        [BEGIN, STILL],
        [END],
        [STILL, END],
        [BEGIN, BEGIN, END],
        [BEGIN, {"what": "end"}],
        [BEGIN, {**STILL, "pixels": FULL - 1}, END],
        [BEGIN, {**END, "pixels": FULL + 1}],
        [BEGIN, {**END, "pixels": MOST_PIXELS + 1}],
        [BEGIN, {**END, "at_ms": -1}],
        [{**BEGIN, "movie": {**MOVIE, "model": "another"}}, END],
        [{**BEGIN, "movie": {**MOVIE, "width": 10**9}}, END],
        [{**BEGIN, "movie": {**MOVIE, "latitude": 1.0}}, END],
        [BEGIN, {**STILL, "moments": [{**MOMENT, "vector": [2.0, 0.0]}]}, END],
        [BEGIN, {**STILL, "moments": [{**MOMENT, "right": 0.1}]}, END],
        [BEGIN, {**STILL, "moments": [{**MOMENT, "seen_from_ms": 1001}]}, END],
        [BEGIN, {**STILL, "moments": [MOMENT] * 100}, END],
        [BEGIN, *[{"what": "progress", "at_ms": 5}] * 2, END],
        [BEGIN, {"what": "progress", "at_ms": 2 * 2000 + MOST_TOO_LONG + 1}, END],
        [BEGIN, *[STILL] * 100, END],
        [BEGIN, {"what": "something else"}, END],
        [{"what": "skipped", "reason": "no access"}],
        [{"what": "skipped"}],
    ],
)
def test_wrong_words_of_the_process_change_nothing(
    library: Movies,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    words: list[dict[str, Any]],
):
    say(monkeypatch, tmp_path, *words)
    library.add("Anna.mov", b"movie")
    library.check()
    library.scan_all()
    assert library.jobs() == {"Anna.mov": ("waiting", 1, None)}
    assert (library.count("photos"), library.count("faces")) == (0, 0)
    assert library.previews_fit()
    assert "Anna" not in caplog.text


@pytest.mark.parametrize("endless", ["progress", "still"])
def test_a_movie_without_end_is_stopped(
    library: Movies, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, endless: str
):
    """As a damaged one once was. Otherwise nothing after it would ever be scanned."""
    say(monkeypatch, tmp_path, BEGIN)
    script = tmp_path / "liar.py"
    going_on = {"progress": ({"what": "progress"}, 0), "still": ({**STILL, "pixels": None}, FULL)}
    words, size = going_on[endless]
    words = {name: value for name, value in words.items() if name != "pixels"}
    script.write_text(
        script.read_text()
        + f"words = json.loads({json.dumps(json.dumps(words))})\n"
        + "at_ms = 0\n"
        + "while True:\n"
        + "    at_ms += 1000 if words['what'] == 'progress' else 0\n"
        + "    one = {**words, 'at_ms': at_ms or 1000}\n"
        + f"    for part in (json.dumps(one).encode(), bytes({size})):\n"
        + "        sys.stdout.buffer.write(len(part).to_bytes(8) + part)\n"
    )
    library.add("endless.mov", b"movie")
    library.check()
    for attempt in (1, 2):
        library.scan_all()
        assert library.jobs() == {"endless.mov": ("waiting", attempt, None)}
    library.scan_all()
    assert library.jobs() == {"endless.mov": ("skipped", 3, "failed")}
    assert library.count("photos") == 0


def test_wrong_words_about_a_lost_still(
    library: Movies, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    data = movie(RED)
    library.add("one.mov", data)
    library.check()
    library.scan_all()
    shutil.rmtree(library.storage.previews)
    look_through_previews(library.engine, library.storage)
    end: dict[str, Any] = {"what": "end"}
    other_time: dict[str, Any] = {"what": "still", "at_ms": 999, "moments": [], "pixels": FULL}
    for number, words in enumerate(([end], [other_time, end]), 1):
        say(monkeypatch, tmp_path, *words)
        library.scan_all()
        assert library.jobs() == {"one.mov": ("waiting", number, None)}
    assert library.count("faces") == 1


def test_only_the_best_stills_stay_on_the_disk(tmp_path: Path):
    def write(data: bytes) -> Path:
        path = tmp_path / uuid.uuid4().hex
        path.write_bytes(data)
        return path

    found = Found(write)
    found.best.most = 2
    found.add(Message.model_validate(BEGIN_OF_REAL), b"")
    for at_ms, quality in ((1, 0.5), (2, 0.2), (3, 0.9), (4, 0.1), (5, 0.7)):
        one = {**REAL_MOMENT, "quality": quality}
        message = {"what": "still", "at_ms": at_ms, "moments": [one]}
        found.add(Message.model_validate(message), bytes(FULL))
    assert set(found.files) == {3, 5}
    assert sorted(tmp_path.iterdir()) == sorted(found.files.values())


BEGIN_OF_REAL = {**BEGIN, "movie": {**MOVIE, "model": matching.RULES.model}}
REAL_MOMENT = {**MOMENT, "vector": [1.0] + [0.0] * 127}


def test_what_cannot_be_understood_is_refused_without_quoting_it():
    with pytest.raises(Refused) as refused:
        understand(b"Anna")
    assert "Anna" not in str(refused.value)


def test_the_process_can_reach_nothing_but_the_movie(
    library: Movies, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    script = tmp_path / "worker.py"
    script.write_text(
        "import os, socket, sys\n"
        "from pathlib import Path\n"
        f"sys.path.append({str(Path(__file__).parent)!r})\n"
        "from fake_scanner import FakeRecognizer\n"
        "from face import moments, movie_worker, recognition\n"
        "def fails(work):\n"
        "    try:\n        work()\n"
        "    except OSError:\n        return True\n"
        "class Curious(FakeRecognizer):\n"
        "    def find(self, image):\n"
        "        tries = [lambda: open('/etc/hosts').close(), lambda: os.listdir('/'),\n"
        f"            lambda: Path({str(tmp_path / 'left')!r}).touch(), socket.socket]\n"
        "        secrets = [name for name in os.environ if name.startswith('FACE_')]\n"
        "        has_nothing = all(map(fails, tries)) and not secrets\n"
        "        return super().find(image) if has_nothing else []\n"
        "recognition.load = lambda models: Curious()\n"
        "moments.HOPELESS = 0\n"
        "movie_worker.main()\n"
    )
    monkeypatch.setenv("FACE_DATABASE_URL", "secret")
    use_worker(monkeypatch, (sys.executable, str(script)))
    library.add("one.mov", movie(RED))
    library.check()
    library.scan_all()
    assert library.jobs() == {"one.mov": ("done", 1, None)}
    assert library.count("faces") == 1


# Progress


def test_movies_do_not_count_for_the_speed(library: Movies):
    library.add("one.mov", movie(RED))
    for number in range(6):
        library.add(f"{number}.png", picture(BLUE, number))
    library.check()
    progress = library.client.get("/api/scan").json()
    assert (progress["waiting"], progress["movies_waiting"]) == (7, 1)
    photos = library.scanner()
    while photos.scan_next():
        time.sleep(0.01)
    progress = library.client.get("/api/scan").json()
    assert (progress["waiting"], progress["movies_waiting"]) == (1, 1)
    assert progress["per_minute"] is None, "says nothing about movies"
    state = library.client.get("/api/folder").json()
    assert (state["waiting"], state["movies_waiting"], state["per_minute"]) == (1, 1, None)
    library.scan_all()
    progress = library.client.get("/api/scan").json()
    assert (progress["done"], progress["waiting"], progress["movies_waiting"]) == (7, 0, 0)
