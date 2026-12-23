import pytest

from app.ai.copilot import CopilotUnavailable
from app.memory.agent import Answer, Citation, ToolCall
from app.routers.memory import get_agent


@pytest.fixture
def crm(client):
    def contact(email, company):
        return client.post(
            "/contacts",
            json={"first_name": "Buyer", "last_name": company, "email": email},
        ).json()

    helio, orbit = contact("b@helio.io", "Helio"), contact("b@orbit.io", "Orbit")
    client.post(
        f"/contacts/{helio['id']}/activities",
        json={
            "kind": "email",
            "subject": "Security review",
            "body": "Their CISO wants the SOC 2 report before signing.",
        },
    )
    client.post(
        f"/contacts/{orbit['id']}/activities",
        json={
            "kind": "note",
            "subject": "Security review stalled",
            "body": "SOC 2 questionnaire unanswered for weeks, deal lost.",
        },
    )
    open_deal = client.post(
        "/deals", json={"title": "Helio pilot", "amount": 8000, "contact_id": helio["id"]}
    ).json()
    lost = client.post(
        "/deals", json={"title": "Orbit rollout", "amount": 12000, "contact_id": orbit["id"]}
    ).json()
    assert client.post(f"/deals/{lost['id']}/stage", json={"stage": "lost"}).status_code == 200
    return {"helio": helio, "orbit": orbit, "deal": open_deal, "lost": lost}


def test_search_finds_the_records_that_answer(client, crm):
    body = client.get("/memory/search", params={"q": "what does the CISO need?"}).json()

    assert body["method"] == "words"
    first = body["passages"][0]
    assert first["contact_id"] == crm["helio"]["id"]
    assert first["source"].startswith("activity:")
    assert "SOC 2 report" in first["text"]


def test_search_can_stay_on_one_contact(client, crm):
    body = client.get(
        "/memory/search", params={"q": "SOC 2", "contact_id": crm["orbit"]["id"]}
    ).json()

    assert {p["contact_id"] for p in body["passages"]} == {crm["orbit"]["id"]}


def test_ask_without_a_key_returns_the_best_records(client, crm):
    body = client.post("/ask", json={"question": "Why was the Orbit deal lost?"}).json()

    assert body["mode"] == "offline"
    assert body["answer"] is None
    assert "ANTHROPIC_API_KEY" in body["note"]
    assert any("stalled" in p["title"] for p in body["passages"])


def test_ask_about_an_unknown_contact_or_deal_is_404(client, crm):
    assert client.post("/ask", json={"question": "Hmm?", "contact_id": 999}).status_code == 404
    assert client.post("/ask", json={"question": "Hmm?", "deal_id": 999}).status_code == 404


class FakeAgent:
    model = "claude-opus-5-5"

    def __init__(self, error=None):
        self.error = error
        self.asked = []

    def ask(self, session, question, contact_id=None, deal_id=None, embedder=None):
        self.asked.append((question, contact_id, deal_id))
        if self.error:
            raise self.error
        return Answer(
            text="The CISO wants the SOC 2 report.[1]",
            citations=[Citation(1, "activity:1", "Security review", "wants the SOC 2 report")],
            tool_calls=[ToolCall("search_crm", {"query": "SOC 2"}, False)],
            turns=2,
            model=self.model,
        )


def test_ask_with_the_agent_returns_a_cited_answer(client, crm):
    agent = FakeAgent()
    client.app.dependency_overrides[get_agent] = lambda: agent

    body = client.post(
        "/ask", json={"question": "What blocks Helio?", "deal_id": crm["deal"]["id"]}
    ).json()

    assert body["mode"] == "agent"
    assert body["answer"] == "The CISO wants the SOC 2 report.[1]"
    assert body["citations"][0]["source"] == "activity:1"
    assert body["tool_calls"] == [
        {"name": "search_crm", "input": {"query": "SOC 2"}, "is_error": False}
    ]
    assert agent.asked == [("What blocks Helio?", None, crm["deal"]["id"])]


def test_an_agent_failure_is_a_503(client, crm):
    client.app.dependency_overrides[get_agent] = lambda: FakeAgent(CopilotUnavailable("down"))

    response = client.post("/ask", json={"question": "Anything?"})

    assert response.status_code == 503
    assert response.json()["detail"] == "down"


def test_similar_deals_show_what_happened_to_deals_like_this_one(client, crm):
    body = client.get(f"/deals/{crm['deal']['id']}/similar").json()

    assert (body["won"], body["lost"]) == (0, 1)
    (lost,) = body["similar"]
    assert lost["deal_id"] == crm["lost"]["id"]
    assert {"soc", "security"} <= set(lost["shared_terms"])
    assert "stalled" in lost["evidence"][0]["title"]


def test_similar_deals_of_an_unknown_deal_is_404(client):
    assert client.get("/deals/999/similar").status_code == 404


def test_reindex_reports_what_changed(client, crm):
    first = client.post("/memory/reindex").json()
    second = client.post("/memory/reindex").json()

    assert first["added"] == 4  # two activities, two deals
    assert second == {
        "added": 0,
        "updated": 0,
        "removed": 0,
        "embedded": 0,
        "embedding_error": None,
    }
