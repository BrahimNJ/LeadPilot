from collections.abc import Iterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from app.domain.events import DESCRIPTIONS, SUBSCRIBABLE, EventType
from app.models import WebhookDelivery, WebhookSubscription, utcnow
from app.routers.deps import PaginationDep, SessionDep, SettingsDep, get_or_404, paginate
from app.schemas import (
    DeliveryDetail,
    DeliveryOut,
    DeliveryStatus,
    Page,
    WebhookCreated,
    WebhookIn,
    WebhookOut,
)
from app.webhooks.dispatcher import DispatchReport, deliver_due
from app.webhooks.outbox import queue_ping
from app.webhooks.signing import new_secret
from app.webhooks.status import FAILED, PENDING
from app.webhooks.urls import UnsafeURL, check_url
from app.webhooks.worker import http_client

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _check_url(url: str, settings: SettingsDep) -> None:
    try:
        check_url(url, settings.webhook_allow_private_urls)
    except UnsafeURL as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


@router.post("", status_code=status.HTTP_201_CREATED)
def create_webhook(
    payload: WebhookIn, session: SessionDep, settings: SettingsDep
) -> WebhookCreated:
    """Subscribe a URL to events. Keep the secret from the answer: it is shown only once."""
    _check_url(payload.url, settings)
    webhook = WebhookSubscription(**payload.model_dump(), secret=new_secret())
    session.add(webhook)
    session.commit()
    session.refresh(webhook)
    return WebhookCreated.model_validate(webhook)


@router.get("")
def list_webhooks(
    session: SessionDep, page: PaginationDep, active: bool | None = None
) -> Page[WebhookOut]:
    """Every webhook, oldest first; `active=false` finds the paused ones."""
    query = select(WebhookSubscription)
    if active is not None:
        query = query.where(WebhookSubscription.active.is_(active))
    return paginate(session, query, page, WebhookOut, WebhookSubscription.id)


class EventInfo(BaseModel):
    type: EventType
    description: str
    subscribable: bool


# Declared before /{webhook_id}, which would otherwise try to read "events" as an ID.
@router.get("/events")
def list_events() -> list[EventInfo]:
    """Every event a webhook can receive, for a tool that builds its subscription."""
    return [
        EventInfo(type=event, description=DESCRIPTIONS[event], subscribable=event in SUBSCRIBABLE)
        for event in EventType
    ]


@router.get("/{webhook_id}")
def get_webhook(webhook_id: int, session: SessionDep) -> WebhookOut:
    return WebhookOut.model_validate(get_or_404(session, WebhookSubscription, webhook_id))


@router.put("/{webhook_id}")
def update_webhook(
    webhook_id: int, payload: WebhookIn, session: SessionDep, settings: SettingsDep
) -> WebhookOut:
    """Change the URL, the events, or pause it with `active: false`. The secret is kept."""
    webhook = get_or_404(session, WebhookSubscription, webhook_id)
    _check_url(payload.url, settings)
    for field, value in payload.model_dump().items():
        setattr(webhook, field, value)
    session.commit()
    session.refresh(webhook)
    return WebhookOut.model_validate(webhook)


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_webhook(webhook_id: int, session: SessionDep) -> None:
    """Delete the subscription with its delivery history."""
    session.delete(get_or_404(session, WebhookSubscription, webhook_id))
    session.commit()


@router.post("/{webhook_id}/rotate-secret")
def rotate_secret(webhook_id: int, session: SessionDep) -> WebhookCreated:
    """Replace the secret, for instance after it leaked. The old one stops working at once."""
    webhook = get_or_404(session, WebhookSubscription, webhook_id)
    webhook.secret = new_secret()
    session.commit()
    session.refresh(webhook)
    return WebhookCreated.model_validate(webhook)


@router.post("/{webhook_id}/ping", status_code=status.HTTP_202_ACCEPTED)
def ping_webhook(webhook_id: int, session: SessionDep) -> DeliveryOut:
    """Queue a `ping` event, to check the URL and the signature check on the receiving end."""
    webhook = get_or_404(session, WebhookSubscription, webhook_id)
    event_id = queue_ping(session, webhook)
    session.commit()
    delivery = session.scalars(
        select(WebhookDelivery).where(WebhookDelivery.event_id == event_id)
    ).one()
    return DeliveryOut.model_validate(delivery)


@router.get("/{webhook_id}/deliveries")
def list_deliveries(
    webhook_id: int,
    session: SessionDep,
    page: PaginationDep,
    status_: Annotated[DeliveryStatus | None, Query(alias="status")] = None,
    event: EventType | None = None,
) -> Page[DeliveryOut]:
    """What was sent to this webhook, newest first, with the last error of each delivery."""
    get_or_404(session, WebhookSubscription, webhook_id)
    query = select(WebhookDelivery).where(WebhookDelivery.subscription_id == webhook_id)
    if status_ is not None:
        query = query.where(WebhookDelivery.status == status_)
    if event is not None:
        query = query.where(WebhookDelivery.event == event)
    order = (WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc())
    return paginate(session, query, page, DeliveryOut, *order)


@router.post("/deliveries/{delivery_id}/retry")
def retry_delivery(delivery_id: int, session: SessionDep) -> DeliveryOut:
    """Send a failed delivery again, with a fresh set of attempts."""
    delivery = get_or_404(session, WebhookDelivery, delivery_id)
    if delivery.status != FAILED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"delivery is {delivery.status}: only a failed one is retried"
        )
    delivery.status = PENDING
    delivery.attempts = 0
    delivery.next_attempt_at = utcnow()
    session.commit()
    session.refresh(delivery)
    return DeliveryOut.model_validate(delivery)


def get_http_client() -> Iterator[httpx.Client]:
    with http_client() as client:
        yield client


@router.post("/dispatch")
def dispatch_now(
    session: SessionDep,
    settings: SettingsDep,
    client: Annotated[httpx.Client, Depends(get_http_client)],
) -> DispatchReport:
    """Send the deliveries that are due now: for a scheduler, or with the loop turned off."""
    return deliver_due(session, client, settings.webhook_allow_private_urls)


@router.get("/deliveries/{delivery_id}")
def get_delivery(delivery_id: int, session: SessionDep) -> DeliveryDetail:
    """One delivery with the event it carries, to see what a receiver was sent."""
    return DeliveryDetail.model_validate(get_or_404(session, WebhookDelivery, delivery_id))
