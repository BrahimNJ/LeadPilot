from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.db import get_session
from app.models import WebhookDelivery

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: str
    version: str
    database: str
    # Webhook deliveries waiting to go out: a number that keeps growing means the dispatcher
    # is stopped or a receiver is down. None if the database can't be read.
    webhooks_pending: int | None = None


@router.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    # Someone opening the bare URL lands on the interactive docs, not on a 404.
    return RedirectResponse("/docs")


@router.get("/health")
def health(session: Annotated[Session, Depends(get_session)]) -> Health:
    try:
        session.execute(text("SELECT 1"))
        database = "ok"
        pending = session.scalar(select(func.count()).where(WebhookDelivery.status == "pending"))
    except SQLAlchemyError:
        database, pending = "unreachable", None
    status = "ok" if database == "ok" else "degraded"
    return Health(status=status, version=__version__, database=database, webhooks_pending=pending)
