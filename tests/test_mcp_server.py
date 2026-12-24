"""The MCP server, through the SDK's own client, connected in memory."""

from contextlib import nullcontext

import pytest
from mcp import Client

from app import __version__
from app.mcp_server.server import build_server

pytestmark = pytest.mark.anyio


@pytest.fixture
def server(session):
    # The test's session, left open after each call, so the test can look at the data.
    return build_server(lambda: nullcontext(session))


async def test_the_server_introduces_itself(server):
    async with Client(server) as client:
        info = client.server_info
        instructions = client.instructions

    assert (info.name, info.version) == ("leadpilot", __version__)
    assert "Every tool only reads." in instructions
