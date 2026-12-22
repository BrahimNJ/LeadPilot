import json
import socket
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.domain.events import EventType
from app.models import WebhookDelivery, WebhookSubscription
from app.webhooks import dispatcher
from app.webhooks.dispatcher import BACKOFF, MAX_ATTEMPTS, body_of, deliver_due
from app.webhooks.outbox import emit
from app.webhooks.signing import verify

SECRET = "whsec_test"


class Receiver:
    """A fake n8n: records each request and answers with the scripted statuses."""

    def __init__(self, *statuses):
        self.statuses = list(statuses) or [200]
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if status == "timeout":
            raise httpx.ConnectTimeout("too slow", request=request)
        return httpx.Response(status)

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self))


@pytest.fixture
def clock(monkeypatch):
    """Freeze the dispatcher's clock; `clock.now += ...` moves it."""

    class Clock:
        # From the real time: the events are queued with it.
        now = datetime.now(UTC) + timedelta(seconds=1)

    monkeypatch.setattr(dispatcher, "utcnow", lambda: Clock.now)
    return Clock


def queue(session, url="https://n8n.example.com/hook", active=True):
    sub = WebhookSubscription(url=url, events=["deal.won"], secret=SECRET, active=active)
    session.add(sub)
    session.commit()
    emit(session, EventType.DEAL_WON, {"deal": {"id": 7}})
    session.commit()
    return session.query(WebhookDelivery).one()


def run(session, receiver, allow_private=True):
    with receiver.client() as client:
        return deliver_due(session, client, allow_private=allow_private)


def test_a_delivery_is_posted_signed_and_marked_delivered(session, clock):
    delivery = queue(session)
    receiver = Receiver(204)

    report = run(session, receiver)

    [request] = receiver.requests
    assert str(request.url) == "https://n8n.example.com/hook"
    assert json.loads(request.content)["data"] == {"deal": {"id": 7}}
    assert request.headers["X-LeadPilot-Event"] == "deal.won"
    assert request.headers["X-LeadPilot-Delivery"] == delivery.event_id
    signature = request.headers["X-LeadPilot-Signature"]
    assert verify(SECRET, signature, request.content, int(clock.now.timestamp()))
    assert request.content == body_of(delivery)
    assert report.delivered == 1
    assert (delivery.status, delivery.attempts, delivery.last_status_code) == ("delivered", 1, 204)
    assert delivery.delivered_at is not None


def test_a_delivered_event_is_not_sent_again(session, clock):
    queue(session)
    receiver = Receiver(200)

    run(session, receiver)
    clock.now += timedelta(days=1)
    run(session, receiver)

    assert len(receiver.requests) == 1


def test_a_failure_is_retried_after_a_growing_delay(session, clock):
    delivery = queue(session)
    receiver = Receiver(500, 503, 200)

    assert run(session, receiver).retrying == 1
    assert delivery.next_attempt_at.replace(tzinfo=UTC) == clock.now + BACKOFF[0]
    assert (delivery.last_status_code, delivery.last_error) == (500, "HTTP 500")

    run(session, receiver)  # not due yet
    assert len(receiver.requests) == 1

    clock.now += BACKOFF[0]
    run(session, receiver)
    assert delivery.next_attempt_at.replace(tzinfo=UTC) == clock.now + BACKOFF[1]

    clock.now += BACKOFF[1]
    run(session, receiver)
    assert (delivery.status, delivery.attempts) == ("delivered", 3)
    assert delivery.last_error is None


def test_a_delivery_fails_for_good_after_the_last_attempt(session, clock):
    delivery = queue(session)
    receiver = Receiver("timeout")

    for _ in range(MAX_ATTEMPTS + 2):
        run(session, receiver)
        clock.now += BACKOFF[-1]

    assert len(receiver.requests) == MAX_ATTEMPTS
    assert (delivery.status, delivery.attempts) == ("failed", MAX_ATTEMPTS)
    assert delivery.last_error.startswith("ConnectTimeout")


def test_a_redirect_counts_as_a_failure(session, clock):
    delivery = queue(session)

    run(session, Receiver(302))

    assert (delivery.status, delivery.last_status_code) == ("pending", 302)


def test_a_paused_webhook_keeps_its_deliveries_for_later(session, clock):
    delivery = queue(session)
    delivery.subscription.active = False
    session.commit()
    receiver = Receiver(200)

    run(session, receiver)
    assert receiver.requests == []

    delivery.subscription.active = True
    session.commit()
    run(session, receiver)
    assert delivery.status == "delivered"


def test_a_name_resolving_to_a_private_address_is_not_called(session, clock, monkeypatch):
    delivery = queue(session)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, **_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))],
    )
    receiver = Receiver(200)

    run(session, receiver, allow_private=False)

    assert receiver.requests == []
    assert delivery.last_error == "refused: n8n.example.com resolves to a private address"


def test_a_claimed_delivery_is_hidden_from_another_dispatcher(session, clock):
    delivery = queue(session)

    claimed = dispatcher._claim(session, clock.now, limit=10)

    assert claimed == [delivery]
    assert dispatcher._claim(session, clock.now, limit=10) == []
    assert dispatcher._claim(session, clock.now + dispatcher.LEASE, limit=10) == [delivery]


@pytest.mark.parametrize(
    ("status", "header", "expected"),
    [
        (429, "120", timedelta(seconds=120)),
        (503, "30", timedelta(seconds=30)),
        (429, "999999", BACKOFF[-1]),
        (429, "Wed, 21 Oct 2026 07:28:00 GMT", None),
        (500, "120", None),
        (429, None, None),
    ],
)
def test_retry_after_is_read_from_throttling_answers(status, header, expected):
    headers = {"Retry-After": header} if header else {}

    assert dispatcher.retry_after(httpx.Response(status, headers=headers)) == expected


def test_a_throttled_delivery_waits_as_long_as_asked(session, clock):
    delivery = queue(session)
    transport = httpx.MockTransport(lambda r: httpx.Response(429, headers={"Retry-After": "900"}))

    with httpx.Client(transport=transport) as client:
        deliver_due(session, client, allow_private=True)

    assert delivery.next_attempt_at.replace(tzinfo=UTC) == clock.now + timedelta(seconds=900)


def test_a_short_retry_after_never_shortens_the_backoff(session, clock):
    delivery = queue(session)
    transport = httpx.MockTransport(lambda r: httpx.Response(503, headers={"Retry-After": "1"}))

    with httpx.Client(transport=transport) as client:
        deliver_due(session, client, allow_private=True)

    assert delivery.next_attempt_at.replace(tzinfo=UTC) == clock.now + BACKOFF[0]


def test_a_gone_url_pauses_its_webhook(session, clock):
    delivery = queue(session)

    run(session, Receiver(410))

    assert delivery.subscription.active is False
    assert (delivery.status, delivery.last_status_code) == ("pending", 410)
    clock.now += BACKOFF[0]
    receiver = Receiver(200)
    run(session, receiver)
    assert receiver.requests == []


def test_a_404_does_not_pause_the_webhook(session, clock):
    delivery = queue(session)

    run(session, Receiver(404))

    assert delivery.subscription.active is True


def test_each_attempt_is_numbered(session, clock):
    queue(session)
    receiver = Receiver(500, 500, 200)

    for wait in (timedelta(), BACKOFF[0], BACKOFF[1]):
        clock.now += wait
        run(session, receiver)

    assert [r.headers["X-LeadPilot-Attempt"] for r in receiver.requests] == ["1", "2", "3"]
    assert len({r.headers["X-LeadPilot-Delivery"] for r in receiver.requests}) == 1
