# Security policy

## Reporting a vulnerability

Please use GitHub's private reporting: **Security → Report a vulnerability** on this
repository. Please don't open a public issue for a security problem.

Only the latest release is supported.

## What the application does today

- Validates every request body and query parameter against a schema
- Uses parameterised queries through SQLAlchemy; `%` and `_` in search terms are plain text
- Sends security headers on every response, and returns a generic 500 with a request ID
- Limits request body size, and optionally requests per client (`RATE_LIMIT_PER_MINUTE`)
- Treats CRM content as data in copilot prompts (see [ADR 0001](docs/adr/0001-copilot-boundary.md))
- CRM memory agent: its tools only read, check their input, and never return contact emails
  or phone numbers. CRM text reaches the model as `search_result` blocks, as data, and a
  citation of a record the tools did not return is dropped
  (see [ADR 0006](docs/adr/0006-crm-memory.md))
- Proposals: the agent writes nothing on its own. Each proposed action is checked against
  the pipeline rules when proposed and again when a person approves it; the schema forbids
  marking a deal won; emails are never sent. Approving takes a full API key, and no MCP tool
  can approve (see [ADR 0008](docs/adr/0008-agent-proposals.md))
- Runs in the container as a non-root user
- Webhooks: refuses URLs to this machine or a private network, at creation and after DNS
  resolution before each send (`WEBHOOK_ALLOW_PRIVATE_URLS` lifts this for local use), follows
  no redirects, and signs each delivery with an HMAC-SHA256 of a timestamp and the body
- Checks an API key on every request but `/health` when `REQUIRE_API_KEY` is on. Keys are
  256 random bits, stored as a SHA-256 hash, shown once at creation, and can be revoked
- MCP server: the same read-only tools as the CRM agent, declared read-only to clients. `/mcp`
  takes the same API keys (any valid key, read-only included) and only accepts the Host headers
  in `MCP_ALLOWED_HOSTS`, localhost by default, against DNS rebinding
  (see [ADR 0007](docs/adr/0007-mcp-server.md))

## Known limits

- **API keys are off by default**, so the public demo opens without one. A deployment holding
  real data must set `REQUIRE_API_KEY=true`, or stay private
  (`--no-allow-unauthenticated`, as in the [deployment guide](docs/deploy-gcp.md)).
- A key has full access, or read-only access (`GET` only). There are no finer roles, such as
  access to some contacts only.
- Webhook secrets are stored readable, as they must be to sign; database access reveals them.
  A leaked secret is replaced with `POST /webhooks/{id}/rotate-secret`.
- The DNS check and the connection are two lookups, so a host that changes its address in
  between (DNS rebinding) could still reach a private address. Keep internal services behind
  their own authentication.
- The intake honeypot stops simple bots only. A public form also needs the rate limit, or a
  captcha in front of it.
- Proposals are approved per API key, not per person: there are no user accounts yet, so
  anyone with a full key can approve any proposal. The scan and each proposal may call the
  model: on an instance with `ANTHROPIC_API_KEY`, keep API keys on and the rate limit set.
- An MCP client sends what the tools return to the model its user chose, outside LeadPilot's
  control. The tools leave out emails and phone numbers, but notes and summaries go out:
  connect only assistants your data may go to, with one read-only key per client.
- `POST /ask` makes up to 8 model calls per question. Anyone who can reach an instance with
  `ANTHROPIC_API_KEY` set can spend on it: keep API keys on, and the rate limit, on any such
  instance. The public demo runs without the key.
- A prompt injection hidden in a note can't make the agent change anything, as no tool
  writes, but it could still mislead the written answer; the citations let a reader check it.
- The rate limiter counts per process, so with several instances the limit is per instance.
- The public demo holds sample data only. Anyone can edit it, and it resets regularly.
