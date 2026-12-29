# LeadPilot user guide

This guide walks through a typical sales day with the API. Every example was run against
the app and can be copied as is.

## Where to try it

- **Public demo:** <https://leadpilot-demo-865877702597.europe-west1.run.app> opens the
  interactive docs, with sample data. Click an endpoint, then **Try it out**. The demo resets
  itself after a few idle minutes and allows 120 requests per minute.
- **On your machine:** follow [Getting started](../README.en.md#getting-started), then open
  <http://localhost:8000/docs>. To start with the sample data, set `SEED_DEMO=true` in `.env`.

The `curl` examples below use a local server. For the demo, replace `localhost:8000` with its
address and add `-d ''` to a `POST` that has no body: Google's front end requires a length.

## API keys

A deployment with `REQUIRE_API_KEY=true` answers `401` to any request without a valid key,
except `/health`. Keys are created on the server, and the secret is printed only once:

```bash
make key NAME=n8n                      # or: python -m app.cli keys create n8n
python -m app.cli keys list            # id, first characters, state, last use
python -m app.cli keys revoke 3        # takes effect on the next request
```

Send the key in either header:

```bash
curl localhost:8000/contacts -H "Authorization: Bearer lp_..."
curl localhost:8000/contacts -H "X-API-Key: lp_..."
```

In the interactive docs, click **Authorize** and paste the key once. Give each client its own
key, named after it, so you can revoke one without touching the others.

A tool that only reads, such as a dashboard or a reporting workflow, should get a read-only
key: `make key-read NAME=dashboard` (or `keys create dashboard --read-only`). It can call
every `GET`, including the CSV exports, and gets `403` on anything else; scoring a contact
counts as a change, since it stores the score.

## Companies and contacts

Create a company, then a contact who works there:

```bash
curl -X POST localhost:8000/companies -H "content-type: application/json" \
  -d '{"name": "Kibo Logistics", "domain": "kibo.example.com", "size": "201-1000"}'

curl -X POST localhost:8000/contacts -H "content-type: application/json" \
  -d '{"first_name": "Sarah", "last_name": "Klein", "email": "sarah@example.com", "role": "CTO", "company_id": 1}'
```

A contact's email and a company's domain are unique: a duplicate answers `409`. Company size
is one of `1-10`, `11-50`, `51-200`, `201-1000` or `1000+`.

Find them again:

| I want to | Call |
| --- | --- |
| Search contacts by name or email | `GET /contacts?q=klein` |
| Search companies by name or domain | `GET /companies?q=kibo` |
| See who works at a company | `GET /companies/1/contacts` |
| See my best leads first | `GET /contacts?sort=score` |
| Keep only hot leads | `GET /contacts?min_score=70` |

To work on your contacts in a spreadsheet, `GET /contacts/export` downloads them as a CSV file.
It takes the same `q`, `company_id` and `min_score` filters as the list, and returns 10,000
rows at most. Text that a spreadsheet would run as a formula, such as `=SUM(A1)`, is
prefixed with `'` so it shows as plain text.

Lists come back as a page: `items`, `total`, `limit` (20 by default, 100 at most) and `offset`.

Deleting a company keeps its contacts and unlinks them. Deleting a contact also deletes their
deals and activities.

## Deals

A deal belongs to one contact and starts at the `lead` stage:

```bash
curl -X POST localhost:8000/deals -H "content-type: application/json" \
  -d '{"title": "Route planning pilot", "amount": 15000, "contact_id": 1, "expected_close": "2027-03-31"}'
```

Move it along the pipeline with its own endpoint:

```bash
curl -X POST localhost:8000/deals/1/stage -H "content-type: application/json" \
  -d '{"stage": "qualified"}'
```

The stages are `lead`, `qualified`, `proposal`, `negotiation`, then `won` or `lost`. The rules:

- A deal can skip stages: a warm referral can go straight to `proposal`.
- A deal can't go back.
- A deal can only be won from `negotiation`.
- Any open deal can be lost.
- A won or lost deal no longer moves.

A refused move answers `422` and says why, for example
`{"detail": "a deal can only be won from negotiation"}`.

`PUT /deals/{id}` changes the title, amount, contact and expected close date, never the stage.
`GET /deals?stage=proposal` filters the list and `GET /deals/pipeline` gives the number and
value of deals in each stage.

`GET /deals?overdue=true` keeps the open deals whose expected close date has passed: the ones
to update or chase. Deals without a date never count as overdue.

`GET /deals/export` downloads the deals as CSV, newest first, with the same `stage`,
`contact_id` and `overdue` filters. Like the contact export, it returns 10,000 rows at most
and neutralises spreadsheet formulas.

## The activity timeline

Log what happens with a contact. The kind is `note`, `call`, `email` or `meeting`:

```bash
curl -X POST localhost:8000/contacts/1/activities -H "content-type: application/json" \
  -d '{"kind": "call", "subject": "Budget check", "body": "Approval expected next quarter."}'
```

`GET /contacts/1/activities` returns the timeline, newest first. Add `?kind=call` (or `note`,
`email`, `meeting`) to see only one kind.
`DELETE /contacts/1/activities/8` removes an activity logged by mistake; the contact's
`last_contacted_at` goes back to the most recent activity left.

To log something that happened earlier, add `occurred_at` with a timezone, such as
`"2026-11-02T14:30:00+01:00"`. The contact's `last_contacted_at` only moves forward, so
logging an old call doesn't make the contact look recently touched.

## Follow-up tasks

A task is something to do for a contact: a call back, a document to send. Give it a due date,
or none for someday, and optionally link it to one of the contact's deals:

```bash
curl -X POST localhost:8000/contacts/1/tasks -H "content-type: application/json" \
  -d '{"title": "Send the security questionnaire answers", "due_date": "2026-11-20", "deal_id": 1}'
```

Each task comes back with a `status`: `overdue`, `today`, `upcoming`, `someday` or `done`.
Days are counted in UTC.

| I want to | Call |
| --- | --- |
| See a contact's tasks, open ones first | `GET /contacts/1/tasks` |
| See everything late | `GET /tasks?due=overdue` |
| Plan my day or my week | `GET /tasks?due=today`, `GET /tasks?due=week` |
| Mark a task done, or undo it | `POST /tasks/1/complete`, `POST /tasks/1/reopen` |
| Push a task back by a few days | `POST /tasks/1/snooze` with `{"days": 3}` |
| Change or remove a task | `PUT /tasks/1`, `DELETE /tasks/1` |

Snoozing counts from the due date, or from today for a late or undated task, so a late task
never stays in the past. It takes 1 to 90 days, and a done task must be reopened first.

`GET /tasks` lists open tasks across all contacts, soonest first; add `done=true` for the
finished ones. Deleting a contact deletes their tasks; deleting a deal keeps its tasks and
unlinks them. `/stats` counts the open and overdue tasks.

The copilot reads a contact's open tasks. With the offline rules, the next task becomes the
suggested next action in `/insights`.

## The copilot

The copilot reads one contact at a time: their details, company, deals and activities.

**Who should I call first?**

```bash
curl -X POST localhost:8000/contacts/1/score
```

```json
{
  "lead": {
    "score": 90,
    "temperature": "hot",
    "reasons": ["Open deal 'Route planning pilot' in negotiation", "Contacted 2 days ago"],
    "risks": []
  },
  "model": "offline-rules"
}
```

Temperature is `hot` from 70, `warm` from 40 and `cold` below. The score is saved on the
contact, which is what `sort=score` and `min_score` use. `model` tells you what produced it.

**Where are we with this client?** `POST /contacts/1/insights` returns a short summary, the
open questions and one next action.

**What do I write?**

```bash
curl -X POST localhost:8000/contacts/1/follow-up -H "content-type: application/json" \
  -d '{"language": "en", "goal": "Get a date for the security review"}'
```

This returns a `subject` and a `body`, in `fr` (the default) or `en`. It is only a draft:
LeadPilot sends nothing and stores nothing, you stay in control.

**Offline or Claude?** Without `ANTHROPIC_API_KEY`, as on the public demo, a set of simple
rules answers and `model` is `offline-rules`. Those rules don't use the `goal`. With a key,
Claude answers from the same data.

## The CRM memory

The memory reads every note, email, call, meeting and deal, and answers questions about them.
It is built in [ADR 0006](adr/0006-crm-memory.md).

**Search, in your own words.**

```bash
curl "localhost:8000/memory/search?q=security+questionnaire&limit=2"
```

```json
{
  "method": "words",
  "passages": [
    {
      "source": "activity:2",
      "contact_id": 1,
      "title": "Email with Sarah Klein (Kibo Logistics) on 2026-12-14: Security questionnaire sent",
      "text": "Security questionnaire sent\nWaiting for their answers.",
      "score": 0.016393
    },
    {
      "source": "activity:8",
      "contact_id": 5,
      "title": "Note with Marco Rossi (Helix Freight) on 2026-11-03: Deal lost",
      "text": "Deal lost\nSecurity questionnaire unanswered for three weeks; they chose a vendor with SOC 2.",
      "score": 0.016129
    }
  ]
}
```

Accents and case don't matter, and French and English both work. `contact_id` keeps the
search to one contact, `kind=activity` or `kind=deal` to one kind of record. `method` is
`words` without `VOYAGE_API_KEY`, and `hybrid` with it, when meaning counts too: "they went
quiet" then also finds "no answer since the demo".

**What happened to deals like this one?**

```bash
curl localhost:8000/deals/1/similar?limit=2
```

```json
{
  "deal_id": 1,
  "won": 1,
  "lost": 1,
  "similar": [
    {
      "deal_id": 6,
      "title": "Fleet tracking rollout",
      "stage": "lost",
      "amount": 18000,
      "shared_terms": ["cto", "logistic", "questionnaire", "security"],
      "evidence": [
        {
          "source": "activity:8",
          "title": "Note with Marco Rossi (Helix Freight) on 2026-11-03: Deal lost",
          "text": "Deal lost\nSecurity questionnaire unanswered for three weeks; they chose a vendor with SOC 2."
        }
      ]
    }
  ]
}
```

Kibo's open deal waits on a security questionnaire: the closest past deal was lost because
one went unanswered. Only won and lost deals of other customers are compared, closest first.
`shared_terms` are the words both histories use, rarest first (in their search form, without
plural), and `evidence` the passages closest to this deal.

**Ask a question.**

```bash
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "Why did we lose Helix Freight?"}'
```

With `ANTHROPIC_API_KEY` set, a Claude agent searches the CRM with its tools, as often as it
needs, and writes a short answer. Each `[n]` in the answer points at a citation, the exact
text of the record it rests on. The response has this shape:

```json
{
  "mode": "agent",
  "answer": "Helix Freight's CISO asked for our SOC 2 report.[1] The security questionnaire then went unanswered for three weeks, and they chose a vendor that had SOC 2.[2]",
  "citations": [
    {"number": 1, "source": "activity:7", "title": "Meeting with Marco Rossi (Helix Freight) on 2026-10-14: Security review", "cited_text": "Their CISO asked for our SOC 2 report and a pentest."},
    {"number": 2, "source": "activity:8", "title": "Note with Marco Rossi (Helix Freight) on 2026-11-03: Deal lost", "cited_text": "Security questionnaire unanswered for three weeks; they chose a vendor with SOC 2."}
  ],
  "tool_calls": [{"name": "search_crm", "input": {"query": "Helix Freight lost"}, "is_error": false}],
  "model": "claude-opus-5-5"
}
```

- `contact_id` or `deal_id` tells the agent what the question is about.
- `tool_calls` shows what it looked up. Its tools only read: it never changes a record.
- When the CRM does not hold the answer, it says so instead of guessing.
- Without a key, as on the public demo, `mode` is `offline`: no answer is written, and
  `passages` holds the records that best match the question.
- `/ask` is a `POST`, so a read-only API key can't use it; `GET /memory/search` works with one.

The index follows the CRM by itself before every search. `POST /memory/reindex`, or
`python -m app.cli memory reindex`, brings it up to date ahead of time, which is when
passages are embedded with `VOYAGE_API_KEY`.

## Proposals: next steps the agent prepares

The agent can prepare the next steps for a contact or a deal: a follow-up task, a note, an
email to send, a deal moved on. **Nothing changes in the CRM until you approve.** It is built
in [ADR 0008](adr/0008-agent-proposals.md).

**Ask for a proposal.**

```bash
curl -X POST localhost:8000/proposals -H "Content-Type: application/json" \
  -d '{"deal_id": 2, "goal": "Get a demo booked"}'
```

```json
{
  "id": 1,
  "status": "pending",
  "trigger": "request",
  "goal": "Get a demo booked",
  "contact_id": 2,
  "deal_id": 2,
  "summary": "No contact for 15 days while 'Warehouse dashboard' is in qualified.",
  "actions": [
    {
      "kind": "create_task",
      "title": "Follow up on Warehouse dashboard",
      "due_in_days": 1,
      "deal_id": 2,
      "reason": "No contact for 15 days while the deal is in qualified.",
      "problem": null
    },
    {
      "kind": "draft_email",
      "title": "Following up on Warehouse dashboard",
      "body": "Hi Yanis,\n\nI wanted to follow up on Warehouse dashboard. Is anything still missing on your side to move forward? Happy to set up a short call this week.\n\nBest regards",
      "deal_id": 2,
      "reason": "No contact for 15 days while the deal is in qualified.",
      "problem": null
    }
  ],
  "model": "offline-rules",
  "expires_at": "2027-01-01T20:24:30"
}
```

(Shortened: empty fields are left out.) Give `contact_id` or `deal_id`, and a `goal` if you
have one. Each action says why, from the record, and carries the rules' verdict: an action
with a `problem` (a task that already exists, a deal that can't move back) can't be approved.

**Decide.**

```bash
curl -X POST localhost:8000/proposals/1/approve -H "Content-Type: application/json" -d '{}'
curl -X POST localhost:8000/proposals/1/approve -H "Content-Type: application/json" -d '{"actions": [0]}'
curl -X POST localhost:8000/proposals/1/reject -H "Content-Type: application/json" \
  -d '{"feedback": "She prefers a call", "revise": true}'
```

- `approve` carries out every approvable action, or the ones listed by index. The rules are
  checked again first; an action that no longer fits is `skipped`, with the reason.
  `results` says what each one created, such as `"record": "task:6"`.
- A draft email is never sent: approving it creates a task "Send the email: ...", and the
  draft stays in `results[].detail`.
- `reject` turns the proposal down. With `"revise": true` the agent proposes again, taking
  the feedback into account, up to `PROPOSAL_MAX_REVISIONS` times (2). The offline rules
  can't read feedback, and say so in the summary.
- A proposal is decided once: a second approval gets `409`. After `PROPOSAL_TTL_HOURS` (72)
  it expires and can't be approved: ask for a new one.
- `GET /proposals?status=pending` is the review queue; `contact_id` filters it.
- Deciding takes a full API key: a read-only key can list proposals, not approve them.

**Let the agent find the deals that need it.**

```bash
curl -X POST localhost:8000/proposals/scan
python -m app.cli proposals scan --days 10
python -m app.cli proposals pending
```

The scan proposes for every open deal with no contact for `PROPOSAL_SCAN_QUIET_DAYS` (10),
ten at most, and skips deals that already have a pending proposal. The n8n workflow
`daily-proposals.json` runs it every weekday at 8:30 and posts the queue to Slack.
`proposal.created` and `proposal.executed` are webhook events.

With `ANTHROPIC_API_KEY` set, Claude writes the proposals; without it, as on the public demo,
offline rules propose a follow-up on a quiet deal and flag a close date that has passed.

## The sales overview

`GET /stats` gives the headline numbers:

```json
{
  "companies": 6,
  "contacts": 8,
  "open_deals": 3,
  "open_pipeline_amount": 65000,
  "won_deals": 2,
  "lost_deals": 3,
  "win_rate": 0.4
}
```

`win_rate` is won / (won + lost). It is `null` until a deal is closed.

## Leads from a form or a workflow

`POST /intake/leads` is the door for leads that don't come from a salesperson: a website
form, a Typeform, an n8n workflow.

```bash
curl -X POST localhost:8000/intake/leads -H "content-type: application/json" \
  -H "Idempotency-Key: typeform:resp_8f2k" \
  -d '{"first_name": "Ines", "last_name": "Garcia", "email": "ines@brightwave.example.org", "company_domain": "brightwave.example.org", "message": "We need a CRM for 12 people", "source": "typeform"}'
```

- The email decides: a new one creates the contact (`201`), a known one adds to it (`200`).
  A form never overwrites what the CRM holds; it only fills empty fields.
- The company is found by domain, then by name, or created. A contact who already has a
  company keeps it.
- The message becomes a `note` on the timeline, and `lead.received` is published.
- With an `Idempotency-Key`, the same request sent again returns the first answer with an
  `Idempotent-Replayed: true` header, and changes nothing. Use the form submission ID.
- On a public form, add a field named `website` hidden from people with CSS. Bots tend to
  fill every field: a lead with `website` filled gets `202` and is not stored.

## Webhooks

A webhook sends CRM events to a URL as they happen, for instance to an n8n workflow. The
[n8n integration](../integrations/n8n/README.md) has ready-made workflows.

```bash
curl -X POST localhost:8000/webhooks -H "content-type: application/json" \
  -d '{"url": "https://n8n.example.com/webhook/leadpilot", "events": ["contact.became_hot", "deal.won"], "description": "Hot leads to Slack"}'
```

The answer holds the `secret`: keep it, it is shown only now. Every delivery is a `POST` of
`{"id", "type", "created_at", "data"}`, signed in `X-LeadPilot-Signature`; how to check it is
in the [n8n guide](../integrations/n8n/README.md#the-signature).

| Event | When | `data` |
| --- | --- | --- |
| `contact.created` | A contact is added, by hand or by intake | `contact` |
| `contact.scored` | Every copilot score | `contact_id`, `lead`, `previous_score`, `model` |
| `contact.became_hot` | A score turns hot, not when it stays hot | Same, plus `contact` |
| `deal.created` | A deal is added | `deal` |
| `deal.stage_changed` | Any move, including won and lost | `deal`, `previous_stage` |
| `deal.won`, `deal.lost` | The deal closes | `deal`, `previous_stage` |
| `task.created`, `task.completed` | A task is added, or done for the first time | `task` |
| `lead.received` | `POST /intake/leads` | `contact`, `created`, `activity_id`, `source`, `message` |

Records in `data` have the same shape as the API returns them, email addresses included.

| I want to | Call |
| --- | --- |
| See which events exist | `GET /webhooks/events` |
| Find the paused webhooks | `GET /webhooks?active=false` |
| Check the URL answers | `POST /webhooks/1/ping` |
| See what was sent and how it went | `GET /webhooks/1/deliveries?status=failed&event=deal.won` |
| See exactly what one delivery carries | `GET /webhooks/deliveries/7` |
| Send a failed delivery again | `POST /webhooks/deliveries/7/retry` |
| Pause it | `PUT /webhooks/1` with `"active": false`: new events skip it, queued ones wait |
| Change the secret | `POST /webhooks/1/rotate-secret` |
| Send what is due right now | `POST /webhooks/dispatch` |

A delivery succeeds on any `2xx`. Otherwise it is tried again after 1 minute, 5 minutes,
30 minutes, 2 hours and 12 hours, then marked `failed`. A `429` or `503` with a
`Retry-After` in seconds waits that long if it is longer, up to 12 hours. A `410 Gone` pauses
the webhook, since the receiver says the URL is closed. Redirects are not followed. Since a
receiver may get an event twice, the `id` (also in `X-LeadPilot-Delivery`) is there to drop
duplicates.

Delivered and failed deliveries are deleted after `WEBHOOK_RETENTION_DAYS` (30 by default),
once an hour by the background loop, or with `python -m app.cli webhooks prune --days 30`.
Pending ones are never deleted.

The URL must be `https` and must not point to this machine or a private network. To reach
n8n on `localhost`, set `WEBHOOK_ALLOW_PRIVATE_URLS=true` locally.

## When something goes wrong

Errors are JSON with a `detail` field.

| Status | Meaning | What to do |
| --- | --- | --- |
| `401` | No API key, or an unknown or revoked one | Send a valid key, see [API keys](#api-keys) |
| `403` | A read-only API key tried to change something | Use a key with full access |
| `404` | The record doesn't exist | Check the ID |
| `409` | The email or domain is already used, or the delivery isn't failed | Read `detail` |
| `411` | The body was sent in chunks | Send a normal body with its length |
| `413` | The body is too large (1 MB by default) | Send less |
| `422` | Invalid data, a refused pipeline move, or the AI declined | Read `detail` |
| `429` | Too many requests | Wait for the seconds given in `Retry-After` |
| `500` | A bug on our side | Report the `request_id` from the answer |
| `503` | The AI provider is unavailable | Retry shortly; the rest of the API still works |

Every response has an `X-Request-ID` header. Include it when you report a problem: it points
to the matching line in the logs.
