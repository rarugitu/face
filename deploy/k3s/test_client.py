"""Uses Face the way a browser does, for test.sh: python test_client.py <step>

Runs in a container next to k3s, which knows face.example.com and iam.example.com as k3s.
"""

import http.cookiejar
import io
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image

FACE = "https://face.example.com"
PASSWORD = "a long password for tests"  # noqa: S105
FIXTURES = Path("/fixtures")


class KeepRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_more: object) -> None:
        return None


class Browser:
    def __init__(self) -> None:
        trust = ssl.create_default_context(cafile="/certificate/tls.crt")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=trust),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            KeepRedirects,
        )

    def ask(self, address: str, body: object = None, method: str | None = None) -> tuple[int, Any]:
        """The status, and JSON as an object, the target of a redirect, or bytes."""
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310
            urllib.parse.urljoin(FACE, address), data, method=method
        )
        if data is not None and not isinstance(body, bytes):
            request.add_header("Content-Type", "application/json")
        try:
            answer = self.opener.open(request, timeout=150)
        except urllib.error.HTTPError as error:
            answer = error
        with answer:
            content = answer.read()
            if location := answer.headers.get("Location"):
                return answer.status, location
            if answer.headers.get_content_type() == "application/json":
                return answer.status, json.loads(content)
            return answer.status, content

    def get(self, address: str) -> Any:
        status, content = self.ask(address)
        assert status == 200, f"{address} answers {status}: {content!r:.200}"
        return content


def until(what: str, done: Callable[[], object], seconds: float = 240) -> None:
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, f"waited too long until {what}"
        time.sleep(0.5)


def owner() -> Browser:
    browser = Browser()
    status, _ = browser.ask("/api/login", {"name": "Owner", "password": PASSWORD})
    assert status == 200, f"the owner cannot log in: {status}"
    return browser


def uploaded(browser: Browser) -> dict[str, dict[str, Any]]:
    return {upload["name"]: upload for upload in browser.get("/api/uploads")["uploads"]}


