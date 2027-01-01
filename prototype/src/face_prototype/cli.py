"""The face-compare command. It prints and saves totals only: no names, file names or pictures."""

import argparse
import json
import multiprocessing
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from face_prototype import models
from face_prototype.faces import FaceFinder, align, crop
from face_prototype.movie_report import measure_movies
from face_prototype.movies import find_movies
from face_prototype.photos import UNREADABLE, find_photos, read_photo
from face_prototype.scoring import CONFIRMED_FACES, Score, evaluate, people_to_test
from face_prototype.totals import peak_memory_mb, percent
from face_prototype.work import Sorting, WorkFolder, check_outside_repo

WARM_UP_FACES = 5


@dataclass(frozen=True)
class FindTotals:
    photos: int
    skipped: int
    faces: int
    read_seconds: float
    find_seconds: float


@dataclass(frozen=True)
class ModelResult:
    name: str
    score: Score
    seconds_per_face: float
    memory_mb: float


def find(photos: Path, work: Path, model_folder: Path) -> FindTotals:
    check_outside_repo(photos)
    check_outside_repo(work)
    paths = find_photos(photos)
    if not paths:
        raise ValueError(f"No supported photos in {photos}")
    finder = FaceFinder(models.YUNET.path(model_folder))
    folder = WorkFolder(work)
    folder.create()

    aligned = []
    skipped = 0
    read_seconds = find_seconds = 0.0
    for done, path in enumerate(paths, start=1):
        started = time.perf_counter()
        try:
            photo = read_photo(path)
        except UNREADABLE:
            skipped += 1
            continue
        read = time.perf_counter()
        faces = finder.find(photo)
        find_seconds += time.perf_counter() - read
        read_seconds += read - started
        for face in faces:
            folder.save_crop(len(aligned), crop(photo, face))
            aligned.append(align(photo, face))
        print(f"\r{done} of {len(paths)} photos", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)

    if not aligned:
        raise ValueError("No faces were found in these photos")
    folder.save_aligned(aligned)
    totals = FindTotals(len(paths) - skipped, skipped, len(aligned), read_seconds, find_seconds)
    folder.timings.write_text(json.dumps(asdict(totals)))
    return totals


def measure(work: Path, model_folder: Path) -> str:
    check_outside_repo(work)
    folder = WorkFolder(work)
    if not folder.has_aligned():
        raise ValueError(f"{work} is not a work folder of find")
    sorting = folder.read_sorting()
    if not people_to_test(sorting.people):
        raise ValueError(f"Sort more than {CONFIRMED_FACES} faces of at least one person first")
    results = []
    for model in models.FACE_MODELS:
        # A new process for each model, so that one does not add to the other's memory use.
        with multiprocessing.get_context("spawn").Pool(1) as pool:
            results.append(pool.apply(measure_model, (model, work, model_folder)))
    totals = FindTotals(**json.loads(folder.timings.read_text()))
    report = write_report(totals, sorting, results)
    folder.results.write_text(report)
    return report


def measure_model(model: models.ModelFile, work: Path, model_folder: Path) -> ModelResult:
    folder = WorkFolder(work)
    sorting = folder.read_sorting()
    faces = folder.load_aligned()[sorting.faces]
    face_model = models.FaceModel(model, model_folder)
    for face in faces[:WARM_UP_FACES]:
        face_model.describe(face)
    started = time.perf_counter()
    vectors = np.stack([face_model.describe(face) for face in faces])
    seconds = (time.perf_counter() - started) / len(faces)
    return ModelResult(
        name=model.name,
        score=evaluate(vectors, sorting.people, sorting.children),
        seconds_per_face=seconds,
        memory_mb=peak_memory_mb(),
    )


def write_report(totals: FindTotals, sorting: Sorting, results: list[ModelResult]) -> str:
    tested = people_to_test(sorting.people)
    per_photo = totals.faces / totals.photos
    before = (totals.read_seconds + totals.find_seconds) / totals.photos
    rows: list[tuple[str, list[str]]] = [
        ("Added automatically and right", [percent(r.score.correct) for r in results]),
        ("Known people's faces added", [percent(r.score.added) for r in results]),
        ("Known people's faces added or offered", [percent(r.score.found) for r in results]),
        ("The same, children only", [percent(r.score.found_children) for r in results]),
        ("New faces the user is asked about", [percent(r.score.asked) for r in results]),
        ("Upper limit", [f"{r.score.limits.upper:.3f}" for r in results]),
        ("Lower limit", [f"{r.score.limits.lower:.3f}" for r in results]),
        ("Time per face", [f"{r.seconds_per_face * 1000:.0f} ms" for r in results]),
        (
            "Time for 1,000 photos",
            [f"{(before + per_photo * r.seconds_per_face) * 1000 / 60:.1f} min" for r in results],
        ),
        ("Peak memory", [f"{r.memory_mb:.0f} MB" for r in results]),
    ]
    lines = [
        f"- Photos: {totals.photos} read, {totals.skipped} skipped",
        f"- Faces found: {totals.faces}, of which {sorting.not_faces} were not faces"
        f" and {sorting.unsorted} are unsorted",
        f"- People tested: {len(tested)}, using {int(np.isin(sorting.people, tested).sum())} faces",
        f"- Reading a photo: {totals.read_seconds / totals.photos * 1000:.0f} ms",
        f"- Finding its faces: {totals.find_seconds / totals.photos * 1000:.0f} ms",
        "",
        "| | " + " | ".join(r.name for r in results) + " |",
        "|---" * (len(results) + 1) + "|",
        *(f"| {title} | " + " | ".join(values) + " |" for title, values in rows),
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(prog="face-compare", description=__doc__)
    parser.add_argument(
        "--models",
        type=Path,
        default=Path.home() / ".cache" / "face-prototype",
        help="where the model files are kept (default: %(default)s)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("get-models", help="download the models")
    find_command = commands.add_parser("find", help="find faces and save crops to sort")
    find_command.add_argument("photos", type=Path)
    find_command.add_argument("work", type=Path)
    measure_command = commands.add_parser("measure", help="compare the models on sorted faces")
    measure_command.add_argument("work", type=Path)
    find_movies_command = commands.add_parser("find-movies", help="the same as find, for movies")
    find_movies_command.add_argument("movies", type=Path)
    find_movies_command.add_argument("work", type=Path)
    measure_movies_command = commands.add_parser(
        "measure-movies", help="measure how well people in movies are recognised"
    )
    measure_movies_command.add_argument("work", type=Path)
    measure_movies_command.add_argument(
        "--photos", type=Path, help="the work folder with sorted faces from photos, if there is one"
    )
    options = parser.parse_args()

    try:
        if options.command == "get-models":
            for model in (models.YUNET, *models.FACE_MODELS):
                models.download(model, options.models)
                print(f"{model.name}: ready")
        elif options.command == "find":
            totals = find(options.photos, options.work, options.models)
            print(f"{totals.faces} faces in {totals.photos} photos, {totals.skipped} skipped")
            print(f"Now sort the pictures in {WorkFolder(options.work).crops}")
        elif options.command == "find-movies":
            totals = find_movies(options.movies, options.work)
            skipped = sum(totals.skipped.values())
            print(f"{len(totals.movies)} movies read, {skipped} skipped")
            print(f"Now sort the pictures in {WorkFolder(options.work).crops}")
        elif options.command == "measure-movies":
            print(measure_movies(options.work, options.photos))
        else:
            print(measure(options.work, options.models))
    except ValueError as error:
        sys.exit(f"Error: {error}")


if __name__ == "__main__":
    main()
