# Railway deployment runbook

Operator steps for running Twiggy Genie (API, MCP at `/mcp`, built frontend) on Railway from the repo `Dockerfile`. The live version is `d222d9e` since 27 December 2026. The [live report](live-evaluation.md) is from an earlier version, `39bbcd0`. Some IDs in these documents are [older ones](progress.md#commit-ids).

## 1. Topology and hard constraints

- One Railway service built from the root `Dockerfile` (multi-stage: frontend `npm run build`, then the catalogue seed, then a non-root runtime image). The service serves the SPA from `/srv/frontend/dist`, the API, and MCP at `/mcp`.
- One PostgreSQL database from Railway's PostgreSQL template.
- **Run exactly one replica with one Uvicorn worker.** `backend/start.sh` starts a single `uvicorn` process. Chat conversation state and the chat rate limiter (`app/api/public_limits.py`) are process-local, so more replicas or workers give inconsistent conversations and per-instance limits. Keep the service at 1 replica and don't add `--workers`.
- The container starts with `alembic upgrade head` and only then Uvicorn. If the migration fails, the service does not start.
- Railway sets `PORT`. `start.sh` honours it, so don't hard-code a port.

## 2. Create the project

1. New Railway project, add the PostgreSQL template.
2. Add a service from this GitHub repo. Railway detects the root `Dockerfile`. Leave the start command empty so the image `CMD` (`sh start.sh`) runs.
3. Set the replica count to 1.
4. Generate a public domain for the service and note the exact hostname (for example `https://<name>.up.railway.app`, or your custom domain).

## 3. Variables

Set these on the app service. Use Railway reference variables for the database so credentials are never copied by hand:

| Variable | Value | Notes |
|---|---|---|
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` | Use the reference form. Use the private-network URL if your template offers one. `postgresql://` is rewritten to `postgresql+psycopg://` by the app. Replace `Postgres` with your database service's name. |
| `TWIGGY_PUBLIC_ORIGIN` | `https://<exact-host>` | Exact HTTPS origin: no path, no trailing junk, no `http`. Startup rejects anything else. It enables MCP host and origin allow-listing (DNS-rebinding protection) and the public chat limits. Leave it unset only for local development. |
| `TWIGGY_SECURE_COOKIE` | `1` | Marks the session cookie `Secure` even if the proxy hides the original scheme. |
| `FORWARDED_ALLOW_IPS` | the proxy's address(es), not `*` | Passed to Uvicorn `--forwarded-allow-ips` (default `127.0.0.1`). It is a trust allowlist for `X-Forwarded-*`. See below. |
| `GEMINI_API_KEY` | secret | Set as a Railway secret variable. Without it the Genie planner can't use Gemini. Optional `TWIGGY_GENIE_MODEL` overrides the first model; `gemini-3.5-flash-lite` is the backup. A free-tier key allows 15 requests per minute per model for the whole site, so enable billing before judging. Failures are logged as `Gemini unavailable: <model>=<reason>`. |
| `SARVAM_API_KEY` | secret, optional | Speech in English and the Indian languages. Without it Gemini is used, and voice in Tamil and Urdu is unavailable. Failures are logged as `sarvam=<reason>` or `gemini=<reason>`. |
| `TWIGGY_VOICE_PER_USER_PER_MINUTE` | integer > 0 (default 10) | Voice clips per account, 60 s window. |
| `TWIGGY_VOICE_GLOBAL_PER_MINUTE` | integer > 0 (default 60) | Voice clips across all accounts. |
| `TWIGGY_WAKE_GLOBAL_PER_DAY` | integer > 0 (default 300) | Wake phrase checks across all accounts, 24 h window. One account can use half. |
| `TWIGGY_CHAT_PER_IP_PER_MINUTE` | integer > 0 (default 60) | Per client IP, 60 s window. |
| `TWIGGY_CHAT_GLOBAL_PER_MINUTE` | integer > 0 (default 120) | Across all clients. |
| `TWIGGY_CHAT_MAX_TURNS` | optional integer > 0 | Total chat turns per process boot, so a restart resets it. Use it as a cost ceiling. The live service uses 5,000. |

Don't set `TWIGGY_PASSWORD` or `TWIGGY_FRONTEND_DIST` in production: the first is only the local-DB fallback, and the image already places the build at the default path. Don't commit variable values or paste them into tickets.

### Trust proxy / client IP

The rate limiter keys on `request.client.host` and deliberately ignores forwarded headers sent by clients. Uvicorn rewrites `client.host` from `X-Forwarded-For` only when the immediate peer is in `FORWARDED_ALLOW_IPS`.

- With the default `127.0.0.1`, behind Railway's edge every request appears to come from the proxy hop, so the per-IP limit effectively becomes one shared bucket and the scheme may be seen as `http`. `TWIGGY_SECURE_COOKIE=1` covers the cookie, but per-IP limiting degrades to the global limit.
- To get real per-client IPs, set `FORWARDED_ALLOW_IPS` to the specific address(es) or CIDR-style list of the Railway proxy peer you observe. Don't use `*`: any peer could then spoof `X-Forwarded-For` and evade limits. Confirm the peer address from a log of a request (without logging secrets) before narrowing. Verify the trusted ranges when the network changes.
- Whatever you choose, test: send requests from two networks and check they are limited separately, or accept that limits are global and tune `TWIGGY_CHAT_GLOBAL_PER_MINUTE` accordingly.

A misconfigured limit value (non-numeric or <= 0) returns 503 on chat instead of disabling protection. Fix the variable and redeploy.

## 4. Frontend build

The frontend is built inside the Docker build (`npm ci && npm run build` in the `web` stage) and copied to `/srv/frontend/dist`. There's nothing to build separately on Railway. To check locally first: `cd frontend && npm ci && npm run build`. A failure in this stage fails the whole image build.

## 5. Revision pinning

- Deploy from a specific commit, not a moving branch tip: after review, point the service at the intended branch/commit and record the deployed SHA next to your verification output. Merging a pull request does not change the site. Release by redeploying the service with the full SHA of the reviewed commit.
- Disable auto-deploy on the tracked branch (or deploy only via an explicit "deploy commit") so an unreviewed push can't change production.
- The image downloads and seeds the catalogue at build time (`scripts/download_dataset.py`, `scripts/seed_database.py`), so a build needs network access to the dataset source. Rebuilding on another day may produce a different catalogue if the upstream source changed. Keep the deployed image and don't rebuild casually if you need an identical catalogue. Rollback below prefers redeploying the previous image.

## 6. Migrations and rollback

- Migrations run automatically on every start (`alembic upgrade head`) using `DATABASE_URL`. Alembic config is `backend/alembic.ini`, scripts in `backend/db_migrations`.
- **Before deploying a revision with schema changes, take a Railway Postgres backup/snapshot** (or a `pg_dump` over the public proxy from a trusted machine).
- Rolling back application code: redeploy the previous commit from Railway's deployment list. If the newer release changed the schema, step the database back first. The old code runs `alembic upgrade head` on boot, does not know the newer revision and refuses to start (“Can't locate revision”). For saved chats, run `alembic downgrade b86d93f213e1` with the newer code, then deploy the older one. This deletes saved chats, but not accounts, carts or orders. It was rehearsed on a local database, not on Railway.
- **For saved taste (`d5e8f3b02c71`) no database step is needed.** Commit `28601fb` has the new column and nothing else, so it behaves like the version before. To go back, redeploy that commit. The answers stay in the database. Do not redeploy an older one, which does not know the new revision.
- **For the new look (#25) no database step is needed.** It changes only the page. To go back, redeploy `b709345`.
- **For connecting an app no database step is needed.** It uses the `logins` table as it is. To go back, redeploy `88f99b7`. That version does not know what an app token is. Until its week ends, the token then works there like any other bearer token, also outside `/mcp`. To end them at once, run `DELETE FROM logins WHERE NOT browser`.
- Rolling back schema: only if the migration has a tested downgrade. Run it as a deliberate one-off against the database (`alembic downgrade <revision>` with the correct `DATABASE_URL`), or restore the snapshot taken before the deploy. Restoring discards data written since the snapshot.
- If a migration fails at start, the deploy crash-loops. Read the deploy logs, fix forward or redeploy the previous commit, and check `alembic current` before retrying.

## 7. Remote verification

Run from the repo root on an operator machine after the deploy is healthy. Replace the URL with the exact `TWIGGY_PUBLIC_ORIGIN`. Run these clients locally from a checkout containing the verification scripts. The deployed server only needs the application code.

```powershell
$env:BASE_URL = 'https://twiggy-production-335f72fe.up.railway.app'
backend/.venv/Scripts/python.exe scripts/remote_mcp.py --base-url $env:BASE_URL
backend/.venv/Scripts/python.exe scripts/live_eval.py --base-url $env:BASE_URL --output-dir .local/live --delay 0.25
# Requires Chrome and Playwright available to Node
node scripts/browser_smoke.cjs
node scripts/bonus_smoke.cjs
node scripts/phase9_smoke.cjs
node scripts/chat_smoke.cjs
node scripts/hands_free_smoke.cjs
node scripts/taste_smoke.cjs
node scripts/comfort_smoke.cjs
node scripts/connect_smoke.cjs
node scripts/phone_smoke.cjs
```

The browser and SDK checks create synthetic accounts and place and cancel simulated orders. The live runner stops before checkout. It returns exit 1 for partial, invalid or unsafe results. Inspect the mode counts even on exit 0 because fallback parsing can complete a task.

- `remote_mcp.py` checks the MCP endpoint (`/mcp`) over the public URL.
- `live_eval.py` runs the evaluation against the deployed app, writing results under `.local/live`. `--delay 0.25` spaces intents without reducing the number of requests. A live run consumes real Gemini quota and chat turns (counted against `TWIGGY_CHAT_MAX_TURNS` if set). Raise the limits temporarily rather than disabling them, and restore them afterwards.
- `.local/` is untracked output. Review it before sharing: it may contain conversation text.
- Also check manually: the site loads over HTTPS, sign-in sets a `Secure; HttpOnly; SameSite=Strict` cookie scoped to `/api`, and an MCP request with a wrong `Host` or `Origin` is rejected.

Record the actual pass/fail output and the deployed commit SHA. Don't claim a result that wasn't observed.

## 8. Caveats

- Rate limits, chat conversation state and `TWIGGY_CHAT_MAX_TURNS` are per process and reset on restart/redeploy. They are not shared storage.
- The limiter bounds abuse but isn't authentication. Expired identities and sandbox accounts still need a retention policy (listed as open in `README.md`).
- Orders are simulated sandbox orders; approvals are explicit and never auto-submitted by evaluation.
- Scaling beyond one replica needs shared state first.

## 9. Safe troubleshooting

- **Service won't start:** read deploy logs. Look for `TWIGGY_PUBLIC_ORIGIN must be an exact HTTPS origin without a path` (fix the variable) or an Alembic/connection error (check the `DATABASE_URL` reference and that the DB service is running).
- **Chat returns 503 `... is misconfigured`:** a limit variable is non-numeric or <= 0.
- **Chat 429 for everyone:** the per-IP bucket is shared because proxy IPs aren't resolved (see section 3), or the global/max-turns limit was reached. `Retry-After` is returned. A restart clears counters, but fixing the configuration is preferable.
- **MCP rejected with a host/origin error:** the request's `Host`/`Origin` doesn't match `TWIGGY_PUBLIC_ORIGIN` exactly (including custom-domain vs `*.up.railway.app`).
- **Cookie not kept:** confirm HTTPS access, `TWIGGY_SECURE_COOKIE=1`, and that the frontend and API use the same origin.
- **Logging:** never print `DATABASE_URL`, `GEMINI_API_KEY` or session tokens, and don't paste `railway variables` output into chats or issues. Prefer the Railway dashboard's masked view. Avoid `railway run` with production variables on a shared machine.
