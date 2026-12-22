"""API keys: how they are made, stored and checked."""

import hashlib
import secrets
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiKey, utcnow

KEY_PREFIX = "lp_"
# full: every endpoint; read: GET only.
Scope = Literal["full", "read"]
# The part of a key shown in lists: `lp_` and 8 characters, about 48 bits.
SHOWN_CHARS = len(KEY_PREFIX) + 8


def hash_key(key: str) -> str:
    # A key is 256 random bits, so a plain SHA-256 is enough: there is nothing to guess,
    # unlike a password, and a fast hash keeps the check cheap on every request.
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass(frozen=True)
class NewKey:
    record: ApiKey
    # Shown once, at creation. Only its hash is kept.
    secret: str


def create_key(session: Session, name: str, scope: Scope = "full") -> NewKey:
    secret = KEY_PREFIX + secrets.token_urlsafe(32)
    record = ApiKey(name=name, prefix=secret[:SHOWN_CHARS], key_hash=hash_key(secret), scope=scope)
    session.add(record)
    session.commit()
    return NewKey(record=record, secret=secret)


def find_key(session: Session, secret: str) -> ApiKey | None:
    """The active key matching `secret`, or None if it is unknown or revoked."""
    if not secret.startswith(KEY_PREFIX):
        return None
    return session.scalar(
        select(ApiKey).where(ApiKey.key_hash == hash_key(secret), ApiKey.revoked_at.is_(None))
    )


def revoke_key(session: Session, key_id: int) -> bool:
    record = session.get(ApiKey, key_id)
    if record is None:
        return False
    if record.revoked_at is None:
        record.revoked_at = utcnow()
        session.commit()
    return True
