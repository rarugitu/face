"""Has photos from users opened by another process, so that the server never decodes one itself.

The server holds the password of the database and can reach the internet. A harmful image file
that takes over a decoder must not get that. So the photo goes through a pipe to `photo_worker.py`,
a process without secrets or rights that ends after one photo.
"""

import asyncio
import logging
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Awaitable
from contextlib import suppress
from typing import BinaryIO, Literal

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, NaiveDatetime, ValidationError

from face import photos
from face.photos import SkippedPhoto, SkipReason

log = logging.getLogger("face.apart")

WORKER = (sys.executable, "-I", "-m", "face.photo_worker")
LONGEST_LOOK = 120  # seconds
SPARES = 2  # so that starting them does not hold up many small photos
KEEP_SPARES = 30  # seconds
PART = 1024**2  # bytes to read and send at once


class PersonLeft(Exception):  # noqa: N818  # not an error
    """Nobody waits for the answer any more."""


class Answer(BaseModel):
    """Checked like any other input, because a harmful photo could have made it."""

    problem: SkipReason | None = None
    kind: Literal["image/jpeg", "image/png", "image/webp"] | None = None
    taken_at: NaiveDatetime | None = None  # what the camera's clock showed


async def unless_left[T](request: Request, work: Awaitable[T], longest: float) -> T:
    """Waits for the work, but not after the person has left, and not for too long.

    The caller then stops the process, which also ends the work.
    """

    async def leaving() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    done, left = asyncio.ensure_future(work), asyncio.ensure_future(leaving())
    try:
        await asyncio.wait((done, left), timeout=longest, return_when=asyncio.FIRST_COMPLETED)
        if done.done():
            return done.result()
        if left.done():
            raise PersonLeft
        raise SkippedPhoto(SkipReason.FAILED)
    finally:
        left.cancel()


def start() -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603  # a fixed command
        WORKER,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,  # libraries could describe the photo there
        env={},  # above all without the password of the database
    )


def stop(worker: subprocess.Popen[bytes]) -> None:
    worker.kill()
    worker.wait()
    for pipe in (worker.stdin, worker.stdout):
        with suppress(OSError):
            if pipe:
                pipe.close()


class Spares:
    """Keeps processes ready, because starting one takes longer than opening most photos.

    They have not seen any photo. While someone uploads many or looks through them, the next ones
    start during the work of the one before. Soon after that, the spare ones end too.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.waiting: deque[subprocess.Popen[bytes]] = deque()  # the oldest first
        self.timer: threading.Timer | None = None

    def take(self) -> subprocess.Popen[bytes]:
        with self.lock:
            worker = self.waiting.popleft() if self.waiting else start()
            while worker.poll() is not None and self.waiting:  # such as when memory ran out
                stop(worker)
                worker = self.waiting.popleft()
            if worker.poll() is not None:
                stop(worker)
                worker = start()
            while len(self.waiting) < SPARES:
                self.waiting.append(start())
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(KEEP_SPARES, self.dismiss)
            self.timer.daemon = True
            self.timer.start()
        return worker

    def dismiss(self) -> None:
        with self.lock:
            while self.waiting:
                stop(self.waiting.popleft())


spares = Spares()


def talk(worker: subprocess.Popen[bytes], task: str, file: BinaryIO) -> bytes:
    """In a thread. Ends soon after the process does, whatever happens to that."""
    assert worker.stdin and worker.stdout  # noqa: S101  # because both are pipes
    with suppress(BrokenPipeError):  # it died, so there is no answer to read either
        worker.stdin.write(f"{task}\n".encode())
        while part := file.read(PART):
            worker.stdin.write(part)
        worker.stdin.close()
    return worker.stdout.read(photos.MAX_BYTES + 1)


async def ask(request: Request, task: str, file: BinaryIO) -> tuple[Answer, bytes]:
    """Gives the answer, and the converted photo if the task has one.

    Raises SkippedPhoto when the photo cannot be used, and PersonLeft. The caller decides how many
    photos are opened at once.
    """
    if await request.is_disconnected():
        raise PersonLeft
    worker = await run_in_threadpool(spares.take)
    talking = asyncio.ensure_future(run_in_threadpool(talk, worker, task, file))
    try:
        return understand(await unless_left(request, talking, LONGEST_LOOK))
    except SkippedPhoto as skipped:
        if skipped.reason is SkipReason.FAILED:
            log.warning("Opening a photo failed")
        raise
    finally:
        worker.kill()
        await asyncio.gather(talking, return_exceptions=True)  # nobody reads the file any more
        await run_in_threadpool(stop, worker)


def understand(output: bytes) -> tuple[Answer, bytes]:
    first, _, converted = output.partition(b"\n")
    try:
        answer = Answer.model_validate_json(first)
    except ValidationError:  # it died
        answer = Answer(problem=SkipReason.FAILED)
    if len(output) > photos.MAX_BYTES or (answer.kind == "image/jpeg" and not converted):
        answer = Answer(problem=SkipReason.FAILED)
    if answer.problem:
        raise SkippedPhoto(answer.problem)
    return answer, converted
