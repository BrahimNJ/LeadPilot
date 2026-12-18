"""Run the dispatcher: once on demand, or in a loop beside the API."""

import asyncio
import logging
from collections.abc import Callable

import httpx
from sqlalchemy.orm import Session

from app.webhooks.dispatcher import TIMEOUT, DispatchReport, deliver_due

logger = logging.getLogger("leadpilot.webhooks")


def http_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)


def dispatch_once(open_session: Callable[[], Session], allow_private: bool) -> DispatchReport:
    with open_session() as session, http_client() as client:
        return deliver_due(session, client, allow_private)


async def run_forever(
    interval: float, open_session: Callable[[], Session], allow_private: bool
) -> None:
    """Dispatch every `interval` seconds until cancelled. An error is logged, not fatal."""
    while True:
        try:
            # In a thread: the database and HTTP calls block, the event loop must not.
            report = await asyncio.to_thread(dispatch_once, open_session, allow_private)
            if report.delivered or report.retrying or report.failed:
                logger.info("webhooks: %s", report)
        except Exception:
            logger.exception("webhook dispatcher run failed")
        await asyncio.sleep(interval)
