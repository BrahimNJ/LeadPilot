"""The API key check every router but /health goes through."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.auth import find_key
from app.config import get_settings
from app.models import ApiKey, utcnow
from app.routers.deps import SessionDep

# Both declared, so the interactive docs offer either in their Authorize dialog.
bearer = HTTPBearer(auto_error=False, description="`Authorization: Bearer lp_...`")
key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="`X-API-Key: lp_...`")

# Writing the last use on every request would turn each read into a write.
LAST_USED_PRECISION = timedelta(minutes=1)


def require_api_key(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
    header_key: Annotated[str | None, Security(key_header)],
) -> ApiKey | None:
    """The caller's key, or None when keys aren't required. Refuses with a 401 otherwise."""
    if not get_settings().require_api_key:
        return None
    secret = credentials.credentials if credentials else header_key
    record = find_key(session, secret) if secret else None
    if record is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "a valid API key is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    now = utcnow()
    last = record.last_used_at
    if last is None or now - _aware(last) >= LAST_USED_PRECISION:
        record.last_used_at = now
        session.commit()
    return record


def _aware(moment: datetime) -> datetime:
    # SQLite gives naive datetimes back, even from a timezone-aware column.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


ApiKeyDep = Depends(require_api_key)
