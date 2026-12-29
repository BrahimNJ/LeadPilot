import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import (
    AbstractContextManager,
    AsyncExitStack,
    asynccontextmanager,
    nullcontext,
    suppress,
)

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import __version__, models  # noqa: F401  (registers the tables)
from app.actions.service import Proposals
from app.config import Settings, get_settings
from app.db import SessionLocal, engine, get_session
from app.demo import seed_demo
from app.mcp_server.http import mount_mcp
from app.memory.embeddings import from_settings
from app.middleware import (
    REQUEST_ID_HEADER,
    SECURITY_HEADERS,
    body_limit_middleware,
    rate_limit_middleware,
    request_id_middleware,
    security_headers_middleware,
)
from app.migrations import migrate
from app.routers import (
    activities,
    companies,
    contacts,
    copilot,
    deals,
    health,
    intake,
    memory,
    proposals,
    stats,
    tasks,
    webhooks,
)
from app.routers.security import ApiKeyDep
from app.webhooks.worker import run_forever

PROTECTED_ROUTERS = [
    companies.router,
    contacts.router,
    deals.router,
    activities.router,
    copilot.router,
    stats.router,
    tasks.contact_router,
    tasks.router,
    intake.router,
    memory.router,
    proposals.router,
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # One line per log record on stdout: Cloud Run sends it to Cloud Logging as is.
    logging.basicConfig(
        level=get_settings().log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # Instances starting together would race on the migrations: a deployment with several
    # replicas runs `alembic upgrade head` as a release step and sets RUN_MIGRATIONS=false.
    if get_settings().run_migrations:
        migrate(engine)
    if not get_settings().require_api_key:
        logging.getLogger("leadpilot").warning(
            "REQUIRE_API_KEY is off: anyone who can reach the API can read and change the data"
        )
    if get_settings().seed_demo:
        with SessionLocal() as session:
            if seed_demo(session):
                logging.getLogger("leadpilot").info("demo data added")
    if get_settings().database_url.startswith("postgresql"):
        # The checkpointer's first setup builds its indexes CONCURRENTLY, which waits for every
        # open transaction: done now, before any request holds one.
        proposals.get_proposals()
    async with AsyncExitStack() as stack:
        if (mcp := getattr(app.state, "mcp", None)) is not None:
            await stack.enter_async_context(mcp.run())
        await stack.enter_async_context(_webhook_dispatcher(app.state.settings))
        # The proposals' checkpointer, if a request opened it, closes on the way out.
        stack.callback(proposals.close_proposals)
        yield


@asynccontextmanager
async def _webhook_dispatcher(settings: Settings) -> AsyncIterator[None]:
    """Deliver queued webhooks in the background while the app runs, unless turned off."""
    if not settings.webhooks_enabled or settings.webhook_dispatch_interval <= 0:
        yield
        return
    task = asyncio.create_task(
        run_forever(
            settings.webhook_dispatch_interval,
            SessionLocal,
            settings.webhook_allow_private_urls,
            keep_days=settings.webhook_retention_days,
        )
    )
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def unhandled_error(request: Request, _: Exception) -> JSONResponse:
    # The traceback goes to the logs. The client only gets the ID to look it up with.
    request_id = getattr(request.state, "request_id", "unknown")
    return JSONResponse(
        {"detail": "internal server error", "request_id": request_id},
        status_code=500,
        headers={**SECURITY_HEADERS, REQUEST_ID_HEADER: request_id},
    )


def create_app() -> FastAPI:
    app = FastAPI(
        title="LeadPilot API",
        version=__version__,
        description="A CRM with an AI copilot for lead scoring and follow-ups.",
        lifespan=lifespan,
        openapi_tags=[
            {"name": "webhooks", "description": "Signed events for n8n and other automations"},
            {"name": "intake", "description": "Leads from forms and workflows"},
            {
                "name": "proposals",
                "description": "Next steps the agent proposes, carried out once a person approves",
            },
            {
                "name": "memory",
                "description": "Search the CRM, ask it questions, learn from similar deals",
            },
        ],
    )
    settings = get_settings()
    app.state.settings = settings
    app.middleware("http")(body_limit_middleware(settings.max_body_bytes))
    if settings.rate_limit_per_minute > 0:
        app.middleware("http")(
            rate_limit_middleware(settings.rate_limit_per_minute, settings.trust_forwarded_for)
        )
    # Added last = runs first: the request ID wraps everything else.
    app.middleware("http")(security_headers_middleware)
    app.middleware("http")(request_id_middleware)
    if origins := settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID"],
        )
    app.add_exception_handler(Exception, unhandled_error)
    app.include_router(health.router)
    # Decided once, here: everything but /health needs a key when REQUIRE_API_KEY is on.
    guard = [ApiKeyDep] if settings.require_api_key else []
    for router in PROTECTED_ROUTERS:
        app.include_router(router, dependencies=guard)
    if settings.webhooks_enabled:
        app.include_router(webhooks.router, dependencies=guard)
    if settings.mcp_http_enabled:
        app.state.mcp = mount_mcp(
            app, settings, _session_factory(app), from_settings(settings), _proposals(app)
        )
    return app


def _proposals(app: FastAPI) -> Callable[[], Proposals]:
    """The proposals service for /mcp, honouring an override of `get_proposals` as above."""

    def service() -> Proposals:
        override = app.dependency_overrides.get(proposals.get_proposals)
        found: Proposals = override() if override is not None else proposals.get_proposals()
        return found

    return service


def _session_factory(app: FastAPI) -> Callable[[], AbstractContextManager[Session]]:
    """Database sessions for /mcp, which sits outside FastAPI's dependency injection.

    It honours an override of `get_session`, as the tests set, so /mcp and the API always
    see the same database.
    """

    def open_session() -> AbstractContextManager[Session]:
        override = app.dependency_overrides.get(get_session)
        if override is not None and isinstance(found := override(), Session):
            return nullcontext(found)
        return SessionLocal()

    return open_session


app = create_app()
