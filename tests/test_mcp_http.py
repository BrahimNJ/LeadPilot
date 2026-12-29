"""/mcp: the MCP server over Streamable HTTP, as a remote client reaches it."""

import pytest
from fastapi.testclient import TestClient

from app.auth import create_key, revoke_key
from app.db import get_session
from app.main import create_app
from app.models import Activity, Contact

HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture
def mcp_client(session, monkeypatch):
    """A client for an app built with these settings, its lifespan running (it starts /mcp)."""
    from app.config import get_settings

    opened = []

    def build(**env):
        env.setdefault("MCP_ALLOWED_HOSTS", '["testserver"]')
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        try:
            app = create_app()
        finally:
            get_settings.cache_clear()
        app.dependency_overrides[get_session] = lambda: session
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        return client

    yield build
    for client in opened:
        client.__exit__(None, None, None)


def rpc(client, method, params=None, **headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", headers=HEADERS | headers, json=body)


def test_a_remote_client_lists_the_tools(mcp_client):
    response = rpc(mcp_client(), "tools/list")

    assert response.status_code == 200
    names = {t["name"] for t in response.json()["result"]["tools"]}
    assert names == {
        "search_crm",
        "get_contact",
        "list_deals",
        "similar_deals",
        "pipeline_summary",
        "propose_actions",
        "pending_proposals",
    }


def test_a_tool_call_reads_the_same_database_as_the_api(mcp_client, session):
    client = mcp_client()
    contact = Contact(first_name="Ines", last_name="Moreau", email="ines@helio.io")
    session.add_all([contact, Activity(contact=contact, kind="call", subject="Pricing objection")])
    session.commit()

    response = rpc(client, "tools/call", {"name": "search_crm", "arguments": {"query": "pricing"}})

    passages = response.json()["result"]["structuredContent"]["passages"]
    assert "Pricing objection" in passages[0]["title"]


def test_mcp_needs_an_api_key_when_keys_are_on(mcp_client, session):
    client = mcp_client(REQUIRE_API_KEY="true")

    missing = rpc(client, "tools/list")
    wrong = rpc(client, "tools/list", authorization="Bearer lp_wrong")

    assert missing.status_code == wrong.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("scope", ["full", "read"])
def test_any_valid_key_opens_mcp_since_every_tool_only_reads(mcp_client, session, scope):
    client = mcp_client(REQUIRE_API_KEY="true")
    secret = create_key(session, "claude-desktop", scope).secret

    by_bearer = rpc(client, "tools/list", authorization=f"Bearer {secret}")
    by_header = rpc(client, "tools/list", **{"x-api-key": secret})

    assert by_bearer.status_code == by_header.status_code == 200


def test_a_revoked_key_is_refused(mcp_client, session):
    client = mcp_client(REQUIRE_API_KEY="true")
    new = create_key(session, "old laptop")
    revoke_key(session, new.record.id)

    assert rpc(client, "tools/list", authorization=f"Bearer {new.secret}").status_code == 401


def test_an_unlisted_host_is_refused(mcp_client):
    # Against DNS rebinding: a page on another site must not reach a local server.
    client = mcp_client(MCP_ALLOWED_HOSTS='["leadpilot.example.com"]')

    assert rpc(client, "tools/list").status_code in (400, 421)


def test_mcp_can_be_turned_off(mcp_client):
    assert rpc(mcp_client(MCP_HTTP_ENABLED="false"), "tools/list").status_code == 404
