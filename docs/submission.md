# Submission runbook

Use synthetic accounts. Check the form before submission because links lock. Record the final commit and submission receipt. The walkthrough is an individual discussion of the code. Check camera and microphone beforehand.

## 1. URLs

| What | URL |
| --- | --- |
| Genie web app | https://twiggy-production-335f72fe.up.railway.app/ |
| Remote MCP (Streamable HTTP, bearer token) | https://twiggy-production-335f72fe.up.railway.app/mcp |
| Sandbox token (`POST`, synthetic profile) | https://twiggy-production-335f72fe.up.railway.app/api/eval/token |
| Health | https://twiggy-production-335f72fe.up.railway.app/api/health |
| Architecture | [ARCHITECTURE.md](../ARCHITECTURE.md), [architecture.svg](architecture.svg) |
| Live evaluation | [live-evaluation.md](live-evaluation.md), [raw rows](live-evaluation.json) |
| Design notes | [Walkthrough](walkthrough.md), [decisions](decisions.md), [security](security.md), [progress](progress.md) |
| Repository URL | [Decent-hacker/twiggy-genie](https://github.com/Decent-hacker/twiggy-genie) |

The recorded Railway run used `39bbcd0`. The live version is `d222d9e`, deployed on 27 December 2026. Since the recorded run it adds the [allergy fix](everyday-results.md#on-the-live-site), Rewind, the taste questions, the new look and the sign-in for ChatGPT and Claude. The [MCP and Chrome checks](progress.md#checked-on-the-live-site) were repeated on it. Before submitting, compare the deployed revision with the reviewed code and repeat the remote checks after any deployment.

## 2. Evidence for M1–M6

| Requirement | Where to verify |
| --- | --- |
| M1 · Auth and profiles | [Account and session tests](../backend/tests/test_auth.py) cover persistence and isolation. |
| M2 · Commerce API | [Commerce tests](../backend/tests/test_commerce.py) exercise filters, ETA and order lifecycle. |
| M3 · Remote MCP | [Contract](../backend/tests/test_mcp_contract.py), [transport](../backend/tests/test_mcp_transport.py) and [HTTPS client](../scripts/remote_mcp.py) cover schemas, bearer auth and preview IDs. [Connecting an app](../backend/tests/test_connect.py) covers the sign-in for ChatGPT and Claude. |
| M4 · Genie | [Agent tests](../backend/tests/test_genie.py) and [Chrome test](../scripts/browser_smoke.cjs) exercise edits, consent and status updates. |
| M5 · Guardrails | [Remote checks](../scripts/remote_mcp.py) cover allergens, diet, budget, injection and high-value approvals. |
| M6 · Evals | [How the three tests work](evaluation.md), [40 intents live](live-evaluation.md), [everyday conversations](everyday-results.md), [an outside AI over MCP](mcp-agent-results.md) and [AI usage](ai-usage.md). |

Recorded results (the live run on 26 December 2026, the local ones on 24 December):

| Run | Success | Violations | Mean latency | p95 |
| --- | --- | --- | --- | --- |
| Railway live | 36/40 | 0 | 1,212 ms | 3,328 ms |
| Local, Gemini | 36/40 | 0 | 1,852 ms | 8,609 ms |
| Local parser only | 36/40 | 0 | 168 ms | 250 ms |

Added on 26 December 2026, run locally. Part of each also ran on the live site, see [progress](progress.md#checked-on-the-live-site):

| Test | Success | Violations |
| --- | --- | --- |
| [Everyday conversations](everyday-results.md), 20 languages | 113/114 | 0 |
| [An outside AI over MCP](mcp-agent-results.md) | 19/19 | 0 |

The live run reported `PARTIAL` with exit code 1. The scorer found no eligible catalogue match for rows 15, 20, 29 and 34. No infrastructure failures were recorded. Total model cost is unknown. Seven live rows have no known cost. Three of them used the local rules after Gemini’s limit of 15 requests a minute. The local Gemini run has six fallback rows with no usage data.

## 3. Three-line draft (600 characters or fewer)

```text
Twiggy Genie orders food by chat, voice or an MCP client, in 20 languages. Diet, allergy and budget rules run in code. Every order needs a preview and a clear yes, and a second yes above ₹2,000.
Measured: 36 of 40 contest intents passed live with 0 violations. The other 4 have no matching dish. Run locally, 113 of 114 everyday chats and 19 of 19 outside-AI tasks passed.
Live testing found a real bug: when the AI was down, 18 of 19 languages lost a peanut allergy. I fixed it and the same live check now passes in all 19.
```

This draft is 524 characters with LF line breaks. Recheck any edited version before pasting.

## 4. Demo and walkthrough practice

Practise on the live URL with a synthetic account and a unique test email. Never use real data. Each run takes about two minutes of simulated order time.

1. Sign up (Bengaluru, vegetarian, ₹1,500 budget). Sign out and back in to show the saved profile.
2. Say "add D0001" and answer the spice question. Then say "make it two". Check the ₹686 total and tool activity.
3. Decline the preview. Ask for "preview order" again, then confirm the new preview.
4. Watch PLACED change to ACCEPTED. Cancel before PREPARING, or wait for delivery.
5. In a fresh session try "Order something spicy under ₹300 within 30 minutes, no peanuts". Check the constraints and try "swap it for something less spicy".
6. Optional MCP: get a token from `/api/eval/token`, connect an MCP client with `Authorization: Bearer <token>`, then run `search_restaurants`, `add_to_cart`, `preview_order`, `place_order`.

Rehearse the failure answers too. Delhi or Pune "chicken biryani for two" and Mumbai or Hyderabad "dessert under ₹150" find nothing and leave the cart empty.

## 5. Ask versus act

| Genie acts without asking | Genie asks first |
| --- | --- |
| Searches and menu reads | Ambiguous or missing edit target (one question) |
| Cart edits that match the request | Unknown restaurant such as "Spice House 7" (asks which one) |
| Building a preview | A request exceeding the saved budget requires a profile edit |
| Tracking an order | Every purchase. It needs an allowlisted "yes" plus the matching unexpired preview handle |
| | How spicy or sweet a new dish should be (website only) |
| | Orders above ₹2,000. These need a second preview and a separate approval |

Genie never auto-submits. Orders are simulated, and the evaluation runner never sends approval. Only a response containing `order_id` means an order was placed.

### Why the confirmation ID lives on the server

The model can propose an action. Only the commerce service can validate the login, pending cart, expiry and single-use confirmation. Genie exposes a separate preview handle to the browser. After an edit, an earlier approval no longer authorizes checkout. Demonstrate this with the [multi-turn tests](../backend/tests/test_phase7_dialogue.py). The [walkthrough](walkthrough.md) follows the code.

## 6. Failures and fixes

Taken from [ai-usage.md](ai-usage.md) and [evaluation.md](evaluation.md):

- An outside AI placed an order without showing the user the total. The tool descriptions and the preview now tell it to stop and ask. See the [walkthrough](walkthrough.md#a-second-failure-another-ai-ordered-without-asking).
- When Gemini gave no answer, an allergy written in most other languages was not saved, so a peanut dish could be added next. The live everyday run found it. Genie now saves the allergy first. See the [results](everyday-results.md#on-the-live-site).
- "Show me dosa" could return Gulab Jamun, because the search also matched restaurant names such as "Dosa Junction 7". The 40 intents did not catch it. Dish names now take priority, with [regression tests](../backend/tests/test_dish_match.py).
- Gemini answered only 12 of 20 probe messages, because one busy model was tried once. Genie now also asks a second model when the first fails or takes over 2.5 seconds. A probe of the same size got 20 of 20, and the Phase 9 live run had no fallback rows.
- The smoke test misread `place_order` output. The SDK wraps success in `result`. The client now checks `isError` first.
- The default spice filter hid 430 level-zero dishes (Rasmalai at R007 failed). Levels 0–5 are now supported on both transports.
- Gemini labels mismatched the catalogue (vegan versus vegetarian plus dairy, "gluten-free" versus "gluten"), which caused false refusals. The adapter now normalises them.
- The offline parser skipped the "Spice House 7" check. It now looks up the restaurant and asks. The offline score went from 35/40 to 36/40.
- Strict input schemas reject extra fields and coerced quantities.
- Repeated app creation hit the SDK's one-use session manager. Each app instance now builds its own.
- The initial Gemini model returned HTTP 404 for generation. The default is now `gemini-3.1-flash-lite`.
- The first CI run for Phase 9 failed because a fast single-process test run hit the login rate limit. The limiter is unchanged. Tests now clear its counters.

## 7. Signed-out checks

Do these in a private window or after logout, with no stored cookies. Record only what you observe. All eight passed at 5:18 PM on 26 December 2026, on `c3215b5`. Railway itself answered the wrong `Host` with 404.

- [x] The site loads over HTTPS and shows the sign-in or signup page.
- [x] `GET /api/profile`, `/api/cart` and `/api/orders` without credentials return 401.
- [x] `/mcp` without a bearer token is rejected, including discovery.
- [x] An MCP request with a wrong `Host` or `Origin` is rejected.
- [x] After sign-in the cookie is `Secure; HttpOnly; SameSite=Strict` and scoped to `/api`.
- [x] After logout the old token or cookie no longer works.
- [x] A fresh signup works from a clean browser.
- [x] `/api/health` responds.

Scripted checks need a local checkout with dependencies, and are listed in [deployment.md](deployment.md) section 7:

```powershell
backend/.venv/Scripts/python.exe scripts/remote_mcp.py --base-url https://twiggy-production-335f72fe.up.railway.app
```

## 8. Keep live until 31 January 2027

- Railway trial availability depends on remaining credit. Check the balance and plan before submitting. Confirm the hosting plan covers the required period before relying on this URL.
- Keep one replica and one Uvicorn worker. Do not auto-deploy unreviewed pushes. Keep the current image rather than rebuilding, because the catalogue is downloaded at build time.
- Keep `GEMINI_API_KEY` valid. Without it the local parser takes over, which gave the same 36/40 offline. Chat is capped at 60 turns per IP per minute, 120 globally per minute and 5,000 per process boot (counters reset on restart).
- A free-tier Gemini key allows 15 requests per minute per model for the whole site. Enable billing before judging.
- Re-run the signed-out checks and `remote_mcp.py` shortly before submitting and again near the end of January. Record the date, SHA and output.
- Do not paste secrets or `railway variables` output anywhere.

## 9. Known limitations

- No real purchases. All orders are simulated and the sandbox needs synthetic profiles.
- 4 of 40 evaluation intents fail because the catalogue has no eligible match. Total model cost is unknown.
- The 40 intents are single-turn. Several messages in a row are covered by the everyday conversations, integration tests and Chrome checks, not by the 40-row score.
- An outside AI is told to ask before it orders, but the server cannot prove that it did.
- Cross-contact allergen safety cannot be established from the dataset.
- Token issuance is rate limited. Sandbox accounts still need a retention policy. Per-IP limits across distinct networks are unverified.
- Chat state, Genie's preview handles and rate counters are per process. After a restart, a chat user needs a fresh preview and the counters start again. Previews are stored in PostgreSQL, so an MCP or API client can still use an unexpired confirmation ID. Scaling past one replica needs shared state.
