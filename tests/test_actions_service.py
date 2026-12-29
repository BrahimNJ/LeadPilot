from datetime import timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from app.actions.graph import build
from app.actions.proposers import OfflineProposer
from app.actions.service import InvalidDecision, ProposalClosed, Proposals
from app.ai.copilot import CopilotUnavailable
from app.models import Task, WebhookDelivery, WebhookSubscription, utcnow
from tests.crm_records import kibo


@pytest.fixture
def crm(session):
    session.add(
        WebhookSubscription(
            url="https://n8n.example/hook",
            events=["proposal.created", "proposal.executed", "task.created"],
            secret="s",
        )
    )
    return kibo(session)


@pytest.fixture
def proposals():
    saver = InMemorySaver()
    return Proposals(build(saver), saver, OfflineProposer(), max_revisions=1)


def events(session):
    return [d.event for d in session.scalars(select(WebhookDelivery).order_by(WebhookDelivery.id))]


def test_a_proposal_waits_for_review_and_announces_itself(session, crm, proposals):
    proposal = proposals.start(session, crm.contact, crm.deal)

    assert proposal.status == "pending"
    assert proposal.deal_id == crm.deal.id
    assert [a["kind"] for a in proposal.actions] == ["create_task", "draft_email"]
    assert proposal.model == "offline-rules"
    assert proposal.expires_at > utcnow() + timedelta(hours=71)
    assert events(session) == ["proposal.created"]


def test_approving_runs_the_actions_and_closes_it(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)

    proposals.approve(session, proposal)

    assert proposal.status == "executed" and proposal.decided_at is not None
    assert [r["status"] for r in proposal.results] == ["done", "done"]
    assert events(session) == [
        "proposal.created",
        "task.created",
        "task.created",
        "proposal.executed",
    ]


def test_a_proposal_is_decided_once(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)
    proposals.approve(session, proposal)

    with pytest.raises(ProposalClosed, match="is executed"):
        proposals.approve(session, proposal)
    with pytest.raises(ProposalClosed):
        proposals.reject(session, proposal, None, revise=False)


def test_rejecting_writes_nothing(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)

    proposals.reject(session, proposal, "Not now", revise=False)

    assert (proposal.status, proposal.feedback) == ("rejected", "Not now")
    assert [t.title for t in session.scalars(select(Task))] == ["Send the pricing grid"]


def test_a_revision_keeps_it_pending_up_to_the_limit(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)

    proposals.reject(session, proposal, "Call instead", revise=True)

    assert (proposal.status, proposal.revisions) == ("pending", 1)
    with pytest.raises(InvalidDecision, match="no more than 1 revisions"):
        proposals.reject(session, proposal, "Again", revise=True)


@pytest.mark.parametrize(
    ("chosen", "message"),
    [([], "at least one"), ([0, 0], "twice"), ([7], "no action 7")],
)
def test_a_choice_must_fit_the_proposal(session, crm, proposals, chosen, message):
    proposal = proposals.start(session, crm.contact)

    with pytest.raises(InvalidDecision, match=message):
        proposals.approve(session, proposal, chosen)
    assert proposal.status == "pending"


def test_an_action_that_failed_the_rules_cannot_be_chosen(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)
    proposal.actions = [proposal.actions[0] | {"problem": "an open task already has this title"}]

    with pytest.raises(InvalidDecision, match="can't be approved"):
        proposals.approve(session, proposal, [0])


def test_an_expired_proposal_cannot_be_approved(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)
    proposal.expires_at = utcnow() - timedelta(minutes=1)

    with pytest.raises(ProposalClosed, match="expired"):
        proposals.approve(session, proposal)
    assert proposal.status == "expired"
    assert [t.title for t in session.scalars(select(Task))] == ["Send the pricing grid"]


def test_a_lost_checkpoint_closes_the_proposal(session, crm, proposals):
    proposal = proposals.start(session, crm.contact)
    proposals.checkpointer.delete_thread(proposal.thread_id)  # as after a demo restart

    with pytest.raises(ProposalClosed, match="can't be resumed"):
        proposals.approve(session, proposal)
    assert proposal.status == "expired"


def test_overdue_proposals_expire_in_bulk(session, crm, proposals):
    old = proposals.start(session, crm.contact)
    old.expires_at = utcnow() - timedelta(hours=1)
    fresh = proposals.start(session, crm.contact, goal="another one")
    session.flush()

    assert proposals.expire_overdue(session) == 1
    assert (old.status, fresh.status) == ("expired", "pending")


def test_nothing_to_do_is_closed_at_once(session, crm, proposals):
    crm.contact.activities[0].occurred_at = utcnow()
    session.flush()

    proposal = proposals.start(session, crm.contact)

    assert (proposal.status, proposal.actions) == ("no_action", [])
    assert events(session) == []


def test_a_proposer_failure_leaves_no_paused_run(session, crm):
    class Down:
        model = "down"

        def propose(self, request):
            raise CopilotUnavailable("the AI provider could not be reached")

    saver = InMemorySaver()
    proposals = Proposals(build(saver), saver, Down())

    with pytest.raises(CopilotUnavailable):
        proposals.start(session, crm.contact)
    assert list(saver.list(None)) == []
