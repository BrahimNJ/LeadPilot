# Configuration

LeadPilot reads environment variables, and a `.env` file locally. Every variable is optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./leadpilot.db` | SQLAlchemy URL of the database |
| `ANTHROPIC_API_KEY` | empty | Enables Claude. Empty: the copilot uses its offline rules |
| `LLM_MODEL` | `claude-opus-5-5` | Claude model |
| `LLM_EFFORT` | `medium` | `low`, `medium`, `high`, `xhigh` or `max` |
| `VOYAGE_API_KEY` | empty | Embeddings for the CRM memory. Empty: search on words only |
| `EMBEDDING_MODEL` | `voyage-3.5` | Voyage embedding model |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `CORS_ORIGINS` | `[]` | Browser origins allowed to call the API, as a JSON list |
| `MAX_BODY_BYTES` | `1048576` | Largest request body accepted |
| `RATE_LIMIT_PER_MINUTE` | `0` | Requests per client and per minute. `0` turns it off |
| `TRUST_FORWARDED_FOR` | `false` | Identify clients by the last `X-Forwarded-For` entry |
| `REQUIRE_API_KEY` | `false` | Refuse requests without a valid API key, except `/health` |
| `WEBHOOKS_ENABLED` | `true` | Serve `/webhooks` and deliver events. `false` on a public demo |
| `PROPOSAL_TTL_HOURS` | `72` | Hours a proposal waits for a decision before it expires |
| `PROPOSAL_MAX_REVISIONS` | `2` | Times a person may send a proposal back with feedback |
| `PROPOSAL_SCAN_QUIET_DAYS` | `10` | The scan proposes for open deals with no contact for this long |
| `MCP_HTTP_ENABLED` | `true` | Serve the MCP server on `/mcp`. The stdio server (`leadpilot-mcp`) does not depend on it |
| `MCP_ALLOWED_HOSTS` | `[]` | Host headers `/mcp` accepts, as a JSON list, for example `["crm.example.com"]`. Empty: localhost only |
| `WEBHOOK_DISPATCH_INTERVAL` | `10` | Seconds between two background deliveries. `0`: only `POST /webhooks/dispatch` |
| `WEBHOOK_RETENTION_DAYS` | `30` | Days delivered and failed deliveries are kept. `0`: forever |
| `WEBHOOK_ALLOW_PRIVATE_URLS` | `false` | Let webhooks use `http://` and private addresses, such as a local n8n |
| `RUN_MIGRATIONS` | `true` | Apply the database migrations at startup |
| `SEED_DEMO` | `false` | Add sample records to an empty database at startup |

## Notes

- Turn `REQUIRE_API_KEY` on for any deployment that holds real data. It is off by default so
  that the public demo and a fresh local install open without a key, and the app says so in
  its logs at startup.
- Keep `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` and any database password in a secret manager
  in production.
- With `VOYAGE_API_KEY` set, the text of notes, emails and deals is sent to Voyage AI to be
  embedded. Changing `EMBEDDING_MODEL` re-embeds every passage at the next search.
- Set `TRUST_FORWARDED_FOR=true` only behind a proxy that appends the client address, as Cloud
  Run does. Otherwise a client could pick its own identity.
- Keep `WEBHOOK_ALLOW_PRIVATE_URLS` off on a server: with it on, anyone who can create a
  webhook can make LeadPilot call addresses on its own network, such as a cloud metadata
  service.
- `CORS_ORIGINS` takes full origins, for example `["https://app.example.com"]`.

## Database migrations

The schema is managed with [Alembic](https://alembic.sqlalchemy.org/). The scripts are in
`app/migrations/versions/`, and the app applies them at startup.

```bash
make migrate                          # apply them by hand to DATABASE_URL
make migration MSG="add a column"     # generate one after changing app/models.py
```

Read a generated migration before committing it: autogenerate misses some changes, such as a
renamed column, which it sees as one column dropped and another added.

A database created by version 0.5.0 or older has the tables but no migration history. At the
first start it is marked as being at the first revision, and its data is kept.

With more than one instance, run `alembic upgrade head` once as a release step and set
`RUN_MIGRATIONS=false`, so instances starting together don't race on the same migration.
