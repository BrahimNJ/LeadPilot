# How LeadPilot works

For how to use the API, see the [user guide](user-guide.md).

## Architecture

LeadPilot is a single FastAPI service in front of a relational database, with an optional
call to Claude.

```mermaid
flowchart LR
    client[API client or browser] --> mw[Middleware]
    assistant[Claude Desktop, Claude Code, Cursor] --> mcp[MCP server]
    mcp --> memory
    mw --> routers[Routers]
    routers --> domain[Pipeline rules]
    routers --> db[(PostgreSQL or SQLite)]
    routers --> port{{Copilot protocol}}
    port --> offline[Offline rules]
    port --> claude[Claude API]
    routers --> memory[CRM memory]
    memory --> agent[Agent loop]
    agent --> claude
    memory --> voyage[Voyage embeddings]
    routers --> proposals[Proposals workflow]
    proposals --> claude
    proposals --> checkpoints[(Checkpointer)]
    routers --> outbox[(Webhook outbox)]
    dispatcher[Dispatcher] --> outbox
    dispatcher --> receivers[n8n and other receivers]
```

| Folder | Role | Depends on |
| --- | --- | --- |
| `app/domain/` | Business rules | Nothing: plain Python |
| `app/ai/` | The copilot and what the model reads | Domain, models |
| `app/memory/` | Search, similar deals and the agent that answers questions | AI, models |
| `app/actions/` | Proposals: the LangGraph workflow, its rules, proposers and checkpointer | Domain, AI, models |
| `app/crm.py` | Writes shared by the API and approved proposals | Domain, models |
| `app/mcp_server/` | The CRM as MCP tools, resources and prompts, over stdio or `/mcp` | Memory, models |
| `app/webhooks/` | Events: queued, signed, delivered | Domain, models |
| `app/routers/` | HTTP endpoints | Everything above |
| `app/migrations/` | Alembic migrations of the schema | Models |
| `app/models.py` | Database tables | SQLAlchemy |
| `app/schemas.py` | What goes in and out of the API | Pydantic |
| `app/middleware.py` | Checks applied to every request | FastAPI |

## The life of a request

Take `POST /deals/1/stage`. Going through the layers from the outside in:

1. **CORS**, only if `CORS_ORIGINS` is set.
2. **Request ID**: reuses a harmless incoming `X-Request-ID` or creates one, then logs the
   method, path, status and duration.
3. **Security headers** are added to the response.
   With `REQUIRE_API_KEY` on, the key is checked once the route is matched (`401` without one).
4. **Rate limit**, if enabled. Over the limit, the request stops here with a `429`.
5. **Body limit**: a body that is too large stops here with a `413`.
6. **FastAPI** matches the route and validates the input against a schema (`422` if invalid).
7. **The router** opens a database session for this request and loads the deal (`404` if missing).
8. **The domain** decides: `check_transition` accepts the move or raises an error with a reason.
9. **The router** commits and returns the deal as JSON.

Anything unexpected is caught at the very top: the traceback goes to the logs, and the client
gets a generic `500` with the request ID.

## Data model

```mermaid
erDiagram
    COMPANY |o--o{ CONTACT : employs
    CONTACT ||--o{ DEAL : has
    CONTACT ||--o{ ACTIVITY : has
    CONTACT ||--o{ TASK : has
    DEAL |o--o{ TASK : "moves forward"
    COMPANY {
        string name
        string domain UK
        string industry
        string size
    }
    CONTACT {
        string email UK
        string role
        datetime last_contacted_at
        int score
        json score_details
        string score_model
    }
    DEAL {
        string title
        int amount
        string stage
        date expected_close
        datetime closed_at
    }
    ACTIVITY {
        string kind
        string subject
        text body
        datetime occurred_at
    }
    TASK {
        string title
        date due_date
        datetime done_at
    }
```

Foreign keys carry the delete rules: a company's contacts are unlinked (`SET NULL`), a contact's
deals, activities and tasks are removed (`CASCADE`), and a deleted deal's tasks are unlinked
(`SET NULL`). SQLite only applies these when asked to on each
connection, which `build_engine` does.

Amounts are whole euros: deal sizes are estimates, so cents would be false precision.

Four more tables sit beside the CRM: `api_keys` (a hash and a prefix per key),
`webhook_subscriptions`, `webhook_deliveries` (the outbox, deleted with their subscription)
and `intake_requests` (the idempotency keys of `POST /intake/leads`).

