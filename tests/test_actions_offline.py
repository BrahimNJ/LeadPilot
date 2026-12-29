from datetime import timedelta

import pytest

from app.actions.proposers import OfflineProposer, Request
from app.actions.schemas import Plan
from app.ai.context import load
from app.models import Contact, utcnow
from tests.crm_records import kibo


@pytest.fixture
def crm(session):
    return kibo(session)


def test_a_quiet_deal_gets_a_follow_up_task_and_a_draft(session, crm):
    plan = OfflineProposer().propose(Request(load(session, crm.contact)))

    task, email = plan.actions
    assert (task.kind, task.title, task.due_in_days, task.deal_id) == (
        "create_task",
        "Follow up on Kibo rollout",
        1,
        crm.deal.id,
    )
    assert email.kind == "draft_email" and email.body.startswith("Hi Sarah,")
    assert "No contact for 12 days while 'Kibo rollout' is in proposal." in plan.summary


def test_a_close_date_that_has_passed_is_flagged(session, crm):
    crm.deal.expected_close = (utcnow() - timedelta(days=3)).date()
    crm.contact.activities[0].occurred_at = utcnow()
    session.flush()

    plan = OfflineProposer().propose(Request(load(session, crm.contact)))

    (fix,) = plan.actions
    assert fix.title == "Update the expected close date of Kibo rollout"


def test_a_contact_with_no_history_gets_a_first_call(session):
    new = Contact(first_name="Lea", last_name="Roy", email="lea@x.io")
    session.add(new)
    session.flush()

    (call,) = OfflineProposer().propose(Request(load(session, new))).actions

    assert call.title == "First call with Lea"


def test_nothing_to_do_says_so(session, crm):
    crm.contact.activities[0].occurred_at = utcnow()
    session.flush()

    plan = OfflineProposer().propose(Request(load(session, crm.contact)))

    assert plan.actions == []
    assert plan.summary == "Nothing needs attention: last contact 0 days ago."


def test_feedback_is_not_pretended_to_be_used(session, crm):
    previous = Plan(
        summary="s", actions=OfflineProposer().propose(Request(load(session, crm.contact))).actions
    )

    plan = OfflineProposer().propose(
        Request(load(session, crm.contact), feedback="Call instead", previous=previous)
    )

    assert plan.actions == previous.actions
    assert "can't take feedback into account" in plan.summary
