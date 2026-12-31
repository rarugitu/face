"""Logging in through iam, a login service that the owner runs (U9).

It speaks OpenID Connect: the browser goes there, the person logs in with a passkey, and the browser
comes back with a code. The server exchanges that code for a signed note that says who this is and
which roles they have in Face. It never learns a password, and iam never learns anything about
photos.

This is the only place in Face that contacts another computer, and only if the settings name one.
"""

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass
from enum import StrEnum
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jwt

from face.tables import Role

TIMEOUT = 10  # seconds
MOST = 1024 * 1024  # bytes of an answer
KEEP_ADDRESSES = 3600  # seconds
CLOCKS_DIFFER = 60  # seconds
WHO_ASKS = {"User-Agent": "Face"}  # some services refuse Python's own name
LOOPBACK = {"127.0.0.1", "localhost"}


class Problem(StrEnum):
    """Why a login did not work. The login page explains it."""

    FAILED = "failed"
    NO_ROLE = "no_role"
    UNAVAILABLE = "unavailable"


class LoginError(Exception):
    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.value)
        self.problem = problem


@dataclass(frozen=True)
class Visit:
    """One way to iam and back. The browser keeps it in a cookie until it returns."""

    state: str
    nonce: str
    verifier: str

    @classmethod
    def new(cls) -> Visit:
        return cls(*(secrets.token_urlsafe(32) for _ in range(3)))

    @classmethod
    def read(cls, cookie: str | None) -> Visit | None:
        parts = (cookie or "").split(".")
        return cls(*parts) if len(parts) == 3 and all(parts) else None

    def __str__(self) -> str:
        return f"{self.state}.{self.nonce}.{self.verifier}"


@dataclass(frozen=True)
class Person:
    iam_id: str  # stays the same for ever, unlike an account with the same name
    name: str
    role: Role
    token: str  # what iam said, for logging out there


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_more: object) -> None:
        return None


class Iam:
    def __init__(self, address: str, client: str) -> None:
        parts = urlsplit(address)
        is_safe = parts.scheme == "https" or (
            parts.scheme == "http" and parts.hostname in LOOPBACK  # only for tests
        )
        if not is_safe or not parts.hostname or parts.path or parts.query:
            raise ValueError("FACE_IAM_ADDRESS has to look like https://iam.example.com")
        self.address = address
        self.host = parts.netloc
        self._client = client
        self._opener = build_opener(NoRedirects)
        self._lock = threading.Lock()
        self._found: tuple[float, dict[str, str], jwt.PyJWKClient] | None = None

    def way_there(self, visit: Visit, back: str) -> str:
        """Where the browser goes to log in."""
        addresses, _ = self._discover()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(visit.verifier.encode()).digest())
        query = {
            "response_type": "code",
            "client_id": self._client,
            "redirect_uri": back,
            "scope": "openid",
            "state": visit.state,
            "nonce": visit.nonce,
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        return f"{addresses['authorization_endpoint']}?{urlencode(query)}"

    def arrive(self, visit: Visit | None, answer: dict[str, str], back: str) -> Person:
        """Finds out who has come back."""
        if visit is None or not hmac.compare_digest(
            answer.get("state", "").encode(), visit.state.encode()
        ):
            raise LoginError(Problem.FAILED)
        if answer.get("iss") != self.address or not answer.get("code"):
            raise LoginError(Problem.FAILED)
        addresses, keys = self._discover()
        body = {
            "grant_type": "authorization_code",
            "code": answer["code"],
            "redirect_uri": back,
            "client_id": self._client,
            "code_verifier": visit.verifier,
        }
        said = self._ask(addresses["token_endpoint"], urlencode(body).encode())
        token = said.get("id_token")
        if not isinstance(token, str):
            raise LoginError(Problem.FAILED)
        return self._read(token, keys, visit.nonce)

    def way_out(self, token: str, after: str) -> str | None:
        """Where the browser goes to log out of iam too. None if iam cannot be reached."""
        try:
            addresses, _ = self._discover()
        except LoginError:
            return None
        query = {"id_token_hint": token, "post_logout_redirect_uri": after}
        return f"{addresses['end_session_endpoint']}?{urlencode(query)}"

    def _read(self, token: str, keys: jwt.PyJWKClient, nonce: str) -> Person:
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                keys.get_signing_key_from_jwt(token),
                algorithms=["RS256"],
                audience=self._client,
                issuer=self.address,
                leeway=CLOCKS_DIFFER,
                options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            )
        except jwt.PyJWKClientConnectionError, ValueError:
            raise LoginError(Problem.UNAVAILABLE) from None
        except jwt.PyJWTError:
            raise LoginError(Problem.FAILED) from None
        if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
            raise LoginError(Problem.FAILED)
        roles = claims.get("roles")
        # The owner role counts more, for whoever has both.
        role = next((one for one in Role if isinstance(roles, list) and one.value in roles), None)
        if role is None:
            raise LoginError(Problem.NO_ROLE)
        name = str(claims.get("preferred_username") or "").strip()[:90]
        if not claims["sub"] or not name.isprintable() or not name:
            raise LoginError(Problem.FAILED)
        return Person(claims["sub"], name, role, token)

    def _discover(self) -> tuple[dict[str, str], jwt.PyJWKClient]:
        """Asks iam for its addresses, at the first login and then once an hour at most."""
        with self._lock:
            found = self._found
        if found and time.monotonic() - found[0] < KEEP_ADDRESSES:
            return found[1], found[2]
        said = self._ask(f"{self.address}/.well-known/openid-configuration")
        names = ("authorization_endpoint", "token_endpoint", "end_session_endpoint", "jwks_uri")
        addresses = {name: str(said.get(name, "")) for name in names}
        # Codes and keys go only to iam itself, whatever it says.
        if said.get("issuer") != self.address or not all(
            address.startswith(f"{self.address}/") for address in addresses.values()
        ):
            raise LoginError(Problem.UNAVAILABLE)
        # Asks for the keys again when a note is signed with one that it does not know. It needs no
        # pause in between, because notes come only from iam, and never from a visitor.
        keys = jwt.PyJWKClient(
            addresses["jwks_uri"],
            lifespan=KEEP_ADDRESSES,
            headers=WHO_ASKS,
            timeout=TIMEOUT,
            cooldown_duration=0,
        )
        with self._lock:
            self._found = (time.monotonic(), addresses, keys)
        return addresses, keys

    def _ask(self, address: str, body: bytes | None = None) -> dict[str, Any]:
        request = Request(address, body, WHO_ASKS)  # noqa: S310 # the address was checked before
        try:
            with self._opener.open(request, timeout=TIMEOUT) as answer:
                said = json.loads(answer.read(MOST))
        except HTTPError as error:
            refused = body is not None and error.code == 400
            raise LoginError(Problem.FAILED if refused else Problem.UNAVAILABLE) from None
        except OSError, HTTPException, ValueError:
            raise LoginError(Problem.UNAVAILABLE) from None
        if not isinstance(said, dict):
            raise LoginError(Problem.UNAVAILABLE)
        return said  # pyright: ignore[reportUnknownVariableType]
