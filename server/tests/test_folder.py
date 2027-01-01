import hashlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from face import folder, scanner
from face.app import create_app
from face.folder import check_if_requested, connect, request_check
from face.library import is_gone
from face.tables import Photo

Check = Callable[[], None]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "library"
    (path / "summer").mkdir(parents=True)
    (path / "one.jpg").write_bytes(b"photo one")
    (path / "summer" / "two.HEIC").write_bytes(b"the second photo")
    (path / "summer" / "two.MOV").write_bytes(b"its video")
    (path / "notes.txt").write_bytes(b"notes")
    return path


@pytest.fixture
def check(engine: Engine, root: Path) -> Check:
    connect(engine)

    def check() -> None:
        with Session(engine) as session, session.begin():
            assert request_check(session)
        assert check_if_requested(engine, root)

    return check


def ask(engine: Engine, question: str) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(question))]


def pairs(rows: list[tuple[object, ...]]) -> dict[object, object]:
    return {row[0]: row[1] for row in rows}


def run(engine: Engine, statement: str) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement))


def scan(engine: Engine, root: Path) -> None:
    """Stands in for the scanner of T12: every waiting file becomes a photo with a named face."""
    waiting = ask(
        engine,
        "SELECT f.id, f.path FROM photo_files f JOIN scan_jobs j ON j.photo_file_id = f.id"
        " WHERE j.state = 'waiting'",
    )
    with engine.begin() as connection:
        for file_id, path in waiting:
            content_hash = hashlib.sha256((root / str(path)).read_bytes()).digest()
            photo = connection.execute(
                text("INSERT INTO photos (content_hash, width, height) VALUES (:h, 9, 9)"
                     " ON CONFLICT (content_hash) DO UPDATE SET width = 9 RETURNING id"),
                {"h": content_hash},
            ).scalar_one()  # fmt: skip
            values = {"photo": photo, "file": file_id}
            for statement in (
                "UPDATE photo_files SET photo_id = :photo WHERE id = :file",
                "UPDATE scan_jobs SET state = 'done' WHERE photo_file_id = :file",
                'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
                " VALUES (:photo, 0, 0, 1, 1, array_fill(0.5::float8, ARRAY[10]), 1)",
                "INSERT INTO people (name) VALUES ('Anna')",
                "INSERT INTO answers (face_id, person_id, answer)"
                " SELECT max(f.id), (SELECT max(id) FROM people), 'yes' FROM faces f",
            ):
                connection.execute(
                    text(statement), {k: v for k, v in values.items() if f":{k}" in statement}
                )


def photos(engine: Engine) -> dict[object, object]:
    """The photo behind each path that is there now."""
    return pairs(ask(engine, "SELECT path, photo_id FROM photo_files WHERE missing_since IS NULL"))


def gone(engine: Engine) -> list[object]:
    with Session(engine) as session:
        return list(session.scalars(select(Photo.id).where(is_gone())))


def states(engine: Engine) -> dict[object, object]:
    return pairs(
        ask(engine, "SELECT path, state FROM photo_files f JOIN scan_jobs ON photo_file_id = f.id")
    )


# A1: the folder and its subfolders


def test_finds_photos_in_all_subfolders(engine: Engine, check: Check):
    check()
    assert states(engine) == {
        "one.jpg": "waiting",
        "summer/two.HEIC": "waiting",
        "notes.txt": "skipped",
    }


def test_links_are_not_followed(engine: Engine, check: Check, root: Path, tmp_path: Path):
    (tmp_path / "private.jpg").write_bytes(b"private")
    (root / "link.jpg").symlink_to(tmp_path / "private.jpg")
    (root / "loop").symlink_to(root)
    check()
    assert set(states(engine)) == {"one.jpg", "summer/two.HEIC", "notes.txt"}


def test_nothing_is_written_to_the_folder(check: Check, root: Path, engine: Engine):
    def everything() -> dict[str, tuple[int, int, bytes]]:
        return {
            str(path): (
                path.stat().st_mtime_ns,
                path.stat().st_mode,
                b"" if path.is_dir() else path.read_bytes(),
            )
            for path in [root, *root.rglob("*")]
        }

    before = everything()
    for path in sorted(root.rglob("*"), reverse=True):
        path.chmod(0o555 if path.is_dir() else 0o444)
    root.chmod(0o555)
    try:
        check()
        scan(engine, root)
        check()
    finally:
        root.chmod(0o755)
        for path in root.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
    assert everything() == before


