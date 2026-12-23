# Twiggy architecture

## Running locally

![Proposed architecture](docs/architecture.svg)

FastAPI owns the lifespan of the official Python MCP server. The SDK handles Streamable HTTP at `/mcp`. REST covers account creation, login, logout, profiles, health and evaluation identities. The browser uses an HttpOnly SameSite Strict cookie and a custom header. MCP requires a bearer token.

## PostgreSQL ownership

- `users` holds a UUID, case-normalized email and Argon2id password hash, address, optional coordinates, diet, allergens and default budget. Evaluation users have no email or password and their profiles are immutable.
- `logins` stores a token digest, user foreign key and absolute expiry. Logout revokes only that login. Sessions expire after an hour. The signup and login limiter is process-local.
- `carts` has one row per owner. A cart is shared across logins. Its single pending preview is bound to the issuing login. A profile change clears the cart to prevent stale dietary or address assumptions.
- `orders` stores an owner, creation time, address, city and JSON snapshot. Each lookup filters by both order and user ID. The server derives identity from the login. No tool takes an owner ID.

Each MCP tool revalidates its token inside a database transaction and locks the user row. This serializes same-user calls, including reads, in exchange for straightforward checkout and profile consistency. Different owners can proceed independently. The transaction commits before a tool returns. Absolute timestamps survive process restarts.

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

1. **M2** Expose commerce REST routes over the same owner-scoped services, expand ETA tests and implement the status event stream.
2. **M3/M5** Require HTTPS, explicit allowed hosts and origins, scoped test identities and bounded token issuance. Validate the deployed URL in Inspector. Move hard request constraints into the session so follow-up calls cannot discard them. Keep the profile cap until an explicit change, and never relax dietary restrictions.
3. **M4/G1/G3** Have Genie call the same MCP endpoint from the server. Persist selected dish IDs, quantities and constraints per conversation. Ask one question when an edit has multiple targets or none. Invalidate consent after any change. Only a fresh affirmative turn against the displayed preview can trigger placement. Stream sanitized tool events and cart snapshots, then order events via SSE.
4. **M6** Run the [evaluation plan](docs/evaluation.md). Prioritize Hinglish and voice after the safety suite passes. Keep group permissions separate from checkout authority.
