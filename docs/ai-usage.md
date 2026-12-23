# AI usage log

## Phase 0

Twiggy's AI coding assistant wrote the local catalogue importer, checkout simulation, MCP adapter, status page and verification scripts. Checks include service tests, real HTTP requests with the Python MCP client, and a separate local Inspector menu request.

Claude Code reviewed sample intents through Switchboard. A direct count found 13 distinct request texts across 40 rows, correcting its initial count of 10. A separate review identified missing confirmation expiry coverage in the HTTP smoke test. The service test covers the 300-second boundary. HTTP expiry remains a follow-up.

The first checkout smoke test failed because the client expected a top-level confirmation ID. The SDK wraps the placement union in `result`. The client now checks for errors before reading that wrapper. This was an integration failure. Agent evaluation is still pending.

Claude flagged a possible second-start failure. Running the HTTP test twice in one Python process reproduced the SDK's one-use session manager error. The app factory now creates a separate MCP server and session store for each app instance.
