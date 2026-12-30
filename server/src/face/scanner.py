"""The scanner. For now it only checks the connected folder (T12 adds finding faces)."""

import argparse
import logging
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import FrameType

from sqlalchemy.exc import SQLAlchemyError

from face import database, folder
from face.settings import Settings

log = logging.getLogger("face.scanner")

SECONDS_BETWEEN_ROUNDS = 2
# Touched on every round, so that a scanner that hangs can be noticed and restarted.
HEARTBEAT = Path(tempfile.gettempdir()) / "face-scanner-heartbeat"
MAX_HEARTBEAT_AGE = 30


class Stopping(Exception):  # noqa: N818  # not an error
    pass


def run(settings: Settings, stop: threading.Event) -> None:
    engine = database.connect(settings)
    was_reachable: bool | None = None
    connected = False

    def keep_going() -> None:
        """Called often during long work, to show that it is not stuck."""
        HEARTBEAT.touch()
        if stop.is_set():
            raise Stopping

    while not stop.is_set():
        reachable = database.is_reachable(engine)
        if reachable != was_reachable:
            log.info("Database %s", "reachable" if reachable else "unavailable, trying again")
            was_reachable = reachable
        HEARTBEAT.touch()
        if reachable and settings.photos_dir:
            try:
                if not connected:
                    folder.connect(engine)
                    connected = True
                folder.check_if_requested(engine, settings.photos_dir, keep_going)
            except Stopping:
                break
            except SQLAlchemyError as error:
                # Only the kind of error, because the full text can contain file names.
                log.warning("Checking the photo folder failed: %s", type(error).__name__)
        stop.wait(SECONDS_BETWEEN_ROUNDS)
    log.info("Stopped")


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

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()

    def stop_soon(_number: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, stop_soon)
    signal.signal(signal.SIGINT, stop_soon)
    run(Settings(), stop)  # pyright: ignore[reportCallIssue]  # filled from the environment
