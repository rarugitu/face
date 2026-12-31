"""Uses the app like a person does, for backup-test.sh. Runs inside the server's container."""

import hashlib
import io
import json
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageEnhance

SERVER = "http://127.0.0.1:8080/api"
OWNER = {"name": "Testowa Właścicielka", "password": "a password only for tests"}
browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())


def ask(path: str, body: object = None, method: str | None = None) -> bytes:
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(SERVER + path, data, headers, method=method)
    with browser.open(request, timeout=30) as answer:
        return answer.read()


def wait_for(condition: Callable[[], object]) -> None:
    deadline = time.monotonic() + 60
    while not condition():
        if time.monotonic() > deadline:
            groups = [group["faces"] for group in people("unnamed")]
            raise SystemExit(f"It takes too long. Scan: {ask('/scan')}, groups: {groups}")
        time.sleep(0.3)


def people(show: str) -> list[dict]:
    return json.loads(ask(f"/people?show={show}"))["people"]


def is_scanned() -> bool:
    scan = json.loads(ask("/scan"))
    return not scan["waiting"] and not scan["checking"]


def upload(name: str, width: float, brightness: float) -> None:
    """The only face we have. Stretched, the face model takes it for someone else."""
    face = Image.open("/photos/astronaut.jpg")
    face = face.resize((int(face.width * width), face.height))
    file = io.BytesIO()
    ImageEnhance.Brightness(face).enhance(brightness).save(file, "JPEG")
    ask(f"/uploads?name={name}.jpg", file.getvalue())


def fill() -> None:
    """Makes a library with two people, answers, uploads and a connected folder."""
    ask("/setup", OWNER)
    ask("/folder/check", method="POST")
    for number in range(2):
        upload(f"anna-{number}", 1, 0.9 - number / 10)
        upload(f"tom-{number}", 2, 0.9 - number / 10)
    wait_for(lambda: is_scanned() and [g["faces"] for g in people("unnamed")] == [3, 2])
    anna, tom = people("unnamed")
    ask(f"/people/{anna['id']}/name", {"name": "Anna Testowa"}, "PUT")
    ask(f"/people/{tom['id']}/name", {"name": "Tom Testowy"}, "PUT")
    answer = {"face_id": tom["face_id"], "person_id": anna["id"], "answer": "not sure"}
    ask("/questions/answers", answer)


def add_more() -> None:
    """Uploads that wait for the scanner, to keep it busy while the backup is made."""
    ask("/login", OWNER)
    for number in range(8):
        upload(f"later-{number}", 1, 1.05 + number / 50)


def look() -> None:
    """Checks that every photo can be seen, and prints what the backup has to bring back."""
    ask("/login", OWNER)
    wait_for(is_scanned)
    photos = json.loads(ask("/photos"))["photos"]
    for photo in photos:
        assert Image.open(io.BytesIO(ask(f"/photos/{photo['id']}/preview"))).width > 100
    for person in people("named"):
        print("person", person["name"], person["faces"])
        ask(f"/faces/{person['face_id']}/picture")
    print("photos", len(photos))
    for file in sorted(Path("/storage/uploads").rglob("*.*")):
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        place = file.relative_to("/storage/uploads")
        print("upload", digest, place, file.stat().st_mtime_ns)
    for upload in json.loads(ask("/uploads"))["uploads"]:
        print("name", upload["name"], upload["size"])


{"fill": fill, "add-more": add_more, "look": look}[sys.argv[1]]()
