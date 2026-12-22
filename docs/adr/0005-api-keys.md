# 5. API keys, stored as a hash

- Status: accepted
- Date: 2026-12-15

## Context

Until 0.5.0, anyone who could reach the API could read and change everything, so a
deployment with real data had to stay behind Cloud Run's IAM. Webhooks and lead intake are
meant to be called by other tools, such as an n8n workflow, which need a simple credential.

## Decision

- **Keys, not user accounts.** Callers are tools and a few people, and there is no web
  interface to log into yet. A key is `lp_` and 256 random bits, sent as
  `Authorization: Bearer` or `X-API-Key`.
- **Only a SHA-256 hash is stored**, with the first characters to tell keys apart. A random key
  can't be guessed, so a slow password hash would add cost to every request and no safety.
  The secret is printed once, when it is created.
- **Created from the command line** (`python -m app.cli keys`), by someone with access to the
  database. No endpoint can create a key, so a leaked key can't mint others.
- **Off by default** (`REQUIRE_API_KEY=false`), so the public demo and a fresh install open
  without one. The app warns in its logs at startup when keys are off.
- The last use is recorded at most once a minute, so reads don't all turn into writes.

## Consequences

- A key does everything, or only reads (`GET`), added in 0.6.1 for dashboards and reports.
  There are no finer roles. Revoking a key is immediate.
- Keys can be lost but not recovered: a lost key is revoked and replaced.
- Login for people, with roles, would come with a web interface, and can sit beside the keys.
