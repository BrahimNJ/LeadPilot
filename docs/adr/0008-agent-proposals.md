# 8. Proposals: an agent that acts only after a person approves

- Status: accepted
- Date: 2026-12-29

## Context

The CRM agent of [ADR 0006](0006-crm-memory.md) reads and advises. What a salesperson then
does with the advice (create the follow-up task, log a note, write the email, move the deal)
is still typed by hand. We want the agent to prepare those steps and carry them out, without
ever writing to the CRM on its own: a model can misread a note, and a prompt injection
hidden in an email must not be able to change anything.

## Decision

1. **The agent proposes, a person decides.** A proposal holds at most five actions of four
   kinds: `create_task`, `log_note`, `draft_email`, `move_deal`. Nothing is written before a
   person approves, all of them or some. LeadPilot never sends an email: an approved draft
   becomes a task to send it.
2. **The rules are checked twice.** Each action is checked against the pipeline rules when
   it is proposed (a deal of this contact, a forward move, no duplicate task) and again when
   approved, as the CRM may have changed in between. The schema itself forbids moving a deal
   to `won`: a win is for a person to record.
3. **LangGraph for the workflow, here.** `propose -> check -> review -> execute`, with
   `review` calling `interrupt()`: the run stops, its state goes to a checkpointer, and it
   resumes when a person decides, on any instance, days later. A rejection with feedback
   loops back to `propose`, at most `PROPOSAL_MAX_REVISIONS` times. Pausing, resuming and
   looping is what LangGraph is built for, so we use it here, and only here: `/ask` stays a
   plain loop on the Messages API, as it never waits for anyone.
4. **Two records, one per job.** The checkpointer keeps what the graph needs to resume.
   `agent_proposals` keeps what people need: status, actions with their verdicts, results,
   feedback, expiry. The state holds only JSON; the database session and the proposer travel
   in the run's context, never in a checkpoint.
5. **The checkpointer follows the database.** PostgreSQL: the same database, in the tables
   LangGraph migrates itself, which Alembic is told to ignore. A SQLite file: a file beside
   it, so the app's schema stays Alembic's alone. In-memory SQLite and tests: memory.
6. **Claude or offline rules.** With `ANTHROPIC_API_KEY`, Claude writes the plan as
   structured output checked against the `Plan` schema. Without it, transparent rules
   propose a follow-up on a quiet deal and flag a close date that has passed, so the demo
   and the tests run with no key. The offline rules can't read feedback, and say so.
7. **Proposals expire.** After `PROPOSAL_TTL_HOURS` (72) a pending proposal can't be
   approved: the record it was written from has moved on. A proposal whose checkpoint is
   gone is closed the same way.
8. **Reacting, not only answering.** A scan finds open deals with no contact for
   `PROPOSAL_SCAN_QUIET_DAYS` and proposes for each, skipping deals that already have a
   pending proposal; n8n runs it every weekday and posts the queue to Slack. `proposal.created`
   and `proposal.executed` are webhook events.
9. **Assistants may propose, not approve.** Over MCP, `propose_actions` creates a proposal
   and `pending_proposals` reads the queue. No tool approves or rejects: that stays an API
   call with a full key, so a read-only key can see proposals but not decide them.

## Consequences

- A prompt injection in a note can, at worst, make the agent propose something odd, which a
  person sees, with its reason, before anything happens.
- The workflow is in LangGraph's hands, so its serialisation and its checkpoint tables are
  too; the tests pause and resume across a fresh checkpointer on SQLite and PostgreSQL to
  catch a change there.
- Approval is per proposal, not per user: there are no user accounts yet, so "who approved"
  is the API key, not a person. Accounts and roles would add that.
- A failed revision (the model unreachable mid-way) leaves the run unresumable, and the
  proposal is closed when next touched: ask for a new one.
