from fastapi import APIRouter, Response, status
from sqlalchemy import func, select

from app.domain.events import EventType
from app.models import Activity, Company, Contact
from app.routers.deps import SessionDep, flush_or_409
from app.schemas import ContactOut, LeadIn, LeadReceived
from app.webhooks.outbox import dump, emit

router = APIRouter(prefix="/intake", tags=["intake"])


def _find_contact(session: SessionDep, email: str) -> Contact | None:
    return session.scalar(select(Contact).where(func.lower(Contact.email) == email.lower()))


def _company(session: SessionDep, lead: LeadIn) -> Company | None:
    """The company the lead names: found by domain, then by name, or else created."""
    domain = (lead.company_domain or "").strip().lower().removeprefix("www.") or None
    if domain:
        found = session.scalar(select(Company).where(func.lower(Company.domain) == domain))
    elif lead.company_name:
        found = session.scalars(
            select(Company)
            .where(func.lower(Company.name) == lead.company_name.strip().lower())
            .order_by(Company.id)
        ).first()
    else:
        return None
    if found is None:
        found = Company(name=(lead.company_name or domain or "").strip(), domain=domain)
        session.add(found)
        session.flush()
    return found


def _fill_blanks(contact: Contact, lead: LeadIn) -> None:
    """Complete a known contact with what the form adds, without overwriting anything.

    A form is filled in by anyone who knows the email: what the CRM already holds wins.
    """
    contact.phone = contact.phone or lead.phone
    contact.role = contact.role or lead.role


@router.post(
    "/leads",
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The email matched an existing contact"}},
)
def receive_lead(payload: LeadIn, session: SessionDep, response: Response) -> LeadReceived:
    """Take a lead from a form or a workflow: a new contact, or the one with that email.

    The message becomes a note on the contact's timeline, and `lead.received` is published
    either way, so a workflow can score the lead or alert someone.
    """
    contact = _find_contact(session, payload.email)
    created = contact is None
    if contact is None:
        contact = Contact(
            first_name=payload.first_name,
            last_name=payload.last_name,
            email=payload.email,
            phone=payload.phone,
            role=payload.role,
            company=_company(session, payload),
        )
        session.add(contact)
        flush_or_409(session, f"a contact with email {payload.email!r} already exists")
        emit(session, EventType.CONTACT_CREATED, {"contact": dump(ContactOut, contact)})
    else:
        response.status_code = status.HTTP_200_OK
        _fill_blanks(contact, payload)
        if contact.company_id is None:
            contact.company = _company(session, payload)

    activity = None
    if payload.message.strip():
        activity = Activity(
            contact_id=contact.id,
            kind="note",
            subject=f"Inbound lead ({payload.source})",
            body=payload.message,
        )
        session.add(activity)
    session.flush()

    result = LeadReceived(
        contact=ContactOut.model_validate(contact),
        created=created,
        activity_id=activity.id if activity else None,
    )
    emit(
        session,
        EventType.LEAD_RECEIVED,
        {**result.model_dump(mode="json"), "source": payload.source, "message": payload.message},
    )
    session.commit()
    return result
