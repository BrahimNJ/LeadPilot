# 6. A CRM memory: hybrid search, a read-only agent, cited answers

- Status: accepted
- Date: 2026-12-23

## Context

A CRM holds the answers a sales team needs, but scattered across notes, emails, call
summaries and deals. "Why did we lose Helix?", "who is waiting on a security
questionnaire?" or "what happened to deals like this one?" mean reading dozens of records.
Someone taking over an account rereads its whole history; what the team learned from a lost
deal stays in one person's head.

We want LeadPilot to answer those questions in plain language, in a way a salesperson can
trust: every statement traceable to a record, and an honest "the CRM does not say" when it
does not.

## Decision

1. **Retrieval first (RAG).** Every activity and every deal becomes a passage that says who,
   when and what (`app/memory/documents.py`). An answer is written only from passages
   retrieved for the question.
2. **Hybrid search with no search engine to run.** BM25 over the passages, in Python, with
   accents folded and French and English stopwords dropped, works on SQLite and PostgreSQL
   alike. With `VOYAGE_API_KEY` set, passages also get embeddings, and the two rankings are
   merged with reciprocal rank fusion (RRF), which needs no tuning between their scores.
   Without a key, search runs on words only.
3. **A derived index.** `memory_documents` stores each passage with a digest and its
   embedding. `sync` brings it up to date before every search, so it is never stale, and
   only changed passages are embedded again. It can be dropped and rebuilt at any time.
4. **An agent with read-only tools.** Claude chooses among `search_crm`, `get_contact`,
   `list_deals` and `similar_deals`, in a loop of at most 8 model calls. No tool writes:
   changing a record stays a person's decision. Tool inputs are validated with Pydantic; a bad
   input goes back to the model as an error it can correct.
5. **Native citations.** Passages reach the model as `search_result` blocks, so the answer
   comes back with citations that point at a record. A citation of anything the tools did
   not return in this conversation is dropped.
6. **The loop runs in the app, on the Messages API.** The tools are in-process database
   reads, so a hosted agent platform would add a network hop and a second place where CRM
   data lives, for no gain at this size. The same code runs against a fake transport in
   tests.
7. **Measured.** `evals/memory.py` scores retrieval on a fixed dataset (hit rate, recall,
   MRR) without network, and CI fails if it regresses.

## Consequences

- The boundary of [ADR 0001](0001-copilot-boundary.md) widens: the copilot reads one
  contact, the agent can read any record its tools return. Contact emails and phone numbers
  are still never sent. With `VOYAGE_API_KEY`, passage text is also sent to Voyage AI.
- Ranking in Python reads every passage on each search: fine up to tens of thousands of
  passages, which covers a small or mid-size sales team. Beyond that, PostgreSQL full-text
  search and pgvector would take over the two rankings, behind the same `search` function.
- Words alone miss questions phrased unlike the records: 25% of those are found in the top
  5 in the eval, against 100% for questions in the records' words. Embeddings are there to
  close that gap; their effect is not measured yet, as it needs a Voyage key.
- Without `ANTHROPIC_API_KEY`, `POST /ask` returns the best passages and no written answer,
  so the demo and the tests still work offline.
