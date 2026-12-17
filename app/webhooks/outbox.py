"""Queue an event for every subscription that wants it, in the caller's transaction."""

import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.events import EventType
from app.models import WebhookDelivery, WebhookSubscription, utcnow


def dump(schema: type[BaseModel], record: object) -> dict[str, Any]:
    """A record as JSON-ready data, in the same shape as the API returns it."""
    return schema.model_validate(record).model_dump(mode="json")


def _envelope(event: EventType, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex,
        "type": str(event),
        "created_at": utcnow().isoformat(),
        "data": data,
    }


def _queue(session: Session, subscription: WebhookSubscription, payload: dict[str, Any]) -> None:
    session.add(
        WebhookDelivery(
            subscription_id=subscription.id,
            event_id=payload["id"],
            event=payload["type"],
            payload=payload,
            next_attempt_at=utcnow(),
        )
    )


def emit(session: Session, event: EventType, data: dict[str, Any]) -> str:
    """Add one delivery per active subscription to `event`, and return the event's ID.

    Nothing is committed here: the deliveries are saved with the change that caused them,
    or not at all. `data` must already be JSON-ready (`model_dump(mode="json")`).
    """
    payload = _envelope(event, data)
    # A JSON list can't be filtered portably in SQL, and there are only a few subscriptions.
    active = session.scalars(
        select(WebhookSubscription).where(WebhookSubscription.active.is_(True))
    )
    for subscription in active:
        if event in subscription.events:
            _queue(session, subscription, payload)
    return str(payload["id"])


def queue_ping(session: Session, subscription: WebhookSubscription) -> str:
    """Queue a `ping` for this one subscription, to check that its URL answers."""
    payload = _envelope(EventType.PING, {"webhook_id": subscription.id})
    _queue(session, subscription, payload)
    return str(payload["id"])
