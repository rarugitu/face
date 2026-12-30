"""Opens the original file of a photo, and decides what a browser gets to see of it.

Only ever reads. The paths come from the database, but the folder can change at any time, so every
file is opened step by step without following links, and compared with what the scan saw.
"""

import errno
import hashlib
import io
import os
import stat
from collections.abc import Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from io import BufferedReader
from pathlib import Path, PurePosixPath

from PIL import ExifTags, Image

from face import photos
from face.photos import FORMATS, TURNS
from face.scan import is_off

PART = 1024**2  # bytes to read and send at once
QUALITY = 90  # of converted photos

HEIC_KINDS = {b"heic", b"heix"}  # what a browser means when it says that it can show HEIC


class OriginalProblem(StrEnum):
    """Why there is no original. The web interface turns these into sentences.

    When a photo has several files, the first of these that fits any of them is reported.
    """

    FOLDER_OFF = "folder_off"  # the whole folder cannot be reached now
    NO_ACCESS = "no_access"
    CHANGED = "changed"  # the file now holds something else
    GONE = "gone"


class Unavailable(Exception):  # noqa: N818  # normal when a disk or NAS is off
    def __init__(self, problem: OriginalProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


@dataclass(frozen=True)
class StoredFile:
    """A file as the scan saw it."""

    root: Path | None  # empty when no folder is connected
    in_folder: bool  # the connected one, which can be off
    path: str
    size: int
    modified_ns: int


@dataclass(frozen=True)
class Original:
    file: BufferedReader  # whoever gets this has to close it
    name: str
    size: int


def open_inside(root: Path, path: str) -> BufferedReader:
    """Opens a file below `root`. Raises OSError for a link anywhere on the way.

    A folder check ignores links, because they can lead out of the folder. One may have taken the
    place of a file or folder since then, even while this function runs.
    """
    parts = PurePosixPath(path).parts
    if not parts or parts[0] == "/" or ".." in parts:
        raise FileNotFoundError
    folder = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = inner
        # Without O_NONBLOCK, opening something that is not a normal file could wait forever.
        number = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    finally:
        os.close(folder)
    if not stat.S_ISREG(os.fstat(number).st_mode):
        os.close(number)
        raise FileNotFoundError
    return os.fdopen(number, "rb")


def why(error: OSError, stored: StoredFile) -> OriginalProblem:
    if stored.in_folder and (stored.root is None or is_off(stored.root)):
        return OriginalProblem.FOLDER_OFF
    if isinstance(error, PermissionError):
        return OriginalProblem.NO_ACCESS
    if error.errno in {None, errno.ENOENT, errno.ENOTDIR, errno.ELOOP} or not stored.in_folder:
        return OriginalProblem.GONE
    return OriginalProblem.FOLDER_OFF  # such as a NAS that stops answering halfway


def open_one(stored: StoredFile, content_hash: bytes) -> Original:
    try:
        if stored.root is None:
            raise FileNotFoundError
        file = open_inside(stored.root, stored.path)
    except OSError as error:
        raise Unavailable(why(error, stored)) from error
    try:
        found = os.fstat(file.fileno())
        same = found.st_size == stored.size
        if same and found.st_mtime_ns != stored.modified_ns:
            # Copying a library to another computer can change the times but not the photos.
            same = hashlib.file_digest(file, "sha256").digest() == content_hash
            file.seek(0)
    except OSError as error:
        file.close()
        raise Unavailable(why(error, stored)) from error
    if not same:
        file.close()
        raise Unavailable(OriginalProblem.CHANGED)
    return Original(file, PurePosixPath(stored.path).name, stored.size)


def open_original(files: Sequence[StoredFile], content_hash: bytes) -> Original:
    """The first file that still holds this photo. All of them hold the same bytes."""
    problems = {OriginalProblem.GONE}
    for stored in files:
        try:
            return open_one(stored, content_hash)
        except Unavailable as unavailable:
            problems.add(unavailable.problem)
    raise Unavailable(next(problem for problem in OriginalProblem if problem in problems))


def read_parts(original: Original) -> Iterator[bytes]:
    """The whole file, without holding it in memory."""
    left = original.size
    with original.file as file:
        while left > 0 and (part := file.read(min(PART, left))):
            left -= len(part)
            yield part


def quick_kind(file: BufferedReader, shows_heic: bool) -> str | None:
    """The media type if the browser shows this file just as the scanner saw it.

    Empty when that is not so, or takes longer to find out. Never decodes a picture.
    """
    start = file.read(12)
    file.seek(0)
    if start[4:8] == b"ftyp":
        return "image/heic" if shows_heic and start[8:12] in HEIC_KINDS else None
    if not start.startswith(b"\xff\xd8"):
        return None
    try:
        image = Image.open(file, formats=FORMATS)
        turned = photos.read_exif(image).get(ExifTags.Base.Orientation, 1)
        # Pillow also finds a rotation in XMP, where browsers do not look.
        exif = Image.Exif()
        with suppress(Exception):
            exif.load(image.info.get("exif", b""))
        browser_turns = exif.get(ExifTags.Base.Orientation, 1)
        same = TURNS.get(turned) == TURNS.get(browser_turns)
        return "image/jpeg" if same and image.mode in {"L", "RGB"} else None  # not print colours
    except Exception:
        return None  # converting it gives the reason
    finally:
        file.seek(0)


def convert(file: BufferedReader) -> str | bytes:
    """The media type if the file can be shown as it is, and otherwise an upright JPEG.

    Can take much memory, so the caller makes sure that this happens once at a time. Raises
    SkippedPhoto when the photo cannot be read.
    """
    data = file.read()
    if kind := upright_kind(data):
        return kind
    # The same code as for scanning, so the outlines of the faces fit.
    image = photos.read(data).image
    del data
    result = io.BytesIO()
    image.save(result, "JPEG", quality=QUALITY, icc_profile=image.info.get("icc_profile"))
    return result.getvalue()


def upright_kind(data: bytes) -> str | None:
    """The media type of a PNG or WebP without a rotation. Not every browser applies one there."""
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "WEBP")) as image:
            rotation = photos.read_exif(image).get(ExifTags.Base.Orientation, 1)
            return None if rotation in TURNS else f"image/{str(image.format).lower()}"
    except Exception:
        return None
