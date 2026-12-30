"""What goes into the logs of the server and scanner: nothing about photos or people.

Web addresses hold searches, file names, and the numbers of photos and people. The text of an error
can hold paths, file names, and rows of the database.
"""

import logging
import traceback
from collections.abc import Generator
from pathlib import Path
from types import TracebackType
from typing import Any, override

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("face.server")

OWN_CODE = Path(__file__).parent
FORMAT = "%(asctime)s %(levelname)s %(message)s"


class DiscreetFormatter(logging.Formatter):
    """Says of an error only its kind and place in the code, whoever reports it."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        record.exc_text = None  # another formatter may have left the whole text there
        return super().format(record)

    @override
    def formatMessage(self, record: logging.LogRecord) -> str:
        if record.name == "asyncio":  # shows the error itself from the second line on
            record.message = record.message.partition("\n")[0]
        return super().formatMessage(record)

    @override
    def formatException(
        self,
        ei: tuple[type[BaseException], BaseException, TracebackType | None]
        | tuple[None, None, None],
    ) -> str:
        return "\n".join(describe(error) for error in causes(ei[1]))


def causes(error: BaseException | None) -> Generator[BaseException]:
    """The error, and those that led to it."""
    seen: set[int] = set()
    while error and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or error.__context__


def describe(error: BaseException) -> str:
    """The places are those in our own code, and the one where it happened."""
    steps = traceback.extract_tb(error.__traceback__)
    places = [
        f"{Path(step.filename).name}:{step.lineno} {step.name}"
        for number, step in enumerate(steps, 1)
        if number == len(steps) or Path(step.filename).is_relative_to(OWN_CODE)
    ]
    return f"{type(error).__name__} at {' > '.join(places)}"


def set_up() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(DiscreetFormatter(FORMAT))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


class RequestLog:
    """One line for each request, with the form of its address, such as /api/photos/{photo_id}."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status = "no answer"

        async def note(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = str(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, note)
        except BaseException:
            status = "failed"
            raise
        finally:
            address = form_of(scope.get("route"))
            # Docker asks for the health every few seconds.
            if (address, status) != ("/api/health", "200"):
                log.info("%s %s: %s", scope["method"], address, status)


def form_of(route: Any) -> str:
    """The files of the web interface have no form of their own, and neither do wrong addresses."""
    return getattr(route, "path", None) or "(no API address)"
