"""From movies to the report. All movies are made up, with the same program as the app's tests."""

import json
from pathlib import Path

import numpy as np
import pytest
from face import recognition
from face.recognition import FoundFace
from made_movies import Hdr, make_movie
from PIL import Image

from face_prototype import cli, models, movies
from face_prototype.movie_report import find_parts, measure_movies
from face_prototype.movie_scoring import Moments
from face_prototype.movies import APP_MODELS, MovieTotals, find_movies
from face_prototype.scoring import STRANGER
from face_prototype.work import WorkFolder

SIZE = (64, 48)
ASTRONAUT = Path(__file__).parents[2] / "server" / "tests" / "fixtures" / "astronaut.jpg"


class ColourFinder:
    """Sees a red, a green or a blue person, and nobody in a black picture."""

    model = "colours"

    def find(self, image: Image.Image) -> list[FoundFace]:
        colour = np.asarray(image)[image.height // 2, image.width // 2].astype(float)
        if colour.max() < 100:
            return []
        vector = np.zeros(128)
        vector[int(colour.argmax())] = 1
        points = (0.4, 0.4, 0.6, 0.4, 0.5, 0.5, 0.4, 0.6, 0.6, 0.6)
        return [FoundFace(0.25, 0.25, 0.75, 0.75, points, 0.9, tuple(vector.tolist()))]


def movie(*colours: str, hdr: Hdr | None = None) -> bytes:
    """One second for each colour."""
    images = [Image.new("RGB", SIZE, colour) for colour in colours]
    codec = "hevc" if hdr else "h264"
    return make_movie(images, seconds=len(colours), fps=10, codec=codec, hdr=hdr)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Six movies. Red and green are in each of them, and red comes back once."""
    folder = tmp_path / "movies"
    (folder / "summer").mkdir(parents=True)
    away = ["black"] * 4
    data = movie("red", "red", "red", *away, "lime", "lime", "lime", *away, "red")
    for number in range(5):
        (folder / f"Anna {number}.mov").write_bytes(data)
    (folder / "summer" / "one.MP4").write_bytes(movie("red", "red", "red", "lime", hdr="hlg"))
    (folder / "damaged.mov").write_bytes(b"not a movie")
    (folder / "old.mov").write_bytes(b"RIFF" + bytes(50))
    (folder / "IMG_1.jpg").write_bytes(b"a photo")
    (folder / "IMG_1.MOV").write_bytes(data)  # the movie half of a Live Photo
    return folder


@pytest.fixture
def no_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(movies, "check_models", lambda models: None)
    monkeypatch.setattr(movies, "in_own_process", lambda work, *values: work(*values))
    monkeypatch.setattr(recognition, "load", lambda models: ColourFinder())


@pytest.fixture
def found(no_models: None, folder: Path, tmp_path: Path) -> tuple[Path, MovieTotals]:
    return tmp_path / "work", find_movies(folder, tmp_path / "work")


def sort_by_colour(work: Path, *names: str) -> None:
    """Red, green and blue go to the folders with these names."""
    faces = work / "faces"
    for file in (faces / "_unsorted").iterdir():
        with Image.open(file) as image:
            colour = int(np.asarray(image)[image.height // 2, image.width // 2].argmax())
        (faces / names[colour]).mkdir(exist_ok=True)
        file.rename(faces / names[colour] / file.name)


def test_finds_the_moments_and_saves_a_picture_of_each(found: tuple[Path, MovieTotals]):
    work, totals = found
    assert len(list((work / "faces" / "_unsorted").glob("*.jpg"))) == 17
    assert [one.moments for one in totals.movies] == [3, 3, 3, 3, 3, 2]
    assert [(one.long, one.once, one.lost) for one in totals.movies[:1]] == [(2, 1, 0)]
    assert totals.skipped == {"damaged": 1, "unsupported": 1}  # and not a word about IMG_1.MOV
    assert [one.kind for one in totals.movies[-2:]] == ["H.264 smaller", "HEVC HDR smaller"]
    assert totals.movies[0].key_distance == pytest.approx(1, abs=0.05)
    assert totals.movies[0].pictures == 15
    stored = np.load(WorkFolder(work).moments)
    assert stored["movies"].tolist() == [*np.repeat(range(5), 3), 5, 5]
    assert stored["came"][:3].tolist() == [0, 7000, 14_000]
    assert stored["went"][:3].tolist() == [2000, 9000, 14_000]


def test_leaves_the_folder_with_movies_alone(folder: Path, tmp_path: Path, no_models: None):
    before = {path: path.stat().st_mtime_ns for path in folder.rglob("*")}
    find_movies(folder, tmp_path / "work")
    assert {path: path.stat().st_mtime_ns for path in folder.rglob("*")} == before


def test_reports_only_totals(found: tuple[Path, MovieTotals]):
    work, _ = found
    sort_by_colour(work, "Anna", "Borys+child", "_strangers")
    report = measure_movies(work, None)
    assert (work / "results.md").read_text() == report
    for word in ("anna", "borys", "summer", ".mov", ".mp4", ".jpg", str(work.parent).lower()):
        assert word not in report.lower()
    for line in (
        "- Movies: 6 read, with 1.3 minutes, and 2 skipped (1 damaged, 1 unsupported)",
        "- Kinds: 5 x H.264 smaller, 1 x HEVC HDR smaller",
        "- Moments found: 17, of which 0 were not faces, 0 are strangers and 0 are unsorted",
        "- Moments in one movie: usually 3, and up to 3",
        "- People tested: 2, using 17 moments",
        "- Moments of one person in one movie: 1.4 on average, 2 at most, and only one in 58.3% of"
        " cases",
        "- Between two of them: 0 overlap, 0 are up to 3.2 s apart, 0 up to 10 s, and 5 more",
        "| With the limits of today | movies |",
        "| Added automatically and right | 100.0% |",
        "| Known people's moments added or offered | 100.0% |",
    ):
        assert line in report


def test_also_measures_with_faces_from_photos(
    found: tuple[Path, MovieTotals], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    work, _ = found
    sort_by_colour(work, "Anna", "Borys+child", "_strangers")

    class Sface:
        def feature(self, face: np.ndarray) -> np.ndarray:
            vector = np.zeros((1, 128), dtype=np.float32)
            vector[0, 2 - int(face[0, 0].argmax())] = 3  # blue comes first in these
            return vector

    monkeypatch.setattr(movies.cv2.FaceRecognizerSF, "create", lambda *files: Sface())
    photos = WorkFolder(tmp_path / "photos")
    photos.create()
    faces = [np.full((112, 112, 3), colour, np.uint8) for colour in ((0, 0, 200), (0, 200, 0))]
    faces = [face for face in faces for _ in range(7)]
    photos.save_aligned(faces)
    for number, face in enumerate(faces):
        photos.save_crop(number, face)
    sort_by_colour(tmp_path / "photos", "anna", "BORYS", "_strangers")

    report = measure_movies(work, tmp_path / "photos")
    assert "| With the limits of today | movies | photos | both |" in report
    assert "| Added automatically and right | 100.0% | 100.0% | 100.0% |" in report
    assert "Suggested for movies: upper 1.000, lower 1.000" in report

    (tmp_path / "photos" / "faces" / "anna").rename(tmp_path / "photos" / "faces" / "Ann")
    (tmp_path / "photos" / "faces" / "BORYS").rename(tmp_path / "photos" / "faces" / "Tommy")
    with pytest.raises(ValueError, match="same folder names"):
        measure_movies(work, tmp_path / "photos")


def test_counts_how_often_a_person_is_split():
    came = [0, 5000, 2000, 30_000, 42_000, 0, 1]
    went = [4000, 6000, 3000, 31_000, 43_000, 9, 9]
    people = np.array([0, 0, 0, 0, 0, 1, STRANGER])
    empty = np.empty((7, 0))
    movies_of = np.array([0, 0, 0, 0, 0, 0, 0])
    parts = find_parts(
        Moments(empty, people, people == 1, movies_of, np.array(came), np.array(went))
    )
    assert sorted(parts.each) == [1, 5]
    assert (parts.together, parts.short, parts.longer, parts.away) == (1, 1, 0, 2)


def test_a_movie_that_stops_its_process_is_only_counted(
    folder: Path, tmp_path: Path, no_models: None, monkeypatch: pytest.MonkeyPatch
):
    def stop_once(work, path: Path, models: Path):
        if path.name == "Anna 0.mov":
            raise RuntimeError(f"{path} was too large")
        return work(path, models)

    monkeypatch.setattr(movies, "in_own_process", stop_once)
    totals = find_movies(folder, tmp_path / "work")
    assert (len(totals.movies), totals.skipped["failed"]) == (5, 1)


def test_says_what_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError, match="make face-models"):
        find_movies(tmp_path / "movies", tmp_path / "work", tmp_path)
    monkeypatch.setattr(movies, "check_models", lambda models: None)
    with pytest.raises(ValueError, match="cannot be opened"):
        find_movies(tmp_path / "nowhere", tmp_path / "work")
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="No movies"):
        find_movies(tmp_path / "empty", tmp_path / "work")
    with pytest.raises(ValueError, match="not a work folder"):
        measure_movies(tmp_path, None)
    with pytest.raises(ValueError, match="not a work folder"):
        cli.measure(tmp_path, tmp_path)


def test_needs_enough_sorted_moments(found: tuple[Path, MovieTotals]):
    with pytest.raises(ValueError, match="Sort more than 5"):
        measure_movies(found[0], None)


@pytest.mark.parametrize("place", ["movies", "work"])
def test_folders_inside_a_repo_are_refused(tmp_path: Path, place: str):
    (tmp_path / place / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="inside a Git repo"):
        find_movies(tmp_path / "movies", tmp_path / "work")
    if place == "work":
        with pytest.raises(ValueError, match="inside a Git repo"):
            measure_movies(tmp_path / "work", None)


def test_with_the_real_models(tmp_path: Path):
    """In a process of its own, as for the owner. `make check-prototype` downloads the models."""
    with Image.open(ASTRONAUT) as image:
        person = image.convert("RGB").resize((512, 512))
    images: list[Image.Image] = []
    for number in range(4):  # walks to the right
        images.append(Image.new("RGB", (1280, 720), "gray"))
        images[-1].paste(person, (100 + 100 * number, 100))
    (tmp_path / "movies").mkdir()
    (tmp_path / "movies" / "walk.mov").write_bytes(make_movie(images, seconds=4, fps=10))
    totals = find_movies(tmp_path / "movies", tmp_path / "work", APP_MODELS)
    [facts] = totals.movies
    assert (facts.kind, facts.moments, facts.long) == ("H.264 720p", 1, 1)
    assert facts.memory_mb > 50 and facts.seconds > 0
    folder = WorkFolder(tmp_path / "work")
    assert json.loads(folder.timings.read_text())["skipped"] == {}
    assert movies.load_totals(folder) == totals
    assert np.load(folder.moments)["vectors"].shape == (1, 128)

    with Image.open(folder.crops / "_unsorted" / "000000.jpg") as crop:
        assert max(crop.size) == 200


def test_faces_from_photos_get_the_same_vectors_as_in_the_app(tmp_path: Path):
    (tmp_path / "photos").mkdir()
    with Image.open(ASTRONAUT) as image:
        person = image.convert("RGB")
    person.save(tmp_path / "photos" / "one.png")
    models.YUNET.path(tmp_path).symlink_to(APP_MODELS / "yunet_2023mar.onnx")
    cli.find(tmp_path / "photos", tmp_path / "work", tmp_path)
    faces = tmp_path / "work" / "faces"
    (faces / "_unsorted").rename(faces / "Anna")
    (faces / "_unsorted").mkdir()
    numbers: dict[str, int] = {}
    found = movies.load_photo_faces(tmp_path / "work", numbers)
    [expected] = recognition.load(APP_MODELS).find(person)
    assert found.people.tolist() == [0]
    assert float(found.vectors[0] @ np.array(expected.vector)) > 0.999
