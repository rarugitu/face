"""Helps the server of Face with a long scan, on another computer (S6). `make help-scan` starts it.

It fetches waiting photos from the server, finds the faces, and sends them back. Photos are only in
memory, and nothing is ever written to a disk. It ends by itself when nothing is left to scan.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, cast

from face.helper_connection import Address, Face, Hopeless, Lost, Stopped
from face.helper_worker import read_number, write_number
from face.helpers import MOST_BYTES

WORKER = (sys.executable, "-I", "-m", "face.helper_worker")
LONGEST_SCAN = 10 * 60  # seconds for one photo, as in the scanner
SAY_HOW_FAR = 5  # seconds. Also tells the server that this computer still works on its photos.
LOOK_AGAIN = 5  # seconds, when others work on the last photos

MB = 1024**2
IDLE = 200 * MB  # a process with the face models
USUAL = 350 * MB  # more, for a photo with 12 megapixels
SHARE = 0.75  # of the free memory. The rest is for everything else on this computer.


class Died(Exception):  # noqa: N818
    """The process that looked at a photo ended, or took too long."""


class Worker:
    def __init__(
        self,
        models: Path,
        threads: int,
        program: tuple[str, ...] = WORKER,
        more: tuple[str, ...] = (),  # both only for tests
    ) -> None:
        self.process = subprocess.Popen(  # noqa: S603  # a fixed command
            (*program, str(models), str(threads), *more),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # libraries could describe the photo there
            env={},
            start_new_session=True,  # Ctrl+C is for the program that started it
        )
        self.asks = cast(BinaryIO, self.process.stdin)
        self.answers = cast(BinaryIO, self.process.stdout)

    def wait_until_ready(self) -> bool:
        return read_number(self.answers) == 0

    def number(self, most: int) -> int:
        number = read_number(self.answers)
        if number is None or number > most:
            raise Died
        return number

    def look_at(self, photo: bytes, room: Room) -> bytes:
        """What to send to the server. Raises Died, and TooMuch before any work."""
        timer = threading.Timer(LONGEST_SCAN, self.process.kill)
        timer.daemon = True
        try:
            write_number(self.asks, len(photo))
            self.asks.write(photo)
            self.asks.flush()
            need = self.number(2**50)
            if need > room.size:
                raise TooMuch
            with room.use(need):
                timer.start()
                write_number(self.asks, 1)
                answer = self.answers.read(size := self.number(MOST_BYTES))
            if len(answer) != size:
                raise Died
            return answer
        except (OSError, ValueError) as error:
            raise Died from error
        finally:
            timer.cancel()

    def end(self) -> None:
        self.process.kill()
        self.process.wait()
        for pipe in (self.asks, self.answers):
            with suppress(OSError):
                pipe.close()


class TooMuch(Exception):  # noqa: N818
    """This photo needs more memory than there is."""


class Room:
    """Memory that several threads share. First come, first served, so a large photo gets its turn.

    What is larger than everything gets everything.
    """

    def __init__(self, size: int, stop: threading.Event) -> None:
        self.size = size
        self.stop = stop
        self.used = 0
        self.queue: deque[object] = deque()
        self.changed = threading.Condition()

    def take(self, amount: int) -> int:
        amount = min(amount, self.size)
        ticket = object()
        with self.changed:
            self.queue.append(ticket)
            try:
                while self.queue[0] is not ticket or self.used + amount > self.size:
                    self.changed.wait(0.5)
                    if self.stop.is_set():
                        raise Stopped
                self.used += amount
            finally:
                self.queue.remove(ticket)
                self.changed.notify_all()
        return amount

    def give_back(self, amount: int) -> None:
        with self.changed:
            self.used -= amount
            self.changed.notify_all()

    @contextmanager
    def use(self, amount: int) -> Generator[None]:
        taken = self.take(amount)
        try:
            yield
        finally:
            self.give_back(taken)


@dataclass(frozen=True)
class Plan:
    """How much to do at once."""

    workers: int
    for_downloads: int  # bytes
    for_photos: int  # bytes, besides what the processes need anyway

    @classmethod
    def make(cls, cores: int, free: int, wanted: int | None) -> Plan:
        budget = int(free * SHARE)
        for_downloads = max(50 * MB, budget // 10)
        fitting = (budget - for_downloads) // (IDLE + USUAL)
        workers = max(1, min(wanted or cores, fitting))
        return cls(workers, for_downloads, max(USUAL, budget - for_downloads - workers * IDLE))


def free_memory() -> int:
    """Of this computer, or of the container if that may use less."""
    free = 4 * 1024 * MB
    with suppress(OSError, ValueError, StopIteration):
        lines = Path("/proc/meminfo").read_text().splitlines()
        line = next(line for line in lines if line.startswith("MemAvailable:"))
        free = int(line.split()[1]) * 1024
    with suppress(OSError, ValueError):  # "max" when there is no limit
        limits = Path("/sys/fs/cgroup")
        limit = int((limits / "memory.max").read_text())
        free = min(free, limit - int((limits / "memory.current").read_text()))
    return free


@dataclass
class Pace:
    """How many photos this computer has done in the last minutes."""

    done: int = 0
    marks: deque[tuple[float, int]] = field(default_factory=deque[tuple[float, int]])

    def a_minute(self) -> int:
        now = time.monotonic()
        self.marks.append((now, self.done))
        while len(self.marks) > 2 and now - self.marks[0][0] > 120:
            self.marks.popleft()
        since, before = self.marks[0]
        return round((self.done - before) / max(1, now - since) * 60)


class Helper:
    def __init__(self, face: Face, models: Path, plan: Plan, cores: int) -> None:
        self.face = face
        self.stop = face.stop
        self.models = models
        self.plan = plan
        self.threads = max(1, cores // plan.workers)
        self.downloads = Room(plan.for_downloads, self.stop)
        self.memory = Room(plan.for_photos, self.stop)
        self.lock = threading.Lock()
        self.held: set[str] = set()  # the photos that the server has lent to this computer
        self.workers: set[Worker] = set()
        self.idle: deque[Worker] = deque()
        self.free = threading.Semaphore(plan.workers)
        self.pace = Pace()
        self.finished = threading.Event()  # nothing is left
        self.problem: BaseException | None = None

    # Processes

    @contextmanager
    def worker(self) -> Generator[Worker]:
        while not self.free.acquire(timeout=0.5):
            if self.stop.is_set():
                raise Stopped
        worker: Worker | None = None
        try:
            with self.lock:
                # `leave` sets this first and then ends all processes, so none may start after it.
                if self.stop.is_set():
                    raise Stopped
                worker = self.idle.pop() if self.idle else None
                if worker is None:
                    worker = Worker(self.models, self.threads)
                    self.workers.add(worker)
                    is_new = True
                else:
                    is_new = False
            if is_new and not worker.wait_until_ready():
                self.end(worker)
                if self.stop.is_set():
                    raise Stopped
                raise Hopeless("The face models cannot be opened, or there is too little memory.")
            yield worker
            with self.lock:
                self.idle.append(worker)
        except BaseException:
            if worker:
                self.end(worker)
            raise
        finally:
            self.free.release()

    def end(self, worker: Worker) -> None:
        worker.end()
        with self.lock:
            self.workers.discard(worker)

    # Work

    def work(self) -> None:
        """What each thread does, one photo after the other.

        There are more threads than processes. So while all processes are busy, others fetch the
        next photos or send results, and the network holds nobody up.
        """
        try:
            while not self.stop.is_set() and not self.finished.is_set():
                self.one_photo()
        except Stopped:
            pass
        except BaseException as error:
            self.problem = self.problem or error
            self.stop.set()

    def one_photo(self) -> None:
        taken = 0
        key: str | None = None

        def coming(photo: str, size: int) -> None:
            nonlocal key, taken
            drop()  # what a lost connection has left
            forget()
            key = photo
            with self.lock:
                self.held.add(photo)
            taken = self.downloads.take(size)

        def drop() -> None:
            nonlocal taken
            self.downloads.give_back(taken)
            taken = 0

        def forget() -> None:
            with self.lock:
                self.held.discard(key or "")

        def fetch() -> bytes | dict[str, Any]:
            answer = self.face.ask("POST", "/api/helper/photos", coming=coming)
            if answer.status != 200:
                raise Lost
            return answer.body if answer.photo else answer.json()

        try:
            photo = fetch()
            if isinstance(photo, dict):
                found = photo
                if not found.get("waiting") and not found.get("checking"):
                    self.finished.set()
                    return
                self.finished.wait(LOOK_AGAIN)
                return
            result = self.look_at(photo)
            del photo
            drop()
            answer = self.face.ask("PUT", f"/api/helper/photos/{key}", result)
            if answer.status in {413, 422}:  # so that this photo does not come back for ever
                self.face.ask("PUT", f"/api/helper/photos/{key}", say("failed"))
            if answer.status == 204:
                with self.lock:
                    self.pace.done += 1
            forget()
        except Lost:
            forget()
            self.stop.wait(1)
        finally:
            drop()

    def look_at(self, photo: bytes) -> bytes:
        try:
            with self.worker() as worker:
                return worker.look_at(photo, self.memory)
        except TooMuch:
            return say("too much")
        except Died:
            if self.stop.is_set():
                raise Stopped from None
            return say("failed")

    # The whole

    def show(self) -> None:
        """Says how far the scan is, again and again."""
        try:
            while not self.stop.is_set() and not self.finished.is_set():
                with self.lock:
                    held = json.dumps({"photos": list(self.held)}).encode()
                answer = self.face.ask("POST", "/api/helper/alive", held)
                if answer.status == 200:
                    self.face.say(describe(answer.json(), self.pace.a_minute()))
                self.finished.wait(SAY_HOW_FAR)
        except Stopped, Lost, KeyError, ValueError:
            pass
        except BaseException as error:
            self.problem = self.problem or error
            self.stop.set()

    def run(self) -> None:
        """Until nothing is left, or someone stops it."""
        self.face.ask("POST", "/api/helper/alive", b'{"photos": []}')  # logs in first
        count = self.plan.workers + self.plan.workers // 2 + 2
        threads = [threading.Thread(target=self.work, daemon=True) for _ in range(count)]
        threads.append(threading.Thread(target=self.show, daemon=True))
        for thread in threads:
            thread.start()
        for thread in threads:
            while thread.is_alive() and not self.stop.is_set():
                thread.join(0.2)

    def leave(self) -> None:
        """Gives all photos back, so that others can have them at once."""
        self.stop.set()
        with self.lock:
            workers = list(self.workers)
            held = list(self.held)
        for worker in workers:
            worker.process.kill()
        self.face.hang_up()
        if self.face.token:
            with suppress(Lost, Hopeless):
                body = json.dumps({"photos": held}).encode()
                self.face.own = threading.local()  # a new connection
                self.face.once("POST", "/api/helper/stop", body, self.face.token, timeout=5)


def say(outcome: str) -> bytes:
    return json.dumps({"outcome": outcome}).encode()


def describe(left: dict[str, Any], a_minute: int) -> str:
    total, waiting = int(left["total"]), int(left["waiting"])
    text = f"Progress: {total - waiting:,} of {total:,} photos done, {a_minute:,} a minute here"
    if left.get("folder_off"):
        text += ". The photo folder or NAS is off, waiting for it"
    return text


def write(line: str) -> None:
    print(line, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(prog="face-scan-helper", description=__doc__)
    parser.add_argument("address", help="of your Face, such as https://face.example.com")
    parser.add_argument("--workers", type=int, help="photos to look at at once")
    parser.add_argument("--models", type=Path, default=os.environ.get("FACE_MODELS_DIR"))
    parser.add_argument("--reach", help=argparse.SUPPRESS)  # for containers on the same computer
    options = parser.parse_args()
    stop = threading.Event()

    def stop_soon(_number: int, _frame: object) -> None:
        if stop.is_set():
            os._exit(1)  # asked twice
        stop.set()

    signal.signal(signal.SIGTERM, stop_soon)
    signal.signal(signal.SIGINT, stop_soon)
    helper: Helper | None = None
    code = 0
    try:
        if options.models is None:
            raise Hopeless("FACE_MODELS_DIR is not set.")
        if options.workers is not None and options.workers < 1:
            raise Hopeless("WORKERS has to be 1 or more.")
        face = Face(Address.read(options.address), write, stop, options.reach)
        face.check()
        cores = os.process_cpu_count() or 1
        plan = Plan.make(cores, free_memory(), options.workers)
        helper = Helper(face, options.models, plan, cores)
        write(f"Looking at up to {plan.workers} photos at once. Ctrl+C stops it at any time.")
        helper.run()
        if helper.problem:
            raise helper.problem
        write("Stopped. Nothing is lost." if stop.is_set() else "Nothing is left to scan.")
    except Stopped:
        write("Stopped. Nothing is lost.")
    except Hopeless as problem:
        write(str(problem))
        code = 1
    except Exception as error:
        write(f"Something went wrong: {type(error).__name__}")
        code = 1
    finally:
        if helper:
            helper.leave()
    sys.stdout.flush()
    os._exit(code)  # without waiting for threads that are still busy


if __name__ == "__main__":
    main()
