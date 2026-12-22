import pytest

from app.models import WebhookDelivery

HOOK = {
    "url": "https://n8n.example.com/webhook/leadpilot",
    "events": ["contact.became_hot", "deal.won"],
    "description": "Hot leads to Slack",
}


def create(client, **changes):
    response = client.post("/webhooks", json={**HOOK, **changes})
    assert response.status_code == 201, response.text
    return response.json()


def test_creating_a_webhook_returns_its_secret_once(client):
    created = create(client)

    assert created["secret"].startswith("whsec_")
    assert created["active"] is True
    assert created["events"] == ["contact.became_hot", "deal.won"]
    again = client.get(f"/webhooks/{created['id']}").json()
    assert "secret" not in again
    assert again["url"] == HOOK["url"]


def test_each_webhook_gets_its_own_secret(client):
    assert create(client)["secret"] != create(client)["secret"]


def test_webhooks_are_listed_oldest_first_without_secrets(client):
    first, second = create(client), create(client, description="Won deals")

    page = client.get("/webhooks").json()

    assert [w["id"] for w in page["items"]] == [first["id"], second["id"]]
    assert all("secret" not in w for w in page["items"])


def test_duplicate_events_are_kept_once(client):
    created = create(client, events=["deal.won", "deal.won", "deal.lost"])

    assert created["events"] == ["deal.won", "deal.lost"]


@pytest.mark.parametrize(
    "events", [[], ["ping"], ["deal.exploded"]], ids=["none", "ping", "unknown"]
)
def test_events_must_be_known_and_subscribable(client, events):
    response = client.post("/webhooks", json={**HOOK, "events": events})

    assert response.status_code == 422


def test_an_unsafe_url_is_refused(client):
    response = client.post("/webhooks", json={**HOOK, "url": "http://169.254.169.254/latest"})

    assert response.status_code == 422
    assert "https" in response.json()["detail"]


def test_a_local_n8n_needs_private_urls_allowed(client_with):
    local = {**HOOK, "url": "http://localhost:5678/webhook/leadpilot"}

    assert client_with().post("/webhooks", json=local).status_code == 422
    allowed = client_with(WEBHOOK_ALLOW_PRIVATE_URLS="true")
    assert allowed.post("/webhooks", json=local).status_code == 201


def test_an_unknown_webhook_is_404(client):
    assert client.get("/webhooks/9").status_code == 404


def test_a_webhook_can_be_paused_and_edited(client):
    created = create(client)

    response = client.put(
        f"/webhooks/{created['id']}", json={**HOOK, "events": ["deal.lost"], "active": False}
    )

    assert response.status_code == 200
    assert response.json()["active"] is False
    assert response.json()["events"] == ["deal.lost"]


def test_editing_checks_the_url_again(client):
    created = create(client)

    response = client.put(f"/webhooks/{created['id']}", json={**HOOK, "url": "https://10.1.2.3/"})

    assert response.status_code == 422
    assert client.get(f"/webhooks/{created['id']}").json()["url"] == HOOK["url"]


def test_a_deleted_webhook_is_gone(client):
    created = create(client)

    assert client.delete(f"/webhooks/{created['id']}").status_code == 204
    assert client.get(f"/webhooks/{created['id']}").status_code == 404
    assert client.delete(f"/webhooks/{created['id']}").status_code == 404


def test_rotating_the_secret_shows_a_new_one(client):
    created = create(client)

    rotated = client.post(f"/webhooks/{created['id']}/rotate-secret")

    assert rotated.status_code == 200
    assert rotated.json()["secret"].startswith("whsec_")
    assert rotated.json()["secret"] != created["secret"]


def test_a_ping_is_queued_for_the_webhook(client):
    created = create(client)

    response = client.post(f"/webhooks/{created['id']}/ping")

    assert response.status_code == 202
    assert response.json()["event"] == "ping"
    assert response.json()["status"] == "pending"
    assert "payload" not in response.json()


def test_deliveries_are_listed_newest_first_and_filtered(client):
    created = create(client)
    first = client.post(f"/webhooks/{created['id']}/ping").json()
    second = client.post(f"/webhooks/{created['id']}/ping").json()

    listed = client.get(f"/webhooks/{created['id']}/deliveries").json()
    delivered = client.get(f"/webhooks/{created['id']}/deliveries", params={"status": "delivered"})

    assert [d["id"] for d in listed["items"]] == [second["id"], first["id"]]
    assert delivered.json()["total"] == 0
    assert client.get("/webhooks/9/deliveries").status_code == 404


def test_only_a_failed_delivery_can_be_retried(client, session):
    created = create(client)
    ping = client.post(f"/webhooks/{created['id']}/ping").json()

    assert client.post(f"/webhooks/deliveries/{ping['id']}/retry").status_code == 409

    delivery = session.get(WebhookDelivery, ping["id"])
    delivery.status, delivery.attempts = "failed", 6
    session.commit()
    retried = client.post(f"/webhooks/deliveries/{ping['id']}/retry")

    assert retried.status_code == 200
    assert (retried.json()["status"], retried.json()["attempts"]) == ("pending", 0)
    assert client.post("/webhooks/deliveries/99/retry").status_code == 404


def test_webhooks_can_be_turned_off(client_with):
    client = client_with(WEBHOOKS_ENABLED="false")

    assert client.post("/webhooks", json=HOOK).status_code == 404
    assert not any(p.startswith("/webhooks") for p in client.app.openapi()["paths"])
    assert client.get("/contacts").status_code == 200


def test_a_delivery_shows_the_event_it_carries(client):
    created = create(client)
    ping = client.post(f"/webhooks/{created['id']}/ping").json()

    detail = client.get(f"/webhooks/deliveries/{ping['id']}")

    assert detail.status_code == 200
    assert detail.json()["payload"]["type"] == "ping"
    assert detail.json()["payload"]["id"] == ping["event_id"]
    assert detail.json()["payload"]["data"] == {"webhook_id": created["id"]}
    assert client.get("/webhooks/deliveries/99").status_code == 404


def test_deliveries_can_be_filtered_by_event(client):
    created = create(client, events=["contact.created"])
    client.post(f"/webhooks/{created['id']}/ping")
    client.post("/contacts", json={"first_name": "A", "last_name": "B", "email": "a@example.com"})
    url = f"/webhooks/{created['id']}/deliveries"

    pings = client.get(url, params={"event": "ping"}).json()
    contacts = client.get(url, params={"event": "contact.created"}).json()

    assert [d["event"] for d in pings["items"]] == ["ping"]
    assert [d["event"] for d in contacts["items"]] == ["contact.created"]
    assert client.get(url, params={"event": "nope"}).status_code == 422


def test_the_event_types_are_listed(client):
    events = {e["type"]: e for e in client.get("/webhooks/events").json()}

    assert events["deal.won"] == {
        "type": "deal.won",
        "description": "A deal is won",
        "subscribable": True,
    }
    assert events["ping"]["subscribable"] is False
    assert len(events) == 11


def test_paused_webhooks_can_be_listed_apart(client):
    running = create(client)
    paused = create(client, active=False)

    def ids(**params):
        return [w["id"] for w in client.get("/webhooks", params=params).json()["items"]]

    assert ids(active="false") == [paused["id"]]
    assert ids(active="true") == [running["id"]]
    assert ids() == [running["id"], paused["id"]]
