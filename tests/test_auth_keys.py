from app.auth import KEY_PREFIX, create_key, find_key, hash_key, revoke_key
from app.models import ApiKey


def test_a_new_key_is_random_prefixed_and_stored_hashed(session):
    first = create_key(session, "n8n")
    second = create_key(session, "n8n")

    assert first.secret.startswith(KEY_PREFIX)
    assert first.secret != second.secret
    assert len(first.secret) > 40
    stored = session.get(ApiKey, first.record.id)
    assert stored.key_hash == hash_key(first.secret)
    assert first.secret not in (stored.key_hash, stored.prefix)
    assert first.secret.startswith(stored.prefix)


def test_a_key_is_found_from_its_secret(session):
    new = create_key(session, "n8n")

    assert find_key(session, new.secret).id == new.record.id
    assert find_key(session, new.secret + "x") is None
    assert find_key(session, "not-a-key") is None


def test_a_revoked_key_is_no_longer_found(session):
    new = create_key(session, "old laptop")

    assert revoke_key(session, new.record.id) is True
    revoked_at = session.get(ApiKey, new.record.id).revoked_at
    assert revoke_key(session, new.record.id) is True

    assert find_key(session, new.secret) is None
    assert session.get(ApiKey, new.record.id).revoked_at == revoked_at
    assert revoke_key(session, 999) is False


def test_keys_have_full_access_unless_created_read_only(session):
    assert create_key(session, "n8n").record.scope == "full"
    assert create_key(session, "dashboard", scope="read").record.scope == "read"
