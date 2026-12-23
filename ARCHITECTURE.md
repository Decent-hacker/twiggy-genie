# Twiggy architecture

## Running locally

FastAPI owns the lifespan of the official Python MCP server. The SDK handles Streamable HTTP at exactly `/mcp`. Bearer middleware resolves the session on each request. The tool functions read a request-local context. The caller cannot supply a user ID. Only the status page and token issuer use REST today.

The import verifies the [v1 archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) against the first observed SHA-256, validates all IDs and menu links, and rebuilds two SQLite tables. Restaurant descriptions are dropped before insertion. Raw files and tokens stay outside Git. The process reads the catalogue once at startup.

Search returns up to three matching dishes per restaurant. Menu and mutation checks use profile diet, declared allergens, city, availability and budget. Jain requires vegetarian plus the Jain flag. Eggetarian allows veg and egg. An unknown allergen fails profile validation. The dataset cannot establish cross-contact safety. The simulator uses the city restaurant centroid until user coordinates exist. Travel minutes are rounded up from great-circle distance at 25 km/h. Cart ETA uses the slowest dish plus one trip. One restaurant per cart, INR item totals only, no invented fees.

An opaque preview is stored on its owner's session for 300 seconds. A new preview replaces the old one. Successful edits invalidate it. Placement consumes the ID, rechecks eligibility and compares quantities and total. Above ₹2,000 the first placement returns another preview. A direct client can submit both IDs, so Genie still needs a server-side record of separate human approvals. Status advances on read every 30 seconds. Cancellation ends when preparation starts.

## Primary references and decisions

- [Python SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x) informs typed FastMCP tools and the integration test. Keep the tested major version locked.
- [DoorDash CLI](https://github.com/doordash-oss/doordash-cli) separates building, previewing and checking out. Test each transition independently of model text.
- [Zomato manifest](https://github.com/Zomato/mcp-server-manifest) connects location, menus and tracking. Add a saved delivery address before computing real ETAs. QR payments are outside this brief.
- [Swiggy manifest](https://github.com/Swiggy/swiggy-mcp-server-manifest) and [builder docs](https://mcp.swiggy.com/builders/docs/) inform the remote transport, bill review and cross-client cart conflict tests. Twiggy must retain the specified bearer-token entry point and cancellation tool.
- [Switchboard](https://github.com/boss6825/switchboard) coordinates development reviews only. Claude Code reviewed the intent file read-only. Its conclusions were checked against the dataset.

## Build sequence

1. **M1/M2** Move sessions, profiles, addresses, carts, order snapshots and events to Postgres. Authorize by owner on every read and write. Add signup/login, hashed credentials, revocation, rate limits and shared commerce service routes. Use a transaction to lock the cart, compare profile and cart revisions, consume confirmation once and create a unique order. Test competing clients.
2. **M3/M5** Require HTTPS, explicit allowed hosts and origins, scoped test identities and bounded token issuance. Validate the deployed URL in Inspector. Move hard request constraints into the session so follow-up calls cannot discard them. Keep the profile cap until an explicit change, and never relax dietary restrictions.
3. **M4/G1/G3** Have Genie call the same MCP endpoint from the server. Persist selected dish IDs, quantities and constraints per conversation. Ask one question when an edit has multiple targets or none. Invalidate consent after any change. Only a fresh affirmative turn against the displayed preview can trigger placement. Stream sanitized tool events and cart snapshots, then order events via SSE.
4. **M6** Run the [evaluation plan](docs/evaluation.md). Prioritize Hinglish and voice after the safety suite passes. Keep group permissions separate from checkout authority.
