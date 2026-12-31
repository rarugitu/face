"""What the files of uploads are called: `2026/03/202603121122.jpg`, after the date of the photo.

People look through these folders without the app, also from a Mac or Windows computer.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import count
from pathlib import PurePosixPath

LONGEST = 200  # bytes of 255, which leaves room for a number and the ending


def key(path: str) -> str:
    """The same for names like A.JPG and a.jpg, which many disks and network shares take for one."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


def numbered(path: str) -> Iterator[str]:
    """a.jpg, a-2.jpg, a-3.jpg and so on. A date that has a number already gets another one."""
    yield path
    whole = PurePosixPath(path)
    stem = re.sub(r"^([0-9]{12})-[0-9]+$", r"\1", whole.stem)
    for number in count(2):
        yield str(whole.with_name(f"{stem}-{number}{whole.suffix}"))


@dataclass(frozen=True)
class Wish:
    """The path that an upload would get if it were the only one."""

    path: str
    dated: bool

    @property
    def folder(self) -> str:
        return str(PurePosixPath(self.path).parent)

    def key(self, path: str) -> str:
        """Two photos of one minute get different numbers, even if one is a JPEG and one a PNG."""
        return key(str(PurePosixPath(path).with_suffix("")) if self.dated else path)

    def free(self, taken: set[str]) -> Iterator[str]:
        keys = {self.key(path) for path in taken}
        return (path for path in numbered(self.path) if self.key(path) not in keys)


def wish(name: str, taken_at: datetime | None, now: datetime) -> Wish:
    """`name` comes from `safe_name`, and `taken_at` is what the camera's clock showed."""
    ending = PurePosixPath(name).suffix.lower()
    when = taken_at or now
    # Not with strftime, which writes the year 1 as "1" on Linux.
    folder = f"{when.year:04}/{when.month:02}"
    if taken_at is None:
        return Wish(f"{folder}/{shareable(PurePosixPath(name).stem)}{ending}", dated=False)
    minute = f"{when.year:04}{when.month:02}{when.day:02}{when.hour:02}{when.minute:02}"
    return Wish(f"{folder}/{minute}{ending}", dated=True)


def shareable(stem: str) -> str:
    """Without the characters that Windows and network shares cannot have in a name."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", unicodedata.normalize("NFC", stem))
    stem = stem.encode("utf-8", "replace")[:LONGEST].decode("utf-8", "ignore")
    return stem.strip(" .") or "photo"
