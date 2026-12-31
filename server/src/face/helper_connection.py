"""How `scan_helper.py` talks to the server of Face, and to nothing else.

It keeps trying while the server or the network is away. The login is only in memory.
"""

import json
import ssl
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from typing import Any, NoReturn
from urllib.parse import urlsplit

from face import photos
from face.version import this_version

THIS_COMPUTER = {"127.0.0.1", "localhost"}
TIMEOUT = 60  # seconds without any sign of the server
PAUSES = (1, 2, 5, 10, 20)  # seconds before the next try. The last one is repeated.
ASK_EVERY = 3  # seconds, whether the owner has allowed it
PAGE = "/help-scan"  # of the website, where the owner allows it
MOST_WORDS = 1024**2  # bytes of an answer that is not a photo


Coming = Callable[[str, int], None]  # the key and size of a photo that is about to arrive


class Stopped(Exception):  # noqa: N818  # not an error
    pass


class Hopeless(Exception):  # noqa: N818
    """Trying again does not help. The text is for the person at the computer."""


class Lost(Exception):  # noqa: N818
    """No answer, or one that makes no sense."""


class LoginEnded(Exception):  # noqa: N818
    pass


@dataclass(frozen=True)
class Address:
    host: str
    port: int | None
    secure: bool

    @classmethod
    def read(cls, text: str) -> Address:
        try:
            parts = urlsplit(text.strip().rstrip("/"))
            host, port = parts.hostname, parts.port
        except ValueError:
            host, port, parts = None, None, urlsplit("")
        if not host or parts.path or parts.query or parts.fragment or parts.username:
            raise Hopeless("The address of Face has to look like https://face.example.com")
        if parts.scheme != "https" and not (parts.scheme == "http" and host in THIS_COMPUTER):
            raise Hopeless("The address of Face has to start with https://")
        return cls(host, port, parts.scheme == "https")

    def __str__(self) -> str:
        port = f":{self.port}" if self.port else ""
        return f"{'https' if self.secure else 'http'}://{self.host}{port}"


@dataclass(frozen=True)
class Answer:
    status: int
    body: bytes
    photo: str | None  # its key, if this is a photo

    def json(self) -> dict[str, Any]:
        try:
            said = json.loads(self.body)
        except ValueError:
            raise Lost from None
        if not isinstance(said, dict):
            raise Lost
        return said  # pyright: ignore[reportUnknownVariableType]


