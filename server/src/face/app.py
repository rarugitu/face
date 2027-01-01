"""The server: the API, and the built web interface."""

from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.types import Scope

from face import confined, database, logs
from face.accounts import account_routes
from face.favourite_routes import favourite_routes
from face.folder_routes import folder_routes
from face.gate import protect
from face.helper_routes import helper_routes
from face.history_routes import history_routes
from face.login import Passwords, login_routes, make_guard, refuse_removed_accounts
from face.logs import RequestLog
from face.map_routes import map_routes
from face.people_routes import people_routes
from face.photo_routes import photo_routes
from face.question_routes import question_routes
from face.search_routes import search_routes
from face.settings import Settings
from face.similar_routes import similar_routes
from face.storage import find_storage
from face.upkeep_routes import upkeep_routes
from face.uploads import upload_routes
from face.viewer_routes import viewer_routes


class Health(BaseModel):
    status: Literal["ok", "database unavailable"]


class WebInterface(StaticFiles):
    """Serves the web interface, which handles its own addresses such as /people."""

    def __init__(self, folder: Path) -> None:
        super().__init__(directory=folder, html=True)

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            is_page = "." not in Path(path).name and path.split("/")[0] != "api"
            if error.status_code != 404 or not is_page:
                raise
            return await super().get_response("index.html", scope)


def create_app(settings: Settings) -> FastAPI:
    engine = database.connect(settings)
    storage = find_storage(settings)
    # FastAPI's own documentation pages load scripts from another site, so they stay off.
    app = FastAPI(
        title="Face",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(make_guard(engine))],
    )

    @app.get("/api/health")
    def health(response: Response) -> Health:  # pyright: ignore[reportUnusedFunction]
        if database.is_reachable(engine):
            return Health(status="ok")
        response.status_code = 503
        return Health(status="database unavailable")

    refuse_removed_accounts(app)
    passwords = Passwords()
    app.include_router(login_routes(engine, passwords, settings))
    app.include_router(account_routes(engine))
    app.include_router(folder_routes(engine, settings, storage))
    app.include_router(upkeep_routes(engine, settings))
    app.include_router(upload_routes(engine, storage))
    app.include_router(photo_routes(engine, settings, storage))
    app.include_router(search_routes(engine))
    app.include_router(map_routes(engine))
    app.include_router(similar_routes(engine, settings.models_dir))
    app.include_router(favourite_routes(engine))
    app.include_router(people_routes(engine, storage))
    app.include_router(question_routes(engine))
    app.include_router(history_routes(engine))
    app.include_router(viewer_routes(engine, settings, storage))
    if settings.iam_address:  # nobody else can allow it
        app.include_router(helper_routes(engine, settings, storage))
    if settings.web_dir:
        # Open to everyone, because it contains the login page. It holds no photos or names.
        app.mount("/", WebInterface(settings.web_dir))
    protect(app, engine, settings)
    app.add_middleware(RequestLog)  # the last one sees every request
    return app


def make_server(app: FastAPI, host: str, port: int) -> uvicorn.Server:
    # Uvicorn's own log of requests would hold whole addresses, with searches and file names.
    return uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_config=None, access_log=False, ws="none")
    )


def main() -> None:
    confined.hide_memory()  # from the processes that open photos, which run as the same user
    confined.keep_little_memory()
    settings = Settings()  # pyright: ignore[reportCallIssue]  # filled from the environment
    logs.set_up()
    make_server(create_app(settings), settings.host, settings.port).run()
