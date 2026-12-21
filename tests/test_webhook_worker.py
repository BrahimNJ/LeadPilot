import asyncio

import httpx
from fastapi.testclient import TestClient

import app.main
from app.config import get_settings
from app.main import create_app
from app.routers.webhooks import get_http_client
from app.webhooks import worker
from app.webhooks.dispatcher import DispatchReport


def test_dispatch_now_sends_what_is_due(client_with):
    # Private URLs allowed only so the test doesn't resolve the host name for real.
    client = client_with(WEBHOOK_ALLOW_PRIVATE_URLS="true")
    seen = []
    transport = httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(200))
    client.app.dependency_overrides[get_http_client] = lambda: httpx.Client(transport=transport)
    hook = client.post(
        "/webhooks", json={"url": "https://n8n.example.com/hook", "events": ["deal.won"]}
    ).json()
    client.post(f"/webhooks/{hook['id']}/ping")

    report = client.post("/webhooks/dispatch")

    assert report.json() == {"delivered": 1, "retrying": 0, "failed": 0}
    assert seen[0].headers["X-LeadPilot-Event"] == "ping"
    deliveries = client.get(f"/webhooks/{hook['id']}/deliveries").json()["items"]
    assert deliveries[0]["status"] == "delivered"


def test_the_loop_keeps_going_after_an_error(monkeypatch):
    runs = []

    def dispatch_once(open_session, allow_private):
        runs.append(allow_private)
        if len(runs) == 1:
            raise RuntimeError("database restarting")
        return DispatchReport(delivered=1)

    monkeypatch.setattr(worker, "dispatch_once", dispatch_once)

    async def run_a_little():
        task = asyncio.create_task(worker.run_forever(0.001, None, allow_private=False))
        while len(runs) < 3:
            await asyncio.sleep(0.001)
        task.cancel()

    asyncio.run(run_a_little())

    assert runs[:3] == [False, False, False]


def test_the_app_runs_the_loop_only_when_an_interval_is_set(monkeypatch):
    started = []

    async def fake_loop(interval, open_session, allow_private, keep_days):
        started.append((interval, keep_days))
        await asyncio.Event().wait()

    monkeypatch.setattr(app.main, "run_forever", fake_loop)
    monkeypatch.setattr(app.main, "migrate", lambda engine: None)

    for interval in ("0", "2.5"):
        monkeypatch.setenv("WEBHOOK_DISPATCH_INTERVAL", interval)
        get_settings.cache_clear()
        try:
            with TestClient(create_app()):
                pass
        finally:
            get_settings.cache_clear()

    assert started == [(2.5, 30)]


def test_the_loop_prunes_once_then_waits_an_hour(monkeypatch):
    pruned, dispatched = [], []
    monkeypatch.setattr(worker, "prune_once", lambda open_session, days: pruned.append(days) or 3)
    monkeypatch.setattr(
        worker,
        "dispatch_once",
        lambda open_session, allow_private: dispatched.append(1) or DispatchReport(),
    )

    async def run_a_little():
        task = asyncio.create_task(worker.run_forever(0.001, None, False, keep_days=30))
        while len(dispatched) < 5:
            await asyncio.sleep(0.001)
        task.cancel()

    asyncio.run(run_a_little())

    assert pruned == [30]


def test_the_loop_never_prunes_without_a_retention(monkeypatch):
    pruned, dispatched = [], []
    monkeypatch.setattr(worker, "prune_once", lambda open_session, days: pruned.append(days))
    monkeypatch.setattr(
        worker,
        "dispatch_once",
        lambda open_session, allow_private: dispatched.append(1) or DispatchReport(),
    )

    async def run_a_little():
        task = asyncio.create_task(worker.run_forever(0.001, None, False, keep_days=0))
        while len(dispatched) < 3:
            await asyncio.sleep(0.001)
        task.cancel()

    asyncio.run(run_a_little())

    assert pruned == []
