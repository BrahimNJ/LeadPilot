"""Proposals over HTTP: ask the agent for next steps, then approve, reject or revise them."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.actions.checkpoints import Close
from app.actions.scan import MAX_PER_SCAN, scan
from app.actions.schemas import ProposalOut, ProposalStatus
from app.actions.service import InvalidDecision, ProposalClosed, Proposals
from app.actions.setup import from_settings
from app.ai.copilot import CopilotError
from app.config import get_settings
from app.models import AgentProposal, Contact, Deal
from app.routers.copilot import copilot_http_error
from app.routers.deps import PaginationDep, SessionDep, SettingsDep, get_or_404, paginate
from app.schemas import Page

router = APIRouter(prefix="/proposals", tags=["proposals"])

_to_close: list[Close] = []


@lru_cache
def get_proposals() -> Proposals:
    """One service per process, opened on first use: an app that never proposes opens nothing."""
    service, close = from_settings(get_settings())
    _to_close.append(close)
    return service


def close_proposals() -> None:
    while _to_close:
        _to_close.pop()()
    get_proposals.cache_clear()


ProposalsDep = Annotated[Proposals, Depends(get_proposals)]


class ProposalIn(BaseModel):
    contact_id: int | None = Field(default=None, description="The contact to propose for.")
    deal_id: int | None = Field(
        default=None, description="Or one deal: the proposal is then about its contact."
    )
    goal: str | None = Field(
        default=None, max_length=300, examples=["Get the security review signed off"]
    )

    @model_validator(mode="after")
    def _one_target(self) -> "ProposalIn":
        if self.contact_id is None and self.deal_id is None:
            raise ValueError("give a contact_id or a deal_id")
        return self


class ApproveIn(BaseModel):
    actions: list[int] | None = Field(
        default=None, description="The indexes to carry out; absent: every approvable action."
    )


class RejectIn(BaseModel):
    feedback: str | None = Field(default=None, max_length=1000)
    revise: bool = Field(default=False, description="true: propose again, with the feedback.")


@contextmanager
def _decision(session: SessionDep) -> Iterator[None]:
    """Turn the service's errors into HTTP ones, keeping what must be kept."""
    try:
        yield
    except ProposalClosed as exc:
        session.commit()  # an expiry found on the way is a fact worth saving
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except InvalidDecision as exc:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except CopilotError as exc:
        session.rollback()
        raise copilot_http_error(exc) from exc
    session.commit()


def _out(session: SessionDep, proposal: AgentProposal) -> ProposalOut:
    session.refresh(proposal)
    return ProposalOut.model_validate(proposal)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_proposal(body: ProposalIn, session: SessionDep, proposals: ProposalsDep) -> ProposalOut:
    """Ask the agent for next steps. Nothing changes in the CRM until a person approves."""
    deal = None
    contact_id = body.contact_id
    if body.deal_id is not None:
        deal = get_or_404(session, Deal, body.deal_id)
        if contact_id is not None and deal.contact_id != contact_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"deal {deal.id} is not this contact's"
            )
        contact_id = deal.contact_id
    assert contact_id is not None  # ProposalIn requires one of the two
    contact = get_or_404(session, Contact, contact_id)
    with _decision(session):
        proposal = proposals.start(session, contact, deal, body.goal)
    return _out(session, proposal)


@router.get("")
def list_proposals(
    session: SessionDep,
    page: PaginationDep,
    proposals: ProposalsDep,
    status: ProposalStatus | None = None,
    contact_id: int | None = None,
) -> Page[ProposalOut]:
    """Proposals, newest first: `status=pending` is the review queue."""
    if proposals.expire_overdue(session):
        session.commit()
    query = select(AgentProposal)
    if status is not None:
        query = query.where(AgentProposal.status == status)
    if contact_id is not None:
        query = query.where(AgentProposal.contact_id == contact_id)
    order = (AgentProposal.created_at.desc(), AgentProposal.id.desc())
    return paginate(session, query, page, ProposalOut, *order)


@router.post("/scan")
def scan_quiet_deals(
    session: SessionDep, proposals: ProposalsDep, settings: SettingsDep
) -> list[ProposalOut]:
    """Propose next steps for open deals gone quiet (no contact for PROPOSAL_SCAN_QUIET_DAYS).

    At most 10 per scan; a deal with a pending proposal is skipped.
    """
    with _decision(session):
        found = scan(session, proposals, settings.proposal_scan_quiet_days, MAX_PER_SCAN)
    return [_out(session, p) for p in found]


@router.get("/{proposal_id}")
def get_proposal(proposal_id: int, session: SessionDep) -> ProposalOut:
    return ProposalOut.model_validate(get_or_404(session, AgentProposal, proposal_id))


def _locked(session: SessionDep, proposal_id: int) -> AgentProposal:
    # FOR UPDATE on PostgreSQL: two approvals at once wait for each other, and the second
    # finds the proposal decided.
    proposal = session.get(AgentProposal, proposal_id, with_for_update=True)
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"proposal {proposal_id} not found")
    return proposal


@router.post("/{proposal_id}/approve")
def approve_proposal(
    proposal_id: int, body: ApproveIn, session: SessionDep, proposals: ProposalsDep
) -> ProposalOut:
    """Carry out the approved actions. The rules are checked again before each one."""
    proposal = _locked(session, proposal_id)
    with _decision(session):
        proposals.approve(session, proposal, body.actions)
    return _out(session, proposal)


@router.post("/{proposal_id}/reject")
def reject_proposal(
    proposal_id: int, body: RejectIn, session: SessionDep, proposals: ProposalsDep
) -> ProposalOut:
    """Turn the proposal down, or send it back with feedback (`revise`) for another plan."""
    proposal = _locked(session, proposal_id)
    with _decision(session):
        proposals.reject(session, proposal, body.feedback, body.revise)
    return _out(session, proposal)
