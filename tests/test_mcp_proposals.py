from contextlib import nullcontext

import pytest
from mcp import Client
from sqlalchemy import select

from app.mcp_server.server import build_server
from app.models import Task
from tests.crm_records import kibo

pytestmark = pytest.mark.anyio


@pytest.fixture
def crm(session):
    records = kibo(session)
    session.commit()
    return records


@pytest.fixture
def server(session, proposals):
    return build_server(lambda: nullcontext(session), proposals=lambda: proposals)


async def test_an_assistant_can_propose_but_nothing_is_written(server, session, crm):
    async with Client(server) as client:
        result = await client.call_tool(
            "propose_actions", {"deal_id": crm.deal.id, "goal": "Get the questionnaire back"}
        )

    proposal = result.structured_content
    assert not result.is_error
    assert (proposal["status"], proposal["trigger"]) == ("pending", "mcp")
    assert (proposal["contact_id"], proposal["deal_id"]) == (crm.contact.id, crm.deal.id)
    assert [t.title for t in session.scalars(select(Task))] == ["Send the pricing grid"]


async def test_the_pending_queue_is_readable(server, crm):
    async with Client(server) as client:
        await client.call_tool("propose_actions", {"contact_id": crm.contact.id})
        result = await client.call_tool("pending_proposals", {"contact_id": crm.contact.id})

    (pending,) = result.structured_content["result"]
    assert pending["contact_id"] == crm.contact.id


async def test_no_tool_can_approve_and_propose_is_not_destructive(server):
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}

    assert not any("approve" in name or "reject" in name for name in tools)
    hints = tools["propose_actions"].annotations
    assert (hints.read_only_hint, hints.destructive_hint) == (False, False)
    assert tools["pending_proposals"].annotations.read_only_hint is True


@pytest.mark.parametrize(
    ("arguments", "message"),
    [({}, "give a contact_id or a deal_id"), ({"deal_id": 999}, "deal 999 not found")],
)
async def test_a_bad_target_is_a_tool_error(server, crm, arguments, message):
    async with Client(server) as client:
        result = await client.call_tool("propose_actions", arguments)

    assert result.is_error
    assert message in result.content[0].text


async def test_a_deal_of_another_contact_is_refused(server, crm):
    async with Client(server) as client:
        result = await client.call_tool(
            "propose_actions", {"contact_id": crm.contact.id, "deal_id": crm.other_deal.id}
        )

    assert result.is_error


async def test_without_the_service_the_tools_are_not_offered(session):
    async with Client(build_server(lambda: nullcontext(session))) as client:
        names = {t.name for t in (await client.list_tools()).tools}

    assert "propose_actions" not in names
