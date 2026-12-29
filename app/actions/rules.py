"""The rules every proposed action must pass: when it is proposed, and again when approved.

The model writes the actions, so nothing in them is trusted: a deal must belong to the
contact, a stage change must follow the pipeline, a task must not repeat an open one. An
action that fails keeps its place in the proposal, with the problem, and can't be approved.
"""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.actions.schemas import CheckedAction, ProposedAction
from app.domain.pipeline import Stage, TransitionError, check_transition
from app.models import Contact, Deal, Task


def check(session: Session, contact: Contact, action: ProposedAction) -> str | None:
    """The problem that stops this action, or None when it may run."""
    deal = None
    if action.deal_id is not None:
        deal = session.get(Deal, action.deal_id)
        if deal is None or deal.contact_id != contact.id:
            return f"deal {action.deal_id} is not one of this contact's deals"

    if action.kind == "move_deal":
        if deal is None or action.stage is None:
            return "moving a deal needs the deal and the stage"
        try:
            check_transition(Stage(deal.stage), Stage(action.stage))
        except TransitionError as exc:
            return str(exc)
    elif action.kind == "create_task":
        if _open_task_titled(session, contact, action.title):
            return "an open task already has this title"
    elif action.kind == "draft_email" and not action.body.strip():
        return "the email has no body"
    return None


def check_all(
    session: Session, contact: Contact, actions: Sequence[ProposedAction]
) -> list[CheckedAction]:
    return [CheckedAction(**a.model_dump(), problem=check(session, contact, a)) for a in actions]


def _open_task_titled(session: Session, contact: Contact, title: str) -> bool:
    same = select(func.count()).where(
        Task.contact_id == contact.id,
        Task.done_at.is_(None),
        func.lower(Task.title) == title.strip().lower(),
    )
    return bool(session.scalar(same))
