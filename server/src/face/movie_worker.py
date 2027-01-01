"""Opens one movie, finds the faces in it and joins them into moments. `movie_scan.py` starts it.

The movie is the standard input: an open file, so that it can be read in parts and in any order.
What was found goes out through a pipe while the work goes on. As `photo_worker.py` says, harmful
files are a known way to take over the program that opens them. So this process gives up its
rights first, and ends after one movie.
"""

import json
import os
import sys
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import BinaryIO

import cv2
import numpy as np
from PIL import Image, ImageStat

from face import moments, movies, photos, recognition
from face.confined import (
    leave_no_trace,
    leave_others_alone,
    let_others_go_first,
    limit_movie,
    open_nothing_more,
    used_much_memory,
)
from face.moments import Moment, Moments, Seen
from face.movies import Movie, MoviePicture
from face.photos import SkippedPhoto, SkipReason
from face.recognition import FoundFace, Recognizer

NUMBER = 8  # bytes of each number between the two processes
DARK = 16  # of 255, on average. Many movies begin with a black picture.
FACE_SIDE = 112  # pixels, to compare how sharp faces of different sizes are
# How good a preview without a face is. One with a face is above 0.
NO_FACE, TOO_DARK = -1.0, -2.0
SHARP = 150.0  # how much the brightness changes in a face that is neither blurred nor very sharp


class Pipe:
    """Everything that this process says. Each message is JSON, and pixels can follow."""

    def __init__(self, pipe: BinaryIO) -> None:
        self.pipe = pipe

    def say(self, what: str, pixels: bytes = b"", **details: object) -> None:
        words = json.dumps({"what": what} | details).encode()
        for part in (words, pixels):
            self.pipe.write(len(part).to_bytes(NUMBER))
            self.pipe.write(part)
        self.pipe.flush()


def scan(pipe: Pipe, movie: Movie, pictures: Iterator[MoviePicture], finder: Recognizer) -> None:
    size = photos.preview_size(movie.width, movie.height)
    latitude, longitude = movie.coordinates or (None, None)
    pipe.say(
        "movie",
        movie={
            "width": movie.width,
            "height": movie.height,
            "length_ms": movie.length_ms,
            "taken_at": movie.taken_at.isoformat() if movie.taken_at else None,
            "latitude": latitude,
            "longitude": longitude,
            "model": finder.model,
        },
    )
    following = Moments(movie.width, movie.height)
    # Only small copies, and only those that may still be needed.
    kept: dict[int, Image.Image] = {}
    preview: tuple[float, int, Image.Image] | None = None  # how good it is, and when

    def finish(over: Sequence[Moment]) -> None:
        nonlocal preview
        for at_ms in sorted({one.seen_at_ms for one in over}):
            here = [one for one in over if one.seen_at_ms == at_ms]
            pipe.say("still", kept[at_ms].tobytes(), at_ms=at_ms, moments=list(map(describe, here)))
            best = max(one.quality for one in here)
            if preview is None or best > preview[0]:
                preview = (best, at_ms, kept[at_ms])

    for picture in pictures:
        at_ms, image = picture.at_ms, picture.image
        faces = [Seen(face, rate(image, face)) for face in finder.find(image)]
        over = following.add(at_ms, faces)
        small = None
        if at_ms in following.best_times() or any(one.seen_at_ms == at_ms for one in over):
            small = kept[at_ms] = shrink(image, size)
        if preview is None or preview[0] == TOO_DARK:
            small = small or shrink(image, size)
            good = TOO_DARK if max(ImageStat.Stat(small).mean) < DARK else NO_FACE
            if preview is None or good > preview[0]:
                preview = (good, at_ms, small)
        finish(over)
        needed = following.best_times()
        kept = {at: one for at, one in kept.items() if at in needed}
        pipe.say("progress", at_ms=at_ms)
    finish(following.end())
    if preview is None:
        raise SkippedPhoto(SkipReason.DAMAGED)
    pipe.say("preview", preview[2].tobytes(), at_ms=preview[1])


def shrink(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    small = photos.shrink(image)
    # A movie can change its size on the way.
    return small if small.size == size else small.resize(size)  # pyright: ignore[reportUnknownMemberType]


def describe(moment: Moment) -> dict[str, object]:
    return {
        **asdict(moment.face),
        "quality": moment.quality,
        "seen_from_ms": moment.seen_from_ms,
        "seen_to_ms": moment.seen_to_ms,
    }


def rate(image: Image.Image, face: FoundFace) -> float:
    return moments.quality(face, *image.size, sharpness(image, face))


def sharpness(image: Image.Image, face: FoundFace) -> float:
    """From 0 to 1."""
    box = (
        *(int(face.left * image.width), int(face.top * image.height)),
        *(int(face.right * image.width) + 1, int(face.bottom * image.height) + 1),
    )
    grey = np.asarray(image.crop(box).convert("L"))
    grey = cv2.resize(grey, (FACE_SIDE, FACE_SIDE), interpolation=cv2.INTER_AREA)
    change = float(cv2.Laplacian(grey, cv2.CV_64F).var())
    return change / (change + SHARP)


def look_again(pipe: Pipe, file: BinaryIO, times: list[int], size: tuple[int, int]) -> None:
    """Only makes pictures that were lost."""
    for picture in movies.pictures_at(file, times):
        small = shrink(picture.image, size)
        pipe.say("still", small.tobytes(), at_ms=picture.at_ms, moments=[])
    pipe.say("end")


def work(pipe: Pipe, file: BinaryIO, finder: Recognizer | None, task: dict[str, object]) -> None:
    try:
        if finder:
            movie, pictures = movies.read(file, str(task["time_zone"] or "") or None)
            scan(pipe, movie, pictures, finder)
        else:
            look_again(pipe, file, task["times"], task["size"])  # type: ignore[arg-type]
    except BrokenPipeError:  # nobody listens any more
        return
    except SkippedPhoto as skipped:
        # Not every decoder says so when it runs out of memory.
        if skipped.reason is SkipReason.DAMAGED and used_much_memory(0.75):
            pipe.say("failed")
        else:
            pipe.say("skipped", reason=skipped.reason)
    except OSError:  # the disk or NAS, and not the movie
        pipe.say("unreadable")
    except Exception:  # without the text of the error, which could say something about the movie
        pipe.say("failed")


def main() -> None:
    let_others_go_first()
    leave_no_trace()
    leave_others_alone()
    pipe = Pipe(sys.stdout.buffer)
    task = json.loads(sys.argv[-1])
    finder = None
    if task["models"]:
        try:
            finder = recognition.load(Path(task["models"]))
        except Exception:
            pipe.say("no models")
            os._exit(0)
    photos.warm_up()
    movies.warm_up(task["time_zone"])
    limit_movie()
    open_nothing_more()
    work(pipe, sys.stdin.buffer, finder, task)
    os._exit(0)  # tidying up would only take time


if __name__ == "__main__":
    main()
