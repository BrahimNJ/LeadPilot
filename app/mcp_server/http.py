"""The MCP server over Streamable HTTP, served by the API on /mcp.

A remote MCP client, such as Claude Code or a team's own agent, connects with an API key, the
same as any other caller: `Authorization: Bearer lp_...` or `X-API-Key: lp_...`. Every MCP tool
only reads, so a read-only key is enough.
"""

from collections.abc import Callable

import anyio.to_thread
from fastapi import FastAPI
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.actions.service import Proposals
from app.auth import find_key
from app.config import Settings
from app.mcp_server.server import SessionFactory, build_server
from app.memory.embeddings import Embedder

PATH = "/mcp"


class ApiKeyGuard:
    """Refuses an MCP request without a valid, unrevoked LeadPilot API key (401)."""

    def __init__(self, app: ASGIApp, open_session: SessionFactory) -> None:
        self.app = app
        self.open_session = open_session

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not await anyio.to_thread.run_sync(self._allowed, scope):
            response = JSONResponse(
                {"detail": "a valid API key is required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _allowed(self, scope: Scope) -> bool:
        headers = Headers(scope=scope)
        authorization = headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        secret = token if scheme.lower() == "bearer" else headers.get("x-api-key")
        if not secret:
            return False
        with self.open_session() as session:
            return find_key(session, secret.strip()) is not None


def mount_mcp(
    app: FastAPI,
    settings: Settings,
    open_session: SessionFactory,
    embedder: Embedder | None,
    proposals: Callable[[], Proposals] | None = None,
) -> StreamableHTTPSessionManager:
    """Serve the MCP server on /mcp. The caller runs the returned manager for the app's life."""
    server = build_server(open_session, embedder, proposals)
    security = None  # the SDK's default: only localhost, against DNS rebinding
    if settings.mcp_allowed_hosts:
        security = TransportSecuritySettings(
            allowed_hosts=settings.mcp_allowed_hosts, allowed_origins=settings.cors_origins
        )
    endpoint: ASGIApp = server.streamable_http_app(
        streamable_http_path=PATH,
        # No session to keep between requests: any instance can answer any call, as on
        # Cloud Run, and every tool call is a plain request and response.
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
    if settings.require_api_key:
        endpoint = ApiKeyGuard(endpoint, open_session)
    # A route, not a mount: /mcp itself is the endpoint, and it goes through the API's
    # middleware (request IDs, body size and rate limits) like every other request.
    app.router.routes.append(Route(PATH, endpoint=endpoint, methods=["GET", "POST", "DELETE"]))
    return server.session_manager
