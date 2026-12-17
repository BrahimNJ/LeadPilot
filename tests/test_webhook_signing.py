import hashlib
import hmac

from app.webhooks.signing import TOLERANCE_SECONDS, new_secret, sign, verify

SECRET = "whsec_test"
BODY = b'{"type":"deal.won"}'
NOW = 1_766_000_000


def test_the_signature_is_an_hmac_of_time_and_body():
    header = sign(SECRET, BODY, NOW)

    expected = hmac.new(SECRET.encode(), f"{NOW}.".encode() + BODY, hashlib.sha256).hexdigest()
    assert header == f"t={NOW},v1={expected}"


def test_a_fresh_signature_verifies():
    assert verify(SECRET, sign(SECRET, BODY, NOW), BODY, NOW + 10)


def test_a_changed_body_or_secret_fails():
    header = sign(SECRET, BODY, NOW)

    assert not verify(SECRET, header, BODY + b" ", NOW)
    assert not verify("whsec_other", header, BODY, NOW)


def test_an_old_signature_fails_so_it_cannot_be_replayed():
    header = sign(SECRET, BODY, NOW)

    assert verify(SECRET, header, BODY, NOW + TOLERANCE_SECONDS)
    assert not verify(SECRET, header, BODY, NOW + TOLERANCE_SECONDS + 1)


def test_a_malformed_header_fails():
    for header in ["", "v1=abc", f"t={NOW}", "t=soon,v1=abc", "garbage"]:
        assert not verify(SECRET, header, BODY, NOW)


def test_secrets_are_random():
    assert new_secret() != new_secret()
    assert new_secret().startswith("whsec_")
