"""Records the proposal tests share: a contact whose deal has gone quiet."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session

from app.models import Activity, Company, Contact, Deal, Task, utcnow


@dataclass
class Kibo:
    contact: Contact
    deal: Deal
    other_deal: Deal
    task: Task


def kibo(session: Session) -> Kibo:
    """Sarah at Kibo: a deal in proposal, quiet for 12 days, and one open task."""
    sarah = Contact(
        first_name="Sarah",
        last_name="Klein",
        email="sarah@kibo.io",
        role="Head of Sales",
        company=Company(name="Kibo"),
    )
    other = Contact(first_name="Olga", last_name="Ri", email="o@orbit.io")
    deal = Deal(title="Kibo rollout", amount=24000, stage="proposal", contact=sarah)
    other_deal = Deal(title="Orbit pilot", amount=6000, stage="lead", contact=other)
    task = Task(contact=sarah, title="Send the pricing grid")
    session.add_all(
        [
            sarah,
            other,
            deal,
            other_deal,
            task,
            Activity(
                contact=sarah,
                kind="email",
                subject="Security questionnaire sent",
                body="Sent the questionnaire to their CISO, waiting for answers.",
                occurred_at=utcnow() - timedelta(days=12),
            ),
        ]
    )
    session.flush()
    return Kibo(sarah, deal, other_deal, task)