def test_names_that_are_not_proper_text_do_not_stop_the_check(
    engine: Engine, check: Check, root: Path
):
    try:
        Path(os.fsdecode(os.fsencode(root) + b"/caf\xe9.jpg")).write_bytes(b"x")
    except OSError:
        pytest.skip("this computer does not allow such names")
    check()
    assert states(engine)["caf\N{REPLACEMENT CHARACTER}.jpg"] == "skipped"


# A6: only new and changed photos


def test_a_second_check_handles_only_new_and_changed_photos(
    engine: Engine, check: Check, root: Path
):
    check()
    scan(engine, root)
    check()
    assert states(engine) == {
        "one.jpg": "done",
        "summer/two.HEIC": "done",
        "notes.txt": "skipped",
    }
    (root / "three.png").write_bytes(b"three")
    (root / "one.jpg").write_bytes(b"one, but edited")
    check()
    assert states(engine) == {
        "one.jpg": "waiting",
        "summer/two.HEIC": "done",
        "notes.txt": "skipped",
        "three.png": "waiting",
    }


def test_a_new_time_alone_is_not_a_change(engine: Engine, check: Check, root: Path):
    check()
    scan(engine, root)
    before = photos(engine)
    os.utime(root / "one.jpg", (1, 1))
    check()
    assert photos(engine) == before
    assert states(engine)["one.jpg"] == "done"


def test_an_edited_photo_does_not_silently_replace_the_old_one(
    engine: Engine, check: Check, root: Path
):
    check()
    scan(engine, root)
    old = photos(engine)["one.jpg"]
    (root / "one.jpg").write_bytes(b"one, but edited")
    check()
    assert gone(engine) == [old]
    assert ask(engine, "SELECT count(*) FROM answers") == [(2,)]


# A7: the same photo elsewhere


def test_moved_renamed_and_copied_photos_keep_their_faces(engine: Engine, check: Check, root: Path):
    check()
    scan(engine, root)
    before = photos(engine)
    (root / "one.jpg").rename(root / "summer" / "renamed.jpg")
    shutil.copy(root / "summer" / "two.HEIC", root / "copy.heic")
    check()
    after = photos(engine)
    assert after["summer/renamed.jpg"] == before["one.jpg"]
    assert after["copy.heic"] == after["summer/two.HEIC"] == before["summer/two.HEIC"]
    assert "one.jpg" not in after
    assert gone(engine) == []
    assert "waiting" not in states(engine).values()
    assert ask(engine, "SELECT count(*) FROM photos") == [(2,)]


def test_photos_that_swap_names_keep_their_faces(engine: Engine, check: Check, root: Path):
    check()
    scan(engine, root)
    before = photos(engine)
    one, two = root / "one.jpg", root / "summer" / "two.HEIC"
    contents = one.read_bytes(), two.read_bytes()
    two.write_bytes(contents[0])
    one.write_bytes(contents[1])
    check()
    after = photos(engine)
    assert after["one.jpg"] == before["summer/two.HEIC"]
    assert after["summer/two.HEIC"] == before["one.jpg"]
    assert gone(engine) == []


def test_a_photo_that_moves_after_it_went_missing_is_recognised(
    engine: Engine, check: Check, root: Path
):
    check()
    scan(engine, root)
    before = photos(engine)["one.jpg"]
    (root / "one.jpg").unlink()
    check()
    assert gone(engine) == [before]
    (root / "back.jpg").write_bytes(b"photo one")
    check()
    assert photos(engine)["back.jpg"] == before
    assert gone(engine) == []


# A8: missing photos


def test_a_missing_photo_is_marked_and_kept_until_it_returns(
    engine: Engine, check: Check, root: Path
):
    check()
    scan(engine, root)
    before = photos(engine)
    shutil.move(root / "one.jpg", root.parent / "one.jpg")
    check()
    assert gone(engine) == [before["one.jpg"]]
    assert ask(engine, "SELECT count(*) FROM answers") == [(2,)]
    shutil.move(root.parent / "one.jpg", root / "one.jpg")
    check()
    assert photos(engine) == before
    assert gone(engine) == []


def test_missing_files_without_a_photo_are_forgotten(engine: Engine, check: Check, root: Path):
    check()
    (root / "one.jpg").unlink()
    (root / "notes.txt").unlink()
    check()
    assert set(states(engine)) == {"summer/two.HEIC"}


def folder_disappears(root: Path) -> None:
    root.rename(root.parent / "elsewhere")


def folder_looks_empty(root: Path) -> None:
    folder_disappears(root)
    root.mkdir()


