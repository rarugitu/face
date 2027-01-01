"""Opens the original file of a photo, and decides what a browser gets to see of it.

Only ever reads. The paths come from the database, but the folder can change at any time, so every
file is opened step by step without following links, and compared with what the scan saw.
"""

import errno
import hashlib
import os
import stat
import threading
from collections import OrderedDict
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from io import BufferedReader
from pathlib import Path, PurePosixPath
from weakref import WeakValueDictionary

from PIL import ExifTags, Image

from face import photos, reach
from face.photos import TURNS
from face.scan import is_off
from face.times import same_time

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

    root: Path | None  # empty when its folder is not connected any more
    can_be_off: bool  # because it is on a disk or NAS of its own
    path: str
    name: str  # what people see. The file of an upload is called something else.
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
    if stored.can_be_off and (stored.root is None or is_off(stored.root)):
        return OriginalProblem.FOLDER_OFF
    if isinstance(error, PermissionError):
        return OriginalProblem.NO_ACCESS
    if error.errno in {None, errno.ENOENT, errno.ENOTDIR, errno.ELOOP} or not stored.can_be_off:
        return OriginalProblem.GONE
    return OriginalProblem.FOLDER_OFF  # such as a NAS that stops answering halfway


class KnownContents:
    """What the newest files that had to be read as a whole turned out to hold.

    A browser asks for a movie in many parts, and reading gigabytes again for each of them would
    take minutes. Someone who changes a file also changes one of the numbers that it is found by.
    The last one is set by the disk itself, and programs cannot set it back.
    """

    MOST = 1000

    def __init__(self) -> None:
        self.hashes = OrderedDict[tuple[int, ...], bytes]()
        self.lock = threading.Lock()
        # One for each file that is being read. Not one for all, because a movie takes minutes, and
        # a NAS can hang. They go when nobody waits for them any more.
        self.reading = WeakValueDictionary[tuple[int, ...], threading.Lock]()

    def find(self, file: BufferedReader) -> bytes | None:
        with self.lock:
            return self.hashes.get(identity(file))

    def read(self, file: BufferedReader) -> bytes:
        """The content hash. Others who want the same file wait for this, instead of reading too."""
        before = identity(file)
        with self.lock:
            this_file = self.reading.setdefault(before, threading.Lock())
        with this_file:
            if known := self.find(file):
                return known
            content_hash = hashlib.file_digest(file, "sha256").digest()
            file.seek(0)
            if identity(file) == before:  # otherwise somebody is changing it right now
                with self.lock:
                    self.hashes[before] = content_hash
                    while len(self.hashes) > self.MOST:
                        self.hashes.popitem(last=False)
            return content_hash


def identity(file: BufferedReader) -> tuple[int, ...]:
    found = os.fstat(file.fileno())
    return found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns


known_contents = KnownContents()


def open_one(stored: StoredFile, content_hash: bytes, quick: bool) -> Original:
    if stored.can_be_off and stored.root and not reach.answers(stored.root):
        raise Unavailable(OriginalProblem.FOLDER_OFF)
    try:
        if stored.root is None:
            raise FileNotFoundError
        file = open_inside(stored.root, stored.path)
    except OSError as error:
        raise Unavailable(why(error, stored)) from error
    try:
        found = os.fstat(file.fileno())
        same = found.st_size == stored.size
        if same and not same_time(found.st_mtime_ns, stored.modified_ns):
            # Copying a library to another computer can change the times but not the photos.
            known = known_contents.find(file)
            if known is None and not quick:
                known = known_contents.read(file)
            same = known is None or known == content_hash
    except OSError as error:
        file.close()
        raise Unavailable(why(error, stored)) from error
    if not same:
        file.close()
        raise Unavailable(OriginalProblem.CHANGED)
    return Original(file, stored.name, stored.size)


def open_original(
    files: Sequence[StoredFile], content_hash: bytes, quick: bool = False
) -> Original:
    """The first file that still holds this photo. All of them hold the same bytes.

    With `quick`, a file whose time alone is different counts as the same until somebody has read
    it. That is for saying whether a movie is there, and never for sending it.
    """
    problems = {OriginalProblem.GONE}
    for stored in files:
        try:
            return open_one(stored, content_hash, quick)
        except Unavailable as unavailable:
            problems.add(unavailable.problem)
    raise Unavailable(next(problem for problem in OriginalProblem if problem in problems))


def quick_kind(file: BufferedReader, shows_heic: bool) -> str | None:
    """The media type if the browser shows this file just as the scanner saw it.

    Empty when that is not so, or takes longer to find out. Reads only the start of a JPEG,
    in Python alone, and never decodes a picture. The rest is for `photo_worker.py`.
    """
    start = file.read(12)
    file.seek(0)
    if start[4:8] == b"ftyp":
        return "image/heic" if shows_heic and start[8:12] in HEIC_KINDS else None
    if not start.startswith(b"\xff\xd8"):
        return None
    try:
        image = Image.open(file, formats=("JPEG",))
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
