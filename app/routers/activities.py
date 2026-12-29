from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.crm import add_activity
from app.models import Activity, Contact
from app.routers.deps import PaginationDep, SessionDep, get_or_404, paginate
from app.schemas import ActivityIn, ActivityKind, ActivityOut, Page

router = APIRouter(prefix="/contacts/{contact_id}/activities", tags=["activities"])


@router.post("", status_code=status.HTTP_201_CREATED)
def log_activity(contact_id: int, payload: ActivityIn, session: SessionDep) -> ActivityOut:
    contact = get_or_404(session, Contact, contact_id)
    activity = add_activity(
        session, contact, payload.kind, payload.subject, payload.body, payload.occurred_at
    )
    session.commit()
    session.refresh(activity)
    return ActivityOut.model_validate(activity)


@router.get("")
def timeline(
    contact_id: int,
    session: SessionDep,
    page: PaginationDep,
    kind: ActivityKind | None = None,
) -> Page[ActivityOut]:
    get_or_404(session, Contact, contact_id)
    query = select(Activity).where(Activity.contact_id == contact_id)
    if kind is not None:
        query = query.where(Activity.kind == kind)

    order = (Activity.occurred_at.desc(), Activity.id.desc())
    return paginate(session, query, page, ActivityOut, *order)


@router.delete("/{activity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_activity(contact_id: int, activity_id: int, session: SessionDep) -> None:
    contact = get_or_404(session, Contact, contact_id)
    activity = session.get(Activity, activity_id)
    # An activity of another contact is reported as missing, not deleted through this URL.
    if activity is None or activity.contact_id != contact.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"activity {activity_id} not found")

    session.delete(activity)
    session.flush()
    # Last contact = the most recent activity left, or none.
    contact.last_contacted_at = session.scalar(
        select(func.max(Activity.occurred_at)).where(Activity.contact_id == contact.id)
    )
    session.commit()
