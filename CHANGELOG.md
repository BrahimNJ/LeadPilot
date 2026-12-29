# Changelog

All notable changes to LeadPilot. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [Unreleased]

## [0.8.0] - 2026-12-29

### Added

- The README is in French by default, with the English version in `README.en.md`
- An MCP server: `search_crm`, `get_contact`, `list_deals`, `similar_deals` and
  `pipeline_summary` as read-only tools with output schemas, the pipeline and contact records
  as resources, and two prompts. Over stdio (`leadpilot-mcp`, `make mcp`) or Streamable HTTP
  on `/mcp`, behind the API keys ([ADR 0007](docs/adr/0007-mcp-server.md), [guide](docs/mcp.md))
- `MCP_HTTP_ENABLED` and `MCP_ALLOWED_HOSTS` settings
- `make mcp-inspect` opens the server in the MCP Inspector
- **Proposals, an agent that acts once approved**: `POST /proposals` asks the agent for up
  to five next steps on a contact or a deal (a task, a note, a draft email, a deal moved
  on), each checked against the pipeline rules. Nothing is written until a person approves
  some or all with `POST /proposals/{id}/approve`; `/reject` turns them down or, with
  `revise`, sends them back with feedback. A LangGraph workflow pauses for the decision
  (`interrupt`), its state in a checkpointer on PostgreSQL, SQLite or memory. Claude writes
  the plan as structured output, or offline rules without a key
  ([ADR 0008](docs/adr/0008-agent-proposals.md))
- `POST /proposals/scan`, `python -m app.cli proposals scan|pending` and the n8n workflow
  `daily-proposals.json`: proposals for open deals gone quiet, every weekday
- `proposal.created` and `proposal.executed` webhook events
- MCP tools `propose_actions` and `pending_proposals`; no tool can approve
- `PROPOSAL_TTL_HOURS`, `PROPOSAL_MAX_REVISIONS` and `PROPOSAL_SCAN_QUIET_DAYS` settings

### Changed

- `/stats` and the agent's contact and deal views are plain functions, shared with the MCP
  server
- Creating a task, logging an activity and moving a deal are shared writes (`app/crm.py`),
  so the API and approved proposals apply the same rules and queue the same events

## [0.7.0] - 2026-12-23

### Added

- **CRM memory**: every note, email, call, meeting and deal is searchable with
  `GET /memory/search`, in French or English. Hybrid search: BM25 always, and embeddings
  merged by reciprocal rank fusion when `VOYAGE_API_KEY` is set
- **CRM agent**: `POST /ask` answers a question in plain language. A Claude agent searches
  the CRM with four read-only tools and answers with citations of the records it rests on.
  Without `ANTHROPIC_API_KEY` it returns the best matching records instead
- `GET /deals/{id}/similar`: won and lost deals of other customers that look like this one,
  with the words they share and the passages that make them alike
- `POST /memory/reindex` and `python -m app.cli memory reindex|search`
- n8n workflow `weekly-pipeline-brief.json`: every Monday, the agent's brief on the deals
  that need attention, posted to Slack
- Retrieval eval, `python -m evals.memory`, run in CI: 88% of questions find their answer in
  the top 5, 100% of those in the records' words
- Demo data: three closed deals with a history, for the memory to learn from
- Migration 0006 creates the `memory_documents` index

## [0.6.2] - 2026-12-22

### Added

- Webhook deliveries respect `Retry-After` on a `429` or `503`, a `410 Gone` pauses the
  webhook, and each request carries `X-LeadPilot-Attempt`
- `GET /webhooks/events` lists the event types, `GET /webhooks/deliveries/{id}` shows what a
  delivery carries, and lists filter by `event` and by `active`
- `/health` reports `webhooks_pending`, the deliveries waiting to go out
- A honeypot field, `website`, on `POST /intake/leads`: a lead that fills it gets `202` and is
  not stored

## [0.6.1] - 2026-12-22

### Added

- Read-only API keys: `python -m app.cli keys create NAME --read-only` (`make key-read`)
  makes a key that can call every `GET` and gets `403` on anything else. Existing keys keep
  full access, and `keys list` shows each key's scope

- Old webhook deliveries are deleted: delivered and failed ones after
  `WEBHOOK_RETENTION_DAYS` (30 by default), once an hour by the background loop, or with
  `python -m app.cli webhooks prune --days N`

## [0.6.0] - 2026-12-20

### Security

- CRM text is escaped before it is placed in the copilot prompt, so a note can no longer
  close the record with a fake tag and inject a "system" rule. Found by the prompt
  injection eval (`inject-02`)
- `WEBHOOKS_ENABLED=false` removes the webhook endpoints, as on the public demo, where any
  visitor could otherwise make the server call any URL

### Added

- Webhooks: subscribe a URL to CRM events (`contact.created`, `contact.scored`,
  `contact.became_hot`, `deal.stage_changed`, `deal.won`, `task.completed`, ...) with
  `POST /webhooks`. Events are queued in the same transaction as the change (outbox), signed
  with HMAC-SHA256, delivered in the background with 6 attempts over about 15 hours, and can
  be listed, pinged, retried and dispatched on demand. URLs to private networks are refused
