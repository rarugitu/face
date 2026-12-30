import errno
import hashlib
import io
import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import Engine, text

from face import photos, uploads
from face.app import create_app
from face.scanner import tidy
from face.storage import Storage, safe_name


def picture(color: str = "red", format: str = "JPEG") -> bytes:
    file = io.BytesIO()
    Image.new("RGB", (32, 16), color).save(file, format)
    return file.getvalue()


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "storage")


@pytest.fixture
def owner(engine: Engine, storage: Storage) -> Iterator[TestClient]:
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    app = create_app(settings.model_copy(update={"storage_dir": storage.uploads.parent}))
    # With one event loop for all requests, as in the real server.
    with TestClient(app) as client:
        client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
        yield client


@pytest.fixture
def disk_refuses(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Nothing below uploads/ and previews/ can be deleted, until `undo` is called."""
    real = os.unlink

    def refuse(path: object, *, dir_fd: int | None = None) -> None:
        if "incoming" not in str(path):
            raise PermissionError(errno.EACCES, "refused", str(path))
        real(str(path), dir_fd=dir_fd)

    monkeypatch.setattr(os, "unlink", refuse)
    return monkeypatch


def upload(client: TestClient, data: bytes, name: str = "a.jpg"):
    return client.post("/api/uploads", params={"name": name}, content=data)


def stored_files(storage: Storage) -> list[str]:
    root = storage.uploads.parent
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def run(engine: Engine, statement: str, **values: object) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), values)


def scan(engine: Engine, storage: Storage, data: bytes) -> None:
    """Stands in for the scanner of T12: makes a photo with a preview and a named face."""
    digest = hashlib.sha256(data).digest()
    run(engine, "INSERT INTO photos (content_hash, width, height) VALUES (:h, 32, 16)", h=digest)
    run(engine, "UPDATE photo_files SET photo_id = (SELECT max(id) FROM photos)")
    run(
        engine,
        'INSERT INTO faces (photo_id, "left", top, "right", bottom, landmarks, confidence)'
        " SELECT max(id), 0, 0, 1, 1, array_fill(0.5::float8, ARRAY[10]), 1 FROM photos",
    )
    run(engine, "INSERT INTO people (name) VALUES ('Anna')")
    run(
        engine,
        "INSERT INTO face_vectors (face_id, model, vector) SELECT max(id), 'm', '[1]' FROM faces",
    )
    run(
        engine,
        "INSERT INTO answers (face_id, person_id, answer)"
        " SELECT max(f.id), max(p.id), 'yes' FROM faces f, people p",
    )
    storage.preview(digest).parent.mkdir(parents=True)
    storage.preview(digest).write_bytes(b"preview")


# A2: uploading


@pytest.mark.parametrize(
    ("format", "name"),
    [("JPEG", "a.jpg"), ("PNG", "a.PNG"), ("WEBP", "a.webp"), ("HEIF", "a.heic")],
)
def test_uploads_are_stored_unchanged_and_wait_for_the_scanner(
    owner: TestClient, storage: Storage, format: str, name: str
):
    data = picture(format=format)
    answer = upload(owner, data, name)
    assert (answer.status_code, answer.json()["already_there"]) == (201, False)
    listed = owner.get("/api/uploads").json()
    assert listed["count"] == 1
    assert (listed["uploads"][0]["name"], listed["uploads"][0]["size"]) == (name, len(data))
    assert listed["uploads"][0]["state"] == "waiting"
    path = f"{hashlib.sha256(data).hexdigest()}/{name}"
    assert stored_files(storage) == [f"uploads/{path}"]
    assert storage.upload(path).read_bytes() == data


def test_different_photos_can_have_the_same_name(owner: TestClient, storage: Storage):
    assert upload(owner, picture("red")).status_code == 201
    assert upload(owner, picture("blue")).status_code == 201
    assert len(stored_files(storage)) == 2


def test_the_same_photo_is_stored_once(owner: TestClient, storage: Storage):
    first = upload(owner, picture(), "a.jpg").json()["id"]
    again = upload(owner, picture(), "b.jpg")
    assert (again.status_code, again.json()) == (200, {"id": first, "already_there": True})
    assert len(stored_files(storage)) == 1


def test_the_same_photo_many_times_at_once_is_stored_once(owner: TestClient, storage: Storage):
    def once(_number: int) -> int:
        return upload(owner, picture()).status_code

    with ThreadPoolExecutor(5) as pool:
        codes = sorted(pool.map(once, range(5)))
    assert codes == [200, 200, 200, 200, 201]
    assert len(stored_files(storage)) == 1


def test_uploads_do_not_count_as_files_of_the_folder(owner: TestClient, engine: Engine):
    upload(owner, picture())
    run(engine, "UPDATE scan_jobs SET state = 'skipped', reason = 'damaged'")
    state = owner.get("/api/folder").json()
    assert (state["files"], state["skipped"]) == (0, [])


@pytest.mark.parametrize(
    ("data", "name", "status"),
    [
        (b"<html>not a photo</html>", "a.jpg", 415),
        (picture(), "a.exe", 415),
        (picture(), "", 415),
        (picture()[:200], "a.jpg", 422),
        (b"", "a.jpg", 422),
    ],
)
def test_other_files_are_refused_and_not_kept(
    owner: TestClient, storage: Storage, data: bytes, name: str, status: int
):
    assert upload(owner, data, name).status_code == status
    assert stored_files(storage) == []
    assert owner.get("/api/uploads").json()["count"] == 0


@pytest.mark.parametrize("announced", [True, False])
def test_uploads_that_are_too_large_are_refused(
    owner: TestClient, storage: Storage, monkeypatch: pytest.MonkeyPatch, announced: bool
):
    monkeypatch.setattr(photos, "MAX_BYTES", 100)
    data = picture()
    answer = owner.post(
        "/api/uploads", params={"name": "a.jpg"}, content=data if announced else iter([data])
    )
    assert answer.status_code == 413
    assert stored_files(storage) == []


def test_enormous_pictures_are_refused(owner: TestClient, storage: Storage):
    enormous = io.BytesIO()
    Image.new("1", (20_000, 15_000)).save(enormous, "PNG")
    answer = upload(owner, enormous.getvalue())
    assert (answer.status_code, answer.json()) == (413, {"detail": "too large"})
    assert stored_files(storage) == []


@pytest.mark.parametrize(
    ("name", "safe"),
    [
        ("../../etc/a.jpg", "a.jpg"),
        ("C:\\Photos\\a.jpg", "a.jpg"),
        ("..jpg", "jpg"),
        (".hidden.jpg", "hidden.jpg"),
        ("a\0\n.jpg", "a.jpg"),
        ("Zażółć.heic", "Zażółć.heic"),
        ("ż" * 300 + ".jpg", "ż" * 100 + ".jpg"),
    ],
)
def test_names_cannot_lead_elsewhere(name: str, safe: str):
    assert safe_name(name) == safe


def test_cut_off_uploads_are_cleaned_up(owner: TestClient, storage: Storage):
    storage.incoming.mkdir(parents=True)
    old, new = storage.incoming / "old", storage.incoming / "new"
    old.touch()
    new.touch()
    long_ago = time.time() - 90_000
    os.utime(old, (long_ago, long_ago))
    upload(owner, picture())
    assert (old.exists(), new.exists()) == (False, True)


# A9: deleting


def test_deleting_an_upload_removes_its_preview_and_face_data(
    owner: TestClient, storage: Storage, engine: Engine
):
    file_id = upload(owner, picture()).json()["id"]
    scan(engine, storage, picture())
    assert len(stored_files(storage)) == 2
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 204
    assert stored_files(storage) == []
    for table in ("photo_files", "scan_jobs", "photos", "faces", "face_vectors", "answers"):
        assert count(engine, table) == 0, table
    assert count(engine, "people") == 1
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 404


def test_deleting_before_the_scan(owner: TestClient, storage: Storage, engine: Engine):
    file_id = upload(owner, picture()).json()["id"]
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 204
    assert (stored_files(storage), count(engine, "scan_jobs")) == ([], 0)


def test_a_file_that_cannot_be_deleted_is_not_forgotten(
    owner: TestClient, storage: Storage, engine: Engine, disk_refuses: pytest.MonkeyPatch
):
    file_id = upload(owner, picture()).json()["id"]
    scan(engine, storage, picture())
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 202, "not finished"
    assert owner.get("/api/uploads").json()["count"] == count(engine, "photos") == 0
    tidy(engine, storage)
    assert len(stored_files(storage)) == 2, "the disk still refuses"
    disk_refuses.undo()
    tidy(engine, storage)
    assert (stored_files(storage), count(engine, "unfinished_deletions")) == ([], 0)


def test_a_server_that_dies_while_deleting_forgets_nothing(
    owner: TestClient, storage: Storage, engine: Engine, monkeypatch: pytest.MonkeyPatch
):
    class Killed(BaseException):
        pass

    def die(*_: object) -> None:
        raise Killed

    file_id = upload(owner, picture()).json()["id"]
    scan(engine, storage, picture())
    monkeypatch.setattr(uploads, "finish_deletion", die)
    with pytest.raises(Killed):
        uploads.delete_upload(engine, storage, file_id)
    monkeypatch.undo()
    assert count(engine, "photo_files") == 0
    assert len(stored_files(storage)) == 2
    tidy(engine, storage)
    assert (stored_files(storage), count(engine, "unfinished_deletions")) == ([], 0)


def test_uploading_again_wins_over_an_unfinished_deletion(
    owner: TestClient, storage: Storage, engine: Engine, disk_refuses: pytest.MonkeyPatch
):
    file_id = upload(owner, picture(), "old.jpg").json()["id"]
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 202
    with pytest.raises(PermissionError):
        upload(owner, picture(), "new.jpg")
    assert owner.get("/api/uploads").json()["count"] == 0, "not without its file"
    assert count(engine, "unfinished_deletions") == 1

    disk_refuses.undo()
    assert upload(owner, picture(), "new.jpg").status_code == 201
    tidy(engine, storage)
    # As if the scanner had read its list just before the upload.
    assert uploads.finish_deletion(engine, storage, hashlib.sha256(picture()).digest())
    path = f"{hashlib.sha256(picture()).hexdigest()}/new.jpg"
    assert stored_files(storage) == [f"uploads/{path}"]
    assert storage.upload(path).read_bytes() == picture()


def test_uploads_that_the_database_does_not_know_are_kept(
    owner: TestClient, storage: Storage, engine: Engine
):
    """Otherwise a lost database would also cost the uploads."""
    upload(owner, picture())
    run(engine, "DELETE FROM photo_files")
    tidy(engine, storage)
    assert len(stored_files(storage)) == 1


def test_a_photo_that_is_also_in_the_folder_stays(
    owner: TestClient, storage: Storage, engine: Engine
):
    file_id = upload(owner, picture()).json()["id"]
    run(engine, "INSERT INTO sources (kind, name) VALUES ('folder', 'photos')")
    run(
        engine,
        "INSERT INTO photo_files (source_id, path, size, modified_ns)"
        " SELECT id, 'a.jpg', 1, 1 FROM sources WHERE name = 'photos'",
    )
    scan(engine, storage, picture())
    in_folder = file_id + 1

    assert owner.delete(f"/api/uploads/{in_folder}").status_code == 404, "not an upload"
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 204
    assert (count(engine, "photos"), count(engine, "answers")) == (1, 1)
    assert [path.split("/")[0] for path in stored_files(storage)] == ["previews"]

    run(engine, "UPDATE photo_files SET missing_since = now()")
    photo = owner.get("/api/folder").json()["gone"][0]["id"]
    assert owner.post("/api/folder/remove", json={"ids": [photo]}).json() == {"removed": 1}
    assert stored_files(storage) == [], "removing a missing photo removes its preview"


def test_a_known_photo_needs_no_new_scan(owner: TestClient, storage: Storage, engine: Engine):
    upload(owner, picture())
    scan(engine, storage, picture())
    run(engine, "DELETE FROM photo_files")
    upload(owner, picture())
    assert owner.get("/api/uploads").json()["uploads"][0]["state"] == "done"


def test_the_date_is_listed_once_the_photo_was_scanned(
    owner: TestClient, storage: Storage, engine: Engine
):
    upload(owner, picture())
    assert owner.get("/api/uploads").json()["uploads"][0]["taken_at"] is None
    scan(engine, storage, picture())
    run(engine, "UPDATE photos SET taken_at = '2023-07-01 12:30:05'")
    listed = owner.get("/api/uploads").json()["uploads"][0]
    assert listed["taken_at"] == "2023-07-01T12:30:05", "without a time zone"


def test_family_members_can_upload_but_not_delete(owner: TestClient, engine: Engine):
    run(engine, "UPDATE users SET role = 'family'")
    file_id = upload(owner, picture()).json()["id"]
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 403


def test_without_storage_nothing_can_be_uploaded(engine: Engine):
    client = TestClient(create_app(settings_for(engine.url.render_as_string(hide_password=False))))
    client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
    assert upload(client, picture()).status_code == 503
