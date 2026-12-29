# LeadPilot as an MCP server

LeadPilot speaks the [Model Context Protocol](https://modelcontextprotocol.io) (MCP), the
open standard AI assistants use to reach tools and data. Any MCP client, such as Claude
Desktop, Claude Code or Cursor, can then answer questions from the CRM: "which deals are
waiting on a security review?", "prepare my meeting with Sarah Klein", "what happened to
deals like this one?". The decisions behind it are in [ADR 0007](adr/0007-mcp-server.md).

## What the server offers

| Kind | Name | What it does |
| --- | --- | --- |
| Tool | `search_crm` | Hybrid search over every note, email, call, meeting and deal |
| Tool | `get_contact` | Where a contact stands: role, company, lead score, deals, open tasks |
| Tool | `list_deals` | Deals, newest first, by stage or contact |
| Tool | `similar_deals` | Won and lost deals of other customers that look like an open one, with evidence |
| Tool | `pipeline_summary` | Open deals and their total, won and lost deals, win rate, tasks |
| Tool | `propose_actions` | Asks the agent for next steps on a contact or deal; saves a proposal for a person to review |
| Tool | `pending_proposals` | The proposals waiting for a decision |
| Resource | `leadpilot://pipeline` | The pipeline summary, as JSON |
| Resource | `leadpilot://contacts/{id}` | A contact's record, as the copilot reads it |
| Prompt | `prepare_meeting` | A one-page brief before meeting a contact, with sources |
| Prompt | `pipeline_review` | The open deals that need attention this week, and why |

Every tool but `propose_actions` only reads and says so in its MCP annotations
(`readOnlyHint`); all of them return structured results. `propose_actions` saves a proposal,
and nothing else: it is marked as neither read-only nor destructive. No tool approves or
rejects a proposal: a person does, in LeadPilot (see [the user guide](user-guide.md)). Contact
email addresses and phone numbers are never returned.

## Two ways to connect

| | Local (stdio) | Remote (Streamable HTTP) |
| --- | --- | --- |
| For | One person, on the machine that holds the database | A team, or a client reaching a deployed LeadPilot |
| Started by | The MCP client, as a subprocess | The API itself, on `/mcp` |
| Command or URL | `leadpilot-mcp` (or `python -m app.mcp_server`) | `https://<your-leadpilot>/mcp` |
| Access | Whoever can run the command | An API key, full or read-only |

### Claude Desktop (local)

In `claude_desktop_config.json` (Settings, Developer, Edit Config), with the absolute paths of
your virtualenv and database:

```json
{
  "mcpServers": {
    "leadpilot": {
      "command": "/path/to/LeadPilot/.venv/bin/leadpilot-mcp",
      "env": { "DATABASE_URL": "sqlite:////path/to/LeadPilot/leadpilot.db" }
    }
  }
}
```

On Windows, the command is `C:\\path\\to\\LeadPilot\\.venv\\Scripts\\leadpilot-mcp.exe`.
Restart Claude Desktop: LeadPilot's tools appear in the tools menu.

### Claude Code

```bash
# Local, over stdio
claude mcp add leadpilot -- /path/to/LeadPilot/.venv/bin/leadpilot-mcp

# Remote, over HTTP, with an API key (make key-read NAME=claude-code)
claude mcp add --transport http leadpilot https://<your-leadpilot>/mcp \
  --header "Authorization: Bearer lp_..."
```

### Cursor and other clients

Most clients read the same `mcpServers` format: the `command` above for a local server, or a
`url` and `headers` for a remote one:

```json
{
  "mcpServers": {
    "leadpilot": {
      "url": "https://<your-leadpilot>/mcp",
      "headers": { "Authorization": "Bearer lp_..." }
    }
  }
}
```

### Try it with the MCP Inspector

`make mcp-inspect` opens the official MCP Inspector (it needs Node.js) on the local server:
list the tools, call them, read the resources.

## Running /mcp on a server

- `/mcp` is on by default (`MCP_HTTP_ENABLED=true`). It is stateless: any instance answers
  any request, so it scales on Cloud Run like the rest of the API.
- **Set `MCP_ALLOWED_HOSTS`** to the host names the server answers to, such as
  `["leadpilot.example.com"]`. While it is empty, `/mcp` only answers on localhost: this
  protects a local server from DNS rebinding, where a web page makes the browser call it.
- **Keep `REQUIRE_API_KEY=true`.** A request without a valid key gets a `401`. Any valid key
  works, read-only included, as no MCP tool writes. Create one per client and revoke it when
  the client goes.
- `/mcp` goes through the same middleware as the API: request IDs, the body size limit and
  the rate limit.
