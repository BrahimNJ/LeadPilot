from sqlalchemy.exc import OperationalError

from app import __version__
from app.db import get_session


def test_health_reports_version_and_database(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": __version__,
        "database": "ok",
        "webhooks_pending": 0,
    }


def test_health_counts_the_pending_webhook_deliveries(client):
    hook = client.post(
        "/webhooks", json={"url": "https://n8n.example.com/hook", "events": ["deal.won"]}
    ).json()
    client.post(f"/webhooks/{hook['id']}/ping")
    client.post(f"/webhooks/{hook['id']}/ping")

    assert client.get("/health").json()["webhooks_pending"] == 2


def test_root_redirects_to_the_docs(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/docs"
    assert "/" not in client.get("/openapi.json").json()["paths"]


def test_an_unreachable_database_reports_no_backlog(client):
    class Down:
        def execute(self, *_):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    client.app.dependency_overrides[get_session] = Down

    body = client.get("/health").json()

    assert (body["status"], body["database"], body["webhooks_pending"]) == (
        "degraded",
        "unreachable",
        None,
    )
