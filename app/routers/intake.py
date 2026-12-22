import logging
from typing import Annotated

from fastapi import APIRouter, Header, Response, status
from sqlalchemy import func, select

from app.domain.events import EventType
from app.models import Activity, Company, Contact, IntakeRequest
from app.routers.deps import SessionDep, commit_or_409, flush_or_409
from app.schemas import ContactOut, LeadIn, LeadReceived
from app.webhooks.outbox import dump, emit

router = APIRouter(prefix="/intake", tags=["intake"])
logger = logging.getLogger("leadpilot.intake")


IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        pattern=r"^[A-Za-z0-9._:-]{1,100}$",
        description="Any unique value per lead, such as the form submission ID",
    ),
]


def _replay(session: SessionDep, key: str, response: Response) -> LeadReceived | None:
    """The answer already given under `key`, or None if the key is new."""
    done = session.scalar(select(IntakeRequest).where(IntakeRequest.key == key))
    if done is None:
        return None
    response.status_code = status.HTTP_201_CREATED if done.created else status.HTTP_200_OK
    response.headers["Idempotent-Replayed"] = "true"
    contact = session.get_one(Contact, done.contact_id)
    return LeadReceived(
        contact=ContactOut.model_validate(contact),
        created=done.created,
        activity_id=done.activity_id,
    )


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
    response_model=LeadReceived,
    responses={
        200: {"description": "The email matched an existing contact"},
        202: {"description": "Taken, but nothing was stored: the honeypot field was filled"},
    },
)
def receive_lead(
    payload: LeadIn,
    session: SessionDep,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> LeadReceived | Response:
    """Take a lead from a form or a workflow: a new contact, or the one with that email.

    The message becomes a note on the contact's timeline, and `lead.received` is published
    either way, so a workflow can score the lead or alert someone.

    With an `Idempotency-Key` header, sending the same request again (a workflow retrying
    after a timeout) returns the first answer and changes nothing.
    """
    if payload.website:
        # A bot: answer as if all went well, so it has no reason to try another way.
        logger.info("intake: lead with a filled honeypot dropped")
        return Response(status_code=status.HTTP_202_ACCEPTED)
    if idempotency_key and (done := _replay(session, idempotency_key, response)):
        return done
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
    if idempotency_key:
        session.add(
            IntakeRequest(
                key=idempotency_key,
                contact_id=contact.id,
                created=created,
                activity_id=result.activity_id,
            )
        )
    # Two requests with the same new key at the same moment: the second one gets a 409.
    commit_or_409(session, "a request with this Idempotency-Key is being processed")
    return result