def picture(megapixels: int, mode: str = "L") -> bytes:
    """As phones save it: lying on its side, with a note about that."""
    width = int((megapixels * 1_000_000 * 3 / 4) ** 0.5)
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    file = io.BytesIO()
    Image.new(mode, (width, width * 4 // 3)).save(file, "JPEG", quality=50, exif=exif.tobytes())
    return file.getvalue()


def start() -> None:
    """Setup, both ways to log in, a photo from the NAS and one that is uploaded."""
    browser = Browser()
    status, there = browser.ask("http://face.example.com/people")
    assert (status, there) == (308, f"{FACE}/people") or (status, there) == (301, f"{FACE}/people")
    assert b'id="root"' in browser.get("/")
    assert browser.get("/api/session")["needs_setup"]
    status, _ = browser.ask("/api/setup", {"name": "Owner", "password": PASSWORD})
    assert status in {200, 201}, f"setup answers {status}"
    browser = owner()

    status, _ = browser.ask(
        "/api/uploads?name=astronaut.jpg", (FIXTURES / "astronaut.jpg").read_bytes()
    )
    assert status == 201, f"an upload answers {status}"
    # One of them is on the NAS as well, so there are three files with two photos.
    until("the photos are scanned", lambda: browser.get("/api/scan")["photos"] == 2)
    until("all is scanned", lambda: browser.get("/api/scan")["done"] == 3)
    until("the upload is done", lambda: uploaded(browser)["astronaut.jpg"]["state"] == "done")
    assert browser.get("/api/scan")["faces"] >= 1

    # Eve goes to iam and comes back. The server asks iam who she is.
    eve = Browser()
    status, there = eve.ask("/api/login/iam")
    assert status in {302, 303, 307} and there.startswith("https://iam.example.com/authorize?"), (
        f"the way to iam: {status} {there!r:.200}"
    )
    _, back = eve.ask(there)
    assert back.startswith(f"{FACE}/api/login/iam/back?")
    eve.ask(back)
    account = eve.get("/api/session")["account"]
    assert account and account["name"] == "eve", f"eve is not logged in: {account}"


def look(nas_is_on: bool) -> None:
    """D6: only the originals need the NAS."""
    browser = owner()
    photos = [photo["id"] for photo in browser.get("/api/photos")["photos"]]
    assert len(photos) >= 2, "photos are gone"
    expected = None if nas_is_on else "folder_off"
    for photo in photos:
        assert browser.get(f"/api/photos/{photo}/preview").startswith(b"\xff\xd8")
        address = f"/api/photos/{photo}/original"
        until(
            f"the NAS is {'on' if nas_is_on else 'off'} for {address}",
            lambda address=address: browser.get(f"{address}/state")["problem"] == expected,
            30,
        )
        assert (browser.ask(address)[0] == 200) == nas_is_on
    browser.get("/api/search")
    status, _ = browser.ask("/api/uploads?name=small.jpg", picture(1))
    assert status in ({200, 201} if nas_is_on else {503}), f"an upload answers {status}"


def memory() -> None:
    """Three processes open large photos at once. None of them may take the server down."""
    browser = owner()
    large, too_large = picture(48, "RGB"), picture(190)
    asked = [
        ("/api/uploads?name=large.jpg", large, 201),
        ("/api/search/example", large, 200),
        ("/api/uploads?name=too-large.jpg", too_large, 413),
        ("/api/search/example", too_large, 413),
    ]
    with ThreadPoolExecutor(len(asked)) as pool:
        answers = list(pool.map(lambda one: browser.ask(one[0], one[1]), asked))
    for (address, _, expected), (status, content) in zip(asked, answers, strict=True):
        assert status == expected, f"{address} answers {status}: {content!r:.200}"


def scanned() -> None:
    """The photo from the NAS that is too large for the scanner is skipped, and nothing else is."""
    browser = owner()
    # As with the button. Otherwise the scanner leaves the NAS alone for a few minutes.
    assert browser.ask("/api/folder/check", {})[0] == 202
    until("the folder is checked", lambda: not browser.get("/api/folder")["checking"])
    until("all is scanned", lambda: browser.get("/api/scan")["waiting"] == 0, 300)
    skipped = browser.get("/api/folder")["skipped"]
    assert [file["path"] for file in skipped] == ["Family/too-large.jpg"], f"skipped: {skipped}"
    assert uploaded(browser)["large.jpg"]["state"] == "done"


def check_folders(browser: Browser) -> dict[str, dict[str, Any]]:
    """Looks for new photos, and gives what the page says about each folder."""
    assert browser.ask("/api/folder/check", {})[0] == 202
    until("the folders are checked", lambda: not browser.get("/api/folder")["checking"])
    return {folder["name"]: folder for folder in browser.get("/api/folder")["folders"]}


ANNA = "Zdjęcia Anny"


def one_is_off() -> None:
    """A8: only that folder has a problem, and nothing of it counts as missing."""
    browser = owner()
    # The step before has uploaded one. It must not be mistaken for the new one in the folder.
    until("uploads are scanned", lambda: uploaded(browser)["small.jpg"]["state"] == "done")
    before = browser.get("/api/scan")["photos"]
    folders = check_folders(browser)
    problems = {name: folder["problem"] for name, folder in folders.items()}
    assert problems == {"Family": None, ANNA: "empty", "Never": "empty"}, problems
    assert (folders[ANNA]["files"], folders["Never"]["files"]) == (1, 0), folders
    assert browser.get("/api/folder")["gone_count"] == 0
    until("the new one is scanned", lambda: browser.get("/api/scan")["photos"] == before + 1)
    assert browser.ask("/api/uploads?name=small.jpg", picture(1))[0] in {200, 201}


def forget() -> None:
    """The photo of Anna's folder was uploaded, too. So it stays, and only the folder goes."""
    browser = owner()
    before = browser.get("/api/scan")["photos"]
    folders = check_folders(browser)
    assert not folders[ANNA]["connected"] and folders[ANNA]["only_here"] == 0, folders[ANNA]
    status, answer = browser.ask("/api/folder/forget", {"id": folders[ANNA]["id"]})
    assert (status, answer) == (200, {"removed": 0}), f"{status} {answer}"
    assert set(check_folders(browser)) == {"Family"}
    assert browser.get("/api/scan")["photos"] == before


def named(browser: Browser) -> dict[str, dict[str, Any]]:
    return {person["name"]: person for person in browser.get("/api/people")["people"]}


def details(browser: Browser) -> dict[int, Any]:
    """Every photo with its faces, and who they are."""
    photos = [photo["id"] for photo in browser.get("/api/photos")["photos"]]
    return {photo: browser.get(f"/api/photos/{photo}")["faces"] for photo in photos}


def name_anna() -> None:
    browser = owner()
    [face] = [face for faces in details(browser).values() for face in faces]
    status, answer = browser.ask("/api/people", {"faces": [face["id"]], "name": "Anna"})
    assert status == 201, f"naming a face answers {status}: {answer}"


def backup_is(warning: str | None, problem: str | None) -> None:
    """R7"""
    state = owner().get("/api/backup")
    assert state["nightly"] and state["good_at"] and state["good_size"], f"no backup: {state}"
    assert (state["warning"], state["problem"]) == (warning, problem), f"the backup: {state}"
    space = owner().get("/api/space")
    assert space["folder"] and space["uploads"] and space["database"], f"the space: {space}"


def change_everything() -> None:
    browser = owner()
    status, _ = browser.ask(
        f"/api/people/{named(browser)['Anna']['id']}/name", {"name": "Tom"}, "PUT"
    )
    assert status == 200
    status, _ = browser.ask("/api/uploads?name=after-the-backup.jpg", picture(2))
    assert status == 201


def is_changed() -> None:
    assert set(named(owner())) == {"Tom"}


def is_restored() -> None:
    """Names from before, uploads from after, and all previews."""
    browser = owner()
    assert set(named(browser)) == {"Anna"}, f"people: {len(named(browser))}"
    assert "after-the-backup.jpg" in uploaded(browser), "an upload is lost"
    until("all is scanned", lambda: browser.get("/api/scan")["waiting"] == 0, 300)
    after = details(browser)
    for photo in after:
        until(
            f"photo {photo} has a preview",
            lambda photo=photo: browser.ask(f"/api/photos/{photo}/preview")[0] == 200,
        )
    until("all is scanned", lambda: browser.get("/api/scan")["waiting"] == 0, 300)
    faces = [face for faces in after.values() for face in faces]
    assert len(faces) == 1 and faces[0]["person"]["name"] == "Anna", "the faces have changed"
    assert browser.get("/api/backup")["good_at"], "the restored backup does not count"


STEPS: dict[str, Callable[[], None]] = {
    "start": start,
    "nas-is-off": lambda: look(nas_is_on=False),
    "nas-is-on": lambda: look(nas_is_on=True),
    "memory": memory,
    "scanned": scanned,
    "one-is-off": one_is_off,
    "forget": forget,
    "make-small": lambda: sys.stdout.buffer.write(picture(3)) and None,
    "name-anna": name_anna,
    "backup-is-good": lambda: backup_is(None, None),
    "backup-failed": lambda: backup_is("failed", "folder"),
    "change-everything": change_everything,
    "is-changed": is_changed,
    "is-restored": is_restored,
    "make-too-large": lambda: sys.stdout.buffer.write(picture(190)) and None,
}

if __name__ == "__main__":
    try:
        STEPS[sys.argv[1]]()
    except AssertionError as problem:
        raise SystemExit(str(problem) or "something is not as expected") from None
