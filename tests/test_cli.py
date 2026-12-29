from contextlib import nullcontext
from datetime import timedelta

import pytest

from app.auth import find_key
from app.cli import run
from app.models import WebhookDelivery, WebhookSubscription, utcnow


@pytest.fixture
def cli(session):
    def call(*argv):
        # The session stays open for the test: the command gets it without closing it.
        return run(argv, lambda: nullcontext(session))

    return call


def test_create_prints_the_key_once_and_stores_its_hash(cli, session, capsys):
    assert cli("keys", "create", "n8n") == 0

    secret = capsys.readouterr().out.strip().splitlines()[-1]
    assert find_key(session, secret).name == "n8n"


def test_list_shows_the_prefix_and_never_the_secret(cli, capsys):
    cli("keys", "create", "n8n")
    secret = capsys.readouterr().out.strip().splitlines()[-1]

    cli("keys", "list")
    listing = capsys.readouterr().out

    assert "n8n" in listing
    assert "active" in listing
    assert secret[:11] in listing
    assert secret not in listing


def test_revoke_disables_the_key(cli, session, capsys):
    cli("keys", "create", "old laptop")
    secret = capsys.readouterr().out.strip().splitlines()[-1]

    assert cli("keys", "revoke", "1") == 0
    assert find_key(session, secret) is None
    cli("keys", "list")
    assert "revoked" in capsys.readouterr().out


def test_revoking_an_unknown_key_fails(cli, capsys):
    assert cli("keys", "revoke", "42") == 1
    assert "no key with id 42" in capsys.readouterr().err


def test_webhooks_prune_deletes_old_finished_deliveries(cli, session, capsys):
    sub = WebhookSubscription(url="https://n8n.example.com/h", events=["deal.won"], secret="s")
    session.add(sub)
    session.commit()
    old = utcnow() - timedelta(days=10)
    for status in ("delivered", "pending"):
        session.add(
            WebhookDelivery(
                subscription_id=sub.id,
                event_id=status,
                event="deal.won",
                payload={},
                status=status,
                created_at=old,
            )
        )
    session.commit()

    assert cli("webhooks", "prune", "--days", "7") == 0

    assert "1 deliveries deleted." in capsys.readouterr().out
    assert [d.status for d in session.query(WebhookDelivery)] == ["pending"]


def test_a_read_only_key_is_created_and_listed_as_such(cli, session, capsys):
    cli("keys", "create", "dashboard", "--read-only")
    out = capsys.readouterr().out
    secret = out.strip().splitlines()[-1]

    assert out.startswith("read-only key 1 (dashboard)")
    assert find_key(session, secret).scope == "read"
    cli("keys", "list")
    assert "read" in capsys.readouterr().out


def test_an_empty_list_says_how_to_create_a_key(cli, capsys):
    cli("keys", "list")

    assert "keys create NAME" in capsys.readouterr().out


def test_an_unused_key_was_never_used(cli, capsys):
    cli("keys", "create", "n8n")
    capsys.readouterr()

    cli("keys", "list")

    assert "last used never" in capsys.readouterr().out


def test_memory_search_and_reindex(cli, session, capsys):
    from app.models import Activity, Contact

    contact = Contact(first_name="Ines", last_name="Moreau", email="ines@helio.io")
    session.add_all([contact, Activity(contact=contact, kind="call", subject="Pricing objection")])
    session.commit()

    assert cli("memory", "reindex") == 0
    assert capsys.readouterr().out == "1 added, 0 updated, 0 removed, 0 embedded.\n"

    assert cli("memory", "search", "pricing") == 0
    assert "Call with Ines Moreau" in capsys.readouterr().out

    assert cli("memory", "search", "kubernetes") == 0
    assert capsys.readouterr().out == "Nothing matches.\n"


def test_proposals_scan_then_pending(session, proposals, capsys):
    from tests.crm_records import kibo

    crm = kibo(session)

    def call(*argv):
        return run(argv, lambda: nullcontext(session), proposals=lambda: proposals)

    assert call("proposals", "scan", "--days", "10") == 0
    assert call("proposals", "pending") == 0

    out = capsys.readouterr().out
    assert "2 proposals created, waiting for review." in out
    assert f"contact {crm.contact.id}" in out
    assert out.count("  contact ") == 4  # two proposals from the scan, two in the list


def test_proposals_pending_says_when_there_is_none(session, proposals, capsys):
    run(["proposals", "pending"], lambda: nullcontext(session), proposals=lambda: proposals)

    assert capsys.readouterr().out == "No proposal is waiting for a decision.\n"
