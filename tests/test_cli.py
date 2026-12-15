from contextlib import nullcontext

import pytest

from app.auth import find_key
from app.cli import run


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
