"""Carry out an approved action, through the same writes the API makes.

The rules are checked again first: the CRM may have changed since the proposal (the deal
moved, the task was created by hand), and an action that no longer fits is skipped, with
the reason, while the others still run.
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.actions.rules import check
from app.actions.schemas import ActionResult, ProposedAction
from app.crm import add_activity, add_task, move_deal
from app.domain.pipeline import Stage
from app.models import Contact, Deal


def run(
    session: Session, contact: Contact, index: int, action: ProposedAction, today: date
) -> ActionResult:
    problem = check(session, contact, action)
    if problem is not None:
        return ActionResult(index=index, kind=action.kind, status="skipped", detail=problem)

    if action.kind == "create_task":
        due = today + timedelta(days=action.due_in_days) if action.due_in_days is not None else None
        task = add_task(session, contact, action.title, due, action.deal_id)
        return _done(index, action, f"task:{task.id}")
    if action.kind == "log_note":
        note = add_activity(session, contact, "note", action.title, action.body)
        return _done(index, action, f"activity:{note.id}")
    if action.kind == "draft_email":
        # LeadPilot sends no email: the salesperson gets a task to send it, with the draft.
        task = add_task(session, contact, f"Send the email: {action.title}", today, action.deal_id)
        return _done(index, action, f"task:{task.id}", detail=action.body)

    deal = session.get(Deal, action.deal_id)
    assert deal is not None and action.stage is not None  # check() made sure of both
    move_deal(session, deal, Stage(action.stage))
    return _done(index, action, f"deal:{deal.id}")


def _done(
    index: int, action: ProposedAction, record: str, detail: str | None = None
) -> ActionResult:
    return ActionResult(index=index, kind=action.kind, status="done", record=record, detail=detail)
