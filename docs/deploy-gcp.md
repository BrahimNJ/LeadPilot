# Deploying LeadPilot on Google Cloud Run

This guide deploys the API on **Cloud Run**, with **Cloud SQL for PostgreSQL** as the
database and **Secret Manager** for the credentials. It takes about twenty minutes the
first time.

```text
            HTTPS
  client ─────────▶ Cloud Run (leadpilot) ──▶ Cloud SQL (PostgreSQL 17)
                          │
                          ├──▶ Secret Manager (DATABASE_URL, ANTHROPIC_API_KEY)
                          └──▶ Claude API
```

## 0. Prerequisites

- A GCP project with billing enabled, and the `gcloud` CLI logged in
- An Anthropic API key (optional: without it the copilot runs on its offline rules)

```bash
export PROJECT_ID=my-project
export REGION=europe-west1
gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com
```

## 1. Database

```bash
gcloud sql instances create leadpilot-db \
  --database-version=POSTGRES_17 --edition=ENTERPRISE --tier=db-f1-micro --region="$REGION"
gcloud sql databases create leadpilot --instance=leadpilot-db
DB_PASSWORD="$(openssl rand -hex 24)"
gcloud sql users create leadpilot --instance=leadpilot-db --password="$DB_PASSWORD"
```

The password goes into the connection string below. It is hexadecimal on purpose: a base64
password can contain `/`, `+` or `=`, which break a database URL.

## 2. Secrets

Cloud Run reaches Cloud SQL through a Unix socket mounted under `/cloudsql`:

```bash
INSTANCE="$PROJECT_ID:$REGION:leadpilot-db"
printf 'postgresql+psycopg://leadpilot:%s@/leadpilot?host=/cloudsql/%s' "$DB_PASSWORD" "$INSTANCE" \
  | gcloud secrets create database-url --data-file=-
printf '%s' "$ANTHROPIC_API_KEY" | gcloud secrets create anthropic-api-key --data-file=-
```

Create a service account for the app, with access to these secrets and to Cloud SQL and
nothing else. Don't use the default Compute Engine account: it usually has the Editor role
on the whole project, so a flaw in the app would expose everything else in it.

```bash
gcloud iam service-accounts create leadpilot-runtime --display-name="LeadPilot runtime"
SA="leadpilot-runtime@$PROJECT_ID.iam.gserviceaccount.com"
for secret in database-url anthropic-api-key; do
  gcloud secrets add-iam-policy-binding "$secret" \
    --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor
done
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$SA" --role=roles/cloudsql.client
```

## 3. Build and deploy

```bash
gcloud artifacts repositories create leadpilot --repository-format=docker --location="$REGION"
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/leadpilot/api:$(git rev-parse --short HEAD)"
gcloud builds submit --tag "$IMAGE"

gcloud run deploy leadpilot \
  --image="$IMAGE" --region="$REGION" \
  --service-account="$SA" \
  --add-cloudsql-instances="$INSTANCE" \
  --set-secrets=DATABASE_URL=database-url:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest \
  --set-env-vars=LLM_MODEL=claude-opus-5-5,LLM_EFFORT=medium \
  --min-instances=0 --max-instances=3 --memory=512Mi --cpu-boost \
  --no-allow-unauthenticated
```

`--cpu-boost` gives the instance extra CPU while it starts, which shortens the wait for the
first request after an idle period.

`--no-allow-unauthenticated` keeps the API behind Google's IAM: call it with an identity
token. To let tools such as n8n call it with an API key instead, add `REQUIRE_API_KEY=true`
to `--set-env-vars`, deploy with `--allow-unauthenticated`, and create a key from a machine
that reaches the database, for instance through the Cloud SQL Auth Proxy:

```bash
DATABASE_URL="postgresql+psycopg://...@127.0.0.1:5432/leadpilot" python -m app.cli keys create n8n
```

To use the CRM from Claude Code, Claude Desktop or Cursor over `/mcp`, also set
`MCP_ALLOWED_HOSTS` to the service's host, for example
`MCP_ALLOWED_HOSTS=["leadpilot-xxxx.a.run.app"]` (a JSON list: quote it, or put it in an
`--env-vars-file`). Without it `/mcp` accepts localhost only and refuses Cloud Run's host. Give
each client its own read-only key (`keys create NAME --read-only`); see [the MCP guide](mcp.md).

