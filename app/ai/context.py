"""Turn a contact and its history into the text the copilot reads.

The copilot only knows what is written here: no browsing, no other customers.
Keeping this in one function makes it easy to see (and test) exactly what
leaves the CRM.
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity, Contact, Deal, Task, utcnow

MAX_ACTIVITIES = 50


@dataclass(frozen=True)
class ContactContext:
    contact: Contact
    deals: list[Deal]
    activities: list[Activity]  # newest first
    now: datetime
    tasks: list[Task] = field(default_factory=list)  # open ones, soonest first


def load(session: Session, contact: Contact) -> ContactContext:
    """Everything the copilot reads about a contact: deals, activities, open tasks."""
    deals = list(session.scalars(select(Deal).where(Deal.contact_id == contact.id)))
    activities = list(
        session.scalars(
            select(Activity)
            .where(Activity.contact_id == contact.id)
            .order_by(Activity.occurred_at.desc(), Activity.id.desc())
        )
    )
    tasks = list(
        session.scalars(
            select(Task)
            .where(Task.contact_id == contact.id, Task.done_at.is_(None))
            .order_by(Task.due_date.asc().nulls_last(), Task.id)
        )
    )
    return ContactContext(
        contact=contact, deals=deals, activities=activities, now=utcnow(), tasks=tasks
    )


def render(ctx: ContactContext) -> str:
    c = ctx.contact
    lines = [
        f"Today: {ctx.now:%Y-%m-%d}",
        f"Contact: {c.first_name} {c.last_name}, {c.role or 'role unknown'}",
    ]
    if c.company is not None:
        company = c.company
        details = ", ".join(
            x for x in (company.industry, company.size and f"{company.size} employees") if x
        )
        lines.append(f"Company: {company.name}" + (f" ({details})" if details else ""))

    lines.append("")
    lines.append("Deals:" if ctx.deals else "Deals: none yet")
    for deal in ctx.deals:
        close = f", expected close {deal.expected_close}" if deal.expected_close else ""
        lines.append(f"- {deal.title}: {deal.amount} EUR, stage {deal.stage}{close}")

    lines.append("")
    lines.append("Open tasks:" if ctx.tasks else "Open tasks: none")
    for task in ctx.tasks:
        due = f", due {task.due_date}" if task.due_date else ""
        lines.append(f"- {task.title}{due}")

    shown = ctx.activities[:MAX_ACTIVITIES]
    lines.append("")
    lines.append(f"Activities (newest first, {len(shown)} of {len(ctx.activities)}):")
    if not shown:
        lines.append("- none logged")
    for activity in shown:
        lines.append(f"- {activity.occurred_at:%Y-%m-%d} [{activity.kind}] {activity.subject}")
        if activity.body:
            lines.append(f"  {activity.body}")
    return "\n".join(lines)
