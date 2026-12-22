"""Send the queued deliveries, retrying a failed one later with a growing delay."""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import __version__
from app.models import WebhookDelivery, WebhookSubscription, utcnow
from app.webhooks.signing import SIGNATURE_HEADER, sign
from app.webhooks.status import DELIVERED, FAILED, PENDING
from app.webhooks.urls import UnsafeURL, check_resolved_host, check_url

logger = logging.getLogger("leadpilot.webhooks")

# The wait after each failed attempt: 6 attempts over about 15 hours, then it is failed.
BACKOFF = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=12),
)
MAX_ATTEMPTS = len(BACKOFF) + 1
# A claimed delivery is hidden from other dispatchers this long, in case this one dies.
LEASE = timedelta(minutes=2)
TIMEOUT = httpx.Timeout(10.0)


@dataclass
class DispatchReport:
    delivered: int = 0
    retrying: int = 0
    failed: int = 0


def body_of(delivery: WebhookDelivery) -> bytes:
    """The exact bytes that are signed and sent."""
    return json.dumps(delivery.payload, separators=(",", ":"), sort_keys=True).encode()


def _claim(session: Session, now: datetime, limit: int) -> list[WebhookDelivery]:
    query = (
        select(WebhookDelivery)
        .join(WebhookSubscription)
        .where(
            WebhookDelivery.status == PENDING,
            WebhookDelivery.next_attempt_at <= now,
            # Deliveries of a paused webhook wait for it to be resumed.
            WebhookSubscription.active.is_(True),
        )
        .order_by(WebhookDelivery.next_attempt_at, WebhookDelivery.id)
        .limit(limit)
        .options(selectinload(WebhookDelivery.subscription))
        # Another dispatcher skips what this one is claiming (PostgreSQL; SQLite has one writer).
        .with_for_update(skip_locked=True, of=WebhookDelivery)
    )
    claimed = list(session.scalars(query))
    for delivery in claimed:
        delivery.next_attempt_at = now + LEASE
    session.commit()
    return claimed


def _send(
    client: httpx.Client, delivery: WebhookDelivery, allow_private: bool, now: datetime
) -> httpx.Response:
    url = delivery.subscription.url
    check_url(url, allow_private)
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    check_resolved_host(parts.hostname or "", port, allow_private)
    body = body_of(delivery)
    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"LeadPilot-Webhooks/{__version__}",
        "X-LeadPilot-Event": delivery.event,
        "X-LeadPilot-Delivery": delivery.event_id,
        # 1 for the first try: a receiver can tell a retry from a new event.
        "X-LeadPilot-Attempt": str(delivery.attempts + 1),
        SIGNATURE_HEADER: sign(delivery.subscription.secret, body, int(now.timestamp())),
    }
    # No redirects: a redirect could lead to an address the checks above would refuse.
    return client.post(url, content=body, headers=headers, follow_redirects=False)


def retry_after(response: httpx.Response) -> timedelta | None:
    """The wait a 429 or 503 asks for in `Retry-After`, in seconds, capped at the last backoff."""
    if response.status_code not in (429, 503):
        return None
    value = response.headers.get("Retry-After", "")
    if not value.isdecimal():
        return None  # an HTTP date, rarely sent by webhook receivers: the backoff applies
    return min(timedelta(seconds=int(value)), BACKOFF[-1])


def _record_failure(
    delivery: WebhookDelivery, now: datetime, error: str, wait: timedelta | None = None
) -> bool:
    """Note the failure; True if the delivery will be retried."""
    delivery.attempts += 1
    delivery.last_error = error[:500]
    if delivery.attempts >= MAX_ATTEMPTS:
        delivery.status = FAILED
        return False
    # The receiver's own wait, if it asked for a longer one than the backoff.
    delivery.next_attempt_at = now + max(BACKOFF[delivery.attempts - 1], wait or timedelta())
    return True


def deliver_due(
    session: Session, client: httpx.Client, allow_private: bool, limit: int = 50
) -> DispatchReport:
    """Send up to `limit` deliveries that are due, and record how each one went."""
    report = DispatchReport()
    for delivery in _claim(session, utcnow(), limit):
        now = utcnow()
        wait = None
        try:
            response = _send(client, delivery, allow_private, now)
        except UnsafeURL as exc:
            error = f"refused: {exc}"
        except httpx.HTTPError as exc:
            error = f"{type(exc).__name__}: {exc}"
        else:
            delivery.last_status_code = response.status_code
            if response.is_success:
                delivery.attempts += 1
                delivery.status = DELIVERED
                delivery.delivered_at = now
                delivery.last_error = None
                report.delivered += 1
                session.commit()
                continue
            error = f"HTTP {response.status_code}"
            wait = retry_after(response)
            if response.status_code == 410:
                # 410 Gone: the receiver says this URL is closed for good. Pause the webhook
                # rather than knock on the door for 15 hours.
                delivery.subscription.active = False
                logger.warning("webhook %d paused: its URL answered 410", delivery.subscription_id)
        if _record_failure(delivery, now, error, wait):
            report.retrying += 1
        else:
            report.failed += 1
            logger.warning("webhook delivery %d failed for good: %s", delivery.id, error)
        session.commit()
    return report
