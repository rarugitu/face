"""Takes the place of iam in tests: the same addresses and signed notes, but no passkeys.

Whoever `person` names is logged in at once. The tests of the server run it in their own process,
smoke-test.sh next to the server: python fake_iam.py <port>, and deploy/k3s/test.sh behind Traefik:
python fake_iam.py <port> <address>. A POST to /person then chooses who comes next.
"""

import base64
import hashlib
import json
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

EVE: dict[str, Any] = {"sub": "id-of-eve", "preferred_username": "eve", "roles": ["family"]}


def new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(65537, 2048)


class FakeIam:
    def __init__(self, port: int = 0, client: str = "face") -> None:
        self.client = client
        self.person = EVE
        self.claims: dict[str, Any] = {}  # these take the place of the right ones
        self.discovery: dict[str, Any] = {}
        self.key = self.signing_key = new_key()
        self.key_id = "first"
        self.is_down = False
        self.asked: list[str] = []  # paths
        self._codes: dict[str, dict[str, str]] = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake.answer(self, {})

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                if self.path == "/person":
                    fake.person = json.loads(body)
                    self.send_response(204)
                    self.end_headers()
                else:
                    fake.answer(self, first_values(body))

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def answer(self, request: BaseHTTPRequestHandler, body: dict[str, str]) -> None:
        parts = urlsplit(request.path)
        query = first_values(parts.query)
        self.asked.append(parts.path)
        if self.is_down:
            send(request, 503, {})
        elif parts.path == "/.well-known/openid-configuration":
            send(request, 200, self.describe())
        elif parts.path == "/jwks.json":
            key = json.loads(RSAAlgorithm.to_jwk(self.key.public_key()))
            key |= {"kid": self.key_id, "alg": "RS256", "use": "sig"}
            send(request, 200, {"keys": [key]})
        elif parts.path == "/authorize":
            assert query["client_id"] == self.client
            assert (query["response_type"], query["scope"]) == ("code", "openid")
            assert query["code_challenge_method"] == "S256"
            code = secrets.token_urlsafe()
            self._codes[code] = query
            back = {"code": code, "state": query["state"], "iss": self.address}
            go(request, f"{query['redirect_uri']}?{urlencode(back)}")
        elif parts.path == "/token":
            token = self.exchange(body)
            send(request, 200 if token else 400, {"id_token": token} if token else {})
        elif parts.path == "/logout":
            assert jwt.decode(query["id_token_hint"], options={"verify_signature": False})
            go(request, query["post_logout_redirect_uri"])
        else:
            send(request, 404, {})

    def describe(self) -> dict[str, Any]:
        return {
            "issuer": self.address,
            "authorization_endpoint": f"{self.address}/authorize",
            "token_endpoint": f"{self.address}/token",
            "jwks_uri": f"{self.address}/jwks.json",
            "end_session_endpoint": f"{self.address}/logout",
            **self.discovery,
        }

    def exchange(self, body: dict[str, str]) -> str | None:
        asked = self._codes.pop(body.get("code", ""), None)
        if asked is None:
            return None
        proof = hashlib.sha256(body["code_verifier"].encode()).digest()
        if (
            base64.urlsafe_b64encode(proof).rstrip(b"=").decode() != asked["code_challenge"]
            or body["redirect_uri"] != asked["redirect_uri"]
            or body["client_id"] != self.client
            or body["grant_type"] != "authorization_code"
        ):
            return None
        now = int(time.time())
        claims = {
            "iss": self.address,
            "aud": self.client,
            "iat": now,
            "exp": now + 600,
            "nonce": asked["nonce"],
            **self.person,
            **self.claims,
        }
        claims = {name: value for name, value in claims.items() if value is not None}
        return jwt.encode(claims, self.signing_key, "RS256", {"kid": self.key_id})


def first_values(query: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(query).items()}


def send(request: BaseHTTPRequestHandler, status: int, body: dict[str, Any]) -> None:
    data = json.dumps(body).encode()
    request.send_response(status)
    request.send_header("Content-Type", "application/json")
    request.send_header("Content-Length", str(len(data)))
    request.end_headers()
    request.wfile.write(data)


def go(request: BaseHTTPRequestHandler, address: str) -> None:
    request.send_response(302)
    request.send_header("Location", address)
    request.send_header("Content-Length", "0")
    request.end_headers()


if __name__ == "__main__":
    iam = FakeIam(int(sys.argv[1]))
    iam.address = sys.argv[2] if len(sys.argv) > 2 else iam.address
    iam.server.serve_forever()
