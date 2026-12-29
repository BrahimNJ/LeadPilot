from datetime import date

import pytest
from sqlalchemy import select

from app.actions.execute import run
from app.actions.schemas import ProposedAction
from app.models import Activity, Task, WebhookDelivery, WebhookSubscription
from tests.crm_records import kibo

TODAY = date(2026, 12, 29)


@pytest.fixture
def crm(session):
    return kibo(session)


def action(**fields):
    defaults = {"kind": "create_task", "title": "Chase the questionnaire", "reason": "r"}
    return ProposedAction(**(defaults | fields))


def test_a_task_is_created_with_its_due_date_and_deal(session, crm):
    result = run(session, crm.contact, 0, action(due_in_days=2, deal_id=crm.deal.id), TODAY)

    task = session.get(Task, int(result.record.split(":")[1]))
    assert result.status == "done"
    assert (task.title, task.due_date, task.deal_id) == (
        "Chase the questionnaire",
        date(2026, 12, 31),
        crm.deal.id,
    )


def test_a_note_lands_in_the_timeline(session, crm):
    result = run(session, crm.contact, 1, action(kind="log_note", body="No answer yet."), TODAY)

    note = session.get(Activity, int(result.record.split(":")[1]))
    assert (note.kind, note.subject, note.body) == (
        "note",
        "Chase the questionnaire",
        "No answer yet.",
    )


def test_a_draft_email_becomes_a_task_to_send_it_and_is_never_sent(session, crm):
    draft = action(kind="draft_email", title="Questionnaire", body="Hi Sarah, any news?")

    result = run(session, crm.contact, 0, draft, TODAY)

    task = session.get(Task, int(result.record.split(":")[1]))
    assert task.title == "Send the email: Questionnaire"
    assert task.due_date == TODAY
    assert result.detail == "Hi Sarah, any news?"
    # Nothing is logged as sent: the only email in the timeline is the earlier one.
    emails = session.scalars(select(Activity).where(Activity.kind == "email")).all()
    assert [e.subject for e in emails] == ["Security questionnaire sent"]


def test_a_deal_moves_and_its_events_are_queued(session, crm):
    session.add(
        WebhookSubscription(url="https://n8n.example/hook", events=["deal.lost"], secret="s")
    )
    session.flush()

    result = run(
        session, crm.contact, 0, action(kind="move_deal", deal_id=crm.deal.id, stage="lost"), TODAY
    )

    assert result.record == f"deal:{crm.deal.id}"
    assert crm.deal.stage == "lost" and crm.deal.closed_at is not None
    assert [d.event for d in session.scalars(select(WebhookDelivery))] == ["deal.lost"]


def test_an_action_that_no_longer_fits_is_skipped(session, crm):
    crm.deal.stage = "negotiation"  # moved by hand since the proposal
    session.flush()

    result = run(
        session,
        crm.contact,
        3,
        action(kind="move_deal", deal_id=crm.deal.id, stage="proposal"),
        TODAY,
    )

    assert (result.index, result.status, result.record) == (3, "skipped", None)
    assert result.detail == "cannot move a deal back from negotiation to proposal"
    assert crm.deal.stage == "negotiation"
