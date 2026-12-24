"""`python -m app.mcp_server` (or `leadpilot-mcp`): LeadPilot over stdio, for a local MCP client.

The client, such as Claude Desktop, starts this process and talks to it on stdin and stdout.
It reads the same settings as the API, from the environment or `.env`: point DATABASE_URL at
the CRM's database.
"""


def main() -> None:  # pragma: no cover  (wiring only; tested through a real subprocess)
    from app.config import get_settings
    from app.db import SessionLocal, engine
    from app.mcp_server.server import build_server
    from app.memory.embeddings import from_settings
    from app.migrations import migrate

    settings = get_settings()
    if settings.run_migrations:
        migrate(engine)
    build_server(SessionLocal, from_settings(settings)).run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
