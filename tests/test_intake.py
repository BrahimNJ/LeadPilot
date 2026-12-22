from sqlalchemy import select

from app.models import WebhookDelivery

LEAD = {
    "first_name": "Ines",
    "last_name": "Garcia",
    "email": "ines@brightwave.example.org",
    "role": "Founder",
    "message": "We need a CRM for 12 people, can we talk next week?",
    "source": "website",
}


def test_a_new_lead_becomes_a_contact_with_its_message(client):
    response = client.post("/intake/leads", json=LEAD)

    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["contact"]["email"] == LEAD["email"]
    timeline = client.get(f"/contacts/{body['contact']['id']}/activities").json()["items"]
    assert [(a["id"], a["kind"], a["subject"]) for a in timeline] == [
        (body["activity_id"], "note", "Inbound lead (website)")
    ]
    assert timeline[0]["body"] == LEAD["message"]


def test_a_known_email_adds_to_the_existing_contact(client):
    first = client.post("/intake/leads", json=LEAD).json()

    again = client.post(
        "/intake/leads", json={**LEAD, "email": LEAD["email"].upper(), "message": "Any news?"}
    )

    assert again.status_code == 200
    assert again.json()["created"] is False
    assert again.json()["contact"]["id"] == first["contact"]["id"]
    assert client.get("/contacts").json()["total"] == 1
    timeline = client.get(f"/contacts/{first['contact']['id']}/activities").json()
    assert timeline["total"] == 2


def test_a_lead_without_a_message_adds_no_note(client):
    body = client.post("/intake/leads", json={**LEAD, "message": "  "}).json()

    assert body["activity_id"] is None


def test_a_lead_is_published_for_workflows(client, session):
    client.post(
        "/webhooks",
        json={
            "url": "https://n8n.example.com/hook",
            "events": ["lead.received", "contact.created"],
        },
    )

    client.post("/intake/leads", json=LEAD)
    client.post("/intake/leads", json=LEAD)

    events = [d.payload for d in session.scalars(select(WebhookDelivery).order_by("id"))]
    assert [e["type"] for e in events] == ["contact.created", "lead.received", "lead.received"]
    assert [e["data"]["created"] for e in events[1:]] == [True, False]
    assert events[1]["data"]["source"] == "website"
    assert events[1]["data"]["message"] == LEAD["message"]


def test_an_invalid_lead_is_refused(client):
    assert client.post("/intake/leads", json={**LEAD, "email": "nope"}).status_code == 422
    assert client.post("/intake/leads", json={**LEAD, "source": ""}).status_code == 422


def test_a_known_contact_is_completed_but_never_overwritten(client):
    existing = client.post(
        "/contacts",
        json={"first_name": "Ines", "last_name": "Garcia", "email": LEAD["email"], "role": "CEO"},
    ).json()

    client.post(
        "/intake/leads",
        json={**LEAD, "first_name": "Mallory", "role": "Intern", "phone": "+33 6 12 34 56 78"},
    )

    contact = client.get(f"/contacts/{existing['id']}").json()
    assert (contact["first_name"], contact["role"]) == ("Ines", "CEO")
    assert contact["phone"] == "+33 6 12 34 56 78"


def test_a_lead_is_linked_to_the_company_with_its_domain(client):
    company = client.post(
        "/companies", json={"name": "Brightwave Studio", "domain": "brightwave.example.org"}
    ).json()

    body = client.post(
        "/intake/leads", json={**LEAD, "company_domain": "WWW.Brightwave.example.org"}
    ).json()

    assert body["contact"]["company_id"] == company["id"]
    assert client.get("/companies").json()["total"] == 1


def test_an_unknown_company_is_created(client):
    body = client.post(
        "/intake/leads",
        json={
            **LEAD,
            "company_name": "Brightwave Studio",
            "company_domain": "brightwave.example.org",
        },
    ).json()

    company = client.get(f"/companies/{body['contact']['company_id']}").json()
    assert (company["name"], company["domain"]) == ("Brightwave Studio", "brightwave.example.org")


def test_a_company_name_alone_matches_case_insensitively(client):
    company = client.post("/companies", json={"name": "Brightwave Studio"}).json()

    body = client.post("/intake/leads", json={**LEAD, "company_name": "brightwave studio"}).json()

    assert body["contact"]["company_id"] == company["id"]


def test_a_known_contact_keeps_its_company(client):
    mine = client.post("/companies", json={"name": "Mine"}).json()
    client.post(
        "/contacts",
        json={
            "first_name": "I",
            "last_name": "G",
            "email": LEAD["email"],
            "company_id": mine["id"],
        },
    )

    body = client.post("/intake/leads", json={**LEAD, "company_name": "Someone else"}).json()

    assert body["contact"]["company_id"] == mine["id"]
    assert client.get("/companies").json()["total"] == 1


def test_a_retried_request_with_the_same_key_changes_nothing(client, session):
    client.post(
        "/webhooks", json={"url": "https://n8n.example.com/hook", "events": ["lead.received"]}
    )
    headers = {"Idempotency-Key": "typeform:resp_8f2k"}

    first = client.post("/intake/leads", json=LEAD, headers=headers)
    retry = client.post("/intake/leads", json=LEAD, headers=headers)

    assert retry.status_code == first.status_code == 201
    # Same answer; only the time format may differ, as SQLite returns naive datetimes.
    for field in ("created", "activity_id"):
        assert retry.json()[field] == first.json()[field]
    assert retry.json()["contact"]["id"] == first.json()["contact"]["id"]
    assert retry.headers["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in first.headers
    contact_id = first.json()["contact"]["id"]
    assert client.get(f"/contacts/{contact_id}/activities").json()["total"] == 1
    assert session.query(WebhookDelivery).count() == 1


def test_a_new_key_is_a_new_lead(client):
    client.post("/intake/leads", json=LEAD, headers={"Idempotency-Key": "a"})

    second = client.post("/intake/leads", json=LEAD, headers={"Idempotency-Key": "b"})

    assert (second.status_code, second.json()["created"]) == (200, False)
    contact_id = second.json()["contact"]["id"]
    assert client.get(f"/contacts/{contact_id}/activities").json()["total"] == 2


def test_an_unsafe_key_is_refused(client):
    response = client.post("/intake/leads", json=LEAD, headers={"Idempotency-Key": "x" * 101})

    assert response.status_code == 422


def test_a_bot_filling_the_honeypot_stores_nothing(client, session):
    client.post(
        "/webhooks", json={"url": "https://n8n.example.com/hook", "events": ["lead.received"]}
    )

    response = client.post("/intake/leads", json={**LEAD, "website": "http://spam.example"})

    assert response.status_code == 202
    assert response.content == b""
    assert client.get("/contacts").json()["total"] == 0
    assert session.query(WebhookDelivery).count() == 0
