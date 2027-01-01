"""Sends an original file to a browser, as a whole or the part that it asks for.

A movie can take as long to send as it takes to watch, and a NAS can answer slowly. So nobody holds
one of the threads that the rest of the website needs: a thread is only borrowed while the disk is
read, and there are few of these. While a browser has paused, nothing is read.
"""

import os
import re
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from typing import BinaryIO, override

from anyio import CancelScope, CapacityLimiter, to_thread
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from face.originals import Original

PART = 1024**2  # bytes to read and send at once

# One part, as in "bytes=500-999", "bytes=500-" or "bytes=-500". No file needs more digits.
ONE_RANGE = re.compile(r"bytes=([0-9]{0,18})-([0-9]{0,18})", re.ASCII | re.IGNORECASE)

# So that a NAS which hangs cannot use up the threads for everything else.
opening = CapacityLimiter(8)
opening_movies = CapacityLimiter(4)  # also holds those who wait until a movie has been compared
reading = CapacityLimiter(8)


@dataclass(frozen=True)
class Part:
    start: int
    end: int  # the first byte that no longer belongs to it

    @property
    def size(self) -> int:
        return self.end - self.start


class OutsideFile(Exception):  # noqa: N818  # a browser may ask for anything
    """The file ends before the part that was asked for."""


def find_part(wanted: str, size: int) -> Part | None:
    """What a `Range` header asks for. None means the whole file.

    Several parts at once, and everything that makes no sense, get the whole file, as HTTP allows.
    """
    match = ONE_RANGE.fullmatch(wanted.strip())
    if not match or match[0].endswith("=-"):
        return None
    first, last = match.groups()
    if not first:  # the end of the file
        start, end = max(0, size - int(last)), size
    else:
        start = int(first)
        end = min(int(last) + 1, size) if last else size
        if last and int(last) < start:
            return None
    if start >= size:
        raise OutsideFile
    return Part(start, end)


async def open_apart[T](work: Callable[[], T], is_movie: bool = False) -> T:
    """Runs what opens an original, or asks whether that is possible."""
    return await to_thread.run_sync(work, limiter=opening_movies if is_movie else opening)


def read_part(file: BinaryIO, size: int) -> tuple[bytes, tuple[int, int]]:
    """Also what shows that somebody has changed the file."""
    data = file.read(size)
    found = os.fstat(file.fileno())
    return data, (found.st_size, found.st_mtime_ns)


class FileAnswer(StreamingResponse):
    """Closes the file in any case, also when nobody listens any more."""

    def __init__(
        self,
        found: Original,
        *,
        media_type: str,
        headers: Mapping[str, str],
        part: Part | None = None,
    ) -> None:
        self.found = found
        self.part = part or Part(0, found.size)
        length = {"Content-Length": str(self.part.size)}
        if part:
            length["Content-Range"] = f"bytes {part.start}-{part.end - 1}/{found.size}"
        super().__init__(
            self.read_parts(),
            status_code=206 if part else 200,
            media_type=media_type,
            headers={**headers, **length},
        )

    async def read_parts(self) -> AsyncIterator[bytes]:
        """Without holding the file in memory. Ends early when the file changes meanwhile, and the
        browser then notices that something is missing."""
        file, left = self.found.file, self.part.size
        file.seek(self.part.start)
        before = None
        while left > 0:
            size = min(PART, left)
            read, now = await to_thread.run_sync(read_part, file, size, limiter=reading)
            if not read or now != (before or now):
                return
            before = now
            left -= len(read)
            yield read

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Not here, because a NAS that hangs would stop the whole website.
            with CancelScope(shield=True):
                await to_thread.run_sync(self.found.file.close, limiter=reading)
