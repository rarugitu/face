import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import settings_for
from sqlalchemy import Engine

from face import scanner
from face.settings import Settings


@pytest.fixture(autouse=True)
def heartbeat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "heartbeat"
    monkeypatch.setattr(scanner, "HEARTBEAT", path)
    return path


def run_one_round(settings: Settings, until: Callable[[], bool] = scanner.is_healthy) -> None:
    stop = threading.Event()
    thread = threading.Thread(target=scanner.run, args=(settings, stop))
    thread.start()
    deadline = time.monotonic() + 20
    while not until() and time.monotonic() < deadline:
        time.sleep(0.05)
    stop.set()
    thread.join(timeout=20)
    assert not thread.is_alive()


def test_reaches_the_database(settings: Settings, caplog: pytest.LogCaptureFixture):
    caplog.set_level("INFO")
    run_one_round(settings)
    assert scanner.is_healthy()
    cannot_scan = "Cannot scan photos: FACE_STORAGE_DIR or FACE_MODELS_DIR is not set"
    assert caplog.messages == [cannot_scan, "Database reachable", "Stopped"]


def test_keeps_going_without_a_database(
    settings_without_database: Settings, caplog: pytest.LogCaptureFixture
):
    caplog.set_level("INFO")
    run_one_round(settings_without_database)
    assert scanner.is_healthy()
    assert caplog.messages[1] == "Database unavailable, trying again"
    assert "secret" not in caplog.text


def test_matching_that_fails_does_not_stop_the_scanner(
    engine: Engine,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
):
    settings = settings_for(engine.url.render_as_string(hide_password=False)).model_copy(
        update={"storage_dir": tmp_path, "models_dir": tmp_path}
    )

    tried = threading.Event()

    def fail(*_arguments: object, **_options: object) -> bool:
        tried.set()
        raise ValueError("Anna")

    monkeypatch.setattr(scanner.matching, "match_waiting", fail)
    run_one_round(settings, tried.is_set)
    assert scanner.is_healthy()
    assert "Matching failed: ValueError" in caplog.messages
    assert "Anna" not in caplog.text


def test_tidies_up_from_time_to_time(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = settings_for(engine.url.render_as_string(hide_password=False)).model_copy(
        update={"storage_dir": tmp_path, "models_dir": tmp_path}
    )
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_ROUNDS", 0.02)
    monkeypatch.setattr(scanner, "SECONDS_BETWEEN_TIDYING", 0)
    times: list[float] = []
    enough, stop = threading.Event(), threading.Event()

    def fail(*_: object) -> None:
        times.append(time.monotonic())
        if len(times) >= 3:
            enough.set()
        raise PermissionError

    monkeypatch.setattr(scanner, "finish_deletions", fail)
    left = tmp_path / "backup"
    left.mkdir()
    thread = threading.Thread(target=scanner.run, args=(settings, stop))
    thread.start()
    try:
        assert enough.wait(timeout=20)
    finally:
        stop.set()
        thread.join(timeout=20)
    assert not left.exists(), "one failure does not keep the other steps from working"


def test_not_healthy_before_starting_or_after_hanging(heartbeat: Path):
    assert not scanner.is_healthy()
    heartbeat.touch()
    assert scanner.is_healthy()
    long_ago = time.time() - scanner.MAX_HEARTBEAT_AGE - 1
    os.utime(heartbeat, (long_ago, long_ago))
    assert not scanner.is_healthy()


def test_stops_quickly_when_the_container_stops(settings: Settings, tmp_path: Path):
    environment = os.environ | {
        "FACE_DATABASE_URL": settings.database_url.get_secret_value(),
        "TMPDIR": str(tmp_path),
    }
    with subprocess.Popen(["face-scanner"], env=environment) as process:
        deadline = time.monotonic() + 20
        while not (tmp_path / "face-scanner-heartbeat").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
