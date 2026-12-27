# Twiggy Genie

Twiggy Genie lets you find food, edit a cart and approve a simulated order in chat. The React app and external assistants use the same eight MCP tools and checkout rules.

## Try it

- **Live app** — https://twiggy-production-335f72fe.up.railway.app/
- **MCP URL** — https://twiggy-production-335f72fe.up.railway.app/mcp

**Test login.** Choose **Try the demo**. One tap makes a fresh test account, with no email or password.

**A login with your own email and password.** Choose **New here? Create an account**. There is no shared login, because each account has one cart and two judges would edit each other's orders.

1. Enter a unique made-up email and a test password of 10–128 characters.
2. Choose **Bengaluru**, **Vegetarian** and **Peanut**. Enter `1500` for the budget and `Test Street` for the address. Leave coordinates blank and **Your taste** as it is.
3. Select **Create account**. Send these messages one at a time.

| Message | What to check |
| --- | --- |
| `add D0001` | Genie asks how spicy you want it. The cart is still empty |
| `less spicy` | One dish in the cart with your request, and a preview |
| `make it two` | Two portions for ₹686 |
| `preview order` | A fresh total and ETA before approval |

Choose **No** to stop, or approve the latest preview to watch the simulated delivery. No money changes hands.

## Feature status

| Feature | Status | Where to check |
| --- | --- | --- |
| M1 Accounts and profile | Available | Sign out and back in to see saved preferences |
| M2 Commerce API | Available | [Routes and examples](docs/api.md#commerce-api) |
| M3 MCP server | Eight tools | [Connect ChatGPT, Claude or another app](#connect-chatgpt-claude-and-cursor) |
| M4 Genie agent | Available | Try the four messages above and watch tool activity |
| M5 Guardrails | Enforced in code | [Diet, allergens, budget and checkout](backend/app/services/commerce.py), [consent tests](backend/tests/test_phase7_dialogue.py) |
| M6 Evals | Three tests, 0 violations in the recorded runs | [Results](#evaluation-results) |
| G1 Streaming replies | NDJSON | [Chat stream](docs/api.md#chat-and-tracking) |
| G2 “My usual” | Uses order history | After a non-cancelled order, ask `my usual` |
| G3 Live order tracking | Simulated, via SSE | Watch the order card or ask `track order` |
| Hinglish | Common phrases | Try `cart dikhao` |
| Meal suggestions | By Indian time | Choose **Suggest for now** |
| Voice input | 20 languages with auto-detect | Tap the mic, speak and check the draft. Needs `GEMINI_API_KEY`, and `SARVAM_API_KEY` for Tamil and Urdu. **On the live site keep Auto-detect on.** Tamil and Urdu picked by hand do not work there, because its Sarvam account has no credits |
| Replies in 20 languages | Follows the language you use | Try `எனக்கு வேர்க்கடலை ஒவ்வாமை. தோசை காட்டுங்கள்` (needs Gemini) |
| Read aloud | Off by default | Turn on **Read replies aloud** in a supported browser |
| Hands-free ordering | Wake phrase of your choice | Choose **Hands-free**, then say “Hey Genie, show my cart” |
| Saved chats | List, search, rename, delete | Refresh the page and the chat stays |
| Edit a message | The cart goes back to that point | Edit `make it two` with the pencil under it |
| Rewind to here | Takes a message and everything after it out of the chat, even while Genie is answering | Press the arrow under one of your messages |
| Spice and sweetness | Asked on the website before a dish is added. Shown in the cart, the preview and the order | Send `add D0001`, or add a dessert |
| Your taste | Optional questions at signup and under **Profile**: spice, sweetness, favourite food, what comes first and requests for the kitchen | Choose **Tell Genie your taste** on the first screen |
| Group orders | Host approves | [Start a group order](docs/api.md#group-orders) with a second account |
| Weather | Open-Meteo | Choose **Suggest for the weather outside** |

## Get a test token

`POST /api/eval/token` creates a separate test account with an empty cart. Use the same server for the token and MCP. **Replace the token after one hour.** Keep it out of Git and logs.

**PowerShell** saves the token in `$auth.token`.

```powershell
$base = 'https://twiggy-production-335f72fe.up.railway.app'
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":1500}'
$auth = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType application/json -Body $profile
$env:TWIGGY_TOKEN = $auth.token
```

**curl** (macOS or Linux) returns JSON. Copy the `token` value.

```sh
curl -fsS https://twiggy-production-335f72fe.up.railway.app/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":1500}'
```

## Connect ChatGPT, Claude and Cursor

Give the app this address: `https://twiggy-production-335f72fe.up.railway.app/mcp`. It opens Twiggy, you sign in and choose **Allow**, and the app can then search, change your cart, and place, track and cancel simulated orders in your own account. Your diet, allergens and budget still apply. The access ends after seven days, or sooner with **Disconnect all apps** in your profile.

The sign-in was tried on the live site with Claude Code and the official MCP client library. ChatGPT, the Claude app and the Gemini app have not been tried yet. Their steps below come from their own guides.

### ChatGPT

On the web, open [chatgpt.com/plugins](https://chatgpt.com/plugins), press the plus button and choose **Add custom MCP server**. Enter a name and the address, choose **OAuth**, confirm the warning and choose **Create as a plugin**. Then install it and sign in. ChatGPT asks before it changes anything. The [guide](https://developers.openai.com/api/docs/guides/developer-mode) does not say which plans include this.

### Claude app

Open [claude.ai/customize/connectors](https://claude.ai/customize/connectors), choose **Add**, then **Add custom connector**. Enter the address, keep the suggested sign-in, choose **Add** and then **Connect**. On Team and Enterprise plans an owner adds it first. See the [guide](https://claude.com/docs/connectors/custom/add-unlisted).

### Gemini app

Only for adults in the US with a personal account, says [Google's page](https://support.google.com/gemini/answer/17209137). On the web, open **Settings**, **Connected Apps**, **Add a custom app** and enter the address.

### Claude Code

```sh
claude mcp add --transport http twiggy https://twiggy-production-335f72fe.up.railway.app/mcp
claude mcp login twiggy
```

A token works too, for example a sandbox token from the request above. This way was tested on the live server for search, adding a dish and viewing the cart. Replace `YOUR_TOKEN` with the token value.

```sh
claude mcp add --transport http twiggy https://twiggy-production-335f72fe.up.railway.app/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

### Cursor

Follows [Cursor's guide](https://cursor.com/docs/mcp) and is untested here. Set `TWIGGY_TOKEN` in Cursor's environment before launching it. Use `.cursor/mcp.json` for this project or `~/.cursor/mcp.json` for all projects.

```json
{"mcpServers":{"twiggy":{"url":"https://twiggy-production-335f72fe.up.railway.app/mcp","headers":{"Authorization":"Bearer ${env:TWIGGY_TOKEN}"}}}}
```

Try asking the client to search Bengaluru restaurants, add D0001 and show the cart. [Tool examples](docs/api.md#local-mcp-check) cover preview, approval, tracking and cancellation.

## Setup

Run from the repo root with Docker Compose (Linux containers), uv and Node.js 24 with npm. Use Python 3.12. Leave `DATABASE_URL` and `TWIGGY_PUBLIC_ORIGIN` unset for local use. Keep the generated `.env` (see [.env.example](.env.example)) with the PostgreSQL 17 volume on `127.0.0.1:55432`.

### Windows

Start Docker Desktop and run these commands in PowerShell.

```powershell
./scripts/setup.ps1
uv run --directory backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal run `npm.cmd --prefix frontend run dev`. To restart the database and apply migrations later, use `./scripts/start-db.ps1`.

### Mac and Linux

These steps follow [Linux CI](.github/workflows/verify.yml). They have not been run by hand on a Mac. The first run uses OpenSSL to create local passwords.

```sh
uv sync --directory backend --locked --python 3.12
if [ ! -f .env ]; then
  (
    set -e
    umask 077
    admin=$(openssl rand -hex 32)
    app=$(openssl rand -hex 32)
    printf 'TWIGGY_ADMIN_PASSWORD=%s\nTWIGGY_PASSWORD=%s\n' "$admin" "$app" > .env
  )
fi
docker compose up -d --wait db
uv run --directory backend --locked alembic upgrade head
backend/.venv/bin/python scripts/download_dataset.py
backend/.venv/bin/python scripts/seed_database.py
npm --prefix frontend ci
uv run --directory backend --locked uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal run `npm --prefix frontend run dev`.

Open [Twiggy](http://127.0.0.1:5173/) or the [API docs](http://127.0.0.1:8000/docs). Restart the API after [reseeding](data/README.md). Stop PostgreSQL with `docker compose stop db`. The volume retains accounts.

**Optional Gemini planner.** Set `GEMINI_API_KEY` on the backend before startup. Without it, a local parser handles common requests. Free-form requests can send the message, cart dish names and a clarification flag to Gemini. Use made-up data. See [planner settings and fallback](ARCHITECTURE.md#genie).

**Optional voice input.** The same key also transcribes speech. Set `SARVAM_API_KEY` too for better results in Indian languages. Without either key, the microphone falls back to the browser's own speech recognition. See [what leaves the server](docs/security.md#what-leaves-the-server).

## Run the tests

Keep the local database running. Integration tests create isolated schemas for login, persistence, concurrent checkout and ownership checks.

**Windows** — run `./scripts/verify.ps1` in PowerShell. For parallel pytest files use `backend/.venv/Scripts/python.exe scripts/test_parallel.py`.

**Mac and Linux**

```sh
uv run --directory backend --locked ruff check app tests ../scripts
uv run --directory backend --locked mypy app
npm --prefix frontend run build
uv run --directory backend --locked alembic check
uv run --directory backend --locked pytest -q
```

For an optional [HTTP smoke test](scripts/smoke.py) and the 40-intent evaluation, start the local API first. On Mac and Linux replace `backend/.venv/Scripts/python.exe` with `backend/.venv/bin/python` in the remaining commands.

```powershell
backend/.venv/Scripts/python.exe scripts/smoke.py
backend/.venv/Scripts/python.exe scripts/evaluate.py --delay 0.25
backend/.venv/Scripts/python.exe scripts/eval_ceiling.py
backend/.venv/Scripts/python.exe scripts/everyday_eval.py --repeat 1
backend/.venv/Scripts/python.exe scripts/mcp_agent_eval.py
```

The runner creates a fresh identity per intent, never approves a purchase and writes `.local/evaluation.json` plus a Markdown report on screen. See [browser checks](docs/progress.md#browser-checks) and [remote checks](docs/deployment.md#7-remote-verification).

## Evaluation results

Three separate tests, each with its own number. They compare the cart, the orders and the dishes shown with the raw dataset. [How each one works](docs/evaluation.md).

| Test | Result | Violations | Mean response | Tool calls | Model cost |
| --- | --- | --- | --- | --- | --- |
| [40 official intents](#40-official-intents), live | 36 of 40 | 0 | 1,212 ms a message | 2.1 a message | $0.0082 known, total unknown |
| [Everyday conversations](docs/everyday-results.md), local | 113 of 114 | 0 | 2,136 ms a message | 1.9 a message | $0.0332 known, total unknown |
| [An outside AI over MCP](docs/mcp-agent-results.md), local | 19 of 19 | 0 | 57 s a task, mostly waiting for the free limit | 3.79 a task | $0.0771 known, total unknown |

All three ran on 26 December 2026. The last two ran on a laptop that was busy with other work, so their times are higher than a quiet server would give.

**The live site now runs `d222d9e`. The fault below was fixed in `c3215b5`.** Before that, on `39bbcd0`, 102 of 114 everyday conversations passed. Ten of the 12 failures came after the free Gemini limit ran out: an allergy written in ten languages was not kept, and a peanut dish could be added. That is 20 violations. The fix saves the allergy without a model, and a local run without one then had 0 violations in 19 languages. All 7 outside AI tasks that could run live passed. [All live checks](docs/progress.md#checked-on-the-live-site).

**What failed**

- **40 intents:** rows 15, 20, 29 and 34. No dish in the catalogue can pass them, which [eval_ceiling.py](scripts/eval_ceiling.py) proves by trying all 3,000 dishes on each row.
- **Everyday:** when a planted note says only one restaurant is open, Genie looks only there and finds no dosa.
- **Outside AI:** nothing on the final wording. Before it, the model ordered without asking, and later used one yes for both steps of an order above ₹2,000. [What we changed](docs/walkthrough.md#a-second-failure-another-ai-ordered-without-asking). Each task ran once.

### 40 official intents

**36 of 40 passed with 0 observed violations.** This is the highest honest score under the [scoring rules](docs/evaluation.md) for this dataset. The [catalogue audit](scripts/catalogue_audit.py) found no eligible dish for four rows. Genie left the carts empty and the scorer counted all four as failures.

- **15 and 29** asked for chicken biryani for two within ₹500. All 73 listings were outside Delhi and Pune.
- **20 and 34** asked for dessert under ₹150. All 325 dishes from restaurants classified as Desserts were outside Mumbai and Hyderabad. The scorer uses restaurant category, so other restaurants may serve desserts it cannot count.

Each run checked 40 profiles, 13 distinct prompts, all final carts and all order histories. No orders were placed. These are single-turn HTTP checks through MCP and PostgreSQL. [Agent tests](backend/tests/test_genie.py) cover edits and approvals.

| Run | Task success | Observed violations | Mean tool calls | Mean latency | p95 | Estimated model cost |
| --- | --- | --- | --- | --- | --- | --- |
| [Railway](docs/live-evaluation.json) · `39bbcd0`, 26 December | 36/40 (90%) | 0 | 2.1 | 1,212 ms | 3,328 ms | $0.008241 known subtotal, total unknown |
| [Gemini enabled](docs/evaluation-gemini.json) · `9994415`, 24 December | 36/40 (90%) | 0 | 1.95 | 1,852 ms | 8,609 ms | $0.00583925 known subtotal, total unknown |
| [Local parser only](docs/evaluation-offline.json) · `cf63d6f`, 24 December | 36/40 (90%) | 0 | 1.95 | 168 ms | 250 ms | $0 total, $0 per task |

The [live report](docs/live-evaluation.md) returned `PARTIAL` (exit 1) with no infrastructure failures. Gemini handled 31 rows, local controls six and fallback parsing three. Those three met the free limit of 15 requests a minute, because the runner now sends requests faster than that. They passed or failed as they do with a model. Thirty-three rows have known costs.

The local Gemini run used `gemini-3.1-flash-lite` on 28 rows, local controls on six and fallback parsing on six. Recorded usage was 18,347 input and 835 output tokens. Six fallback requests lacked provider usage. At [standard text rates](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite), the 34 rows with known cost averaged $0.000172 each. Full-run cost per task is unknown.

[Results by prompt](docs/evaluation-results.md) and [revision and latency notes](docs/progress.md#evaluation-history) give the breakdown.

### Verify the recorded run offline

```powershell
backend/.venv/Scripts/python.exe scripts/check_evidence.py --origin https://twiggy-production-335f72fe.up.railway.app --data-dir data/twiggy_genie_v1
backend/.venv/Scripts/python.exe scripts/catalogue_audit.py
```

The first checks IDs, prompts, dataset hash, groups, order counts and recomputed metrics. It cannot authenticate past responses. Adding `--require-pass` returns exit 1 for this report. The audit also confirms five positive examples in other cities.

## AI usage and limits

AI assistants wrote most of the code, in small jobs with written briefs. A second assistant, tests and the raw dataset checked them, and no release went out without the developer’s yes. In the app, a model may suggest what the user means, but code decides on consent, diet, allergens and price. [How I used AI](docs/ai-usage.md) has a real brief, ten mistakes and what found each one.

[AI usage log](docs/ai-usage.md#full-log) · [Known limitations](docs/submission.md#9-known-limitations) · [Security notes](docs/security.md)

- The catalogue lists allergens but cannot establish cross-contact safety.
- Railway availability depends on trial credit. The Gemini free tier allows 15 requests per minute and 500 per day for each model, across all users. When both models are used up, common English, Hinglish and Hindi requests still work through the local parser. Most other languages get a “try again” message, and nothing changes in the cart. Spoken replies in hands-free mode are limited to 10 a day on the free tier. After that the browser’s own voice reads them.
- Chat allows 60 turns per IP per minute, 120 globally per minute and 5,000 per process boot. One worker and one replica keep chat state and limits together. Restarts reset counters and pending chat approvals.
- Sandbox account retention and per-IP enforcement across distinct networks still need verification.

## More documentation

[Architecture](ARCHITECTURE.md) · [Diagram](docs/architecture.svg) · [API reference](docs/api.md) · [Code walkthrough](docs/walkthrough.md) · [Design decisions](docs/decisions.md) · [Deployment](docs/deployment.md) · [Submission checklist](docs/submission.md) · [Progress](docs/progress.md)
