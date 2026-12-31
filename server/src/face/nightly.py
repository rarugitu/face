"""The nightly backup of the database to the NAS (R7), and deleting old ones.

Runs once each night in a container of its own, see deploy/k3s/base/backup.yaml. Nothing else can
reach the folder with the backups. So the result goes into the database, where the website finds it.

The NAS can be a network share of any kind. So this needs no links, rights or exact times there.
"""

import argparse
import contextlib
import errno
import logging
import os
import re
import signal
import sys
import tempfile
import time
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import FrameType

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from face import database, logs
from face.backup import Refused, only_one, pack, read
from face.settings import Settings
from face.tables import BackupProblem, NightlyBackup, Role, User

log = logging.getLogger("face.nightly")

# In UTC, so that a clock change cannot give two of them the same name.
NAME = re.compile(r"face-nightly-([0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6})-utc\.tar")
WRITTEN = "%Y-%m-%d-%H%M%S"
PART = ".part"  # until it is complete and checked

DAYS, WEEKS, MONTHS = 7, 4, 6
TOO_OLD = timedelta(hours=36)  # one night was missed, and there was time to catch up
BETWEEN_TRIES = 5  # seconds
NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL  # never over another file


class Failed(Exception):  # noqa: N818  # said to the owner on the website
    def __init__(self, problem: BackupProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


# Which ones to keep


def moment_of(name: str) -> datetime | None:
    """When a backup was made. None for every name that is not exactly one of ours."""
    found = NAME.fullmatch(name)
    try:
        return datetime.strptime(found[1], WRITTEN).replace(tzinfo=UTC) if found else None
    except ValueError:  # such as the 31st of February
        return None


def choose_old(names: Iterable[str], newest: str) -> list[str]:
    """The backups that can go, once `newest` is complete.

    Keeps all of the last 7 days, and the last one of each of the last 4 weeks and 6 months. Counts
    only days, weeks and months with a backup, so a long break makes nobody lose the old ones.
    """
    moments = {name: moment for name in names if (moment := moment_of(name))}
    latest_first = sorted(moments, key=lambda name: moments[name], reverse=True)
    keep = {newest}
    days: set[date] = set()
    weeks: set[tuple[int, int]] = set()
    months: set[tuple[int, int]] = set()
    for name in latest_first:
        day = moments[name].date()
        if day in days or len(days) < DAYS:
            days.add(day)
            keep.add(name)
        week, month = day.isocalendar()[:2], (day.year, day.month)
        if week not in weeks and len(weeks) < WEEKS:
            weeks.add(week)
            keep.add(name)
        if month not in months and len(months) < MONTHS:
            months.add(month)
            keep.add(name)
    return [name for name in latest_first if name not in keep]


# The folder on the NAS


def is_connected(folder: int, place: Path) -> bool:
    """Whether this open folder is really on another disk than the folder around it."""
    return os.fstat(folder).st_dev != place.parent.stat().st_dev


@contextmanager
def open_folder(place: Path) -> Generator[int]:
    """Everything after this uses the open folder and not its path. So nothing can end up on the
    disk of the Pi when the NAS goes away in between. Raises Failed when it is not there."""
    try:
        folder = os.open(place, os.O_RDONLY | os.O_DIRECTORY)  # which also connects the NAS
    except OSError as error:
        raise Failed(BackupProblem.FOLDER) from error
    try:
        if not is_connected(folder, place):
            raise Failed(BackupProblem.FOLDER)
        yield folder
    finally:
        os.close(folder)


def folder_answers(place: Path) -> bool:
    try:
        with open_folder(place):
            return True
    except Failed:
        return False


def names_in(folder: int) -> list[str]:
    return os.listdir(folder)


def exists(folder: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def remove_parts(folder: int) -> None:
    """What a backup that was stopped halfway has left. No other one is running."""
    for name in names_in(folder):
        if name.endswith(PART) and moment_of(name.removesuffix(PART)):
            os.unlink(name, dir_fd=folder)


def remove_old(folder: int, newest: str) -> None:
    """Only called when `newest` is complete and checked. Tries again the next night."""
    failed = 0
    old: list[str] = []
    try:
        old = choose_old(names_in(folder), newest)
    except OSError:
        failed += 1
    for name in old:
        try:
            os.unlink(name, dir_fd=folder)
        except OSError:
            failed += 1
    log.info("Old backups deleted: %d", len(old) - failed if old else 0)
    if failed:
        log.warning("Old backups that cannot be deleted now: %d", failed)


# Making one


def save(engine: Engine, folder: int, name: str) -> tuple[datetime, int]:
    """Writes a backup under another name, reads it again, and then gives it its name.

    Gives the moment that it shows, and its size.
    """
    part = name + PART
    try:
        with (
            tempfile.TemporaryDirectory() as temporary,
            os.fdopen(os.open(part, NEW, 0o600, dir_fd=folder), "wb") as file,
        ):
            pack(engine, file, Path(temporary), None)
            file.flush()
            # A network share says only now whether it really has everything.
            os.fsync(file.fileno())
            # What is read below comes from the NAS then, and not from the memory of this computer.
            with contextlib.suppress(OSError):
                os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        with os.fdopen(os.open(part, os.O_RDONLY, dir_fd=folder), "rb") as file:
            try:
                about, _ = read(file)
            except Refused as error:
                raise Failed(BackupProblem.DAMAGED) from error
            size = os.fstat(file.fileno()).st_size
        # Nobody else makes files with such a name, and only one backup runs at a time.
        if exists(folder, name):
            raise FileExistsError
        os.rename(part, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(part, dir_fd=folder)
        raise
    return about.made_at, size


def what_failed(error: BaseException) -> BackupProblem:
    if isinstance(error, Failed):
        return error.problem
    if isinstance(error, OSError):
        full = error.errno in {errno.ENOSPC, errno.EDQUOT}
        return BackupProblem.NO_SPACE if full else BackupProblem.FOLDER
    return BackupProblem.FAILED


def note(engine: Engine, **values: object) -> None:
    values = {"tried_at": func.now(), "problem": None, **values}
    with Session(engine) as session, session.begin():
        session.execute(
            insert(NightlyBackup)
            .values(id=1, **values)
            .on_conflict_do_update(index_elements=[NightlyBackup.id], set_=values)
        )


def wait_for(is_ready: Callable[[], bool], seconds: float) -> bool:
    """After a power cut, the Pi can be up long before the NAS."""
    deadline = time.monotonic() + seconds
    while not is_ready():
        if time.monotonic() >= deadline:
            return False
        time.sleep(BETWEEN_TRIES)
    return True


def has_library(engine: Engine) -> bool:
    with Session(engine) as session:
        return session.scalar(select(User.id).where(User.role == Role.OWNER)) is not None


def back_up(engine: Engine, place: Path) -> bool:
    """False when there is nothing to back up yet. The caller has made sure that the database
    answers. Every failure is noted for the website, except when another backup is running."""
    if not has_library(engine):
        return False
    with only_one(engine):
        saved = False
        try:
            with open_folder(place) as folder:
                remove_parts(folder)
                name = f"face-nightly-{datetime.now(UTC):{WRITTEN}}-utc.tar"
                made_at, size = save(engine, folder, name)
                note(engine, good_at=made_at, good_size=size)
                saved = True
                log.info("Saved and checked: %s (%d bytes)", name, size)
                remove_old(folder, name)
        except BaseException as error:  # also when k3s stops it
            if not saved:
                with contextlib.suppress(SQLAlchemyError):
                    note(engine, problem=what_failed(error))
            raise
    return True


# The command


def list_backups(place: Path) -> None:
    """The latest first. For deploy/k3s/restore.sh."""
    with open_folder(place) as folder:
        for name in sorted(filter(moment_of, names_in(folder)), reverse=True):
            print(name)


def explain(error: Exception) -> str:
    """Without the text of other errors, which can contain names of people and files."""
    if isinstance(error, Refused):
        return str(error)
    problem = what_failed(error)
    if problem is BackupProblem.FAILED:
        return f"There is no new backup: {type(error).__name__}"
    return {
        BackupProblem.FOLDER: "The folder for backups on the NAS cannot be used now.",
        BackupProblem.NO_SPACE: "There is not enough free space for a backup.",
        BackupProblem.DAMAGED: "What arrived on the NAS is damaged, so there is no new backup.",
    }[problem]


def run(arguments: argparse.Namespace) -> None:
    settings = Settings()  # pyright: ignore[reportCallIssue]  # filled from the environment
    place = settings.backups_dir
    if place is None:
        raise Refused("FACE_BACKUPS_DIR is not set.")
    if arguments.list:
        list_backups(place)
        return
    engine = database.connect(settings)
    if not wait_for(lambda: database.is_reachable(engine), arguments.wait):
        # Nobody can be told now. But the website warns when the last good backup gets too old.
        raise Refused("The database does not answer.")
    wait_for(lambda: folder_answers(place), arguments.wait)  # if not, the backup says so
    if not back_up(engine, place):
        log.info("There is no library to back up yet")


def main() -> None:
    parser = argparse.ArgumentParser(prog="face-nightly-backup")
    parser.add_argument("--list", action="store_true", help="only say which backups there are")
    parser.add_argument(
        "--wait",
        type=float,
        default=0,
        metavar="SECONDS",
        help="how long to wait for the database, and then for the folder",
    )
    arguments = parser.parse_args()
    logs.set_up()

    def stop(_number: int, _frame: FrameType | None) -> None:
        sys.exit("Stopped.")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        run(arguments)
    except Exception as error:
        sys.exit(explain(error))
