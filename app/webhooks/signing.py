"""Webhook secrets and the signature that proves a delivery comes from LeadPilot."""

import secrets

SECRET_PREFIX = "whsec_"


def new_secret() -> str:
    return SECRET_PREFIX + secrets.token_urlsafe(32)
