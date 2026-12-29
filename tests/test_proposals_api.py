from datetime import timedelta

import pytest
from sqlalchemy import select

from app.auth import create_key
from app.models import AgentProposal, Task, utcnow
from tests.crm_records import kibo


@pytest.fixture
def crm(session):
    records = kibo(session)
    session.commit()
    return records


def propose(client, **body):
    response = client.post("/proposals", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def titles(session, crm):
    return sorted(
        t.title for t in session.scalars(select(Task).where(Task.contact_id == crm.contact.id))
    )


def test_a_proposal_for_a_deal_waits_for_review(client, crm):
    proposal = propose(client, deal_id=crm.deal.id, goal="Unblock the security review")

    assert proposal["status"] == "pending"
    assert (proposal["contact_id"], proposal["deal_id"]) == (crm.contact.id, crm.deal.id)
    assert proposal["goal"] == "Unblock the security review"
    assert [a["kind"] for a in proposal["actions"]] == ["create_task", "draft_email"]
    assert all(a["problem"] is None for a in proposal["actions"])
    assert proposal["model"] == "offline-rules"


def test_nothing_is_written_before_approval(client, session, crm):
    propose(client, contact_id=crm.contact.id)

    assert titles(session, crm) == ["Send the pricing grid"]


def test_approving_some_actions_carries_out_only_those(client, session, crm):
    proposal = propose(client, contact_id=crm.contact.id)

    response = client.post(f"/proposals/{proposal['id']}/approve", json={"actions": [0]})

    assert response.status_code == 200
    done = response.json()
    assert done["status"] == "executed" and done["decided_at"] is not None
    assert [(r["index"], r["status"]) for r in done["results"]] == [(0, "done")]
    assert titles(session, crm) == ["Follow up on Kibo rollout", "Send the pricing grid"]


def test_approving_twice_is_a_conflict(client, crm):
    proposal = propose(client, contact_id=crm.contact.id)
    url = f"/proposals/{proposal['id']}/approve"

    assert client.post(url, json={}).status_code == 200
    second = client.post(url, json={})

    assert second.status_code == 409
    assert second.json()["detail"] == f"proposal {proposal['id']} is executed"


def test_a_bad_choice_is_unprocessable(client, crm):
    proposal = propose(client, contact_id=crm.contact.id)

    response = client.post(f"/proposals/{proposal['id']}/approve", json={"actions": [9]})

    assert response.status_code == 422
    assert client.get(f"/proposals/{proposal['id']}").json()["status"] == "pending"


def test_rejecting_and_revising(client, crm):
    first = propose(client, contact_id=crm.contact.id)
    second = propose(client, contact_id=crm.contact.id, goal="second")

    rejected = client.post(f"/proposals/{first['id']}/reject", json={"feedback": "Not now"})
    revised = client.post(
        f"/proposals/{second['id']}/reject", json={"feedback": "Call her", "revise": True}
    )

    assert (rejected.json()["status"], rejected.json()["feedback"]) == ("rejected", "Not now")
    assert (revised.json()["status"], revised.json()["revisions"]) == ("pending", 1)


def test_an_expired_proposal_cannot_be_approved(client, session, crm):
    proposal = propose(client, contact_id=crm.contact.id)
    row = session.get(AgentProposal, proposal["id"])
    row.expires_at = utcnow() - timedelta(minutes=5)
    session.commit()

    response = client.post(f"/proposals/{proposal['id']}/approve", json={})

    assert response.status_code == 409
    assert client.get(f"/proposals/{proposal['id']}").json()["status"] == "expired"


def test_the_review_queue_lists_pending_proposals_newest_first(client, crm):
    old = propose(client, contact_id=crm.contact.id)
    new = propose(client, deal_id=crm.other_deal.id)
    client.post(f"/proposals/{old['id']}/reject", json={})

    queue = client.get("/proposals", params={"status": "pending"}).json()
    every = client.get("/proposals", params={"contact_id": crm.contact.id}).json()

    assert [p["id"] for p in queue["items"]] == [new["id"]]
    assert [p["id"] for p in every["items"]] == [old["id"]]


def test_the_scan_proposes_for_quiet_deals(client, crm):
    found = client.post("/proposals/scan").json()

    assert sorted(p["deal_id"] for p in found) == sorted([crm.deal.id, crm.other_deal.id])
    assert {p["trigger"] for p in found} == {"scan"}
    assert client.post("/proposals/scan").json() == []


@pytest.mark.parametrize(
    ("body", "status"),
    [({}, 422), ({"contact_id": 999}, 404), ({"deal_id": 999}, 404)],
)
def test_a_proposal_needs_an_existing_target(client, crm, body, status):
    assert client.post("/proposals", json=body).status_code == status


def test_a_deal_of_another_contact_is_refused(client, crm):
    response = client.post(
        "/proposals", json={"contact_id": crm.contact.id, "deal_id": crm.other_deal.id}
    )

    assert response.status_code == 422


def test_a_read_only_key_can_see_proposals_but_not_decide(client_with, session, crm):
    locked = client_with(REQUIRE_API_KEY="true")
    full = {"Authorization": f"Bearer {create_key(session, 'sales').secret}"}
    read = {"Authorization": f"Bearer {create_key(session, 'dashboard', scope='read').secret}"}
    proposal = locked.post("/proposals", json={"contact_id": crm.contact.id}, headers=full).json()

    assert locked.get("/proposals", headers=read).status_code == 200
    refused = locked.post(f"/proposals/{proposal['id']}/approve", json={}, headers=read)
    assert refused.status_code == 403
    assert locked.get(f"/proposals/{proposal['id']}", headers=read).json()["status"] == "pending"
