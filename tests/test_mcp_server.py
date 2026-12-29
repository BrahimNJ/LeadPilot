"""The MCP server, through the SDK's own client, connected in memory."""

import json
import os
import sys
from contextlib import nullcontext

import pytest
from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError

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
    assert "These tools only read." in instructions
    assert "No tool approves one." in instructions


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


async def test_get_contact_gives_the_current_state_without_contact_details(server, crm):
    result = await call(server, "get_contact", contact_id=crm["ines"].id)

    data = result.structured_content
    assert data["name"] == "Ines Moreau"
    assert data["company"] == {"name": "Helio", "industry": "Energy"}
    assert (data["lead_score"], data["temperature"]) == (82, "hot")
    assert [d["title"] for d in data["deals"]] == ["Helio pilot"]
    assert data["open_tasks"][0]["title"] == "Send the SOC 2 report"
    # The email address and the phone number never leave the CRM.
    assert "ines@helio.io" not in str(result) and "+33 6" not in str(result)


async def test_an_unknown_contact_is_a_tool_error(server, crm):
    result = await call(server, "get_contact", contact_id=999)

    assert result.is_error
    assert "No contact with id 999" in result.content[0].text


async def test_list_deals_filters_by_stage(server, crm):
    result = await call(server, "list_deals", stage="lost")

    assert [d["title"] for d in result.structured_content["result"]] == ["Orbit rollout"]


async def test_list_deals_refuses_a_stage_that_does_not_exist(server, crm):
    assert (await call(server, "list_deals", stage="maybe")).is_error


async def test_similar_deals_come_with_their_evidence(server, crm):
    result = await call(server, "similar_deals", deal_id=crm["deal"].id)

    (lost,) = result.structured_content["result"]
    assert (lost["title"], lost["stage"]) == ("Orbit rollout", "lost")
    assert {"soc", "security"} <= set(lost["shared_terms"])
    assert "stalled" in lost["evidence"][0]["title"]


async def test_similar_deals_of_an_unknown_deal_is_a_tool_error(server, crm):
    result = await call(server, "similar_deals", deal_id=999)

    assert result.is_error and "No deal with id 999" in result.content[0].text


async def test_pipeline_summary(server, crm):
    data = (await call(server, "pipeline_summary")).structured_content

    assert (data["open_deals"], data["open_pipeline_amount"]) == (1, 8000)
    assert (data["won_deals"], data["lost_deals"], data["win_rate"]) == (0, 1, 0.0)
    assert data["open_tasks"] == 1


async def test_every_tool_says_it_only_reads(server):
    async with Client(server) as client:
        tools = (await client.list_tools()).tools

    assert {t.name for t in tools} == {
        "search_crm",
        "get_contact",
        "list_deals",
        "similar_deals",
        "pipeline_summary",
    }
    for tool in tools:
        hints = tool.annotations
        assert hints.read_only_hint is True, tool.name
        assert hints.destructive_hint is False, tool.name
        assert tool.description, tool.name
        assert tool.output_schema, tool.name  # structured results, not free text


async def read(server, uri):
    async with Client(server) as client:
        return await client.read_resource(uri)


async def test_the_pipeline_is_a_json_resource(server, crm):
    (content,) = (await read(server, "leadpilot://pipeline")).contents

    assert content.mime_type == "application/json"
    assert json.loads(content.text)["open_deals"] == 1


async def test_each_contact_is_a_resource_without_their_contact_details(server, crm):
    (content,) = (await read(server, f"leadpilot://contacts/{crm['ines'].id}")).contents

    assert "Contact: Ines Moreau, CTO" in content.text
    assert "Security review" in content.text
    assert "ines@helio.io" not in content.text and "+33 6" not in content.text


async def test_an_unknown_contact_resource_is_not_found(server, crm):
    async with Client(server) as client:
        with pytest.raises(MCPError, match="No contact with id 999"):
            await client.read_resource("leadpilot://contacts/999")


async def test_prompts_guide_the_assistant_through_the_tools(server):
    async with Client(server) as client:
        names = {p.name for p in (await client.list_prompts()).prompts}
        meeting = await client.get_prompt("prepare_meeting", {"contact_id": "7"})
        review = await client.get_prompt("pipeline_review")

    assert names == {"prepare_meeting", "pipeline_review"}
    text = meeting.messages[0].content.text
    assert "contact 7" in text and "similar_deals" in text
    assert "pipeline_summary" in review.messages[0].content.text


async def test_the_stdio_server_runs_as_a_process(tmp_path):
    # What Claude Desktop does: start `python -m app.mcp_server` and talk over stdio.
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        env={**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path / 'crm.db'}"},
    )
    async with Client(params) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        summary = await client.call_tool("pipeline_summary", {})

    assert "search_crm" in names
    assert summary.structured_content["open_deals"] == 0


def test_building_the_server_leaves_the_app_logging_alone(session):
    import logging

    before = list(logging.getLogger().handlers)
    build_server(lambda: nullcontext(session))

    assert logging.getLogger().handlers == before