The schema is changed only through Alembic migrations in `app/migrations/versions/`, applied
at startup. CI applies them to an empty database and fails if they differ from the models.

## Webhooks

```mermaid
sequenceDiagram
    participant R as Router
    participant DB as Database
    participant D as Dispatcher
    participant N as Receiver (n8n)
    R->>DB: change + one delivery per subscriber, one transaction
    loop every WEBHOOK_DISPATCH_INTERVAL seconds
        D->>DB: claim due deliveries for 2 minutes
        D->>D: check the URL and what its host resolves to
        D->>N: POST, signed with the subscription's secret
        N-->>D: 2xx, or an error
        D->>DB: delivered, or the next attempt time
    end
```

- **The outbox.** `emit()` adds the deliveries to the session of the change that caused them,
  so they are committed together or not at all. A crash after the commit loses nothing: the
  deliveries are still in the table. The reasoning is in
  [ADR 0004](adr/0004-webhooks-through-an-outbox.md).
- **The claim.** The dispatcher pushes `next_attempt_at` two minutes ahead before sending, so
  a second instance doesn't send the same delivery; on PostgreSQL it also skips rows another
  dispatcher has locked. If it dies mid-way, the delivery comes back after the lease.
- **Retries.** After a failure: 1 minute, 5 minutes, 30 minutes, 2 hours, 12 hours, then
  `failed`, or longer when a `429` or `503` asks for it with `Retry-After`. A `410 Gone`
  pauses the webhook. Delivery is at least once; the event ID lets a receiver drop duplicates.
- **SSRF.** A URL must be `https`, and its host must not be this machine or a private address,
  checked when the webhook is saved and again, after DNS resolution, before each send.
  Redirects are not followed.
- **The signature.** `t=<time>,v1=<HMAC-SHA256 of "t.body">`, the scheme Stripe uses: the
  timestamp in the signed message lets a receiver refuse replays.

## Pipeline rules

```mermaid
stateDiagram-v2
    direction LR
    [*] --> lead
    lead --> qualified
    qualified --> proposal
    proposal --> negotiation
    negotiation --> won
    lead --> lost
    qualified --> lost
    proposal --> lost
    negotiation --> lost
    won --> [*]
    lost --> [*]
```

Stages can also be skipped going forward, except `won`, which needs `negotiation`. Going back
is refused because it would hide how long a deal really took. The rules live in
`app/domain/pipeline.py`, with no web or database code, so they are tested on their own.

## The copilot

Routers only know the small `Copilot` protocol. On the first copilot call,
`get_copilot` picks an implementation: `ClaudeCopilot` if `ANTHROPIC_API_KEY` is set,
`OfflineCopilot` otherwise. The reasoning is in [ADR 0001](adr/0001-copilot-boundary.md).

```mermaid
sequenceDiagram
    participant R as Router
    participant C as render()
    participant M as Claude
    R->>R: load contact, deals, activities
    R->>C: build the record
    C-->>R: text, 50 latest activities at most
    R->>M: system prompt + crm_record + task
    M-->>R: JSON matching the schema
    R->>R: validate, store the score
```

Four rules keep this safe:

- **One door out.** `render()` in `app/ai/context.py` writes all the text the model receives.
  The contact's email address and phone number aren't sent.
- **Data stays data.** The record sits in `<crm_record>` tags, and the system prompt says that
  anything inside is not an instruction.
- **Checked answers.** Claude answers against a Pydantic schema. An answer that doesn't fit
  becomes a `503`, never a crash.
- **Humans send the emails.** Follow-ups are returned as drafts and never stored or sent.

### The offline score

Without an API key, the score is plain arithmetic, starting from 10:

| Signal | Points |
| --- | --- |
| Best open deal is `lead` / `qualified` / `proposal` / `negotiation` | +15 / +30 / +45 / +60 |
| Last activity within 14 days | +20 |
| Last activity more than 45 days ago | -10 |
| 3 activities or more | +5 |

The result is kept between 0 and 100. Sarah in the demo data: 10 + 60 (negotiation) + 20
(contacted 2 days ago) = 90, hot.

## The CRM memory

The memory answers questions from the whole CRM. The decisions behind it are in
[ADR 0006](adr/0006-crm-memory.md).