class Face:
    """The server. Used by many threads, each with a connection of its own."""

    def __init__(
        self,
        address: Address,
        say: Callable[[str], None],
        stop: threading.Event,
        reach: str | None = None,
    ) -> None:
        self.address = address
        self.say = say
        self.stop = stop
        # Where this computer itself is, seen from a container. Never for a real address.
        self.reach = reach if not address.secure else None
        self.context = ssl.create_default_context() if address.secure else None
        self.own = threading.local()
        self.open: set[HTTPConnection] = set()
        self.token: str | None = None
        self.login = threading.Lock()
        self.is_lost = False
        self.first: dict[str, Any] | None = None  # the start of a login

    # One request

    def connect(self, timeout: float) -> HTTPConnection:
        host, port = self.address.host, self.address.port
        if self.context:
            return HTTPSConnection(host, port, timeout=timeout, context=self.context)
        connection = HTTPConnection(host, port, timeout=timeout)
        if self.reach:
            name, _, other = self.reach.partition(":")
            connection.host, connection.port = name, int(other or connection.port)
        return connection

    def once(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        token: str | None = None,
        *,
        coming: Coming = lambda photo, size: None,
        timeout: float = TIMEOUT,
    ) -> Answer:
        """Raises Lost. `coming` can wait until there is enough memory for a photo."""
        connection: HTTPConnection | None = getattr(self.own, "connection", None)
        if connection is None:
            connection = self.own.connection = self.connect(timeout)
            self.open.add(connection)
        headers = {
            "Host": str(self.address).partition("://")[2],
            "User-Agent": "Face",
            "Face-Version": this_version(),
            "Content-Type": "application/json" if body[:1] == b"{" else "application/octet-stream",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            connection.request(method, path, body, headers)
            answer = connection.getresponse()
            return self.read(answer, coming)
        except ssl.SSLCertVerificationError:
            self.forget(connection)
            raise Hopeless(
                f"The certificate of {self.address} is not valid, so this may be another computer."
            ) from None
        except (OSError, HTTPException, ValueError) as error:
            self.forget(connection)
            raise Lost from error
        except BaseException:
            self.forget(connection)
            raise

    def read(self, answer: HTTPResponse, coming: Coming) -> Answer:
        photo = answer.headers.get("Face-Photo") if answer.status == 200 else None
        if photo is None:
            body = answer.read(MOST_WORDS)
            if not answer.isclosed():
                raise Lost
            return Answer(answer.status, body, None)
        size = int(answer.headers.get("Content-Length", -1))
        if not 0 <= size <= photos.MAX_BYTES:
            raise Lost
        coming(photo, size)
        return Answer(200, answer.read(), photo)

    def forget(self, connection: HTTPConnection) -> None:
        connection.close()
        self.open.discard(connection)
        self.own.connection = None

    def hang_up(self) -> None:
        """Ends all waiting for the server, in every thread."""
        for connection in list(self.open):
            if connection.sock:
                with suppress(OSError):
                    connection.sock.shutdown(2)

    # Requests that get through in the end

    def until_answered(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        token: str | None = None,
        coming: Coming = lambda photo, size: None,
    ) -> Answer:
        tries = 0
        while not self.stop.is_set():
            try:
                answer = self.once(method, path, body, token, coming=coming)
                if answer.status < 500 and answer.status not in {404, 405, 408, 429}:
                    if self.is_lost:
                        self.is_lost = False
                        self.say("Face is there again.")
                    return answer
            except Lost:
                pass
            # Several threads notice it, and one says so. Not at once, because this is often over
            # after a second.
            if tries == 2 and not self.is_lost and not self.stop.is_set():
                self.is_lost = True
                self.say(f"There is no answer from {self.address}. Trying again and again...")
            self.stop.wait(PAUSES[min(tries, len(PAUSES) - 1)])
            tries += 1
        raise Stopped

    def ask(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        coming: Coming = lambda photo, size: None,
    ) -> Answer:
        """As a helper. Asks for a new login whenever the old one has ended."""
        while True:
            token = self.token
            if token is None:
                self.log_in(None)
                continue
            answer = self.until_answered(method, path, body, token, coming)
            if answer.status == 401:
                self.log_in(token)
                continue
            if answer.status == 409:
                other_version()
            return answer

    # Logging in

    def check(self) -> None:
        """Whether this is Face, and one that can be helped. Said at once, and not after an hour."""
        try:
            self.first = self.start_login()
        except Lost:
            raise Hopeless(f"There is no answer from {self.address}.") from None

    def start_login(self) -> dict[str, Any]:
        answer = self.once("POST", "/api/helper/login", b"{}")
        if answer.status == 409:
            other_version()
        if answer.status in {400, 403, 404, 405}:
            raise Hopeless(
                f"Nobody can help the Face at {self.address}. Either it is not Face, or an old"
                " version, or it has no login through iam."
            )
        if answer.status != 200:
            raise Lost
        return answer.json()

    def log_in(self, old: str | None) -> None:
        """One thread does this, and the others wait."""
        while not self.login.acquire(timeout=0.5):
            if self.stop.is_set():
                raise Stopped
        try:
            if self.token != old:
                return
            if old:
                self.say("The login has ended. Please allow this computer again.")
            is_first = True
            while (token := self.try_to_log_in(is_first)) is None:
                is_first = False
            self.token = token
            self.say("This computer may help now.")
        finally:
            self.login.release()

    def try_to_log_in(self, is_first: bool) -> str | None:
        """None when nobody has allowed it in time."""
        try:
            start, self.first = self.first or self.start_login(), None
            secret, code, seconds = str(start["secret"]), str(start["code"]), int(start["seconds"])
        except Lost, KeyError, ValueError:
            self.pause(PAUSES[-1])
            return None
        if is_first:
            self.say(f"Open {self.address}{PAGE}, log in, and type this code:")
        else:
            self.say("That code has ended. This is a new one:")
        self.say(f"Code: {code}" if code.replace("-", "").isalpha() else "Code: ?")
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.pause(ASK_EVERY)
            try:
                body = json.dumps({"secret": secret}).encode()
                answer = self.once("POST", "/api/helper/login/token", body)
                if answer.status == 410:
                    return None
                if answer.status == 200 and (token := answer.json().get("token")):
                    return str(token)
            except Lost:
                continue
        return None

    def pause(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            raise Stopped


def other_version() -> NoReturn:
    raise Hopeless(
        "This computer has another version of Face than the server, so their faces could not be"
        " compared. Get the same version on both, and try again."
    )
