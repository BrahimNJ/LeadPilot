from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables (and `.env` locally)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "LeadPilot"
    database_url: str = "sqlite:///./leadpilot.db"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Browser origins allowed to call the API, as a JSON list. Empty: no CORS headers.
    cors_origins: list[str] = []
    # Largest request body accepted, in bytes.
    max_body_bytes: int = 1_048_576
    # Requests per client and per minute. 0 turns the limit off.
    rate_limit_per_minute: int = 0
    # Behind a proxy that appends the real client to X-Forwarded-For (Cloud Run does).
    trust_forwarded_for: bool = False
    # Refuse requests without a valid API key (created with `python -m app.cli keys create`).
    # Off by default so the public demo and a fresh local install open without one.
    require_api_key: bool = False
    # Off: no /webhooks endpoints and no dispatcher, as on the public demo, where anyone
    # could otherwise make the server call any URL.
    webhooks_enabled: bool = True
    # Let webhooks target http:// and private addresses, such as n8n on localhost. Leave it
    # off on a server: a webhook could otherwise make it call its own internal network.
    webhook_allow_private_urls: bool = False
    # Seconds between two runs of the in-process webhook dispatcher. 0 turns it off, for
    # instance when a scheduler calls POST /webhooks/dispatch instead.
    webhook_dispatch_interval: float = 10.0
    # Days a delivered or failed webhook delivery is kept, for its history. 0 keeps them all.
    webhook_retention_days: int = 30
    # Serve the MCP server over Streamable HTTP on /mcp, behind the API keys when they are on.
    mcp_http_enabled: bool = True
    # Host headers /mcp accepts, as a JSON list, e.g. ["leadpilot.example.com"]. Empty: only
    # localhost, which protects a local server from DNS rebinding. A server must list its own.
    mcp_allowed_hosts: list[str] = []
    # Hours a proposal waits for a decision before it expires and can no longer be approved.
    proposal_ttl_hours: int = 72
    # Times a person may send a proposal back for another try.
    proposal_max_revisions: int = 2
    # The scan proposes actions for open deals with no contact for this many days.
    proposal_scan_quiet_days: int = 10
    # Apply the database migrations at startup.
    run_migrations: bool = True
    # Fill an empty database with sample records at startup (public demo).
    seed_demo: bool = False

    # Without a key the copilot runs on transparent offline rules.
    anthropic_api_key: str | None = None
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"

    # Without a key the CRM memory searches on words alone (BM25). With one, passages are
    # also embedded, and a search matches by meaning too.
    voyage_api_key: str | None = None
    embedding_model: str = "voyage-3.5"


@lru_cache
def get_settings() -> Settings:
    return Settings()
