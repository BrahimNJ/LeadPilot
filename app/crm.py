"""The CRM's writes that more than one caller makes: the API, and the proposals a person
approves (app.actions). Each one applies the same rules and queues the same webhook events,
whoever asks; none of them commits, so the caller decides what one transaction holds.
"""

from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.domain.events import EventType
from app.domain.pipeline import Stage, check_transition
from app.models import Activity, Contact, Deal, Task, utcnow
from app.schemas import ActivityKind, DealOut, TaskOut
from app.webhooks.outbox import dump, emit


def as_utc(moment: datetime) -> datetime:
    # SQLite hands datetimes back without a timezone; everything we store is UTC.
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def add_task(
    session: Session,
    contact: Contact,
    title: str,
    due_date: date | None = None,
    deal_id: int | None = None,
) -> Task:
    """A new open task, and its `task.created` event."""
    task = Task(contact_id=contact.id, title=title, due_date=due_date, deal_id=deal_id)
    session.add(task)
    session.flush()
    emit(session, EventType.TASK_CREATED, {"task": dump(TaskOut, task)})
    return task


def add_activity(
    session: Session,
    contact: Contact,
    kind: ActivityKind,
    subject: str,
    body: str = "",
    occurred_at: datetime | None = None,
) -> Activity:
    """A new entry in the contact's timeline, which may make it the latest contact."""
    moment = as_utc(occurred_at or utcnow())
    activity = Activity(
        contact_id=contact.id, kind=kind, subject=subject, body=body, occurred_at=moment
    )
    session.add(activity)
    # Logging an old call afterwards must not make the contact look recently touched.
    if contact.last_contacted_at is None or moment > as_utc(contact.last_contacted_at):
        contact.last_contacted_at = moment
    session.flush()
    return activity


def move_deal(session: Session, deal: Deal, stage: Stage) -> None:
    """Move the deal along the pipeline, or raise `TransitionError`, and queue its events."""
    check_transition(Stage(deal.stage), stage)
    previous = deal.stage
    deal.stage = stage
    if stage in (Stage.WON, Stage.LOST):
        deal.closed_at = utcnow()
    session.flush()
    data = {"deal": dump(DealOut, deal), "previous_stage": previous}
    emit(session, EventType.DEAL_STAGE_CHANGED, data)
    if stage == Stage.WON:
        emit(session, EventType.DEAL_WON, data)
    elif stage == Stage.LOST:
        emit(session, EventType.DEAL_LOST, data)
