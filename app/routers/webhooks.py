from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.models import WebhookSubscription
from app.routers.deps import PaginationDep, SessionDep, SettingsDep, get_or_404, paginate
from app.schemas import Page, WebhookCreated, WebhookIn, WebhookOut
from app.webhooks.signing import new_secret
from app.webhooks.urls import UnsafeURL, check_url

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
def list_webhooks(session: SessionDep, page: PaginationDep) -> Page[WebhookOut]:
    query = select(WebhookSubscription)
    return paginate(session, query, page, WebhookOut, WebhookSubscription.id)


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
