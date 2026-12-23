# Twiggy Genie

Twiggy Genie is a food-ordering project for people who want to find a meal, adjust their cart and confirm an order through chat.

## Proposed architecture

The Genie web app and external AI assistants will use the same authenticated MCP server at `/mcp`. The commerce backend will enforce dietary restrictions, allergens and budget limits across both paths.

Before checkout, `preview_order` will show the cart and issue a short-lived confirmation ID. Changing the cart will invalidate that preview.

[![Proposed architecture showing Genie and external clients sharing one MCP server, commerce services and PostgreSQL](docs/architecture.svg)](docs/architecture.svg)

## Current implementation

Phase 1 includes browser signup, login and a food profile editor. PostgreSQL stores users, login sessions, carts and simulated orders. Eight authenticated MCP tools use the seeded local catalogue. There are no real purchases.

## Start on Windows

Use PowerShell from the repo root with Docker Desktop running Linux containers, uv and Node.js 24 including npm. Setup uses Python 3.12, installs locked dependencies, starts PostgreSQL 17 on 127.0.0.1:55432, applies Alembic migrations and seeds the catalogue. The first run creates a local ignored `.env` with random database passwords. Keep this file with the local volume. See [.env.example](.env.example) for the variable names. Use a local development database for setup and tests.

```powershell
./scripts/setup.ps1
uv run --directory backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Run `npm.cmd --prefix frontend run dev` in a second terminal. Open [Twiggy](http://127.0.0.1:5173/) or [API docs](http://127.0.0.1:8000/docs). Use `docker compose stop db` to stop PostgreSQL and `./scripts/start-db.ps1` to restart it. The volume retains accounts. Restart the API after reseeding.

## Accounts and test logins

Choose **Create an account** with a unique test email and a 10–128 character test password. Enter an address, city, diet, allergens and budget. Coordinates are optional. Sign out and back in to verify the saved profile. There is no shared password. Changing a profile empties its cart and invalidates any outstanding confirmation.

API clients can POST `/api/auth/signup` with `email`, `password` and a nested `profile` containing the fields below plus a nonblank `address`. POST `/api/auth/login` with email and password. Use the returned bearer token for GET or PUT `/api/profile`, POST `/api/auth/logout` or MCP. PUT replaces the full profile. Browser requests use `X-Twiggy-Client: web` with an HttpOnly cookie scoped to `/api`. The MCP endpoint only accepts bearer tokens.

## Test the MCP contract

```powershell
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$auth = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $profile
```

Each POST creates a fresh one-hour sandbox identity. Configure MCP Inspector with Streamable HTTP, URL `http://127.0.0.1:8000/mcp` and an Authorization header containing `Bearer ` followed by the value of `$auth.token`. Keep tokens out of logs and Git.

Try `search_restaurants`, `get_menu(restaurant_id="R001")`, `add_to_cart(dish_id="D0001")`, `view_cart` and `preview_order`. Show the cart and obtain approval before `place_order(confirmation_id=...)`. Read the SDK's structured `result` for placement. A second preview requires a fresh approval. Use the resulting order ID with `track_order` or `cancel_order`.

## Verification

```powershell
./scripts/verify.ps1

# Optional separate check against an already running API on port 8000
backend/.venv/Scripts/python.exe scripts/smoke.py
```

The verification script runs Ruff, mypy, pytest and the frontend type check and build. Integration tests create isolated PostgreSQL schemas and exercise login, persistence, concurrent checkout and owner boundaries. The loopback test runs all eight tools through the official Python client. MCP Inspector discovered the tools and returned the R001 menu locally in Phase 0.

**M6 has not run.** There is no agent success rate, cost or latency result yet. See [evaluation design](docs/evaluation.md), [architecture](ARCHITECTURE.md) and [AI usage](docs/ai-usage.md).

## Remaining before submission

Commerce REST routes, deployment, remote Inspector verification, Genie chat with explicit consent and live cart, and end-to-end agent evals remain open. The Compose service runs the database only. Before exposing the app publicly, configure HTTPS, secure cookies, rate limits for the evaluation endpoint and retention for expired identities.