The migrations run at startup. With `--max-instances` above 1, two instances can start at
once: run `alembic upgrade head` before the deploy and set `RUN_MIGRATIONS=false`.

## Webhooks

The dispatcher runs inside the instance, between requests. With Cloud Run's default
request-based billing the CPU is throttled outside requests, so deliveries would stall while
nobody calls the API. Pick one:

- **A scheduler** (recommended at low volume): set `WEBHOOK_DISPATCH_INTERVAL=0`, and have
  Cloud Scheduler call `POST /webhooks/dispatch` every minute with an API key (`$URL` is
  the service URL, read as in [step 4](#4-check-it)).

  ```bash
  gcloud scheduler jobs create http leadpilot-webhooks --location="$REGION" \
    --schedule="* * * * *" --http-method=POST --uri="$URL/webhooks/dispatch" \
    --headers="X-API-Key=lp_..."
  ```

  The background loop also deletes old deliveries; without it, run
  `python -m app.cli webhooks prune` from time to time, for instance as a Cloud Run job.

  `/health` reports `webhooks_pending`. An uptime check that alerts when it keeps growing
  catches a stopped scheduler or a receiver that is down.

- **Instance-based billing**: deploy with `--no-cpu-throttling --min-instances=1`, and the
  loop keeps running. Simpler, but the instance is billed all the time.

## 4. Check it

```bash
URL="$(gcloud run services describe leadpilot --region="$REGION" --format='value(status.url)')"
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/health"
# {"status":"ok","version":"0.7.0","database":"ok","webhooks_pending":0}
```

## Costs

With `min-instances=0` Cloud Run costs nothing while idle. The smallest Cloud SQL tier is
the main fixed cost; stop the instance (`gcloud sql instances patch leadpilot-db
--activation-policy=NEVER`) when you are not using it.

## Public demo, without a database server

For a demo that anyone can open and that costs nothing while idle, skip Cloud SQL and
Secret Manager: the app runs on SQLite inside the container, fills it with sample data
at startup, and the copilot uses its offline rules.

```bash
gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com
gcloud artifacts repositories create leadpilot --repository-format=docker --location="$REGION"
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/leadpilot/api:$(git rev-parse --short HEAD)"
gcloud builds submit --tag "$IMAGE"

# The demo needs no Google Cloud access at all, so this account gets no role.
gcloud iam service-accounts create leadpilot-demo-runtime --display-name="LeadPilot demo runtime"

gcloud run deploy leadpilot-demo \
  --image="$IMAGE" --region="$REGION" \
  --service-account="leadpilot-demo-runtime@$PROJECT_ID.iam.gserviceaccount.com" \
  --set-env-vars=DATABASE_URL=sqlite:////tmp/leadpilot.db,SEED_DEMO=true,RATE_LIMIT_PER_MINUTE=120,TRUST_FORWARDED_FOR=true,WEBHOOKS_ENABLED=false \
  --min-instances=0 --max-instances=1 --memory=512Mi --cpu-boost \
  --allow-unauthenticated
```

What to know about this mode:

- **Data is temporary.** `/tmp` lives in the instance's memory: when Cloud Run stops the
  instance after a few idle minutes, the next request starts again from the sample data.
- **One instance only.** Each instance would have its own SQLite file, so
  `--max-instances=1` keeps every visitor on the same data.
- **No API key, no AI bill.** Without `ANTHROPIC_API_KEY` the copilot answers with its
  offline rules, so a public URL can't run up a Claude bill.
- **Anyone can write.** API keys are off: don't put real data in it.
- **No webhooks.** `WEBHOOKS_ENABLED=false`, or any visitor could make the demo call any URL.
- **No remote MCP.** `MCP_ALLOWED_HOSTS` is not set, so `/mcp` refuses the demo's host. To try
  the MCP server, run `leadpilot-mcp` locally.
- **Requests are limited.** 120 per minute and per client; beyond that the API answers `429`.