@pytest.mark.parametrize(
    ("disconnect", "problem"),
    [(folder_disappears, "unavailable"), (folder_looks_empty, "empty")],
)
def test_an_unavailable_folder_changes_nothing(
    engine: Engine,
    check: Check,
    root: Path,
    disconnect: Callable[[Path], None],
    problem: str,
):
    check()
    scan(engine, root)
    everything = "SELECT * FROM photo_files JOIN scan_jobs s ON photo_file_id = photo_files.id"
    before = ask(engine, everything), ask(engine, "SELECT checked_at FROM sources")
    disconnect(root)
    check()
    assert (ask(engine, everything), ask(engine, "SELECT checked_at FROM sources")) == before
    assert ask(engine, "SELECT problem, check_requested_at FROM sources") == [(problem, None)]

    shutil.rmtree(root, ignore_errors=True)
    (root.parent / "elsewhere").rename(root)
    check()
    assert ask(engine, "SELECT problem FROM sources") == [(None,)]


def test_an_unreadable_subfolder_is_not_missing(
    engine: Engine, check: Check, root: Path, monkeypatch: pytest.MonkeyPatch
):
    check()
    scan(engine, root)
    before = photos(engine)
    real = os.scandir

    def fail_for_summer(path: Path):
        if Path(path).name == "summer":
            raise PermissionError
        return real(path)

    monkeypatch.setattr(folder.os, "scandir", fail_for_summer)
    check()
    assert photos(engine) == before


def test_a_changed_file_that_cannot_be_read_keeps_its_photo(
    engine: Engine, check: Check, root: Path, monkeypatch: pytest.MonkeyPatch
):
    check()
    scan(engine, root)
    before = photos(engine)
    (root / "one.jpg").write_bytes(b"half cop")
    monkeypatch.setattr(folder, "hash_file", lambda path, go_on: None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    check()
    assert photos(engine) == before


def test_an_interrupted_check_is_done_again(engine: Engine, root: Path):
    connect(engine)

    def stop() -> None:
        raise scanner.Stopping

    with pytest.raises(scanner.Stopping):
        check_if_requested(engine, root, stop)
    assert states(engine) == {}
    assert check_if_requested(engine, root), "still requested, and not locked"
    assert not check_if_requested(engine, root), "done, so nothing is requested"
    connect(engine)
    assert not check_if_requested(engine, root), "restarting does not check again"


# Asking the owner


@pytest.fixture
def owner(engine: Engine, root: Path) -> TestClient:
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    client = TestClient(create_app(settings.model_copy(update={"photos_dir": root})))
    client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
    return client


def test_the_owner_sees_the_folder_and_removes_missing_photos(
    engine: Engine, check: Check, root: Path, owner: TestClient
):
    assert owner.get("/api/folder").json()["checking"] is True
    check()
    scan(engine, root)
    one = photos(engine)["one.jpg"]
    two = photos(engine)["summer/two.HEIC"]
    (root / "one.jpg").unlink()
    check()

    state = owner.get("/api/folder").json()
    assert (state["connected"], state["checking"], state["problem"]) == (True, False, None)
    assert (state["files"], state["waiting"], state["gone_count"]) == (1, 0, 1)
    assert [(photo["id"], photo["path"]) for photo in state["gone"]] == [(one, "one.jpg")]
    assert state["skipped"] == [{"path": "notes.txt", "reason": "unsupported"}]

    answer = owner.post("/api/folder/remove", json={"ids": [one, two]})
    assert answer.json() == {"removed": 1}, "a photo that is there is never removed"
    assert photos(engine) == {"summer/two.HEIC": two, "notes.txt": None}
    for table in ("photos", "faces", "answers"):
        assert ask(engine, f"SELECT count(*) FROM {table}") == [(1,)]


def test_the_owner_asks_for_a_check(engine: Engine, check: Check, root: Path, owner: TestClient):
    check()
    assert not check_if_requested(engine, root)
    assert owner.post("/api/folder/check").status_code == 202
    assert check_if_requested(engine, root)


def test_without_a_folder_there_is_nothing_to_check(engine: Engine):
    client = TestClient(create_app(settings_for(engine.url.render_as_string(hide_password=False))))
    client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
    state = client.get("/api/folder").json()
    assert (state["connected"], state["checking"]) == (False, False)
    assert client.post("/api/folder/check").status_code == 409


def test_family_members_cannot_remove_photos(engine: Engine, owner: TestClient):
    run(engine, "UPDATE users SET role = 'family', password_hash = NULL, iam_id = '1'")
    assert owner.post("/api/folder/remove", json={"ids": []}).status_code == 403
    assert owner.post("/api/folder/check").status_code == 403
    assert owner.get("/api/folder").status_code == 403
