from datetime import UTC, date, datetime

from app.memory.documents import MAX_CHARS, activity_passage, deal_passage
from app.models import Activity, Company, Contact, Deal

COMPANY = Company(id=1, name="Helio", industry="Energy", size="51-200")
CONTACT = Contact(id=7, first_name="Ines", last_name="Moreau", email="i@h.io", role="CTO")
WHEN = datetime(2026, 11, 3, 10, tzinfo=UTC)


def test_an_activity_passage_says_who_when_and_what():
    activity = Activity(
        id=12,
        kind="email",
        subject="Security review",
        body="Send the SOC 2 report.",
        occurred_at=WHEN,
    )

    passage = activity_passage(activity, CONTACT, COMPANY)

    assert passage.source == "activity:12"
    assert passage.contact_id == 7
    assert passage.title == "Email with Ines Moreau (Helio) on 2026-11-03: Security review"
    assert passage.text == "Security review\nSend the SOC 2 report."


def test_a_long_body_is_cut():
    activity = Activity(id=1, kind="note", subject="Thread", body="x" * 10_000, occurred_at=WHEN)

    assert len(activity_passage(activity, CONTACT, None).text) == MAX_CHARS


def test_a_deal_passage_lists_the_facts_that_make_deals_alike():
    deal = Deal(
        id=3,
        title="Helio pilot",
        amount=8000,
        stage="lost",
        contact_id=7,
        created_at=WHEN,
        expected_close=date(2026, 12, 1),
        closed_at=WHEN,
    )

    passage = deal_passage(deal, CONTACT, COMPANY)

    assert passage.source == "deal:3"
    assert passage.title == "Deal 'Helio pilot' (lost, 8000 EUR)"
    for fact in ("contact role: CTO", "industry: Energy", "amount: 8000 EUR", "stage: lost"):
        assert fact in passage.text


def test_the_digest_changes_with_the_text():
    a = Activity(id=1, kind="note", subject="A", body="", occurred_at=WHEN)
    b = Activity(id=1, kind="note", subject="B", body="", occurred_at=WHEN)

    assert activity_passage(a, CONTACT, None).digest != activity_passage(b, CONTACT, None).digest
