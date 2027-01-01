"""The scanner: checks the connected folders regularly, and scans waiting photos one by one.

Movies come after all photos. A long one is scanned a little at a time, so that everything else
goes on in between."""

import argparse
import logging
import math
import os
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from face import confined, database, folder, logs, matching, reach
from face.backup import forget_interrupted
from face.copies import Copies
from face.folders import find_folders
from face.lookalikes import Lookalikes
from face.movie_scan import MovieScanner
from face.scan import PhotoScanner, Stopping, Stuck, look_through_previews
from face.settings import Settings
from face.storage import Storage, find_storage
from face.uploads import clear_incoming, finish_deletions

log = logging.getLogger("face.scanner")

SECONDS_BETWEEN_ROUNDS = 2
SECONDS_BETWEEN_TIDYING = 10 * 60
# On a NAS, where every look can wake the disks
SECONDS_BETWEEN_TIDYING_UPLOADS = 12 * 60 * 60
# Touched on every round, so that a scanner that hangs can be noticed and restarted.
HEARTBEAT = Path(tempfile.gettempdir()) / "face-scanner-heartbeat"
MAX_HEARTBEAT_AGE = 30


def run(settings: Settings, stop: threading.Event) -> None:
    engine = database.connect(settings)
    was_reachable: bool | None = None
    connected: set[str] | None = None  # not known before the first round
    folders = find_folders(settings)
    tidy_at = tidy_uploads_at = 0.0
    quiet_hours = settings.quiet()
    seconds_between_checks = settings.check_folder_minutes * 60 or math.inf
    check_at = time.monotonic() + seconds_between_checks

    def keep_going() -> None:
        """Called often during long work, to show that it is not stuck."""
        HEARTBEAT.touch()
        if stop.is_set():
            raise Stopping

    def is_quiet() -> bool:
        return quiet_hours is not None and quiet_hours.include(datetime.now(UTC))

    storage = find_storage(settings)
    photos = movies = None
    copies = Copies(engine, storage) if storage else None
    lookalikes = Lookalikes(engine, storage) if storage else None
    if storage and settings.models_dir:
        movies = MovieScanner(
            *(engine, storage, settings.models_dir, folders, keep_going),
            time_zone=settings.time_zone,
        )
        photos = PhotoScanner(
            *(engine, storage, settings.models_dir, folders, keep_going),
            stop_movie=movies.stop,
        )
        # What cannot be read now is left alone by both. Otherwise, the check that one asks for
        # because a folder is off would give the other one a new chance, and so on without a pause.
        photos.later = movies.later
    else:
        log.warning("Cannot scan photos: FACE_STORAGE_DIR or FACE_MODELS_DIR is not set")

    try:
        while not stop.is_set():
            reachable = database.is_reachable(engine)
            if reachable != was_reachable:
                log.info("Database %s", "reachable" if reachable else "unavailable, trying again")
                was_reachable = reachable
            HEARTBEAT.touch()
            busy = False
            doing = "Checking the photo folders"
            try:
                # After every photo, so that a request does not wait for the end of a long scan.
                now = folders.now()
                if reachable and now:
                    for name in now.keys() - (connected or set()):
                        folder.connect(engine, name)
                    if connected is not None and (back := now.keys() - connected):
                        folder.look_again(engine, back)
                    if connected and connected - now.keys():
                        # The photos of a folder that is gone may have moved to one of the others.
                        folder.look_again(engine, now)
                    connected = set(now)
                    # Only what nobody has asked for waits. What is on the list is still scanned.
                    if time.monotonic() >= check_at and not is_quiet():
                        folder.look_again(engine, now)
                        check_at = time.monotonic() + seconds_between_checks
                    if folder.check_all_requested(engine, now, keep_going) and photos:
                        photos.folder_was_checked()
                        if copies:
                            copies.look_again()
                        if lookalikes:
                            lookalikes.look_again()
                doing = "Scanning"
                if reachable and photos and storage:
                    if time.monotonic() >= tidy_at:
                        tidy(engine, storage)
                        if storage.apart and time.monotonic() >= tidy_uploads_at and not is_quiet():
                            disk = storage.uploads_disk
                            if reach.answers(disk, reach.LONG_PATIENCE, keep_going):
                                tidy_nas(engine, storage)
                                tidy_uploads_at = time.monotonic() + SECONDS_BETWEEN_TIDYING_UPLOADS
                        tidy_at = time.monotonic() + SECONDS_BETWEEN_TIDYING
                        if copies:
                            copies.look_again()
                        if lookalikes:
                            lookalikes.look_again()
                    busy = scan_photo(photos, movies) if movies else photos.scan_next()
                    if movies and not busy:
                        doing = "Scanning a movie"
                        if confined.has_to_share():
                            photos.make_room()
                        busy = movies.go_on()
                    # Before matching, because copies are not matched.
                    doing = "Looking for copies"
                    if copies:
                        busy = find_copies(copies, keep_going) or busy
                # After every photo, so that groups appear while the scan is still running (S5).
                doing = "Matching"
                if reachable and photos:
                    busy = match_faces(engine, keep_going) or busy
                # Only after everything else, and never beside a movie: on the Pi, there is no room.
                doing = "Looking for similar photos"
                if (
                    reachable
                    and photos
                    and lookalikes
                    and not busy
                    and not (movies and movies.steps)
                ):
                    busy = find_lookalikes(lookalikes, keep_going)
            except Stopping:
                break
            except (SQLAlchemyError, OSError) as error:
                # Only the kind of error, because the full text can contain file names.
                log.warning("%s failed: %s", doing, type(error).__name__)
            if not busy:
                stop.wait(SECONDS_BETWEEN_ROUNDS)
    finally:
        # Also when a photo takes too long. The movie is not to blame for that.
        if movies:
            with suppress(SQLAlchemyError):
                movies.stop()
    engine.dispose()
    log.info("Stopped")


