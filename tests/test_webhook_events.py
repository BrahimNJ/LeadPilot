"""The CRM queues the right events, with the data a workflow needs."""

import pytest
from sqlalchemy import select

from app.ai.offline import OfflineCopilot
from app.ai.schemas import LeadScore, ScoreResult
from app.models import WebhookDelivery
from app.routers.copilot import get_copilot

ALL_EVENTS = [
    "contact.created",
    "contact.scored",
    "contact.became_hot",
    "deal.created",
    "deal.stage_changed",
    "deal.won",
    "deal.lost",
    "task.created",
    "task.completed",
    "lead.received",
]


@pytest.fixture
def events(client, session):
    """Subscribe to everything, then read back what was queued, oldest first."""
    response = client.post(
        "/webhooks", json={"url": "https://n8n.example.com/hook", "events": ALL_EVENTS}
    )
    assert response.status_code == 201

    def queued(type_=None):
        query = select(WebhookDelivery).order_by(WebhookDelivery.id)
        payloads = [d.payload for d in session.scalars(query)]
        return [p for p in payloads if type_ is None or p["type"] == type_]

    return queued


def new_contact(client, email="sarah@example.com"):
    body = {"first_name": "Sarah", "last_name": "Klein", "email": email, "role": "CTO"}
    return client.post("/contacts", json=body).json()


def test_a_new_contact_is_published(client, events):
    contact = new_contact(client)

    [event] = events()
    assert event["type"] == "contact.created"
    assert event["data"]["contact"]["id"] == contact["id"]
    assert event["data"]["contact"]["email"] == "sarah@example.com"
    assert set(event) == {"id", "type", "created_at", "data"}


def test_a_duplicate_contact_publishes_nothing(client, events):
    new_contact(client)

    assert (
        client.post(
            "/contacts", json={"first_name": "S", "last_name": "K", "email": "sarah@example.com"}
        ).status_code
        == 409
    )
    assert len(events("contact.created")) == 1


def test_a_deal_publishes_its_creation_and_each_move(client, events):
    contact = new_contact(client)
    deal = client.post(
        "/deals", json={"title": "Pilot", "amount": 15000, "contact_id": contact["id"]}
    ).json()

    client.post(f"/deals/{deal['id']}/stage", json={"stage": "qualified"})

    assert events("deal.created")[0]["data"]["deal"]["id"] == deal["id"]
    [moved] = events("deal.stage_changed")
    assert moved["data"]["previous_stage"] == "lead"
    assert moved["data"]["deal"]["stage"] == "qualified"
    assert events("deal.won") == []


@pytest.mark.parametrize("outcome", ["won", "lost"])
def test_closing_a_deal_publishes_its_outcome(client, events, outcome):
    contact = new_contact(client)
    deal = client.post(
        "/deals", json={"title": "Pilot", "amount": 15000, "contact_id": contact["id"]}
    ).json()

    client.post(f"/deals/{deal['id']}/stage", json={"stage": "negotiation"})

    client.post(f"/deals/{deal['id']}/stage", json={"stage": outcome})

    [closed] = events(f"deal.{outcome}")
    assert closed["data"]["previous_stage"] == "negotiation"
    assert closed["data"]["deal"]["closed_at"] is not None
    assert len(events("deal.stage_changed")) == 2


def test_a_refused_move_publishes_nothing(client, events):
    contact = new_contact(client)
    deal = client.post(
        "/deals", json={"title": "Pilot", "amount": 15000, "contact_id": contact["id"]}
    ).json()
    client.post(f"/deals/{deal['id']}/stage", json={"stage": "proposal"})

    assert client.post(f"/deals/{deal['id']}/stage", json={"stage": "won"}).status_code == 422
    assert len(events("deal.stage_changed")) == 1


class ScriptedCopilot(OfflineCopilot):
    """Offline for everything but the score, which follows a script."""

    def __init__(self, *scores):
        self.scores = list(scores)

    def score_lead(self, ctx):
        score, temperature = self.scores.pop(0)
        lead = LeadScore(score=score, temperature=temperature, reasons=["r"], risks=[])
        return ScoreResult(lead=lead, model="scripted")


def test_every_score_is_published_and_a_lead_turning_hot_once(client, events):
    contact = new_contact(client)
    client.app.dependency_overrides[get_copilot] = lambda: copilot
    copilot = ScriptedCopilot((55, "warm"), (82, "hot"), (88, "hot"))

    for _ in range(3):
        assert client.post(f"/contacts/{contact['id']}/score").status_code == 200

    scored = events("contact.scored")
    assert [e["data"]["lead"]["score"] for e in scored] == [55, 82, 88]
    assert [e["data"]["previous_score"] for e in scored] == [None, 55, 82]
    [hot] = events("contact.became_hot")
    assert hot["data"]["lead"]["score"] == 82
    assert hot["data"]["contact"]["email"] == "sarah@example.com"


def test_tasks_publish_their_creation_and_first_completion(client, events):
    contact = new_contact(client)
    task = client.post(
        f"/contacts/{contact['id']}/tasks", json={"title": "Send the questionnaire"}
    ).json()

    client.post(f"/tasks/{task['id']}/complete")
    client.post(f"/tasks/{task['id']}/complete")

    assert events("task.created")[0]["data"]["task"]["title"] == "Send the questionnaire"
    [done] = events("task.completed")
    assert done["data"]["task"]["status"] == "done"
