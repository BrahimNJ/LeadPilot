"""Delete the deliveries that are done with, so the outbox doesn't grow forever."""

from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import WebhookDelivery
from app.webhooks.status import FINISHED


def prune_deliveries(session: Session, keep_days: int, now: datetime) -> int:
    """Delete delivered and failed deliveries older than `keep_days`; return how many.

    Pending ones are kept whatever their age: they still have to go out.
    """
    if keep_days <= 0:
        return 0
    cutoff = now - timedelta(days=keep_days)
    result = session.execute(
        delete(WebhookDelivery).where(
            WebhookDelivery.status.in_(FINISHED),
            WebhookDelivery.created_at < cutoff,
        )
    )
    session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
