# Twiggy architecture

## Diagram

[![React sends chat to Genie, which calls the same MCP server as Claude and Cursor. REST and MCP share commerce checks, PostgreSQL and a read-only SQLite catalogue.](docs/architecture.svg)](docs/architecture.svg)

FastAPI owns the lifespan of the official Python MCP server. The SDK handles Streamable HTTP at `/mcp`. REST covers accounts, profiles, health, evaluation identities, chat, group carts and commerce. The browser uses an HttpOnly SameSite Strict cookie and a custom header. MCP requires a bearer token, which an app gets from `/api/eval/token` or by [signing its user in](#signing-in-from-another-app).

## MCP boundary

The stateless Streamable HTTP transport checks one bearer header on every request, including discovery. Tools receive identity through a request context. The SDK validates typed inputs and emits structured results. The adapter rejects undeclared fields, hides raw validation inputs and returns generic errors for unexpected failures. MCP bodies are limited to 64 KiB. The SDK checks local hosts by default. With `TWIGGY_PUBLIC_ORIGIN` set, the application requires HTTPS and MCP checks the configured Host and any supplied Origin. Evaluation token issuance is limited to 120 attempts per client address per minute per process.

## Genie

The browser posts one message at a time. FastAPI authenticates the browser cookie or bearer token and creates an official Python MCP client with an in-process HTTP transport. The client sends its bearer header to the same mounted `/mcp` route used externally. There is no model access to credentials, checkout IDs, addresses from the profile or raw restaurant descriptions.

The planner handles explicit commands locally. With `GEMINI_API_KEY` set, it sends other requests to Gemini's `plan_intent` function. `TWIGGY_GENIE_MODEL` defaults to `gemini-3.1-flash-lite`. The backup is `gemini-3.5-flash-lite`. If the first model fails or takes over 2.5 seconds, a second model is asked too and the first valid answer is used. Without a key, after eight seconds or if both fail, a local parser reads the message. The model can propose a search or an edit. Only application code can submit checkout. Questions about listed allergens and delivery time are answered by code from the catalogue, the cart or the order, and they never change a limit. A request for several dishes finds one restaurant that has all of them within budget, or adds nothing. Gemini also returns a plain English version of the message. Code reads price, time, spice, diet and allergy limits from both, and the English version can only make them stricter. It never counts as a yes. When nothing matches, code names the condition that blocks it and lists up to three close dishes that still meet the diet and allergens. Genie asks one question for a missing or non-unique edit target. It resolves suggestions against the current menu and sends expected cart quantities on writes. An optional `swap_out` on `add_to_cart` removes and adds within a single database transaction.

The cart stores additional diet, allergen, total and ETA limits. Each new restriction narrows the allowed set. There are two exceptions. A direct request such as “raise my budget to ₹600” replaces the chat budget, with the saved profile budget still the ceiling. “Allow 45 minutes” replaces the time limit. Diet and allergens can never be relaxed in chat. Profile edits, successful orders and the exact command “reset preferences” clear chat limits. A reset leaves saved profile restrictions in force. Reducing a cap below an existing cart blocks checkout until the conflict is resolved.

Each login has a process-local lock, option IDs and one pending approval. The UI receives a random handle instead of the MCP confirmation ID. The next turn consumes that handle even on refusal or an edit. Only an allowlisted affirmative with the matching unexpired handle can call placement. An unclear one, such as “ok” or “theek hai”, shows a fresh preview instead. High-value orders rotate both IDs. A worker restart loses these handles and suggestion references. The user can request a fresh preview against the durable cart. The preview itself is stored with the cart, so an MCP or API client can still submit an unexpired confirmation ID after a restart.

Tool summaries, cart snapshots, previews and text chunks stream as NDJSON. Server-sent events check `track_order` every three seconds and send status changes until delivery or cancellation. History queries scope the latest 20 orders to the authenticated user. “My usual” ranks dishes by frequency in non-cancelled orders and checks the top choice against current menu rules. [Saved chats](#saved-chats-and-editing) keep the messages and replies in PostgreSQL. Model prompts are not stored.

## Data model

The [models](backend/app/database/models.py) and [migrations](backend/db_migrations/versions) define six application tables in PostgreSQL. All columns are required unless marked nullable. Times are Unix seconds. Deleting a user cascades to their logins, cart, orders and chats. Logging out deletes only that login.

### users

| Column | Type | Rule |
| --- | --- | --- |
| `id` | UUID | Primary key. The app generates a UUIDv4 |
| `email` | VARCHAR | Unique, nullable. The app case-folds it before storage |
| `password_hash` | VARCHAR | Nullable. Argon2id hash. Both credentials must be present or both null |
| `address` | VARCHAR | Delivery address. Signup requires a nonblank value |
| `city` | VARCHAR | Profile city used to filter restaurants |
| `diet` | VARCHAR | Must be `veg`, `jain`, `eggetarian` or `nonveg` |
| `allergens` | JSONB | List of allergens to avoid |
| `budget` | INTEGER | Must be positive, in rupees |
| `latitude` | FLOAT | Nullable. API accepts −90 to 90 |
| `longitude` | FLOAT | Nullable. API accepts −180 to 180 and requires both coordinates together |
| `preferences` | JSONB | What the user likes. Database default `{}`, which means nothing was chosen |

Evaluation users have no email or password. Their profiles are immutable.

### logins

| Column | Type | Rule |
| --- | --- | --- |
| `digest` | VARCHAR | Primary key. SHA-256 digest of the bearer token |
| `user_id` | UUID | Indexed foreign key to `users.id` with `ON DELETE CASCADE` |
| `expires_at` | FLOAT | Indexed. A browser login lasts seven days and is renewed when the page loads. A bearer token lasts one hour, and one from a connected app seven days. Neither is renewed |
| `browser` | BOOLEAN | True for a login that got a cookie. Only these are renewed |

### carts

| Column | Type | Rule |
| --- | --- | --- |
| `user_id` | UUID | Primary key and foreign key to `users.id` with `ON DELETE CASCADE`. One cart per account |
| `items` | JSONB | Dish IDs mapped to quantities. The app starts with `{}` |
| `limits` | JSONB | Chat restrictions, and how spicy or sweet the user wants each dish. Database default `{}` |
| `preview_owner` | VARCHAR | Nullable. Issuing login digest, checked by the app without a foreign key |
| `preview` | JSONB | Nullable. Cart snapshot with a digest of the confirmation ID |
| `expires_at` | FLOAT | Nullable. Preview expires after 300 seconds |
| `invite_digest` | VARCHAR | Unique, nullable. SHA-256 digest of the current group link token |
| `invite_until` | FLOAT | Nullable. Group link expires after one hour |

All logins share the cart. A profile change clears the cart, pending approval and invite. A change to only `preferences` clears just the approval.

### orders

| Column | Type | Rule |
| --- | --- | --- |
| `id` | VARCHAR | Primary key. Random order ID |
| `user_id` | UUID | Indexed foreign key to `users.id` with `ON DELETE CASCADE` |
| `snapshot` | JSONB | Order details and current simulated status |
| `created_at` | FLOAT | Placement time used by the simulator |
| `address` | VARCHAR | Delivery address at placement |
| `city` | VARCHAR | Delivery city at placement |

### chats

| Column | Type | Rule |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `user_id` | UUID | Indexed foreign key to `users.id` with `ON DELETE CASCADE` |
| `title` | VARCHAR | First 60 characters of the first message until the user renames it |
| `created_at`, `updated_at` | FLOAT | Creation and last message |

### chat_turns

| Column | Type | Rule |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `chat_id` | UUID | Foreign key to `chats.id` with `ON DELETE CASCADE` |
| `position` | INTEGER | Order in the chat. Unique with `chat_id` |
| `message` | VARCHAR | What the user typed |
| `language` | VARCHAR | Nullable. Language chosen or heard |
| `events` | JSONB | The reply as shown, without preview handles |
| `before`, `after` | JSONB | Cart, limits, options shown and last order around the turn. `after` is null if the server stopped in the middle |
| `orders` | JSONB | Orders placed in this turn or kept by an edit |
| `status` | VARCHAR | `running`, `done` or `stopped` |
| `created_at` | FLOAT | When the message was sent |

Confirmation IDs, preview handles, tokens and recordings are never stored in a chat.

## Signing in from another app

ChatGPT, Claude and other apps can use `/mcp` with the user's own account through OAuth 2.1. The MCP library checks the protocol. [connect.py](backend/app/api/connect.py) decides who may ask and what a yes opens.

1. A request without a token gets a 401 that names the sign-in pages.
2. The app registers its return address. Only ChatGPT, Claude, Gemini and this computer are accepted. The app's ID is that address, so nothing is stored.
3. The user signs in on Twiggy's own page and chooses **Allow** or **Cancel**. Open questions and codes stay in memory for minutes.
4. The app swaps a code that works once for a token. The token is a row in `logins` like any other, so the database did not change. It opens `/mcp` and no other route that needs a login.

## Ownership and checkout

The server derives identity from the login. No tool accepts an owner ID. Each lookup for a specific order filters by both order and user ID.

REST and MCP use the same [commerce service](backend/app/services/commerce.py). Each request revalidates its token inside a database transaction and locks the user row. This serializes same-user calls, including reads, in exchange for straightforward checkout and profile consistency. Different owners can proceed independently. The transaction commits before a result is sent. Absolute timestamps survive process restarts.

The import verifies the [v1 archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) against the first observed SHA-256, validates all IDs and menu links, and rebuilds two SQLite tables. Restaurant descriptions are dropped before insertion. Raw files and tokens stay outside Git. The process reads the catalogue once at startup.

Search returns up to three matching dishes per restaurant. If any catalogue dish carries the requested words, only dish names match, so "dosa" cannot return desserts from "Dosa Junction 7". Other words match restaurant names and cuisines. Filler words such as "food" are ignored. "Spicy", "mild", "veg", "non-veg" and "jain" become filters, and "masala dosa and idli" looks for both. A word the search does not know matches nothing, so "peanut free dosa" never returns an unchecked dish. Menu and mutation checks use profile diet, declared allergens, city, availability and budget. Jain requires vegetarian plus the Jain flag. Eggetarian allows veg and egg. An unknown allergen fails profile validation. The dataset cannot establish cross-contact safety. The simulator uses the city restaurant centroid until user coordinates exist. Travel minutes are rounded up from great-circle distance at 25 km/h. Cart ETA uses the slowest dish plus one trip. One restaurant per cart, INR item totals only, no invented fees.

The cart stores the preview and a SHA-256 digest of its random confirmation ID for 300 seconds, bound to the issuing login. A new preview replaces the old one. Successful edits invalidate it. Placement consumes the ID under the owner lock, rechecks eligibility and compares the restaurant, line prices, quantities, total and ETA. Above ₹2,000 the first placement returns another preview. A direct client can submit both IDs, so Genie additionally checks two separate affirmative turns on the server.

## Order simulator

Simulation time is independent of the delivery estimate. At 0, 30, 60, 90 and 120 seconds the stages are PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. Cancellation is allowed before 60 seconds. CANCELLED and DELIVERED are terminal.

The app runs a background tick at startup and every five seconds. It uses PostgreSQL row locks with SKIP LOCKED to avoid competing with cancellations and other workers. Tracking and order history calculate the same elapsed-time state under a lock, so a slow tick or restart cannot extend the cancellation window. Progress never moves backwards. The database stores the current snapshot. The authenticated SSE endpoint calls track_order every three seconds and pushes status changes to the chat. The stream closes on cancellation or delivery.

## Trade-offs

| Choice | Reason | Cost |
| --- | --- | --- |
| Shared REST and MCP checks | Both paths enforce the same restrictions | Rule changes affect both clients |
| Genie calls MCP in process | Chat exercises the public tool contract | Every turn opens a session |
| Code handles consent | A model reply cannot place an order | Some phrases require a clearer yes |
| One lock per owner | Keeps cart edits and checkout consistent | Requests for one user run in sequence |
| Drop restaurant descriptions | Keeps planted instructions out of model input | Genie loses the descriptions |
| An app signs in with OAuth, and tokens still work | ChatGPT takes only OAuth or no sign-in, and nobody has to copy a token | More code at a sensitive place |
| One worker | Approval handles, open sign-in questions, running replies and counters stay in memory | Restarts clear them and scaling requires shared storage |
| Save the cart with every message | Editing can put the cart back exactly | More rows, limited to 200 chats and 200 messages each |

## Primary references and decisions

[Design decisions](docs/decisions.md) records the main choices and what each one costs. [Security notes](docs/security.md) lists the protections and known gaps.

- [Python SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x) informs typed FastMCP tools and the integration test. Keep the tested major version locked.
- [DoorDash CLI](https://github.com/doordash-oss/doordash-cli) separates building, previewing and checking out. Test each transition independently of model text.
- [Zomato manifest](https://github.com/Zomato/mcp-server-manifest) connects location, menus and tracking. Add a saved delivery address before computing real ETAs. QR payments are outside this brief.
- [Swiggy manifest](https://github.com/Swiggy/swiggy-mcp-server-manifest) and [builder docs](https://mcp.swiggy.com/builders/docs/) inform the remote transport, bill review and cross-client cart conflict tests. Twiggy must retain the specified bearer-token entry point and cancellation tool.
- [Switchboard](https://github.com/boss6825/switchboard) coordinates development reviews and isolated implementation jobs. See the [AI usage log](docs/ai-usage.md).

## Deployment and verification

Railway terminates HTTPS. One non-root container serves the built React app, REST and Streamable HTTP MCP from the same origin. PostgreSQL holds user and order state. The catalogue is a SQLite snapshot built into the image. Migrations run before Uvicorn starts.

The [runbook](docs/deployment.md) describes proxy trust, chat limits and rollback. Keep one worker until approval state and request counters can be shared. The public evaluation endpoint issues fresh test identities. Signup and login share a rolling 60-second window of 20 requests per IP and 120 per worker. Evaluation token issuance has its own window of 120 per IP and 240 per worker. Rejected requests return HTTP 429 with Retry-After. These limits bound the active request queues. They do not remove old accounts from PostgreSQL.

The ASGI response middleware marks API and MCP responses as non-cacheable and forwards streaming body chunks unchanged. The built SPA uses same-origin scripts and styles. Swagger and ReDoc keep their own script loading behaviour. HTTPS responses set HSTS for the current host only.

The [live evaluation](docs/live-evaluation.md) covers single-turn behaviour. The remote SDK and Chrome checks separately exercise approval, rejection, cancellation and session isolation.

## Saved chats and editing

[chats.py](backend/app/services/chats.py) saves each message before the reply starts and the reply when it ends, so a refresh or a closed tab loses nothing. Only one reply runs in a chat at a time. The task belongs to the server, not to the open page. A step that has started, such as placing an order, finishes even after **Stop**, and its result is shown. If a step is stuck for 45 seconds, the reply ends and asks the user to check their cart and orders.

Editing message N runs in one transaction before the new reply:

1. Clear the pending approval. The new text cannot use an old preview, so an edited "yes" orders nothing.
2. Remove message N and everything after it. Orders placed there stay, and their cards move to the new reply.
3. Put the budget and time limit back to before message N. Diet and allergen rules stay, because they can only get stricter inside a chat. Placing an order does not clear them either. "Reset preferences" does.
4. Put the cart back to before message N, but only if it still equals the cart this chat last saw. If a friend, another chat or an MCP client changed it, even in the middle of a reply, the cart stays as it is.
5. Check the old cart against the current profile, open restaurants and limits. If it no longer passes, the cart stays as it is.

**Rewind to here** follows the same five steps without a new message. It first stops a reply that is still running and waits for a started step to finish. If an order was placed in the part that goes, its card moves to the message that is now the last one.

Genie says in the reply which of these kept something. Requests without `chat_id`, such as the evaluation, save nothing and work as before.

## Spice and sweetness

[taste.py](backend/app/genie/taste.py) decides what to ask. A dish from a dessert restaurant gets a question about sweetness, and any other dish with a spice level above zero gets one about spice. The dataset has no sweetness field and no way to change a recipe, so the answer is a request to the kitchen. It never affects which dishes are allowed, the price or the ETA.

1. Nothing is in the cart while the question is open. The waiting dish is part of the chat's memory, so a refresh, an edit and a rewind all bring the right question back.
2. A yes to this question means “as on the menu”. It can never place an order, because no approval is open at the same time.
3. The answer is matched by code first: whole messages in English, Hindi and Hinglish, and Genie's own three answers in all 20 languages. Other wording goes through the planner's English translation.
4. Then the budget, diet and allergens are checked again and the dish is added through `add_to_cart` like any other. A request that changes after a preview cancels that preview.
5. “Preview order” or another dish without an answer means as on the menu. A search leaves the dish out, and Genie says so.

## Saved taste

The profile form asks five optional questions. `Preferences` in [contracts.py](backend/app/mcp/contracts.py) checks the answers, and only fixed choices are possible.

- **Order of suggestions.** `Preferences.order` sorts dishes by favourite cuisine first, then by rating, time or price. [search.py](backend/app/services/search.py) and Genie both use it after the filters, so it can move a dish up but never let one in. A dish that matches the words exactly still comes first.
- **Spice and sweetness.** `use_saved_taste` in [commerce.py](backend/app/services/commerce.py) puts the saved answer on a new dish, so an MCP client gets it as well. A message that says the opposite, such as “add a spicy dosa” from someone who likes it mild, wins for that dish. The page offers the other two answers, and they change only the dish that was just added.
- **Requests for the kitchen.** They are read from the profile each time the cart is built and are part of what the user approves. If they change after a preview, that preview no longer counts. A dessert order leaves them out.
- **Group orders.** The host's requests apply to the order. The host's spice level is not put on a guest's dish.

`preferences` is not part of the `Profile` that decides which dishes are safe.

## Mixed-language turns and meal suggestions

Genie checks explicit consent against the original turn before normalizing Roman Hindi commands. The normalizer maps recognised phrases to the existing intent parser. A dish-code lookup uses a read-only menu request. Cart edits and any later approval still pass through the same MCP tools. Only known reply sentences change language. [replies.py](backend/app/genie/replies.py) recognises them from the English file itself, so the two cannot drift apart. If one sentence in a line is unknown, the whole line stays in English.

For a current-meal request, the server determines the meal from Indian Standard Time. It applies a stable ranking by dish-name keywords after the existing eligibility and budget checks. Restaurant descriptions never influence this ranking. The three displayed IDs remain in the conversation so selecting an option uses the same dish even when the meal window changes.

## Voice, group carts and weather

The browser records up to 29 seconds and stops after 1.5 seconds of silence. `POST /api/voice/transcribe` checks the login, type, length, size and rate, then asks Sarvam for English and the Indian languages. It asks Gemini when Sarvam fails, returns nothing or is less than 50% sure of the language, and for the other six languages. Both services get the most common dish names as hints. The whole request has 12 seconds, of which Sarvam gets at most 7. The text returns as a draft. If both services fail, the next tap uses the browser's own speech recognition. Read-aloud always runs in the browser.

[language.py](backend/app/genie/language.py) picks the reply language from the script, a few common words, the menu choice or the language heard. A button, a number or a single "yes" keeps the language of the chat. Every fixed reply has a key in [locales](backend/app/genie/locales/en.py), and names, prices and numbers go in as values, so a translation cannot change them. A missing reply falls back to English. Messages outside English and Hindi are read by the planner, and its English translation may steer a search or an edit but never a purchase or a cancellation.

Hindi-script words are mapped to Roman Hindi only when every word in the message is known. Otherwise the original message goes to the planner, so an unrecognised negation is never dropped. Consent is still checked against the original turn and the current preview handle.

A group link holds a random token in the URL fragment, which browsers do not send to servers. `carts` stores its SHA-256 digest and expiry, one link per cart. Guests send the token in a header with their own login. The route locks both user rows in ID order, then checks the link again, so an addition cannot race checkout or revocation and two mutual invites cannot deadlock. Guests can only add. The checkout tools never accept an invite, so a guest cannot place the host's order.

Weather comes from Open-Meteo, using the city's restaurant centroid rounded to two decimals. Results are cached for 15 minutes per city and failures for one minute. Ranking is a stable sort applied after diet, allergen, budget and ETA checks, so it cannot add an ineligible dish. A failed lookup is reported to the user.