def scan_photo(photos: PhotoScanner, movies: MovieScanner) -> bool:
    """Scans the next photo. On the Pi, there is no room for a photo beside a movie, not even for
    the face models. So the movie is stopped first, and starts again after all photos."""
    if movies.steps and confined.has_to_share() and not (photos.has_work() and movies.give_way()):
        return False
    return photos.scan_next()


def tidy(engine: Engine, storage: Storage) -> None:
    """Deletes files that nobody needs any more, and looks for previews that are missing.

    When uploads are on a NAS, this looks there only if there is something to do.
    """
    do_all(
        lambda: finish_deletions(engine, storage),
        lambda: look_through_previews(engine, storage),
        lambda: forget_interrupted(engine, storage, [storage.root]),
        lambda: clear_incoming(storage.new_previews),  # also the uploads, if not on a NAS
    )


def tidy_nas(engine: Engine, storage: Storage) -> None:
    do_all(
        lambda: forget_interrupted(engine, storage, [storage.uploads_disk]),
        lambda: clear_incoming(storage.incoming),
    )


def do_all(*steps: Callable[[], None]) -> None:
    """A step that fails does not keep the others from their work."""
    for step in steps:
        try:
            step()
        except (SQLAlchemyError, OSError) as error:
            log.warning("Tidying up failed: %s", type(error).__name__)


def match_faces(engine: Engine, keep_going: Callable[[], None]) -> bool:
    try:
        return matching.match_waiting(engine, keep_going=keep_going)
    except Stopping, SQLAlchemyError:
        raise
    except Exception as error:
        # Must not keep the scanner from scanning. The photo stays on the list.
        log.error("Matching failed: %s", type(error).__name__)
        return False


def find_copies(copies: Copies, keep_going: Callable[[], None]) -> bool:
    try:
        return copies.join_waiting(keep_going=keep_going)
    except Stopping, SQLAlchemyError:
        raise
    except Exception as error:
        # As above. Until it works, all copies are shown.
        log.error("Looking for copies failed: %s", type(error).__name__)
        return False


def find_lookalikes(lookalikes: Lookalikes, keep_going: Callable[[], None]) -> bool:
    try:
        return lookalikes.join_waiting(keep_going=keep_going)
    except Stopping, SQLAlchemyError:
        raise
    except Exception as error:
        # As above. Until it works, some groups are missing on the page "Similar".
        log.error("Looking for similar photos failed: %s", type(error).__name__)
        return False


def is_healthy() -> bool:
    try:
        return time.time() - HEARTBEAT.stat().st_mtime < MAX_HEARTBEAT_AGE
    except FileNotFoundError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="face-scanner")
    parser.add_argument("--check", action="store_true", help="report whether the scanner is alive")
    if parser.parse_args().check:
        sys.exit(0 if is_healthy() else 1)

    logs.set_up()
    stop = threading.Event()

    def stop_soon(_number: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, stop_soon)
    signal.signal(signal.SIGINT, stop_soon)
    try:
        run(Settings(), stop)  # pyright: ignore[reportCallIssue]  # filled from the environment
        code = 0
    except Stuck:
        log.error("One photo takes too long. Starting again")  # Docker does that
        code = 1
    # Without waiting for a thread that is still busy with a photo.
    logging.shutdown()
    os._exit(code)
