# 7. LeadPilot as an MCP server

- Status: accepted
- Date: 2026-12-24

## Context

Sales teams increasingly work in AI assistants (Claude Desktop, Claude Code, Cursor, their
own agents). Each one can reach outside tools through the Model Context Protocol (MCP). The
CRM agent of [ADR 0006](0006-crm-memory.md) answers through `POST /ask`, which only LeadPilot's
own callers use. We want any MCP client to be able to use the CRM, without writing an
integration per assistant.

## Decision

1. **The official Python SDK** (`mcp` 2.x, its `MCPServer`), built by `build_server` in
   `app/mcp_server/server.py`.
2. **The same views as the CRM agent.** `search_crm`, `get_contact`, `list_deals`,
   `similar_deals` call the functions the agent's tools call (`app/memory/tools.py`), so the
   two can't drift apart. `pipeline_summary` reuses the `/stats` computation.
3. **Read-only, and declared so.** Every tool carries `readOnlyHint` and no
   `destructiveHint`, and a test fails if one doesn't. Tools that write will come with human
   approval, not as plain MCP tools.
4. **Structured results.** Each tool has an output schema (Pydantic models), so a client gets
   fields to use, not text to parse.
5. **Resources and prompts too.** The pipeline and each contact's record are resources; two
   prompts (`prepare_meeting`, `pipeline_review`) show an assistant how to chain the tools.
6. **Two transports.** stdio (`leadpilot-mcp`) for one person on their machine; Streamable
   HTTP on `/mcp` for a team or a client, served by the API itself.
7. **Stateless HTTP with JSON responses.** No session lives between requests, so any Cloud
   Run instance answers any call, and the API's middleware (request IDs, limits) applies.
8. **The API keys guard `/mcp`.** Not OAuth: the SDK's OAuth support needs an authorization
   server, which LeadPilot doesn't have yet. Keys are what n8n and scripts already use, any
   valid key works, and a read-only one is enough. Host headers are checked against
   `MCP_ALLOWED_HOSTS` (localhost only by default) against DNS rebinding.

## Consequences

- Any MCP client can use LeadPilot, with no code on its side.
- What the tools return goes to the assistant's model, chosen by the user, not to the
  model LeadPilot is configured with. The same rules hold: no email addresses or phone
  numbers, and CRM text is data.
- An API key in a client's config is a long-lived secret on a laptop. Create one per client,
  read-only, and revoke it when the client goes. OAuth, with short-lived tokens, would come
  with user accounts.
- The SDK configures global logging when a server is built; LeadPilot turns that off
  (`log_level=None`) and keeps its own plain log lines.
