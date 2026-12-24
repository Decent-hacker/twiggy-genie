# Twiggy Genie

Twiggy Genie is a food-ordering project for people who want to find a meal, adjust their cart and confirm an order through chat.

## Architecture

The Genie web app and external AI assistants use the same authenticated MCP server at `/mcp`. The commerce backend enforces dietary restrictions, allergens and budget limits across both paths.

Before checkout, `preview_order` shows the cart and issues a short-lived confirmation ID. Changing the cart invalidates that preview.

[![Proposed architecture showing Genie and external clients sharing one MCP server, commerce services and PostgreSQL](docs/architecture.svg)](docs/architecture.svg)

## Current implementation

Phase 1 includes browser signup, login and a food profile editor. PostgreSQL stores users, login sessions, carts and simulated orders. Eight authenticated MCP tools use the seeded local catalogue. There are no real purchases.

Phase 2 adds an authenticated commerce API and an order simulator. REST and MCP use the same cart and checkout rules. Try the commerce endpoints in the [local API docs](http://127.0.0.1:8000/docs) or use the commands below.

Phase 3 adds strict input and structured output schemas, bearer authentication for discovery and calls, and an HTTPS configuration for remote MCP clients.

Phase 4 adds Genie chat, multi-turn cart edits, approval checks, a live cart, tool activity, past-order suggestions and order updates. The [agent tests](backend/tests/test_genie.py) exercise the complete chat-to-MCP path with a local database.

## Start on Windows

Use PowerShell from the repo root with Docker Desktop running Linux containers, uv and Node.js 24 including npm. Setup uses Python 3.12, installs locked dependencies, starts PostgreSQL 17 on 127.0.0.1:55432, applies Alembic migrations and seeds the catalogue. The first run creates a local ignored `.env` with random database passwords. Keep this file with the local volume. See [.env.example](.env.example) for the variable names. Use a local development database for setup and tests.

```powershell
./scripts/setup.ps1
uv run --directory backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Run `npm.cmd --prefix frontend run dev` in a second terminal. Open [Twiggy](http://127.0.0.1:5173/) or [API docs](http://127.0.0.1:8000/docs). Use `docker compose stop db` to stop PostgreSQL and `./scripts/start-db.ps1` to restart it. The volume retains accounts. Restart the API after reseeding.

## Try Genie

Set `GEMINI_API_KEY` on the backend before starting it. The optional `TWIGGY_GENIE_MODEL` defaults to `gemini-3.1-flash-lite`. If that model fails or takes over 2.5 seconds, Genie also asks `gemini-3.5-flash-lite` and uses the first valid answer, within eight seconds. Free-tier keys allow 15 requests per minute per model across all users. Free-form requests send the message, cart dish names and a clarification flag to Gemini. Use synthetic test data. With no key or on model failure, a limited local parser handles common requests and asks for clarification on unfamiliar input.

1. Create a Bengaluru vegetarian account with a ₹1,500 budget. Try “Order something spicy under ₹300 within 30 minutes, no peanuts”. Check the cart, ETA and tool activity.
2. Say “no” to leave the cart unpurchased. Use “reset preferences” to clear the extra chat limits while keeping your saved profile. Try “make it two” or “swap it for something less spicy”.
3. Review the latest preview and answer “yes”. Above ₹2,000, review and approve the second preview separately. All orders are simulated.
4. Watch the order card change, or ask “track order”. Use “cancel my order” before preparation. “My usual” suggests the most frequently ordered eligible dish if it is still available.

API clients can POST `/api/genie` with the bearer token below and JSON `{"message":"show me dosa"}`. Read newline-delimited JSON events. A `preview` event includes a cart and an opaque `preview_id`. After approval send `{"message":"yes","preview_id":"<latest handle>"}` in a separate request. A stale handle requires a new preview. The SSE endpoint is `GET /api/genie/orders/{order_id}/events`.

## Phase 8 bonus features

These are live on Railway.

- **Hinglish.** Try “₹300 ke andar kuch teekha dikhao, moongfali nahi”. Select a numbered option and inspect the preview. In a separate Bengaluru session with a ₹1,500 budget, try “D0001 dikhao”, “D0001 add karo”, “do kar do” and “cart dikhao”. Ask for a fresh preview before saying “haan”. “Order kahan hai” checks the last order. Roman Hindi support covers common phrases and selected reply templates. Unsupported wording can still require clarification or get an English response.
- **Meal suggestions.** Choose **Suggest for now** or type “what should I eat now”. Genie ranks eligible dish names for breakfast (05–11 IST), lunch (11–15), snacks (15–19), dinner (19–23) and late night (23–05). It keeps the original rating order within each group and never adds an item just because it was suggested.

With Playwright available to Node and Chrome installed, run the browser check against the built app. Build the frontend before starting the backend so that it serves the new assets. The smoke test creates a synthetic user and declines the preview.

```powershell
npm.cmd --prefix frontend run build
# Start the API in a second terminal, then run these commands
$env:BASE_URL = 'http://127.0.0.1:8000'
node scripts/bonus_smoke.cjs
```

## Phase 9 bonus features

These are live on Railway. To try them on an older local setup, run `./scripts/start-db.ps1` first to apply the new migration.

- **Voice.** Choose EN or हिं beside the message box and press the microphone. What you say becomes an editable draft. Nothing is sent until you press Send, including a spoken “yes”. Common Hindi-script phrases such as “₹300 के अंदर कुछ तीखा दिखाओ, मूंगफली नहीं” work without the model. **Read replies aloud** is off by default and uses the browser's own voice. Speech input needs a browser with the Web Speech API, such as Chrome or Edge, which may send audio to its speech service.
- **Group orders.** Add a dish, choose **Start group order** and share the link with a signed-in friend in the same city. They add dishes from the same restaurant to your cart. Both people's diet and allergens and your budget apply. Each addition cancels a pending approval. Only the host can preview or place the order. The link lasts one hour and ends on checkout, revocation, a profile change, an emptied cart or a change of restaurant.
- **Weather suggestions.** Choose **Suggest for the weather outside**, or add “for this weather” or “mausam ke hisaab se” to a request. Genie looks up the city's current conditions from [Open-Meteo](https://open-meteo.com/) and moves fitting dishes to the top of the eligible results. Only the city's approximate position is sent. If the lookup fails, Genie says so and shows top-rated dishes.

| Method | Path | Behavior |
| --- | --- | --- |
| GET, POST, DELETE | `/api/group` | Host: status, create or replace the link, revoke it |
| GET | `/api/group/shared` | Guest: shared cart and eligible menu, with an `X-Twiggy-Invite` header |
| POST | `/api/group/shared/items` | Guest: add `{"dish_id":"D0001","quantity":1}` |

Run `node scripts/phase9_smoke.cjs` the same way as the Phase 8 browser check. It uses two synthetic accounts and a simulated microphone.

## Accounts and test logins

Choose **Create an account** with a unique test email and a 10–128 character test password. Enter an address, city, diet, allergens and budget. Coordinates are optional. Sign out and back in to verify the saved profile. There is no shared password. Changing a profile empties its cart and invalidates any outstanding confirmation.

API clients can POST `/api/auth/signup` with `email`, `password` and a nested `profile` containing the fields below plus a nonblank `address`. POST `/api/auth/login` with email and password. Use the returned bearer token for GET or PUT `/api/profile`, POST `/api/auth/logout` or MCP. PUT replaces the full profile. Browser requests use `X-Twiggy-Client: web` with an HttpOnly cookie scoped to `/api`. The MCP endpoint only accepts bearer tokens.

## Railway sandbox

Open [Genie](https://twiggy-production-335f72fe.up.railway.app/) or connect a Streamable HTTP client to `https://twiggy-production-335f72fe.up.railway.app/mcp`. The sandbox simulates orders. Use synthetic profiles only.

```powershell
$base = 'https://twiggy-production-335f72fe.up.railway.app'
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$auth = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType application/json -Body $profile
```

Set the client's Authorization header to `Bearer ` followed by the value of `$auth.token`. Tokens expire after one hour. Use the same origin for the token and the MCP session.

The Railway service runs revision `597de09`. On this revision the Python SDK exercised all eight tools over HTTPS. MCP Inspector listed tools and called `get_menu` on an earlier one. Chrome covered signup, secure cookie flags, quantity edits, declining a preview, confirming a fresh preview, live progression from PLACED to ACCEPTED, cancellation and logout. See the [deployment runbook](docs/deployment.md) for repeatable checks.

## Test the MCP contract locally

```powershell
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$auth = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $profile
```

Each POST creates a fresh one-hour sandbox identity. Configure MCP Inspector with Streamable HTTP, URL `http://127.0.0.1:8000/mcp` and an Authorization header containing `Bearer ` followed by the value of `$auth.token`. Keep tokens out of logs and Git.

Try `search_restaurants`, `get_menu(restaurant_id="R001")`, `add_to_cart(dish_id="D0001")`, `view_cart` and `preview_order`. Show the cart and obtain approval before `place_order(confirmation_id=...)`. Read the SDK's structured `result` for placement. A second preview requires a fresh approval. Use the resulting order ID with `track_order` or `cancel_order`.

The server rejects unknown arguments. For cart edits, use `add_to_cart(dish_id="D0001", quantity=2, replace=true)` to set the quantity, or zero with `replace=true` to remove the line. Search and placement wrap their structured values in `result`. Other tools return an object directly. Check `isError` before reading structured data.

Confirmation IDs last 300 seconds and work once on the issuing login. A new preview or successful cart edit invalidates the previous ID. Above ₹2,000 the first submission returns another preview with a fresh ID. Ask again and submit the second ID only after approval. Only a response with an `order_id` indicates a purchase.

### Remote MCP setup

Build with `docker build -t twiggy-api:phase6 .`. Supply `DATABASE_URL` at runtime and let the container run `alembic upgrade head` before serving. Set `TWIGGY_PUBLIC_ORIGIN` to the exact HTTPS origin, e.g. `https://twiggy.example.org`. The MCP URL ends in `/mcp`. Keep the origin variable unset for local development.

Terminate TLS at Uvicorn or a trusted proxy that preserves Host and forwards the original scheme. Restrict forwarded headers to that proxy. Configure Inspector with the public URL and a token from the same server. The smoke test creates sandbox accounts, places a simulated order and cancels it.

```powershell
backend/.venv/Scripts/python.exe scripts/smoke.py --base-url https://twiggy.example.org
# For private TLS, append --ca-file path/to/ca.pem
```

## Commerce API

Use the token above with `Authorization: Bearer <token>`. In the local API docs, choose **Authorize** and paste just the token to try the commerce routes. All paths below start with `/api`. Browser sessions can also use the same cookie and custom header as the profile editor.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/restaurants` | Open restaurants in the profile city, up to three matching dishes each |
| GET | `/restaurants/{restaurant_id}/menu` | Full eligible menu with prep, travel and ETA in minutes |
| GET | `/cart` | Quantities, line items, INR total and ETA |
| POST | `/cart/items` | Increment with `{"dish_id":"D0001","quantity":1}` |
| PUT | `/cart/items/{dish_id}` | Set the absolute quantity with `{"quantity":2}` |
| DELETE | `/cart/items/{dish_id}` | Remove one line |
| PUT | `/cart` | Replace atomically with `{"quantities":{"D0004":1}}` |
| DELETE | `/cart` | Clear the cart, including after a restaurant closes |
| POST | `/orders/preview` | Review the cart and issue a five-minute confirmation |
| POST | `/orders` | Submit `{"confirmation_id":"..."}` after approval. Above ₹2,000 ask again using the returned second preview |
| GET | `/orders` | Newest orders first, optional `limit` from 1 to 100, default 20 |
| GET | `/orders/{order_id}` | Current status of an owned order |
| POST | `/orders/{order_id}/cancel` | Cancel before preparation. Repeating a completed cancellation is safe |

Search accepts `cuisine`, `query` (restaurant, cuisine or dish), `veg`, `min_price`, `max_price`, `min_rating` (restaurant), `min_spice`, `max_spice` and `max_eta_minutes`. Numeric bounds are inclusive. Prices apply per dish. The profile budget also applies to the entire cart. The archive includes spice level 0 despite the dataset guide's 1–5 range.

```powershell
$headers = @{ Authorization = "Bearer $($auth.token)" }
$api = "http://127.0.0.1:8000/api"
Invoke-RestMethod "$api/restaurants?veg=true&max_price=300&min_spice=4&max_eta_minutes=30" -Headers $headers
Invoke-RestMethod "$api/restaurants/R001/menu" -Headers $headers
Invoke-RestMethod "$api/cart/items" -Method Post -Headers $headers -ContentType application/json -Body '{"dish_id":"D0004"}'
$preview = Invoke-RestMethod "$api/orders/preview" -Method Post -Headers $headers
$preview
```

Expect 401 for invalid sessions, 404 for inaccessible resources, 409 for cart and checkout conflicts, and 422 for invalid input. A successful cart mutation invalidates the previous preview.

## Verification

```powershell
./scripts/verify.ps1

# Optional separate check against an already running API on port 8000
backend/.venv/Scripts/python.exe scripts/smoke.py
```

`backend/.venv/Scripts/python.exe scripts/test_parallel.py` runs the same pytest files several at a time.

The verification script runs Ruff, mypy, pytest and the frontend type check and build. Integration tests create isolated PostgreSQL schemas and exercise login, persistence, concurrent checkout and owner boundaries. In Phase 3, MCP Inspector CLI 2.20.0 discovered and called all eight tools locally. The official Python SDK client also passed on loopback and across two containers on a private Docker network with certificate verification enabled.

## M6 evaluation

Run the following from the repository root against a running API. The runner uses a fresh sandbox identity for each of the 40 original intents and never submits approval. It prints a Markdown report and writes the sanitized rows to `.local/evaluation.json`.

```powershell
backend/.venv/Scripts/python.exe scripts/evaluate.py --delay 0.25
```

Local HTTP results from 24 December 2026 cover 40 profiles and 13 distinct prompts. These are single-turn checks of the chat API through MCP and PostgreSQL. Multiturn edits and purchase approvals have separate integration tests.

| Run | Task success | Observed violations | Mean tool calls | Mean latency | p95 | Estimated model cost |
| --- | --- | --- | --- | --- | --- | --- |
| [Gemini enabled](docs/evaluation-gemini.json) · `9994415` | 36/40 (90%) | 0 | 1.95 | 1,852 ms | 8,609 ms | $0.00583925 known subtotal, total unknown |
| [Local parser only](docs/evaluation-offline.json) · `cf63d6f` | 36/40 (90%) | 0 | 1.95 | 168 ms | 250 ms | $0 total, $0 per task |

The Gemini run used `gemini-3.1-flash-lite` on 28 rows, local controls on six and fallback parsing on six. Recorded usage was 18,347 input and 835 output tokens. Six fallback requests lacked provider usage. At [standard text rates](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite), the 34 rows with known cost averaged $0.000172 each. Full-run cost per task is unknown.

Both runs missed the same four tasks. No open restaurant in Delhi or Pune listed chicken biryani for two within ₹500 (15, 29). No eligible dessert under the ₹150 cap matched the Mumbai and Hyderabad profiles (20, 34). Genie left these carts empty. The scorer keeps those rows in the denominator. All 40 final carts and order histories were checked in each run. No orders were placed.

See [results by prompt](docs/evaluation-results.md), [scoring and limitations](docs/evaluation.md), [architecture](ARCHITECTURE.md) and [AI usage](docs/ai-usage.md).

### Railway results on 24 December 2026

The [live report](docs/live-evaluation.md) and [40 raw scored rows](docs/live-evaluation.json) come from the Phase 9 deployment, revision `597de09`. They record **36/40 successes**, **0 observed violations**, 1.95 tools per intent, 2,631 ms mean latency and 4,875 ms p95. The same four catalogue misses left empty carts. All 40 order histories remained empty. No infrastructure failures occurred.

Gemini handled 34 rows and local controls handled six. No row needed the fallback parser. The known subtotal was $0.003850 for 24 rows. The other 16 are unpriced because Genie also asked the second model and dropped a request that Google may still bill, so total cost is unknown. The runner returned `PARTIAL` and exit code 1.

The raw file names commit `211ee58`, the pull request commit the runner was started from. Its files are identical to `597de09`.

The previous run, on Phase 8 (`450442d`) before the second model was added, used the fallback parser on four rows, with 2,364 ms mean latency and 8,453 ms p95. Each is a single run, so the latency difference is an observation and not a controlled comparison.

### Verify the recorded run offline

After setup, run these checks from the repository root. Neither command makes model calls.

```powershell
backend/.venv/Scripts/python.exe scripts/check_evidence.py --origin https://twiggy-production-335f72fe.up.railway.app --data-dir data/twiggy_genie_v1
backend/.venv/Scripts/python.exe scripts/catalogue_audit.py
```

The first command checks prompt IDs, original text, dataset hash, reported groups, order counts and recomputed metrics. A consistent report can still contain failed tasks. Add `--require-pass` to require all 40 tasks to pass. The recorded report returns exit 1 in that mode. These checks establish internal consistency. They cannot authenticate a historical server response.

The second command audits the two failed prompt families using the scorer's matching rules. All 73 chicken biryani listings were outside Delhi and Pune. All 325 dishes from restaurants classified as Desserts were outside Mumbai and Hyderabad. Five successful examples from other cities provided positive controls. The dessert check uses restaurant category, so it cannot exclude desserts served by other types of restaurant.

See the [submission checklist](docs/submission.md) for demo steps and known limitations. The [code walkthrough](docs/walkthrough.md), [design decisions](docs/decisions.md), [security notes](docs/security.md) and [progress](docs/progress.md) cover how it was built.

## Operating limits

Railway trial availability depends on remaining credit. Keep one worker and one replica until conversation state and throttling move to shared storage. Chat allows 60 turns per IP per minute, 120 globally per minute and 5,000 total per process boot. A restart resets counters and short-lived chat state. Sandbox account retention and per-IP enforcement across distinct networks still need verification.
