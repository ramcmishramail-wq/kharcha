"""Putting the application together."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from kharcha import __version__
from kharcha.api import insights, ledger, wealth
from kharcha.config import Settings
from kharcha.db import make_engine, migrate, session_factory
from kharcha.defaults import add_defaults
from kharcha.services.ledger import Invalid, NotFound
from kharcha.statements import PasswordNeeded, StatementError

STATIC = Path(__file__).parent / "static"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _problem(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    settings.database.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.database_url)
    migrate(engine)
    sessions = session_factory(engine)
    with sessions.begin() as session:
        add_defaults(session)

    app = FastAPI(title="Kharcha", version=__version__, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json")  # fmt: skip
    app.state.settings, app.state.sessions, app.state.engine = settings, sessions, engine

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # There is no login, so another website open in the same browser must not be able to
        # post to us. Browsers always name the site a cross-origin write came from.
        origin = request.headers.get("origin")
        if (
            request.method not in _SAFE_METHODS
            and origin
            and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return _problem(403, "Requests from other websites are not accepted.")
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.url.path.startswith("/api/docs"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "frame-ancestors 'none'"
            )
        return response

    # Refusing unknown host names stops a website from reaching us by pointing its own domain
    # at 127.0.0.1.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.exception_handler(NotFound)
    async def not_found(_: Request, exc: NotFound) -> JSONResponse:
        return _problem(404, f"That {exc} no longer exists.")

    @app.exception_handler(PasswordNeeded)
    async def locked(_: Request, exc: PasswordNeeded) -> JSONResponse:
        return _problem(423, str(exc))

    @app.exception_handler(Invalid)
    @app.exception_handler(StatementError)
    async def invalid(_: Request, exc: ValueError) -> JSONResponse:
        return _problem(422, str(exc))

    @app.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"][1:])
        message = str(first["msg"]).removeprefix("Value error, ")
        return _problem(422, f"{where}: {message}" if where else message)

    app.include_router(ledger.router, prefix="/api", tags=["ledger"])
    app.include_router(insights.router, prefix="/api", tags=["insights"])
    app.include_router(wealth.router, prefix="/api", tags=["wealth"])

    @app.get("/api/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   include_in_schema=False)  # fmt: skip
    def unknown_api(path: str) -> JSONResponse:
        return _problem(404, "There is no such endpoint.")

    if (STATIC / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def page(path: str) -> FileResponse:
            # Every other address is a page inside the single-page app.
            icon = STATIC / "favicon.svg"
            return FileResponse(icon if path == "favicon.svg" else STATIC / "index.html")

    return app
