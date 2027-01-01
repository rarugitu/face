"""Finds the moments in movies, and saves a picture of each for the owner to sort (T56).

The app's own code reads the movies, finds the faces and joins them into moments. So whatever
changes there is measured here as well. Nothing here ever writes to the folder with the movies.
"""

import json
import multiprocessing
import sys
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np
from face import movie_worker, opencv_faces, recognition
from face.folder import Unavailable, list_files
from face.moments import Best, Moment
from face.movies import HDR, Reader, is_movie, pictures_at, read
from face.photos import SkippedPhoto, SkipReason
from face.recognition import FoundFace

from face_prototype.faces import Face, crop
from face_prototype.movie_scoring import LONG_ENOUGH_MS, Faces, Moments
from face_prototype.photos import Pixels
from face_prototype.totals import peak_memory_mb
from face_prototype.work import WorkFolder, check_outside_repo

# Where `make face-models` puts the models that the app uses.
APP_MODELS = Path(__file__).parents[3] / "server" / ".models"

SIZES = ((4320, "8K"), (2160, "4K"), (1080, "1080p"), (720, "720p"))  # lines
CODECS = {"h264": "H.264", "hevc": "HEVC"}


@dataclass(frozen=True)
class MovieFacts:
    """What the report says about the movies. Only ever shown for all of them together."""

    kind: str
    length_ms: int
    key_distance: float  # seconds between two key pictures, usually
    largest_key_distance: float
    seconds: float  # to scan it
    memory_mb: float
    pictures: int  # that the app looked at
    moments: int
    long: int  # of these, the ones that count for the targets
    once: int  # seen in only one picture
    lost: int  # whose picture was not there a second time, so nobody can sort them


@dataclass(frozen=True)
class FoundMovie:
    facts: MovieFacts
    moments: list[Moment]
    crops: list[Pixels]  # one for each moment


@dataclass(frozen=True)
class MovieTotals:
    movies: list[MovieFacts]
    skipped: dict[str, int]  # how many for each reason


class Listener(movie_worker.Pipe):
    """Takes what the app's worker says, instead of sending it to another process."""

    def __init__(self) -> None:
        self.best = Best(lambda _: None)
        self.pictures = 0

    def say(self, what: str, pixels: bytes = b"", **details: object) -> None:
        if what == "progress":
            self.pictures += 1
        elif what == "still":
            self.take(**details)  # type: ignore[arg-type]

    def take(self, at_ms: int, moments: list[dict[str, object]]) -> None:
        for one in moments:
            quality, start, end = (one.pop(n) for n in ("quality", "seen_from_ms", "seen_to_ms"))
            face = FoundFace(**one)  # type: ignore[arg-type]
            self.best.add(Moment(face, quality, start, at_ms, end))  # type: ignore[arg-type]


def find_movies(movies: Path, work: Path, models: Path = APP_MODELS) -> MovieTotals:
    check_outside_repo(movies)
    check_outside_repo(work)
    check_models(models)
    try:
        listed = list_files(movies).files
    except Unavailable:
        raise ValueError(f"{movies} cannot be opened") from None
    paths = [movies / path for path in sorted(listed) if is_movie(path)]
    if not paths:
        raise ValueError(f"No movies in {movies}")
    folder = WorkFolder(work)
    folder.create()

    facts: list[MovieFacts] = []
    skipped: dict[str, int] = {}
    moments: list[Moment] = []
    movie_of: list[int] = []
    for done, path in enumerate(paths, start=1):
        try:
            found = in_own_process(look_at, path, models)
        except Exception:  # without its text, which could say something about the movie
            found = SkipReason.FAILED
        if isinstance(found, FoundMovie):
            for moment, picture in zip(found.moments, found.crops, strict=True):
                folder.save_crop(len(moments), picture)
                moments.append(moment)
                movie_of.append(len(facts))
            facts.append(found.facts)
        else:
            skipped[found.value] = skipped.get(found.value, 0) + 1
        print(f"\r{done} of {len(paths)} movies", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)

    if not moments:
        raise ValueError(
            f"No faces were found in {len(facts)} movies, and {sum(skipped.values())} were skipped"
        )
    np.savez(
        folder.moments,
        vectors=np.array([one.face.vector for one in moments]),
        movies=np.array(movie_of),
        came=np.array([one.seen_from_ms for one in moments]),
        went=np.array([one.seen_to_ms for one in moments]),
    )
    totals = MovieTotals(facts, skipped)
    folder.timings.write_text(json.dumps(asdict(totals)))
    return totals