- An n8n integration in `integrations/n8n/`: three workflows (hot leads to Slack and a
  kick-off task for won deals, a web form to a scored lead, a daily digest of overdue tasks)
  and a Compose file running LeadPilot, PostgreSQL and n8n
- `POST /intake/leads` takes a lead from a form or a workflow: finds the contact by email or
  creates it, links its company by domain or name, keeps the message as a note, publishes
  `lead.received`, and honours an `Idempotency-Key` header
- API keys: with `REQUIRE_API_KEY=true` every endpoint but `/health` needs a key, sent as
  `Authorization: Bearer` or `X-API-Key`. Keys are created, listed and revoked with
  `python -m app.cli keys` (`make key NAME=...`), stored hashed, and record their last use
- Database migrations with Alembic. The app applies them at startup (`RUN_MIGRATIONS`), a
  database created by an older version is adopted with its data, and CI fails if the models
  and the migrations drift apart
- An evaluation suite for the lead scoring copilot (`make eval`): 30 labelled synthetic
  contacts and 8 prompt injection cases scored by the real model, compared with the
  offline rules, with a markdown report of accuracy, stability, injection resistance,
  latency and cost
- `POST /tasks/{id}/snooze` pushes a task back by 1 to 90 days, counting from today for a
  late or undated task (#56)

### Changed

- The schema is created by the migrations instead of `create_all` at startup
- `httpx` is now a runtime dependency, used to deliver webhooks

## [0.5.0] - 2026-11-17

### Added

- Follow-up tasks: create them on a contact, optionally linked to a deal; list them per
  contact or in an agenda (`overdue`, `today`, `week`); complete, reopen, edit and delete
  them. `/stats` counts open and overdue tasks, the copilot reads open tasks, and the demo
  data includes some (#53)
- `GET /contacts/{id}/activities?kind=` filters the timeline by kind (#51)
- `GET /deals/export` downloads deals as CSV, with the list filters (#51)

### Changed

- Every list endpoint shares one pagination helper; the company contacts list now has a
  stable order for namesakes (#49)

## [0.4.0] - 2026-11-11

### Added

- `DELETE /contacts/{id}/activities/{activity_id}` removes an activity logged by mistake (#46)
- `GET /contacts/export` downloads contacts as CSV, with the list filters (#46)
- `GET /deals?overdue=true` lists open deals past their expected close date (#43)
- CI runs the test suite on PostgreSQL 17 too, through `TEST_DATABASE_URL` (#41)

### Changed

- Faster cold starts: the Anthropic SDK is only loaded when an API key is set, and the
  deployment uses startup CPU boost. The demo went from 18 s to 4.5 s (#39)
- CI uses `actions/checkout` and `actions/setup-python` v7

### Security

- The CSV export prefixes text that a spreadsheet would run as a formula (#46)

## [0.3.0] - 2026-11-09

### Added

- `GET /contacts?sort=score` and `GET /stats`, a sales overview (#33)
- User guide, how-it-works, configuration reference and two ADRs (#34)
- `SECURITY.md` and a dependency audit in CI (#32)

### Security

- Security headers on every response (#32)
- Rate limit per client with `RATE_LIMIT_PER_MINUTE`, and request body limits (#32)
- Unexpected errors return a generic 500 with a request ID (#32)
- The deployment guide uses dedicated, least-privilege service accounts (#32)

### Fixed

- `%` and `_` in search terms no longer act as wildcards, and terms are capped at 100
  characters (#32)

## [0.2.0] - 2026-11-05

### Added

- Edit (`PUT /deals/{id}`) and delete (`DELETE /deals/{id}`) deals (#20)
- Search companies by name or domain with `GET /companies?q=` (#21)
- List a company's contacts with `GET /companies/{id}/contacts` (#21)
- Filter contacts by lead score with `GET /contacts?min_score=` (#21)
- `X-Request-ID` on every response, written in the request log (#22)
- `LOG_LEVEL` and `CORS_ORIGINS` settings (#22)
- Sample data at startup with `SEED_DEMO=true`, and `/` redirects to the docs (#22)
- Public demo on Cloud Run, documented in `docs/deploy-gcp.md` (#22)
- Dependabot, pre-commit hooks, a Makefile, coverage in CI and a contributing guide (#23)

### Fixed

- Foreign keys are now enforced on SQLite: deleting a contact also deletes its deals
  instead of leaving them behind (#19)

## [0.1.0] - 2026-11-04

First release: companies, contacts, a forward-only deals pipeline, an activity timeline,
and a Claude copilot for lead scoring, relationship summaries and follow-up drafts, with
an offline fallback. Container image and Cloud Run deployment guide.

[0.8.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.6.2...v0.7.0
[0.6.2]: https://github.com/BrahimNJ/LeadPilot/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/BrahimNJ/LeadPilot/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/BrahimNJ/LeadPilot/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/BrahimNJ/LeadPilot/releases/tag/v0.1.0
