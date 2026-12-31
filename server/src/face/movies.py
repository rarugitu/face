"""Reads movies from phones: when and where they were taken, and about one picture for each second.

Works on an open file, reads it in parts and never writes. Damaged movies are expected here, and
lead to a SkippedPhoto that says why, as in `photos.py`.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePath
from typing import BinaryIO

from PIL import Image

MOVIE_ENDINGS = {".mov", ".mp4", ".m4v"}


@dataclass(frozen=True)
class Movie:
    width: int  # of the upright picture
    height: int
    length_ms: int
    taken_at: datetime | None  # what the clock showed there, without a time zone
    coordinates: tuple[float, float] | None  # latitude and longitude


@dataclass(frozen=True)
class MoviePicture:
    at_ms: int
    image: Image.Image  # upright, in RGB, with the normal colours of a screen


def is_movie(path: str) -> bool:
    return PurePath(path).suffix.lower() in MOVIE_ENDINGS


def read(file: BinaryIO, time_zone: str | None = None) -> tuple[Movie, Iterator[MoviePicture]]:
    """What the movie is, and its pictures in order, about one for each second.

    `time_zone` is for the many phones that store only the time in UTC. Raises SkippedPhoto, also
    while going through the pictures if there is not a single good one.
    """
    raise NotImplementedError


def pictures_at(file: BinaryIO, times: list[int]) -> Iterator[MoviePicture]:
    """The same pictures as `read` gave at these times, to make lost previews again."""
    raise NotImplementedError
