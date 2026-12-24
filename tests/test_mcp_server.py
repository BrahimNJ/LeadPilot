"""The MCP server, through the SDK's own client, connected in memory."""

from contextlib import nullcontext

import pytest
from mcp import Client

from app import __version__
from app.mcp_server.server import build_server
from app.models import Activity, Company, Contact, Deal, Task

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


@pytest.fixture
def crm(session):
    helio = Company(name="Helio", industry="Energy")
    ines = Contact(
        first_name="Ines",
        last_name="Moreau",
        email="ines@helio.io",
        phone="+33 6",
        role="CTO",
        company=helio,
        score=82,
        score_details={"temperature": "hot"},
    )
    orbit = Contact(first_name="Olga", last_name="Ri", email="olga@orbit.io")
    deal = Deal(title="Helio pilot", amount=8000, stage="proposal", contact=ines)
    session.add_all(
        [
            ines,
            orbit,
            deal,
            Activity(
                contact=ines,
                kind="email",
                subject="Security review",
                body="Their CISO wants the SOC 2 report.",
            ),
            Activity(
                contact=orbit,
                kind="note",
                subject="Security review stalled",
                body="SOC 2 questions unanswered, we lost it.",
            ),
            Deal(title="Orbit rollout", amount=12000, stage="lost", contact=orbit),
            Task(contact=ines, title="Send the SOC 2 report"),
        ]
    )
    session.commit()
    return {"ines": ines, "orbit": orbit, "deal": deal}


async def call(server, tool, **arguments):
    async with Client(server) as client:
        return await client.call_tool(tool, arguments)


async def test_search_returns_structured_passages(server, crm):
    result = await call(server, "search_crm", query="SOC 2 report", contact_id=crm["ines"].id)

    assert not result.is_error
    data = result.structured_content
    assert data["method"] == "words"
    (passage,) = data["passages"]
    assert passage["source"].startswith("activity:")
    assert passage["text"] == "Security review\nTheir CISO wants the SOC 2 report."


async def test_a_search_with_a_bad_limit_is_refused(server, crm):
    result = await call(server, "search_crm", query="SOC 2", limit=500)

    assert result.is_error
