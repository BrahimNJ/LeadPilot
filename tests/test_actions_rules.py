import pytest

from app.actions.rules import check, check_all
from app.actions.schemas import ProposedAction
from tests.crm_records import kibo


@pytest.fixture
def crm(session):
    return kibo(session)


def action(**fields):
    defaults = {"kind": "create_task", "title": "Call Sarah", "reason": "r"}
    return ProposedAction(**(defaults | fields))


def test_a_new_task_passes(session, crm):
    assert check(session, crm.contact, action(due_in_days=1)) is None


def test_a_task_that_repeats_an_open_one_does_not(session, crm):
    problem = check(session, crm.contact, action(title="  send the PRICING grid "))

    assert problem == "an open task already has this title"


def test_a_deal_of_another_contact_is_refused(session, crm):
    problem = check(session, crm.contact, action(deal_id=crm.other_deal.id))

    assert problem == f"deal {crm.other_deal.id} is not one of this contact's deals"


def test_a_deal_moves_forward_or_to_lost(session, crm):
    forward = action(kind="move_deal", deal_id=crm.deal.id, stage="negotiation")
    lost = action(kind="move_deal", deal_id=crm.deal.id, stage="lost")

    assert check(session, crm.contact, forward) is None
    assert check(session, crm.contact, lost) is None


def test_a_deal_never_moves_back(session, crm):
    back = action(kind="move_deal", deal_id=crm.deal.id, stage="qualified")

    assert check(session, crm.contact, back) == "cannot move a deal back from proposal to qualified"


def test_moving_a_deal_needs_the_deal_and_the_stage(session, crm):
    assert check(session, crm.contact, action(kind="move_deal", stage="lost")) is not None
    assert check(session, crm.contact, action(kind="move_deal", deal_id=crm.deal.id)) is not None


def test_the_agent_cannot_propose_a_win():
    with pytest.raises(ValueError):
        action(kind="move_deal", stage="won")


def test_an_email_needs_a_body(session, crm):
    assert check(session, crm.contact, action(kind="draft_email", body=" ")) is not None
    assert check(session, crm.contact, action(kind="draft_email", body="Hello")) is None


def test_check_all_keeps_every_action_with_its_verdict(session, crm):
    checked = check_all(session, crm.contact, [action(), action(title="Send the pricing grid")])

    assert [c.problem for c in checked] == [None, "an open task already has this title"]
    assert checked[1].title == "Send the pricing grid"
