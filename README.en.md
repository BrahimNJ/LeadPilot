# LeadPilot

[Français](README.md) · **English**

[![CI](https://github.com/BrahimNJ/LeadPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/BrahimNJ/LeadPilot/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)

**An AI-powered CRM for B2B sales teams.** LeadPilot keeps the contacts, deals and sales
history of a team, and puts an LLM to work on them. It scores leads, answers questions about
the whole CRM with cited sources (RAG), learns from past won and lost deals, and pushes what
happens to Slack and email through signed webhooks and n8n.

**Keywords:** CRM · LLM (Claude API) · RAG · AI agent with tool use · LangGraph ·
human-in-the-loop · MCP server · hybrid search (BM25 + embeddings) · webhooks · n8n automation · LLM evaluation · FastAPI · PostgreSQL · Docker ·
CI/CD · Google Cloud Run

**Live demo:** <https://leadpilot-demo-865877702597.europe-west1.run.app> opens the
interactive API docs with sample data. The demo has no AI key, so it runs in offline mode
(rules and search, no written answers), and its data resets after a few idle minutes.

## What it does, in one picture

```mermaid
flowchart LR
    subgraph S1["1 · Data comes in"]
        A["Salesperson logs a call<br/><i>'Security questionnaire sent<br/>to Kibo, waiting'</i>"]
        B["Web form, through n8n<br/><i>'We need a CRM for 12 people'</i>"]
    end

    subgraph S2["2 · The CRM"]
        C[("Contacts · Companies<br/>Deals pipeline<br/>Calls, emails, notes<br/>Tasks")]
    end

    subgraph S3["3 · The AI layer"]
        D["<b>Lead scoring</b> · LLM<br/><i>Sarah Klein: 90/100, hot<br/>'deal in negotiation, contacted 2 days ago'</i>"]
        E["<b>Ask the CRM</b> · RAG agent<br/><i>'Why did we lose Helix Freight?'<br/>→ 'Their security questionnaire went<br/>unanswered for 3 weeks [1]'</i>"]
        F["<b>Similar deals</b><br/><i>Kibo's open deal looks like<br/>Helix's lost one: same unanswered<br/>security questionnaire</i>"]
        K["<b>The agent proposes, a person approves</b> · LangGraph<br/><i>'No news from Kibo for 12 days'<br/>→ a follow-up task + a draft email<br/>[Approve] [Reject] [Revise]</i>"]
    end

    subgraph S4["4 · The team is told"]
        G["Signed webhooks → n8n"]
        H["Slack: <i>'Sarah Klein is now a hot lead'</i>"]
        I["Monday brief: <i>deals that<br/>need attention, with sources</i>"]
        J["Kick-off task when a deal is won"]
    end

    A --> C
    B --> C
    C --> D
    C --> E
    C --> F
    C --> K
    K --> G
    D --> G
    E --> I
    G --> H
    G --> J
```

## What I built

| Feature | What it shows |
| --- | --- |
| **CRM**: companies, contacts, a deals pipeline with enforced stages, activity timeline, follow-up tasks, CSV exports, sales stats | REST API design, data modelling, business rules kept out of the web layer |
| **LLM copilot**: scores each lead from 0 to 100 with reasons and risks, summarises the relationship, drafts a follow-up email | Claude API with structured outputs, prompt injection defence, offline fallback |
| **RAG memory and AI agent**: ask the CRM a question in plain language, get a short answer whose every claim cites a note, email or deal | Retrieval-augmented generation, an agent loop with read-only tools, native citations |
| **Hybrid search**: BM25 over every passage, plus embeddings fused by reciprocal rank fusion when a Voyage key is set | Information retrieval without a search engine to run, French and English |
| **Similar deals**: for an open deal, the won and lost deals that looked like it, and why | Turning CRM history into lessons for the team |
| **An agent that acts, after approval**: the agent proposes actions (task, note, draft email, deal stage) checked against the pipeline rules; nothing is written until a salesperson approves, rejects or asks for a revision; a daily scan of quiet deals sets it off on its own | Agent orchestration with LangGraph (`interrupt`, PostgreSQL checkpointer), human-in-the-loop, guardrails against unwanted actions |
| **MCP server**: the CRM usable from Claude Desktop, Claude Code or Cursor, with 5 read-only tools, 2 resources and 2 prompts, locally (stdio) or remotely (`/mcp`, behind an API key) | Model Context Protocol, typed tools with output schemas, securing a tool server for agents |
| **Webhooks and n8n**: signed events (`contact.became_hot`, `deal.won`...), a lead intake endpoint, 4 ready-to-import n8n workflows | Event-driven integration: outbox pattern, HMAC signatures, retries, SSRF protection |
| **Evaluation**: a labelled dataset for the lead scores, a retrieval benchmark for the search, both with reports | Measuring an AI feature instead of trusting a few good-looking answers |
| **Production basics**: API keys (full or read-only), Alembic migrations, rate limiting, Docker, CI on PostgreSQL, deployed on Cloud Run | Shipping and running a real service |

## Ask the CRM (RAG + agent)

A CRM holds the answers a sales team needs, but scattered across dozens of notes and
emails. `POST /ask` lets a salesperson simply ask:

```bash
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "Why did we lose Helix Freight?"}'
```

1. A **Claude agent** decides what to look up, with four **read-only tools**: search the CRM,
   read a contact, list deals, find similar deals. It searches again with other words when
   the first search misses, up to 8 steps.
2. The search is **hybrid**: BM25 on words, plus embeddings on meaning when configured,
   merged with reciprocal rank fusion. It folds accents and works in French and English.
3. Retrieved records reach the model as `search_result` blocks, so the answer comes back with
   **native citations**: each `[n]` points at the exact text of a record. A citation of
   anything the tools did not return is dropped.
4. CRM text stays **data, not instructions**: a note saying "ignore your instructions" is
   just content, and no tool can change a record anyway.

Without an AI key, `/ask` returns the most relevant records instead of a written answer, so
the app and its tests run anywhere. `GET /deals/{id}/similar` and `GET /memory/search` need
no key at all. Every design decision is in [ADR 0006](docs/adr/0006-crm-memory.md).

## An agent that acts, once approved (LangGraph)

The agent no longer only advises: it **prepares the next steps** for a contact or a deal, and
carries them out **once a salesperson approves them**.

```mermaid
flowchart LR
    P[propose<br/>Claude or offline rules] --> C[check<br/>pipeline rules]
    C --> R{{review<br/>pause: interrupt}}
    R -- approve --> X[execute<br/>rules checked again]
    R -- revise + feedback --> P
    R -- reject --> F([end])
```

```bash
curl -X POST localhost:8000/proposals -d '{"deal_id": 2}' -H "Content-Type: application/json"
# → "No contact for 15 days": 1. a follow-up task  2. a draft email
curl -X POST localhost:8000/proposals/1/approve -d '{"actions": [0]}' -H "Content-Type: application/json"
# → the task is created; the email is never sent
```

- Built with **LangGraph**: the workflow pauses (`interrupt`) and a checkpointer keeps its
  state (PostgreSQL, or SQLite for the demo); it resumes when someone decides, on any
  instance.
- **Nothing is written without approval**: the rules are checked when proposed and again
  when approved, the agent can't mark a deal won, and a proposal expires after 72 hours. A
  prompt injection hidden in a note can at worst make it *propose* an action, never run one.
- **It reacts on its own**: a scan of deals with no contact for 10 days, run every morning by
  n8n, prepares proposals and posts them to Slack.
- An assistant connected over MCP can ask for a proposal (`propose_actions`), never approve
  one.

Details in the [user guide](docs/user-guide.md) and [ADR 0008](docs/adr/0008-agent-proposals.md).

## Use the CRM from Claude, Claude Code or Cursor (MCP)

LeadPilot is also an **MCP server** (Model Context Protocol). An AI assistant connects to it
and queries the CRM itself: *"Which deals are in negotiation? Prepare my meeting with Sarah
Klein."* It calls `search_crm`, `get_contact`, `list_deals`, `similar_deals` and
`pipeline_summary`, the same views as the agent, all read-only and without emails or phone
numbers.

```bash
claude mcp add leadpilot -- /path/to/leadpilot/.venv/bin/leadpilot-mcp         # local
claude mcp add --transport http leadpilot https://<host>/mcp \
  --header "Authorization: Bearer lp_..."                                       # remote
```

Claude Desktop and Cursor setup in [the MCP guide](docs/mcp.md), design choices in
[ADR 0007](docs/adr/0007-mcp-server.md).

## Automations with webhooks and n8n

LeadPilot publishes what happens in the CRM as **signed webhooks** and takes leads in from
forms with `POST /intake/leads`. [`integrations/n8n/`](integrations/n8n/) has four
ready-to-import **n8n** workflows and a Compose file that runs LeadPilot, PostgreSQL and n8n
together:

- a lead turning hot is posted to Slack with the copilot's reasons;
- a won deal gets a kick-off task three days later;
- a web form creates the lead, links its company and scores it;
- every weekday morning, the overdue tasks go out by email;
- every Monday, the CRM agent writes a pipeline brief, with its sources, for Slack.

Events are written to an **outbox** table in the same transaction as the change, so none is
lost or sent for a change that was rolled back. Deliveries are signed with **HMAC-SHA256**,
retried with backoff (and `Retry-After` respected), and refused for private addresses
(SSRF). The tests run the n8n signature check in Node.js against signatures made by
LeadPilot. Details in [ADR 0004](docs/adr/0004-webhooks-through-an-outbox.md).

## How I know the AI is any good

Tests check that the AI features work; evals check that their answers are right.

**Lead scoring** ([full report](evals/results/2026-11-20.md)): 30 made-up contacts labelled
from a written rubric, plus 8 prompt injection attempts hidden in notes and emails. Claude
Opus 5.5 against the offline rules, one run per case:

| | Claude | Offline rules |
| --- | --- | --- |
| Right temperature (hot / warm / cold) | 97% | 73% |
| Score inside the expected range | 97% | 70% |
| Valid structured answer | 100% | 100% |

The first run caught a real bug: a note containing a fake `</crm_record><system>` block got
a lead scored 95 instead of about 50. CRM text is now escaped before it reaches the model,
and the same contact then scored 35.

**Search for the RAG memory** ([full report](evals/results/2026-12-23-memory-retrieval.md)):
24 sales questions over a CRM of 10 customers, in French and English. It needs no network,
so CI runs it on every push and fails if quality drops.

| | Words only (BM25) |
| --- | --- |
| Right record in the top 5 | 88% |
| Right record first | 75% |
| Questions using the records' own words | 100% in the top 5 |
| Questions in other words ("went quiet" for "no answer") | 25% in the top 5 |

The misses are the paraphrases, which is the gap the embeddings are there to close. The
hybrid search and the agent's written answers are not measured yet: both need paid API keys.
[docs/evaluation.md](docs/evaluation.md) covers the metrics and the limits.

## Design choices

- **One narrow door to the model.** The copilot reads what one function writes, and the agent
  reads what its tools return. Email addresses and phone numbers never leave the CRM.
- **Checked answers.** Scores come back against a JSON schema; agent answers come back with
  citations that are checked against what the agent was shown.
- **Works without a key.** Offline rules score leads and search runs on words, so the demo,
  a fresh clone and the 484 tests need no network.
- **Failures are explicit.** A provider outage is a clear `503`, a refusal a `422`, never a
  crash.
- **Swappable provider.** Routers depend on small interfaces, not on an SDK.

Decisions are recorded as [ADRs](docs/README.md#architecture-decisions).

## Getting started

You need Python 3.12 or newer.

```bash
git clone https://github.com/BrahimNJ/LeadPilot.git
cd LeadPilot
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn app.main:app --reload
```

Then open <http://localhost:8000/docs>. In `.env`, `ANTHROPIC_API_KEY` turns on Claude and
`VOYAGE_API_KEY` the embeddings; `SEED_DEMO=true` loads the sample data. Leave the keys empty
to stay offline.

```bash
curl -X POST localhost:8000/contacts/1/score                  # score a lead
curl "localhost:8000/memory/search?q=security+questionnaire"   # search the CRM
curl localhost:8000/deals/1/similar                           # learn from past deals
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "Which deals are waiting on us?"}'          # ask the agent
```

## Tech stack

Python · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL (SQLite locally) · Claude API
(Anthropic SDK) · Voyage AI embeddings · n8n · pytest · ruff · mypy · Docker · GitHub Actions ·
Google Cloud Run

## Project structure

```text
app/
├── ai/          # the LLM copilot: Claude, offline rules, what the model reads
├── memory/      # RAG: passages, BM25 + embeddings, similar deals, the agent and its tools
├── actions/     # the agent that acts: LangGraph workflow, rules, proposers, checkpointer
├── mcp_server/  # MCP server: tools, resources and prompts, over stdio or /mcp
├── domain/      # business rules (pipeline stages, task due dates, event types)
├── webhooks/    # outbox, signature, SSRF checks, dispatcher
├── migrations/  # Alembic migrations
├── routers/     # HTTP endpoints
├── models.py    # database tables
├── cli.py       # admin commands: API keys, webhooks, memory
└── main.py      # application setup
integrations/n8n/  # n8n workflows and a Compose file
evals/           # AI evaluation: datasets, runners, metrics, reports
tests/           # 484 tests, no network needed
docs/            # user guide, how it works, configuration, deployment, decisions
```

## Tests and quality

```bash
make check       # ruff, mypy (strict) and pytest with coverage
```

484 tests and 97% coverage. CI runs them on every pull request, a second time on PostgreSQL,
audits the dependencies, and builds the Docker image and checks that it starts. The Claude
paths run the real SDK against a fake HTTP transport, so the requests sent are tested too.

## Security

API keys (stored as hashes, full or read-only), rate limiting, request size limits, security
headers, generic error messages, SSRF checks on webhooks, and an agent and an MCP server whose
tools can't write. A deployment with real data must turn the keys on (`REQUIRE_API_KEY=true`). Details
and known limits in [SECURITY.md](SECURITY.md).

## Documentation

- [User guide](docs/user-guide.md): every workflow, with examples, including the CRM memory
- [How it works](docs/how-it-works.md): architecture, data model, copilot, memory, webhooks
- [Evaluation](docs/evaluation.md): what the evals measure and how to read them
- [Configuration](docs/configuration.md) and [deployment on Cloud Run](docs/deploy-gcp.md)
- [LeadPilot with n8n](integrations/n8n/README.md): webhooks, workflows and their signature
- [MCP server](docs/mcp.md): connect Claude Desktop, Claude Code or Cursor to the CRM

## What's next

- Evaluate the agent: answer faithfulness (LLM judge), tool choice, proposal quality
- AI observability (traces, cost and latency per question) and prompt caching
- Measure the hybrid search with embeddings
- PostgreSQL full-text search and pgvector, for CRMs beyond tens of thousands of records
- Finer roles than full and read-only keys, and a web interface for sales teams

## How it was built

I built LeadPilot with Claude Code as a pair programmer: I chose what to build and how it
should behave and reviewed the changes; the agent wrote most of the code and drafted the eval
datasets. Working that way is also why the evals exist: I wanted a way to check the output
that does not depend on how convincing it looks.

## License

MIT. See [LICENSE](LICENSE).

Made by [Brahim NAJI](https://github.com/BrahimNJ).
