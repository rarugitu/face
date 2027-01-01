"""What every request has to pass before anything of it is read, and what every answer gets.

FastAPI reads the whole body of a request before it asks the guard in login.py. So whoever is not
welcome has to be sent away here.
"""

from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from face.login import find_login, is_helper, visitors_may_look
from face.rights import FOR_HELPERS, OPEN_ROUTES, VISITOR_POSTS
from face.settings import Settings

THIS_COMPUTER = ["127.0.0.1", "localhost"]

MAX_JSON = 1024 * 1024  # bytes. The largest action, with 10,000 faces, needs a fifth of it.
# They take a photo as it is, part by part, and have their own limit.
TAKE_PHOTOS = {"/api/uploads", "/api/search/example"}
TAKE_RESULTS = "/api/helper/photos/"  # as they are, too, with one more limit

SAFE_HEADERS = {
    # Only the app itself. The pages show the preview of a photo from outside as a data: address.
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; media-src 'self';"
    " object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class SafeHeaders:
    """Adds headers to every answer, unless a route has already chosen its own."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_safely(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SAFE_HEADERS.items():
                    headers.setdefault(name, value)
                if headers.get("content-type", "").startswith("application/json"):
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, send_safely)


class Gate:
    def __init__(self, app: ASGIApp, engine: Engine) -> None:
        self.app = app
        self.engine = engine

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return
        try:
            await self.check(Request(scope))
        except HTTPException as refused:
            answer = JSONResponse({"detail": refused.detail}, refused.status_code)
            await answer(scope, receive, send)
            return
        if scope["path"] not in TAKE_PHOTOS and not scope["path"].startswith(TAKE_RESULTS):
            receive = limited(receive)
        await self.app(scope, receive, send)

    async def check(self, request: Request) -> None:
        # Browsers say where a request comes from. Other websites, and other programs on this
        # computer, must not change anything in the name of a user.
        if request.headers.get("sec-fetch-site", "none") not in {"same-origin", "none"}:
            raise HTTPException(403, "request from another site")
        # The guard asks again. It decides, and this only keeps strangers from sending much.
        path = request.url.path
        if path in OPEN_ROUTES:
            return
        knows = is_helper if path.startswith(FOR_HELPERS) else find_login
        if await run_in_threadpool(knows, self.engine, request):
            return
        if path in VISITOR_POSTS and await run_in_threadpool(visitors_may_look, self.engine):
            return
        raise HTTPException(401, "not logged in")


def limited(receive: Receive) -> Receive:
    """Stops reading a body that is too large, whatever its Content-Length says."""
    size = 0

    async def receive_some() -> Message:
        nonlocal size
        message = await receive()
        size += len(message.get("body", b""))
        if size > MAX_JSON:
            raise HTTPException(413, "too large")
        return message

    return receive_some


def protect(app: FastAPI, engine: Engine, settings: Settings) -> None:
    """The last one added sees a request first."""
    app.add_middleware(Gate, engine=engine)
    # Another website can give its own name the address of this computer. The browser then takes
    # both for the same website, and only the name in the request tells them apart.
    own = urlsplit(settings.address or "").hostname
    more = settings.allowed_hosts.replace(",", " ").split()
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[*THIS_COMPUTER, *([own] if own else []), *more],
        www_redirect=False,
    )
    app.add_middleware(SafeHeaders)