def in_own_process[**P, T](work: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """As in the app, so that memory is measured for each movie, and a crash only ends this one."""
    spawn = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(1, mp_context=spawn) as pool:
        return pool.submit(work, *args, **kwargs).result()


def look_at(path: Path, models: Path) -> FoundMovie | SkipReason:
    finder = recognition.load(models)
    try:
        with path.open("rb") as file:
            kind, distances = describe(Reader(file))
            file.seek(0)
            started = time.perf_counter()
            movie, pictures = read(file)
            listener = Listener()
            movie_worker.scan(listener, movie, pictures, finder)
            seconds = time.perf_counter() - started
            memory = peak_memory_mb()
            moments = listener.best.moments()
            # The app only keeps smaller pictures. In the original, small faces are easier to sort.
            file.seek(0)
            crops: dict[int, Pixels] = {}
            for picture in pictures_at(file, sorted({one.seen_at_ms for one in moments})):
                pixels = np.asarray(picture.image)
                for number, one in enumerate(moments):
                    if one.seen_at_ms == picture.at_ms:
                        crops[number] = crop_of(pixels, one.face)
    except SkippedPhoto as skipped:
        return skipped.reason
    lengths = [one.seen_to_ms - one.seen_from_ms for one in moments]
    facts = MovieFacts(
        kind=kind,
        length_ms=movie.length_ms,
        key_distance=float(np.median(distances)) if len(distances) else 0.0,
        largest_key_distance=float(distances.max()) if len(distances) else 0.0,
        seconds=seconds,
        memory_mb=memory,
        pictures=listener.pictures,
        moments=len(moments),
        long=sum(length >= LONG_ENOUGH_MS for length in lengths),
        once=lengths.count(0),
        lost=len(moments) - len(crops),
    )
    return FoundMovie(facts, [moments[n] for n in sorted(crops)], [crops[n] for n in sorted(crops)])


def describe(reader: Reader) -> tuple[str, np.ndarray]:
    """What kind of movie it is, and the seconds between its key pictures."""
    with reader.container:
        codec = reader.stream.codec_context
        lines = min(reader.size)
        size = next((name for least, name in SIZES if lines >= least), "smaller")
        hdr = ["HDR"] if codec.color_trc in HDR else []
        keys = [one.timestamp for one in reader.stream.index_entries if one.is_keyframe]
        distances = np.diff(np.array(keys, dtype=np.float64)) / reader.second
        return " ".join([CODECS[codec.name], *hdr, size]), distances


def crop_of(pixels: Pixels, face: FoundFace) -> Pixels:
    height, width = pixels.shape[:2]
    left, top = face.left * width, face.top * height
    box = (left, top, face.right * width - left, face.bottom * height - top)
    small = crop(pixels, Face(box, np.empty((0, 2)), face.confidence))
    return np.ascontiguousarray(small[:, :, ::-1])  # blue first, as the work folder expects


def check_models(models: Path) -> None:
    for name in (opencv_faces.YUNET_FILE, opencv_faces.SFACE_FILE):
        if not (models / name).is_file():
            raise ValueError(
                "The face models are missing. Run `make face-models` in the main folder"
            )


def load_moments(folder: WorkFolder, numbers: dict[str, int]) -> tuple[Moments, int, int]:
    """The sorted moments, and how many are unsorted and not faces."""
    if not folder.moments.exists():
        raise ValueError("This is not a work folder of find-movies")
    sorting = folder.read_sorting(numbers)
    stored = np.load(folder.moments)
    chosen = sorting.faces
    moments = Moments(
        vectors=stored["vectors"][chosen],
        people=sorting.people,
        children=sorting.children,
        movies=stored["movies"][chosen],
        came=stored["came"][chosen],
        went=stored["went"][chosen],
    )
    return moments, sorting.unsorted, sorting.not_faces


def load_totals(folder: WorkFolder) -> MovieTotals:
    stored = json.loads(folder.timings.read_text())
    return MovieTotals([MovieFacts(**one) for one in stored["movies"]], stored["skipped"])


def load_photo_faces(work: Path, numbers: dict[str, int], models: Path = APP_MODELS) -> Faces:
    """The faces that the owner sorted for the first measurement, described as the app does it."""
    check_outside_repo(work)
    check_models(models)
    folder = WorkFolder(work)
    if not folder.has_aligned():
        raise ValueError("The folder after --photos is not a work folder of find")
    sorting = folder.read_sorting(numbers)
    sface = cv2.FaceRecognizerSF.create(str(models / opencv_faces.SFACE_FILE), "")
    aligned = folder.load_aligned()[sorting.faces]
    vectors = np.array([np.asarray(sface.feature(face))[0] for face in aligned], dtype=np.float64)
    vectors = vectors.reshape(len(aligned), -1)
    return Faces(vectors / np.linalg.norm(vectors, axis=1, keepdims=True), sorting.people)
