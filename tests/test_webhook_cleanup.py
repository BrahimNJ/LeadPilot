from datetime import UTC, datetime, timedelta

from app.models import WebhookDelivery, WebhookSubscription
from app.webhooks.cleanup import prune_deliveries

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def add(session, sub, status, days_old):
    session.add(
        WebhookDelivery(
            subscription_id=sub.id,
            event_id=f"{status}{days_old}",
            event="deal.won",
            payload={},
            status=status,
            created_at=NOW - timedelta(days=days_old),
        )
    )


def test_old_finished_deliveries_go_and_the_rest_stays(session):
    sub = WebhookSubscription(url="https://n8n.example.com/h", events=["deal.won"], secret="s")
    session.add(sub)
    session.commit()
    for status in ("delivered", "failed", "pending"):
        add(session, sub, status, days_old=40)
        add(session, sub, status, days_old=5)
    session.commit()

    assert prune_deliveries(session, keep_days=30, now=NOW) == 2

    left = sorted(d.event_id for d in session.query(WebhookDelivery))
    assert left == ["delivered5", "failed5", "pending40", "pending5"]


def test_zero_days_keeps_everything(session):
    sub = WebhookSubscription(url="https://n8n.example.com/h", events=["deal.won"], secret="s")
    session.add(sub)
    session.commit()
    add(session, sub, "delivered", days_old=400)
    session.commit()

    assert prune_deliveries(session, keep_days=0, now=NOW) == 0
    assert session.query(WebhookDelivery).count() == 1
