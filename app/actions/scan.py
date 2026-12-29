"""Find the open deals that have gone quiet, and propose what to do about each.

This is the agent reacting rather than being asked: run it every morning (n8n's schedule,
cron, `python -m app.cli proposals scan`) and the team finds proposals waiting for review.
A deal that already has a pending proposal is left alone, so a daily scan doesn't pile up
the same suggestion.
"""

from datetime import timedelta

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.actions.service import Proposals
from app.domain.pipeline import CLOSED_STAGES
from app.models import Activity, AgentProposal, Deal, utcnow

MAX_PER_SCAN = 10  # each proposal may be a model call: a cap on one scan's cost


def quiet_deals(session: Session, days: int, limit: int = MAX_PER_SCAN) -> list[Deal]:
    """Open deals whose contact has had no activity for `days` days, quietest first."""
    last = (
        select(Activity.contact_id, func.max(Activity.occurred_at).label("at"))
        .group_by(Activity.contact_id)
        .subquery()
    )
    pending = exists().where(AgentProposal.deal_id == Deal.id, AgentProposal.status == "pending")
    query = (
        select(Deal)
        .outerjoin(last, last.c.contact_id == Deal.contact_id)
        .where(
            Deal.stage.not_in(list(CLOSED_STAGES)),
            or_(last.c.at.is_(None), last.c.at < utcnow() - timedelta(days=days)),
            ~pending,
        )
        .order_by(last.c.at.asc().nulls_first(), Deal.id)
        .limit(limit)
    )
    return list(session.scalars(query))


def scan(
    session: Session, proposals: Proposals, days: int, limit: int = MAX_PER_SCAN
) -> list[AgentProposal]:
    """A proposal for each quiet deal; the caller commits."""
    return [
        proposals.start(session, deal.contact, deal, trigger="scan")
        for deal in quiet_deals(session, days, limit)
    ]
