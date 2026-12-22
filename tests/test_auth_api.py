import re
from datetime import UTC, timedelta

import pytest

from app.auth import create_key, revoke_key
from app.models import ApiKey
from app.routers import security


@pytest.fixture
def locked(client_with):
    return client_with(REQUIRE_API_KEY="true")


def test_keys_are_not_required_by_default(client):
    assert client.get("/contacts").status_code == 200


def test_a_request_without_a_key_is_refused(locked):
    response = locked.get("/contacts")

    assert response.status_code == 401
    assert response.json() == {"detail": "a valid API key is required"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_a_bearer_key_is_accepted(locked, session):
    key = create_key(session, "n8n").secret

    response = locked.get("/contacts", headers={"Authorization": f"Bearer {key}"})

    assert response.status_code == 200


def test_an_x_api_key_header_is_accepted(locked, session):
    key = create_key(session, "n8n").secret

    assert locked.get("/deals", headers={"X-API-Key": key}).status_code == 200


def test_an_unknown_key_is_refused(locked, session):
    create_key(session, "n8n")

    response = locked.get("/contacts", headers={"Authorization": "Bearer lp_guessed"})

    assert response.status_code == 401


def test_a_revoked_key_is_refused(locked, session):
    new = create_key(session, "old laptop")
    revoke_key(session, new.record.id)

    assert locked.get("/contacts", headers={"X-API-Key": new.secret}).status_code == 401


def test_health_stays_open_for_uptime_checks(locked):
    assert locked.get("/health").status_code == 200


def test_every_route_but_health_is_protected(locked):
    # From the OpenAPI document: `app.routes` nests the included routers, so walking it
    # would quietly check nothing.
    paths = locked.app.openapi()["paths"]
    checked = 0
    for path, operations in paths.items():
        if path == "/health":
            continue
        for method in operations:
            response = locked.request(method.upper(), re.sub(r"\{\w+\}", "1", path))
            assert response.status_code == 401, f"{method.upper()} {path} is open"
            checked += 1

    assert checked > 40


def test_the_docs_offer_both_ways_to_send_a_key(locked):
    schemes = locked.get("/openapi.json").json()["components"]["securitySchemes"]

    assert schemes["HTTPBearer"]["scheme"] == "bearer"
    assert schemes["APIKeyHeader"]["name"] == "X-API-Key"


def test_a_key_records_when_it_was_last_used(locked, session, monkeypatch):
    new = create_key(session, "n8n")
    assert new.record.last_used_at is None

    locked.get("/contacts", headers={"X-API-Key": new.secret})
    first = session.get(ApiKey, new.record.id).last_used_at

    locked.get("/contacts", headers={"X-API-Key": new.secret})
    assert session.get(ApiKey, new.record.id).last_used_at == first

    later = first.replace(tzinfo=UTC) + timedelta(minutes=2)
    monkeypatch.setattr(security, "utcnow", lambda: later)
    locked.get("/contacts", headers={"X-API-Key": new.secret})
    assert session.get(ApiKey, new.record.id).last_used_at.replace(tzinfo=UTC) == later


def test_an_open_app_does_not_ask_for_a_key_in_its_docs(client):
    components = client.get("/openapi.json").json().get("components", {})

    assert "securitySchemes" not in components


def test_a_read_only_key_can_read(locked, session):
    key = create_key(session, "dashboard", scope="read").secret

    for path in ("/contacts", "/deals/pipeline", "/stats", "/contacts/export"):
        assert locked.get(path, headers={"X-API-Key": key}).status_code == 200, path


def test_a_read_only_key_cannot_change_anything(locked, session):
    key = create_key(session, "dashboard", scope="read").secret
    headers = {"X-API-Key": key}

    created = locked.post("/companies", json={"name": "Kibo"}, headers=headers)

    assert created.status_code == 403
    assert created.json() == {"detail": "this API key is read-only"}
    assert locked.delete("/companies/1", headers=headers).status_code == 403
    assert locked.post("/contacts/1/score", headers=headers).status_code == 403
    assert locked.get("/companies", headers=headers).json()["total"] == 0


def test_every_write_is_refused_to_a_read_only_key(locked, session):
    key = create_key(session, "dashboard", scope="read").secret
    checked = 0
    for path, operations in locked.app.openapi()["paths"].items():
        for method in operations:
            if method in ("get", "head") or path == "/health":
                continue
            url = re.sub(r"\{\w+\}", "1", path)
            response = locked.request(method.upper(), url, headers={"X-API-Key": key})
            assert response.status_code == 403, f"{method.upper()} {path}"
            checked += 1

    assert checked > 20
