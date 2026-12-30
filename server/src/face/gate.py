"""What every request has to pass before anything of it is read.

FastAPI reads the whole body of a request before it asks the guard in login.py. So whoever is not
welcome has to be sent away here.
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from face.login import OPEN_ROUTES, find_login
from face.settings import Settings

THIS_COMPUTER = ["127.0.0.1", "localhost"]

MAX_JSON = 1024 * 1024  # bytes. The largest action, with 10,000 faces, needs a fifth of it.
# They take a photo as it is, part by part, and have their own limit.
TAKE_PHOTOS = {"/api/uploads", "/api/search/example"}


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
        if scope["path"] not in TAKE_PHOTOS:
            receive = limited(receive)
        await self.app(scope, receive, send)

    async def check(self, request: Request) -> None:
        # Browsers say where a request comes from. Other websites, and other programs on this
        # computer, must not change anything in the name of a user.
        if request.headers.get("sec-fetch-site", "none") not in {"same-origin", "none"}:
            raise HTTPException(403, "request from another site")
        # The guard asks again. It decides, and this only keeps strangers from sending much.
        if request.url.path not in OPEN_ROUTES and not await run_in_threadpool(
            find_login, self.engine, request
        ):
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
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[*THIS_COMPUTER, *settings.allowed_hosts.replace(",", " ").split()],
        www_redirect=False,
    )
