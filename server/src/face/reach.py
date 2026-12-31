"""Whether a folder answers. One on a NAS that is off does not fail: it keeps everyone waiting."""

import errno
import os
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from pathlib import Path

PATIENCE = 3.0  # seconds. A NAS whose disks were asleep needs longer, and answers the next time.
LONG_PATIENCE = 30.0  # for the scanner. Nobody waits for it, and it wakes the disks.
ASK_AGAIN = 5.0  # seconds, while work on a folder takes long
LONGEST_WORK = 10 * 60  # seconds without any progress, even if the folder still answers


class NoAnswer(OSError):  # noqa: N818  # normal when a NAS is off
    def __init__(self) -> None:
        super().__init__(errno.EHOSTDOWN, "the folder does not answer")


class Question:
    def __init__(self) -> None:
        self.answer: Future[bool] = Future()
        self.asked_at = time.monotonic()


asking: dict[Path, Question] = {}
lock = threading.Lock()


def look(folder: Path, answer: Future[bool]) -> None:
    try:
        # Both ask the NAS, while other questions may be answered from memory: opening does so with
        # NFS, and asking for the free space with SMB.
        os.close(os.open(folder, os.O_RDONLY | os.O_DIRECTORY))
        os.statvfs(folder)
        answer.set_result(True)
    except OSError:
        answer.set_result(False)


def ask(folder: Path) -> Question:
    """Does not wait. However many ask, only one thread waits for the folder."""
    with lock:
        question = asking.get(folder)
        if question is None or question.answer.done():
            question = asking[folder] = Question()
            # Not from a pool, because Python would wait for that thread before it ends.
            threading.Thread(target=look, args=(folder, question.answer), daemon=True).start()
    return question


def answers(
    folder: Path, patience: float | None = None, keep_going: Callable[[], None] = lambda: None
) -> bool:
    """Never takes longer than `patience`, which starts when somebody first asked."""
    question = ask(folder)
    until = question.asked_at + (PATIENCE if patience is None else patience)
    while True:
        keep_going()
        try:
            return question.answer.result(max(0, min(0.5, until - time.monotonic())))
        except TimeoutError:
            if time.monotonic() >= until:
                return False


def wake(folders: Iterable[Path]) -> None:
    """Asks all of them at once, so that several on a NAS that is off take no longer than one."""
    for folder in folders:
        ask(folder)


def work_on[T](
    folder: Path, work: Callable[[Callable[[], None]], T], keep_going: Callable[[], None]
) -> T:
    """Does something that only reads in this folder. Raises NoAnswer when the folder hangs.

    Nothing can interrupt a program that waits for a NAS. So the work gets a thread of its own,
    which is left behind if the folder stops answering, or if `keep_going` raises an exception.
    The work gets a function to call often. That shows progress, and ends work left behind.
    """
    result: Future[T] = Future()
    left_behind = threading.Event()
    progress = time.monotonic()

    def show_progress() -> None:
        nonlocal progress
        progress = time.monotonic()
        if left_behind.is_set():
            raise NoAnswer

    def do() -> None:
        try:
            result.set_result(work(show_progress))
        except BaseException as error:
            result.set_exception(error)

    keep_going()
    threading.Thread(target=do, daemon=True).start()
    asked_at = time.monotonic()
    try:
        while True:
            try:
                return result.result(0.5)
            except TimeoutError:
                if result.done():  # just now, or the work itself has raised this
                    return result.result()
            keep_going()
            silent = time.monotonic() - max(progress, asked_at)
            if silent > ASK_AGAIN:
                asked_at = time.monotonic()
                gave_answer = answers(folder, LONG_PATIENCE, keep_going)
                if not gave_answer or time.monotonic() - progress > LONGEST_WORK:
                    raise NoAnswer
    finally:
        left_behind.set()
