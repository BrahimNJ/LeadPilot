from sqlalchemy import select

from app.domain.events import DESCRIPTIONS, EventType
from app.models import WebhookDelivery, WebhookSubscription
from app.webhooks.outbox import emit, queue_ping


def subscribe(session, events, active=True):
    sub = WebhookSubscription(
        url="https://n8n.example.com/hook", events=events, secret="whsec_x", active=active
    )
    session.add(sub)
    session.commit()
    return sub


def deliveries(session):
    return list(session.scalars(select(WebhookDelivery).order_by(WebhookDelivery.id)))


def test_an_event_reaches_only_the_subscriptions_that_want_it(session):
    wants = subscribe(session, ["deal.won", "deal.lost"])
    subscribe(session, ["contact.created"])

    event_id = emit(session, EventType.DEAL_WON, {"deal": {"id": 1}})
    session.commit()

    [delivery] = deliveries(session)
    assert delivery.subscription_id == wants.id
    assert delivery.status == "pending"
    assert delivery.attempts == 0
    assert delivery.payload["id"] == event_id == delivery.event_id
    assert delivery.payload["type"] == "deal.won"
    assert delivery.payload["data"] == {"deal": {"id": 1}}


def test_every_subscriber_gets_the_same_event_id(session):
    subscribe(session, ["deal.won"])
    subscribe(session, ["deal.won"])

    emit(session, EventType.DEAL_WON, {})
    session.commit()

    assert len({d.event_id for d in deliveries(session)}) == 1
    assert len(deliveries(session)) == 2


def test_a_paused_subscription_gets_nothing(session):
    subscribe(session, ["deal.won"], active=False)

    emit(session, EventType.DEAL_WON, {})
    session.commit()

    assert deliveries(session) == []


def test_a_rolled_back_change_sends_no_event(session):
    subscribe(session, ["deal.won"])

    emit(session, EventType.DEAL_WON, {})
    session.rollback()

    assert deliveries(session) == []


def test_a_ping_goes_to_one_subscription(session):
    target = subscribe(session, ["deal.won"])
    subscribe(session, ["deal.won"])

    queue_ping(session, target)
    session.commit()

    [delivery] = deliveries(session)
    assert (delivery.subscription_id, delivery.event) == (target.id, "ping")


def test_every_event_type_is_described():
    assert set(DESCRIPTIONS) == set(EventType)
