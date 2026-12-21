"""Run the dispatcher: once on demand, or in a loop beside the API."""

import asyncio
import logging
import time
from collections.abc import Callable

import httpx
from sqlalchemy.orm import Session

from app.models import utcnow
from app.webhooks.cleanup import prune_deliveries
from app.webhooks.dispatcher import TIMEOUT, DispatchReport, deliver_due

logger = logging.getLogger("leadpilot.webhooks")

PRUNE_EVERY = 3600.0  # seconds


def http_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)


def dispatch_once(open_session: Callable[[], Session], allow_private: bool) -> DispatchReport:
    with open_session() as session, http_client() as client:
        return deliver_due(session, client, allow_private)


def prune_once(open_session: Callable[[], Session], keep_days: int) -> int:
    with open_session() as session:
        return prune_deliveries(session, keep_days, utcnow())


async def run_forever(
    interval: float,
    open_session: Callable[[], Session],
    allow_private: bool,
    keep_days: int = 0,
) -> None:
    """Dispatch every `interval` seconds until cancelled. An error is logged, not fatal.

    Once an hour it also deletes the deliveries older than `keep_days`.
    """
    next_prune = 0.0
    while True:
        if keep_days > 0 and time.monotonic() >= next_prune:
            next_prune = time.monotonic() + PRUNE_EVERY
            try:
                if pruned := await asyncio.to_thread(prune_once, open_session, keep_days):
                    logger.info("webhooks: %d old deliveries deleted", pruned)
            except Exception:
                logger.exception("webhook delivery cleanup failed")
        try:
            # In a thread: the database and HTTP calls block, the event loop must not.
            report = await asyncio.to_thread(dispatch_once, open_session, allow_private)
            if report.delivered or report.retrying or report.failed:
                logger.info("webhooks: %s", report)
        except Exception:
            logger.exception("webhook dispatcher run failed")
        await asyncio.sleep(interval)
