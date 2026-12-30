"""Finds the faces in a photo that someone searches with, without keeping anything of it.

The photo goes from the request straight into the memory of another process, part by part. So it is
never in a file, and the server itself never holds it, decodes it or loads OpenCV. That process
ends after one photo. It is stopped at once when the person who asked has gone.

The server does not remember the answer either. The browser holds it in memory, and sends a vector
back for each page of results.
"""

import asyncio
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path

from fastapi import Request
from pydantic import Base64Bytes, BaseModel, ValidationError

from face import photos
from face.photos import SkippedPhoto, SkipReason

log = logging.getLogger("face.example")

WORKER = (sys.executable, "-I", "-m", "face.example_worker")
LONGEST_PAUSE = 30  # seconds without a part of the photo, such as from a laptop that fell asleep
LONGEST_LOOK = 120  # seconds, once the photo is there


class ExampleFace(BaseModel):
    """The position is in fractions of the upright photo, from 0 to 1."""

    left: float
    top: float
    right: float
    bottom: float
    vector: list[float]


class LookedAt(BaseModel):
    model: str  # that made the vectors
    width: int  # of the upright photo
    height: int
    preview: Base64Bytes  # a JPEG, because not every browser can show HEIC


class ExamplePhoto(LookedAt):
    faces: list[ExampleFace]  # from left to right


class Problem(BaseModel):
    problem: SkipReason


class PersonLeft(Exception):  # noqa: N818  # not an error
    """Nobody waits for the answer any more."""


async def find_faces(request: Request, models: Path) -> ExamplePhoto:
    """Raises SkippedPhoto when the photo cannot be used, and PersonLeft."""
    worker = await asyncio.create_subprocess_exec(
        *(*WORKER, str(models)),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,  # libraries could describe the photo there
        env={},  # it opens files from strangers, and has no use for the password of the database
    )
    assert worker.stdin and worker.stdout  # noqa: S101  # because both are pipes
    try:
        await send(request, worker.stdin)
        output = await read_unless_left(request, worker.stdout)
    finally:
        with suppress(ProcessLookupError):
            worker.kill()
        await worker.wait()
    return understand(output)


async def send(request: Request, worker: asyncio.StreamWriter) -> None:
    size = 0
    parts = aiter(request.stream())
    try:
        while part := await next_part(parts):
            size += len(part)
            if size > photos.MAX_BYTES:
                raise SkippedPhoto(SkipReason.TOO_LARGE)
            worker.write(part)
            await worker.drain()  # waits until there is room, so nothing piles up here
        worker.close()
    except BrokenPipeError, ConnectionResetError:
        return  # it died, so there is no answer to read, and `understand` deals with that


async def next_part(parts: AsyncIterator[bytes]) -> bytes:
    try:
        async with asyncio.timeout(LONGEST_PAUSE):
            return await anext(parts, b"")
    except TimeoutError as error:
        raise PersonLeft from error


async def read_unless_left(request: Request, worker: asyncio.StreamReader) -> bytes:
    async def leaving() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    answer, left = asyncio.ensure_future(worker.read()), asyncio.ensure_future(leaving())
    try:
        await asyncio.wait(
            (answer, left), timeout=LONGEST_LOOK, return_when=asyncio.FIRST_COMPLETED
        )
        if answer.done():
            return answer.result()
        if left.done():
            raise PersonLeft
        raise SkippedPhoto(SkipReason.FAILED)
    finally:
        answer.cancel()
        left.cancel()


def understand(output: bytes) -> ExamplePhoto:
    """Checks the answer like any other input, because a harmful photo could have made it."""
    with suppress(ValidationError):
        return ExamplePhoto.model_validate_json(output)
    try:
        reason = Problem.model_validate_json(output).problem
    except ValidationError:  # it died, for example because it needed too much memory
        reason = SkipReason.FAILED
    if reason is SkipReason.FAILED:
        log.warning("Looking for faces in an example photo failed")
    raise SkippedPhoto(reason)
