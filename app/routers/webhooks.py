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
