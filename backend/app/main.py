"""Application entry point. The API and the interface share one origin."""
import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.ai.sandbox import DockerSandbox
from app.ai.team import live_plan
from app.models.database import connect
from app.routers.runs import router
from app.services import config, intake
from app.services.errors import ApiError
from app.services.runs import RunService

log = logging.getLogger("datapilot")
MAX_REQUEST = intake.MAX_BYTES + 64 * 1024
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
       "img-src 'self' data: blob:; media-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def problem(status, code, message):
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


class Guard:
    """Request ID, size limit and security headers for every response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid.uuid4().hex

        async def reply(message):
            if message["type"] == "http.response.start":
                private = scope["path"].startswith("/api")
                extra = {"X-Request-ID": request_id, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": CSP,
                         "X-Frame-Options": "DENY", "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}
                if private:
                    extra["Cache-Control"] = "private, no-store"
                message["headers"] = [*message["headers"], *((k.lower().encode(), v.encode()) for k, v in extra.items())]
            await send(message)
        if scope["method"] in ("POST", "PUT", "PATCH", "DELETE"):
            size = dict(scope["headers"]).get(b"content-length")
            if size is None and scope["method"] != "DELETE":
                return await problem(411, "length_required", "The request needs a length.")(scope, receive, reply)
            if size is not None and (not size.isdigit() or int(size) > MAX_REQUEST):
                return await problem(413, "too_large", "The file is larger than 10 MB.")(scope, receive, reply)
        await self.app(scope, receive, reply)


def create_app(settings=None, sandbox=None, model_plan=None, interface=None):
    """Tests pass their own settings, sandbox and model plan. The environment cannot switch on a test model."""

    @asynccontextmanager
    async def lifespan(app):
        chosen = settings or config.load()
        engine, sessions = connect(chosen.database_url)
        runs = RunService(sessions, chosen.data_dir, sandbox or DockerSandbox(), model_plan or (live_plan(chosen.live) if chosen.live else None))
        app.state.settings, app.state.runs, app.state.closing, app.state.sessions = chosen, runs, asyncio.Event(), sessions
        await asyncio.to_thread(runs.recover)
        upkeep = asyncio.create_task(clean_hourly(runs))
        try:
            yield
        finally:
            app.state.closing.set()
            upkeep.cancel()
            await asyncio.gather(upkeep, return_exceptions=True)
            await runs.stop()
            engine.dispose()

    app = FastAPI(title="DataPilot", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    # The host is checked inside the guard, so refusals carry the same headers.
    app.add_middleware(Hosts)
    app.add_middleware(Guard)
    app.include_router(router)

    @app.exception_handler(ApiError)
    async def known(_: Request, error: ApiError):
        return problem(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, __: RequestValidationError):
        return problem(422, "bad_request", "Some fields are missing or not valid.")

    @app.exception_handler(HTTPException)
    async def http(_: Request, error: HTTPException):
        codes = {404: ("not_found", "Not found."), 405: ("bad_request", "This method is not allowed.")}
        code, message = codes.get(error.status_code, ("bad_request", "The request is not valid."))
        return problem(error.status_code, code, message)

    @app.exception_handler(Exception)
    async def unknown(_: Request, error: Exception):
        log.error("request failed: %s", type(error).__name__)
        return problem(500, "internal_error", "Something went wrong. Try again.")

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/ready")
    def ready(request: Request):
        try:
            with request.app.state.sessions() as db:
                db.execute(text("select version_num from alembic_version")).one()
        except Exception:
            return problem(503, "not_ready", "The database is not ready.")
        return {"status": "ready"}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def missing(rest: str):
        return problem(404, "not_found", "Not found.")

    folder = interface or config.ROOT / "frontend" / "dist"
    if folder.is_dir():
        app.mount("/", StaticFiles(directory=folder, html=True))
    return app


class Hosts:
    """Trusted hosts from the settings, which are known only after start-up."""

    def __init__(self, app):
        self.app, self.inner = app, None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if self.inner is None:
            self.inner = TrustedHostMiddleware(self.app, allowed_hosts=list(scope["app"].state.settings.allowed_hosts), www_redirect=False)
        await self.inner(scope, receive, send)


async def clean_hourly(runs):
    while True:
        try:
            await asyncio.to_thread(runs.clean)
        except Exception as error:
            log.error("clean-up failed: %s", type(error).__name__)
        await asyncio.sleep(3600)


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
for noisy in ("httpx", "httpx2", "openai", "agent_framework", "matplotlib"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
app = create_app()
