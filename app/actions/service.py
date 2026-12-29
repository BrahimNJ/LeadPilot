"""Proposals end to end: the graph's runs, and the `agent_proposals` row that tracks each.

The row is what people see and filter; the graph's checkpoint is what lets the run resume.
A proposal is decided once: approved (its actions run), rejected, or expired. Asking for
another try keeps it pending, with a new plan.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.actions.graph import Decision, Deps
from app.actions.proposers import Proposer
from app.actions.schemas import ProposalOut
from app.crm import as_utc
from app.domain.events import EventType
from app.models import AgentProposal, Contact, Deal, utcnow
from app.webhooks.outbox import dump, emit

Trigger = Literal["request", "scan", "mcp"]


class ProposalClosed(Exception):
    """The proposal can't take a decision any more: decided, expired or lost."""


class InvalidDecision(ValueError):
    """The decision does not fit the proposal, such as an action that does not exist."""


@dataclass
class Proposals:
    graph: Any
    checkpointer: BaseCheckpointSaver[Any]
    proposer: Proposer
    ttl: timedelta = timedelta(hours=72)
    max_revisions: int = 2

    def start(
        self,
        session: Session,
        contact: Contact,
        deal: Deal | None = None,
        goal: str | None = None,
        trigger: Trigger = "request",
    ) -> AgentProposal:
        """Propose actions for the contact, and pause for review. The caller commits."""
        proposal = AgentProposal(
            thread_id=uuid.uuid4().hex,
            status="pending",
            trigger=trigger,
            goal=goal,
            contact_id=contact.id,
            deal_id=deal.id if deal is not None else None,
            model=self.proposer.model,
            expires_at=utcnow() + self.ttl,
        )
        session.add(proposal)
        session.flush()
        start = {
            "contact_id": contact.id,
            "deal_id": proposal.deal_id,
            "goal": goal,
            "revisions": 0,
        }
        try:
            self._run(session, proposal, start)
        except Exception:
            # The caller rolls the row back; the half-run must not linger either.
            self.checkpointer.delete_thread(proposal.thread_id)
            raise
        if proposal.status == "pending":
            emit(session, EventType.PROPOSAL_CREATED, {"proposal": dump(ProposalOut, proposal)})
        return proposal

    def approve(
        self, session: Session, proposal: AgentProposal, actions: list[int] | None = None
    ) -> AgentProposal:
        """Carry out these actions (all that passed the rules, by default)."""
        self._check_open(proposal)
        if actions is not None:
            self._check_choice(proposal, actions)
        decision: Decision = {"decision": "approve", "actions": actions}
        self._run(session, proposal, Command(resume=decision))
        emit(session, EventType.PROPOSAL_EXECUTED, {"proposal": dump(ProposalOut, proposal)})
        return proposal

    def reject(
        self, session: Session, proposal: AgentProposal, feedback: str | None, revise: bool
    ) -> AgentProposal:
        """Turn it down, or send it back with feedback for another plan."""
        self._check_open(proposal)
        if revise and proposal.revisions >= self.max_revisions:
            raise InvalidDecision(f"no more than {self.max_revisions} revisions per proposal")
        proposal.feedback = feedback
        decision: Decision = {"decision": "revise" if revise else "reject", "feedback": feedback}
        self._run(session, proposal, Command(resume=decision))
        return proposal

    def _run(self, session: Session, proposal: AgentProposal, input: Any) -> None:
        deps = Deps(session, self.proposer, utcnow().date(), self.max_revisions)
        config = _config(proposal)
        self.graph.invoke(input, config, context=deps)
        state = self.graph.get_state(config)
        values = state.values
        proposal.summary = values.get("summary", "")
        proposal.actions = values.get("actions", [])
        proposal.model = values.get("model", proposal.model)
        proposal.revisions = values.get("revisions", 0)
        if state.next == ("review",):
            return  # paused again, waiting for a person
        if "results" in values:
            proposal.results = values["results"]
            self._close(proposal, "executed")
        elif values.get("decision") is None:
            self._close(proposal, "no_action")
        else:
            self._close(proposal, "rejected")

    def _check_open(self, proposal: AgentProposal) -> None:
        if proposal.status != "pending":
            raise ProposalClosed(f"proposal {proposal.id} is {proposal.status}")
        if as_utc(proposal.expires_at) <= utcnow():
            self._close(proposal, "expired")
            raise ProposalClosed(f"proposal {proposal.id} expired at {proposal.expires_at}")
        if self.graph.get_state(_config(proposal)).next != ("review",):
            # Its checkpoint is gone, as on the demo after a restart: nothing can resume it.
            self._close(proposal, "expired")
            raise ProposalClosed(f"proposal {proposal.id} can't be resumed; ask for a new one")

    @staticmethod
    def _check_choice(proposal: AgentProposal, chosen: list[int]) -> None:
        if not chosen:
            raise InvalidDecision("choose at least one action, or reject the proposal")
        if len(set(chosen)) != len(chosen):
            raise InvalidDecision("an action is chosen twice")
        for index in chosen:
            if not 0 <= index < len(proposal.actions):
                raise InvalidDecision(f"proposal {proposal.id} has no action {index}")
            if problem := proposal.actions[index].get("problem"):
                raise InvalidDecision(f"action {index} can't be approved: {problem}")

    def _close(self, proposal: AgentProposal, status: str) -> None:
        proposal.status = status
        proposal.decided_at = utcnow()
        # The run is over: its checkpoints are of no further use.
        self.checkpointer.delete_thread(proposal.thread_id)

    def expire_overdue(self, session: Session) -> int:
        """Expire every pending proposal past its deadline; how many there were."""
        overdue = session.scalars(
            select(AgentProposal).where(
                AgentProposal.status == "pending", AgentProposal.expires_at <= utcnow()
            )
        ).all()
        count = 0
        for proposal in overdue:
            self._close(proposal, "expired")
            count += 1
        return count


def _config(proposal: AgentProposal) -> Any:
    return {"configurable": {"thread_id": proposal.thread_id}}