```mermaid
sequenceDiagram
    participant U as Salesperson
    participant A as POST /ask
    participant M as Claude
    participant T as Tools
    participant S as Hybrid search
    U->>A: "Why did we lose Helix Freight?"
    A->>M: question + tool definitions
    M->>T: search_crm("Helix Freight lost")
    T->>S: sync the index, then BM25 (+ embeddings) fused by RRF
    S-->>T: best passages
    T-->>M: search_result blocks
    M-->>A: answer with citations
    A->>A: drop citations of passages it was never shown
    A-->>U: answer, [n] markers, cited records, tool calls
```

- **Passages.** Each activity and each deal becomes a passage that says who, when and what
  (`app/memory/documents.py`). They are kept in `memory_documents`, with a digest, so only a
  changed passage is embedded again. The index catches up with the CRM before each search.
- **Two rankings, one list.** BM25 ranks by words, with accents folded and French and English
  stopwords dropped. Embeddings, with `VOYAGE_API_KEY`, rank by meaning. Reciprocal rank
  fusion merges them: a passage scores 1/(60 + rank) in each list.
- **Similar deals.** A deal's profile is its passage and its contact's activities. Closed
  deals of other customers are ranked the same way, by words and by mean embedding.
- **The agent.** A loop on the Messages API, at most 8 model calls. Its four tools only read,
  check their input with Pydantic, and return passages as `search_result` blocks, which
  Claude cites natively. CRM text reaches the model inside those blocks, as data.

## Proposals

The agent prepares actions; a person approves them; then they run. The workflow is a
LangGraph graph (`app/actions/graph.py`):

```mermaid
flowchart LR
    start([POST /proposals, the scan, or MCP]) --> propose
    propose[propose: Claude or offline rules] --> check[check: pipeline rules]
    check -- nothing approvable --> done([no_action])
    check --> review{{review: interrupt, wait for a person}}
    review -- approve --> execute[execute: rules again, then the writes]
    review -- revise + feedback --> propose
    review -- reject --> rejected([rejected])
    execute --> executed([executed])
```

- `review` calls `interrupt()`: the run stops and its state goes to the checkpointer under
  the proposal's thread ID. `POST /proposals/{id}/approve` or `/reject` resumes it with
  `Command(resume=decision)`, from any instance.
- The state holds only JSON. The database session and the proposer travel in the run's
  context (`Deps`), so a checkpoint never holds a connection or a client.
- The checkpointer follows `DATABASE_URL` (`app/actions/checkpoints.py`): PostgreSQL's own
  database, a `<file>.checkpoints` file beside a SQLite one, or memory.
- `agent_proposals` is what the API lists: status, actions with the rules' verdicts,
  results, feedback, expiry. `app/actions/service.py` keeps it in step with the graph, and
  deletes a run's checkpoints once the proposal is decided.
- Approved actions go through `app/crm.py`, the same writes the API makes, so they queue
  the same webhook events (`task.created`, `deal.lost`...).
- `app/actions/scan.py` finds open deals with no contact for a while, and starts a proposal
  for each, unless one is already pending.

## The MCP server

The same read-only views the agent uses are also offered to any MCP client: Claude Desktop,
Claude Code, Cursor or another agent. `build_server` in `app/mcp_server/server.py` declares five
tools (`search_crm`, `get_contact`, `list_deals`, `similar_deals`, `pipeline_summary`), each
with an output schema and the read-only hint, two resources (the pipeline, a contact's record)
and two prompts. It runs two ways:

- **stdio**: `leadpilot-mcp` (or `make mcp`), started by the client on the user's machine, on
  the database `DATABASE_URL` names. Its logs go to stderr, as stdout carries the protocol.
- **Streamable HTTP**: `/mcp` on the API itself, stateless and answering in JSON, behind the
  API keys and a Host header check. Its session manager runs for the app's life, in the
  lifespan next to the webhook dispatcher.

How to connect each client is in [the MCP guide](mcp.md), and the choices in
[ADR 0007](adr/0007-mcp-server.md).

## How it is tested

The tests need no network and no key. Each one gets its own in-memory database, built with the
app's engine settings. CI runs the same suite a second time on PostgreSQL 17, the production
database. The Claude path runs the real SDK against a fake HTTP transport, which
checks both the request sent and how the answer is read. CI also audits dependencies, then
builds the container and calls `/health` on it. The memory's search quality is measured on
a fixed dataset by `evals/memory.py` in the same run, and CI fails if it drops.
