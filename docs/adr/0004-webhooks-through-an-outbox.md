# 4. Webhooks through an outbox table

- Status: accepted
- Date: 2026-12-16

## Context

Automations such as n8n need to know when something happens in the CRM: a lead turns hot, a
deal is won. Polling the API would be slow and wasteful, so LeadPilot calls them: webhooks.

Calling the receiver inside the request that made the change has two problems. If the call
fails or is slow, the user's request fails or waits on someone else's server. And the change
and the call can disagree: the call can go out for a change that is then rolled back, or the
process can stop between the commit and the call, and the event is lost.

## Decision

Each event is written as a row of `webhook_deliveries`, one per subscriber, in the same
database transaction as the change. A dispatcher reads the due rows, sends them, and records
the outcome. It runs in the app's process every few seconds, and `POST /webhooks/dispatch`
runs it on demand for a scheduler.

- The dispatcher claims rows by moving their next attempt two minutes ahead, and skips rows
  locked by another dispatcher on PostgreSQL, so several instances don't send the same row.
- A failed delivery is retried 5 times over about 15 hours, then marked `failed`, and can be
  sent again by hand.
- No queue service (Redis, Pub/Sub): the database the app already has is enough at this
  volume, and a single place holds the CRM and its events.

## Consequences

- An event exists if and only if its change was committed.
- Delivery is at least once, not exactly once: after a timeout the dispatcher can't know
  whether the receiver got the event. Events carry an ID for receivers to drop duplicates.
- Events are not ordered across retries: a retried `deal.stage_changed` can arrive after a
  later one. Each event carries the full record, so a receiver can use the latest state.
- On Cloud Run with request-based billing, the CPU is throttled between requests and the
  in-process loop stalls. A scheduler calling `/webhooks/dispatch`, or instance-based billing,
  fixes that ([deployment guide](../deploy-gcp.md#webhooks)).
- The table grows with every event. Delivered and failed rows are deleted after
  `WEBHOOK_RETENTION_DAYS` (added in 0.6.1); pending ones are kept until they go out.
