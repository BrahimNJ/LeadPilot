# LeadPilot with n8n

Five [n8n](https://n8n.io) workflows built on LeadPilot's webhooks and API, and a Compose
file to run them on your machine.

| Workflow | Trigger | What it does |
| --- | --- | --- |
| [`leadpilot-events.json`](workflows/leadpilot-events.json) | LeadPilot webhook | Checks the signature, then posts hot leads to Slack and adds a kick-off task when a deal is won |
| [`form-to-lead.json`](workflows/form-to-lead.json) | n8n form | Creates the lead with `POST /intake/leads`, then scores it |
| [`overdue-digest.json`](workflows/overdue-digest.json) | Weekdays at 8:00 | Emails the list of overdue tasks, if there are any |
| [`daily-proposals.json`](workflows/daily-proposals.json) | Weekdays at 8:30 | Scans for quiet deals (`POST /proposals/scan`), and posts the proposals waiting for review to Slack |
| [`weekly-pipeline-brief.json`](workflows/weekly-pipeline-brief.json) | Mondays at 8:00 | Asks the CRM agent (`POST /ask`) which deals need attention, learning from similar past deals, and posts the cited answer to Slack |

```mermaid
sequenceDiagram
    participant S as Salesperson
    participant L as LeadPilot
    participant N as n8n
    participant K as Slack
    S->>L: POST /contacts/1/score
    L->>L: score saved and contact.became_hot queued, one transaction
    L-->>S: 200 score
    L->>N: POST /webhook/leadpilot-events (signed)
    N->>N: check the HMAC and the timestamp
    N->>K: "Sarah Klein is now a hot lead: 82/100"
```

## Run it

You need Docker. From the repository root:

```bash
make n8n     # docker compose -f integrations/n8n/docker-compose.yml up --build
```

LeadPilot starts on <http://localhost:8080/docs> with sample data and API keys required,
and n8n on <http://localhost:5678>. Then:

**1. Create an API key for n8n.**

```bash
docker compose -f integrations/n8n/docker-compose.yml exec leadpilot python -m app.cli keys create n8n
```

**2. In n8n**, create your owner account, then import the three files from `workflows/`
(**Workflows → Import from file**). Create the credentials they use:

- **LeadPilot API key**: type *Header Auth*, name `X-API-Key`, value the key from step 1
- **Slack** and **SMTP**, for the messages; or swap those nodes for the ones you use

The digest only reads: give it its own read-only key (`keys create n8n-digest --read-only`)
and credential, so a mistake in that workflow can't change the CRM.

Activate the *LeadPilot events* workflow: its production URL is
`http://n8n:5678/webhook/leadpilot-events` inside the Compose network.

**3. Subscribe that URL to the events.** The answer holds the secret, shown only once:

```bash
curl -X POST localhost:8080/webhooks -H "X-API-Key: lp_..." -H "content-type: application/json" \
  -d '{"url": "http://n8n:5678/webhook/leadpilot-events", "events": ["contact.became_hot", "deal.won"], "description": "n8n"}'
```

Copy `.env.example` to `.env` in this folder, put the secret in `LEADPILOT_WEBHOOK_SECRET`,
and restart n8n so it reads it:

```bash
docker compose -f integrations/n8n/docker-compose.yml up -d n8n
```

**4. Try it.** The demo deal *Route planning pilot* is in negotiation; win it, and a
kick-off task appears on its contact a few seconds later:

```bash
curl -X POST localhost:8080/deals/1/stage -H "X-API-Key: lp_..." -H "content-type: application/json" \
  -d '{"stage": "won"}'
curl localhost:8080/contacts/1/tasks -H "X-API-Key: lp_..."
curl localhost:8080/webhooks/1/deliveries -H "X-API-Key: lp_..."   # what was sent, and how it went
```

`POST /webhooks/1/ping` sends a test event, which the workflow verifies and then ignores.

## The signature

Every delivery carries these headers:

| Header | Value |
| --- | --- |
| `X-LeadPilot-Event` | The event type, such as `deal.won` |
| `X-LeadPilot-Delivery` | The event ID, the same for every retry: use it to drop duplicates |
| `X-LeadPilot-Attempt` | `1` for the first try, then `2`, `3`... for the retries |
| `X-LeadPilot-Signature` | `t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<raw body>" with the secret>` |

A receiver recomputes the HMAC over the **raw** body (re-encoding the JSON would change the
bytes), compares it in constant time, and refuses a timestamp more than 5 minutes old. The
*Verify signature* node does exactly this, and the test suite runs that node's code in
Node.js against signatures made by LeadPilot. In Python:

```python
import hashlib, hmac, time


def verify(secret: str, header: str, raw_body: bytes) -> bool:
    fields = dict(part.split("=", 1) for part in header.split(","))
    t = int(fields["t"])
    expected = hmac.new(secret.encode(), f"{t}.".encode() + raw_body, hashlib.sha256).hexdigest()
    return abs(time.time() - t) <= 300 and hmac.compare_digest(fields["v1"], expected)
```

## Good to know

- Delivery is **at least once**: after a timeout, LeadPilot can't tell whether n8n got the
  event, so it sends it again. These workflows only add a task or send a message, but one
  that must not run twice should remember the `X-LeadPilot-Delivery` IDs it has seen.
- The Webhook node answers `200` as soon as the request arrives, before the signature is
  checked. A forged request is not acted on, but shows up as a failed execution in n8n rather
  than as a `401` to the sender.
- The Code node needs `NODE_FUNCTION_ALLOW_BUILTIN=crypto` and access to `$env`, which the
  Compose file sets. On n8n Cloud, where neither is available, check the signature with the
  *Crypto* node instead.
- `WEBHOOK_ALLOW_PRIVATE_URLS=true` is what lets LeadPilot call `http://n8n:5678`. A LeadPilot
  on the internet should keep it off and call n8n over https on a public address.
- The weekly brief needs a **full** API key: `/ask` is a `POST`, which a read-only key can't
  make. It needs `ANTHROPIC_API_KEY` on LeadPilot for a written answer; without it, the brief
  lists the most relevant records instead. Each run makes up to 8 model calls.
