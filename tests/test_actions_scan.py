from datetime import timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.actions.graph import build
from app.actions.proposers import OfflineProposer
from app.actions.scan import quiet_deals, scan
from app.actions.service import Proposals
from app.models import Activity, Contact, Deal, utcnow
from tests.crm_records import kibo


@pytest.fixture
def crm(session):
    return kibo(session)


@pytest.fixture
def proposals():
    saver = InMemorySaver()
    return Proposals(build(saver), saver, OfflineProposer())


def test_a_deal_quiet_for_longer_than_the_threshold_is_found(session, crm):
    assert quiet_deals(session, days=10) == [crm.other_deal, crm.deal]  # never touched first
    assert quiet_deals(session, days=15) == [crm.other_deal]


def test_closed_deals_and_recent_contact_are_left_out(session, crm):
    crm.other_deal.stage = "lost"
    session.add(
        Activity(contact=crm.contact, kind="call", subject="Catch-up", occurred_at=utcnow())
    )
    session.flush()

    assert quiet_deals(session, days=10) == []


def test_the_scan_proposes_once_per_deal(session, crm, proposals):
    first = scan(session, proposals, days=10)
    session.flush()
    second = scan(session, proposals, days=10)

    assert [(p.deal_id, p.trigger, p.status) for p in first] == [
        (crm.other_deal.id, "scan", "pending"),
        (crm.deal.id, "scan", "pending"),
    ]
    assert second == []


def test_the_scan_is_capped(session, crm, proposals):
    lone = Contact(first_name="Al", last_name="Bo", email="al@bo.io")
    session.add_all([Deal(title=f"D{i}", amount=1, contact=lone) for i in range(4)])
    session.flush()

    assert len(scan(session, proposals, days=10, limit=3)) == 3


def test_a_deal_is_quiet_by_its_contacts_latest_activity(session, crm):
    crm.contact.activities[0].occurred_at = utcnow() - timedelta(days=30)
    session.add(
        Activity(
            contact=crm.contact, kind="note", subject="n", occurred_at=utcnow() - timedelta(days=2)
        )
    )
    session.flush()

    assert crm.deal not in quiet_deals(session, days=10)
