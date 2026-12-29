# LeadPilot documentation

| I want to | Read |
| --- | --- |
| Use the API, step by step | [User guide](user-guide.md) |
| Understand how it is built | [How it works](how-it-works.md) |
| See every setting | [Configuration](configuration.md) |
| Ask the CRM questions, find similar deals | [User guide: the CRM memory](user-guide.md#the-crm-memory) |
| Measure the quality of the AI | [Evaluation](evaluation.md) |
| Deploy it | [Deployment on Cloud Run](deploy-gcp.md) |
| Connect n8n | [LeadPilot with n8n](../integrations/n8n/README.md) |
| Use the CRM from Claude Desktop, Claude Code or Cursor | [LeadPilot as an MCP server](mcp.md) |
| Report a security problem | [Security policy](../SECURITY.md) |
| Contribute | [Contributing guide](../CONTRIBUTING.md) |

## Architecture decisions

1. [A narrow boundary between the CRM and the language model](adr/0001-copilot-boundary.md)
2. [A public demo on SQLite, with no database server](adr/0002-public-demo-on-sqlite.md)
3. [An in-memory rate limiter](adr/0003-in-memory-rate-limit.md)
4. [Webhooks through an outbox table](adr/0004-webhooks-through-an-outbox.md)
5. [API keys, stored as a hash](adr/0005-api-keys.md)
6. [A CRM memory: hybrid search, a read-only agent, cited answers](adr/0006-crm-memory.md)
7. [LeadPilot as an MCP server](adr/0007-mcp-server.md)
8. [Proposals: an agent that acts only after a person approves](adr/0008-agent-proposals.md)
