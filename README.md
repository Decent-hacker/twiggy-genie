# Twiggy Genie

Twiggy Genie is a food-ordering project for people who want to find a meal, adjust their cart and confirm an order through chat.

## Proposed architecture

The Genie web app and external AI assistants will use the same authenticated MCP server at `/mcp`. The commerce backend will enforce dietary restrictions, allergens and budget limits across both paths.

Before checkout, `preview_order` will show the cart and issue a short-lived confirmation ID. Changing the cart will invalidate that preview.

[![Proposed architecture showing Genie and external clients sharing one MCP server, commerce services and PostgreSQL](docs/architecture.svg)](docs/architecture.svg)

## Current implementation

Local development sandbox for the India AI Open food ordering brief. It includes a seeded catalogue, simulated checkout, authenticated Streamable HTTP tools and a React connectivity page. No real purchases, accounts or model credentials are involved.

## Start on Windows

Use PowerShell from the repo root with uv and Node.js 24 including npm. Setup uses Python 3.12 and the committed dependency lockfiles. It regenerates only the local dataset and catalogue.

```powershell
./scripts/setup.ps1
uv run --directory backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Run `npm.cmd --prefix frontend run dev` in a second terminal. Open [local status](http://127.0.0.1:5173/) or [API docs](http://127.0.0.1:8000/docs). Restart the backend after reseeding. Use one worker. Sessions, carts and orders disappear on restart.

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

The verification script runs Ruff, mypy, pytest and the frontend type check and build. Pytest includes seven service cases and one integration test that starts its own loopback server and exercises all eight tools through the official Python client. MCP Inspector also discovered the tools and returned the R001 menu locally.

**M6 has not run.** There is no agent success rate, cost or latency result yet. See [evaluation design](docs/evaluation.md), [architecture](ARCHITECTURE.md) and [AI usage](docs/ai-usage.md).

## Remaining before submission

Persistent auth and addresses, production commerce routes and storage, a deployed HTTPS MCP endpoint, remote Inspector verification, Genie chat with explicit consent and live cart, and end-to-end agent evals remain open. Empty scaffold files, including Docker files, are reserved for future work.
