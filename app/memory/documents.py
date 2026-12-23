"""Turn CRM records into passages: the units the memory searches, ranks and cites."""

import hashlib
from dataclasses import dataclass

from app.models import Activity, Company, Contact, Deal

# A passage longer than this is cut: the end of a long email thread is rarely the answer,
# and every passage the agent reads costs tokens.
MAX_CHARS = 4000


@dataclass(frozen=True)
class Passage:
    source: str  # "activity:12" or "deal:3"
    contact_id: int
    title: str
    text: str

    @property
    def digest(self) -> str:
        return hashlib.sha256(f"{self.title}\n{self.text}".encode()).hexdigest()


def _who(contact: Contact, company: Company | None) -> str:
    name = f"{contact.first_name} {contact.last_name}"
    return f"{name} ({company.name})" if company else name


def activity_passage(activity: Activity, contact: Contact, company: Company | None) -> Passage:
    title = (
        f"{activity.kind.capitalize()} with {_who(contact, company)}"
        f" on {activity.occurred_at:%Y-%m-%d}: {activity.subject}"
    )
    text = activity.subject if not activity.body else f"{activity.subject}\n{activity.body}"
    return Passage(f"activity:{activity.id}", contact.id, title[:300], text[:MAX_CHARS])


def deal_passage(deal: Deal, contact: Contact, company: Company | None) -> Passage:
    facts = [
        f"Deal '{deal.title}' with {_who(contact, company)}",
        f"contact role: {contact.role}" if contact.role else None,
        f"industry: {company.industry}" if company and company.industry else None,
        f"company size: {company.size} employees" if company and company.size else None,
        f"amount: {deal.amount} EUR",
        f"stage: {deal.stage}",
        f"opened {deal.created_at:%Y-%m-%d}",
        f"expected close {deal.expected_close}" if deal.expected_close else None,
        f"closed {deal.closed_at:%Y-%m-%d}" if deal.closed_at else None,
    ]
    title = f"Deal '{deal.title}' ({deal.stage}, {deal.amount} EUR)"
    return Passage(f"deal:{deal.id}", contact.id, title[:300], ", ".join(f for f in facts if f))
