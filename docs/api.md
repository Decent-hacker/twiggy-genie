# API reference

Run commands from the repository root after [setup](../README.md#setup). Use only made-up data. All orders are simulated.

## Accounts

API clients can POST `/api/auth/signup` with `email`, `password` and a nested `profile` containing `city`, `diet`, `allergens` and `budget` plus a nonblank `address`. POST `/api/auth/login` with email and password. A change to any of these profile fields clears the cart and cancels pending confirmation. Use the returned bearer token for GET or PUT `/api/profile`, POST `/api/auth/logout` or MCP. PUT replaces the full profile. Browser requests use `X-Twiggy-Client: web` with an HttpOnly cookie scoped to `/api`. The MCP endpoint only accepts bearer tokens.

The profile can also hold `preferences`. Every field is optional:

| Field | Values | Default |
| --- | --- | --- |
| `spice`, `sweet` | `ask`, `less`, `menu`, `extra` | `ask` |
| `cuisines` | Any of the eight cuisines in the dataset | `[]` |
| `first` | `rating`, `time`, `price` | `rating` |
| `kitchen` | `no onion`, `no garlic`, `no coriander`, `less oil`, `less salt` | `[]` |

A PUT without `preferences` keeps the saved ones. A change to them keeps the cart and cancels a pending confirmation. `/api/eval/token` does not take them.

## Chat and tracking

API clients can POST `/api/genie` with the bearer token below and JSON `{"message":"show me dosa"}`. Read newline-delimited JSON events. An `options` event lists dishes that meet the request. A `close_options` event lists dishes that miss one limit and gives the reason. A `preview` event includes a cart and an opaque `preview_id`. After approval send `{"message":"yes","preview_id":"<latest handle>"}` in a separate request. A stale handle requires a new preview. The SSE endpoint is `GET /api/genie/orders/{order_id}/events`.

Genie replies in the language of the message. To choose one, add `"language":"ta"`. The codes are `en hi bn mr te ta gu ur kn or ml pa as ne es fr ar de pt ja`. A `language` event with the code comes first when the reply is not in English.

## Voice

`POST /api/voice/transcribe?language=auto` takes a recording of up to 1 MB and about 30 seconds as the raw body, with the normal login. Tokens from `/api/eval/token` get a 403. Set `Content-Type` to `audio/webm`, `audio/mp4`, `audio/ogg` or `audio/wav`. Use a language code instead of `auto` if you know it. It returns text only and never changes the cart:

```json
{"text": "मुझे ₹300 के अंदर मसाला डोसा चाहिए", "language": "hi", "detected": true, "provider": "gemini"}
```

Errors are `{"detail": {"code", "message"}}`: `too_long` (413, also for a transcript over 1,000 characters), `too_quiet` (422), `busy` (429 with `Retry-After`), `failed` (502, or 415 for another audio type) and `not_configured` (503).

Hands-free mode adds `&purpose=wake`. It takes clips of 0.4 to 3.5 seconds and has its own limits.

`POST /api/voice/speak` with `{"chat_id", "turn_id"}` reads a saved reply aloud. It takes no text of your own. The answer is `{"text", "language", "audio", "mime"}`, where `audio` is a base64 WAV file, or `null` if no speech service answered. Someone else's chat gives a 404.

To send a message that was spoken without a tap, add `"input": "voice"` to `/api/genie`. A spoken yes then needs a preview that this route has just read out, and a total of ₹2,000 or less. Send that reply's turn as `"read_turn_id"`, and only if it was heard to its end.

## Sign in from another app

`/mcp` follows the MCP authorization rules, so an app needs only its address. A request without a token gets a 401 that names the first of these pages.

| Route | What it does |
| --- | --- |
| `GET /.well-known/oauth-protected-resource/mcp` | Says which server signs people in |
| `GET /.well-known/oauth-authorization-server` | Lists the addresses below |
| `POST /register` | Gives the app an ID. Only ChatGPT, Claude, Gemini and localhost addresses are accepted |
| `GET /authorize` | Checks the request and opens `/connect`, where the user signs in and answers |
| `POST /token` | Swaps the code for a token that lasts seven days. There is no refresh token |
| `GET` and `POST /api/connect/{key}` | For the page only: who asks, and the answer `{"allow":true}` |
| `DELETE /api/connect` | For the profile page only: ends every app's access |

PKCE with S256 is required and there is no client secret. The token opens `/mcp` only. Every other route that needs a login answers 401.

## Local MCP check

```powershell
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":1500}'
$auth = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $profile
```

Each POST creates a fresh one-hour sandbox identity. Configure MCP Inspector with Streamable HTTP, URL `http://127.0.0.1:8000/mcp` and an Authorization header containing `Bearer ` followed by the value of `$auth.token`. Keep tokens out of logs and Git.

Try `search_restaurants`, `get_menu(restaurant_id="R001")`, `add_to_cart(dish_id="D0001")`, `view_cart` and `preview_order`. Show the cart and obtain approval before `place_order(confirmation_id=...)`. Read the SDK's structured `result` for placement. A second preview requires a fresh approval. Use the resulting order ID with `track_order` or `cancel_order`.

The server rejects unknown arguments. For cart edits, use `add_to_cart(dish_id="D0001", quantity=2, replace=true)` to set the quantity, or zero with `replace=true` to remove the line. Search and placement wrap their structured values in `result`. Other tools return an object directly. Check `isError` before reading structured data.

Every preview has a `next_step` line that tells an AI client to show the total and wait for the user’s yes. Confirmation IDs last 300 seconds and work once on the issuing login. A new preview or successful cart edit invalidates the previous ID. Above ₹2,000 the first submission returns another preview with a fresh ID. Ask again and submit the second ID only after approval. Only a response with an `order_id` indicates a purchase.

## Commerce API

Use the [local token](#local-mcp-check) with `Authorization: Bearer <token>`. In the local API docs, choose **Authorize** and paste just the token to try the commerce routes. All paths below start with `/api`. Browser sessions can also use the same cookie and custom header as the profile editor.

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

Search accepts `cuisine`, `query` (restaurant, cuisine, dish or words such as “spicy dosa”), `veg`, `min_price`, `max_price`, `min_rating` (restaurant), `min_spice`, `max_spice` and `max_eta_minutes`. Numeric bounds are inclusive. Prices apply per dish. The profile budget also applies to the entire cart. The archive includes spice level 0 despite the dataset guide's 1–5 range.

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

## Saved chats

The website uses these routes. They need the normal login. Another user's chat returns 404.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/api/chats?q=` | Newest first, up to 100. `q` searches titles and your own messages |
| POST | `/api/chats` | Create an empty chat |
| GET, PATCH, DELETE | `/api/chats/{id}` | Read with all messages, rename with `{"title":"..."}`, delete. Orders and the cart are not touched |
| POST | `/api/chats/{id}/stop` | Stop the reply that is running |
| POST | `/api/chats/{id}/rewind` | Stop the reply, then remove the message `{"turn_id":"..."}` and everything after it. Returns the chat and `notes` about what stayed |
| POST | `/api/auth/demo` | Fresh test account with a browser cookie. Needs `X-Twiggy-Client: web`. 5 a minute per address |

`POST /api/genie` accepts `chat_id` to save the turn, and `edit_turn_id` to replace that message and everything after it. It answers 409 while a reply in the chat is running. With `chat_id` the stream also sends `turn`, `note`, `cards` and `stopped`. Without it nothing changes.

With `"ask_taste": true`, Genie asks how spicy or sweet a new dish should be before adding it, and the stream sends `taste`. The website turns this on. It is off by default, so scripts and the evaluation add a dish straight away. The eight MCP tools take the same input as before. Each cart line they return has one more field, `taste`, which is empty unless the user asked for something.

A saved answer replaces the question. The dish is added with it, the stream sends `seasoned` with `kind`, `dish` and `level`, and “extra spicy” as the next message changes that dish. A cart also has `kitchen`, the user's requests for the whole order. Both work for MCP clients too, because the shop adds them. `PUT /api/cart` sets exactly the dishes you send and leaves the saved spice level out. `cards` marks a dish of a favourite cuisine with `favourite`.

## Group orders

Add a dish, choose **Start group order** and share the link with a signed-in friend in the same city. They add dishes from the same restaurant to your cart. Both people's diet and allergens and your budget apply. Each addition cancels a pending approval. Only the host can preview or place the order. The link lasts one hour and ends on checkout, revocation, a host profile change, an emptied cart or a change of restaurant.

| Method | Path | Behavior |
| --- | --- | --- |
| GET, POST, DELETE | `/api/group` | Host: status, create or replace the link, revoke it |
| GET | `/api/group/shared` | Guest: shared cart and eligible menu, with an `X-Twiggy-Invite` header |
| POST | `/api/group/shared/items` | Guest with the same header: add `{"dish_id":"D0001","quantity":1}` |

## Remote MCP setup

Build with `docker build -t twiggy-api .`. See the [deployment runbook](deployment.md) for proxy and cookie settings. Supply `DATABASE_URL` at runtime and let the container run `alembic upgrade head` before serving. Set `TWIGGY_PUBLIC_ORIGIN` to the exact HTTPS origin, e.g. `https://twiggy.example.org`. The MCP URL ends in `/mcp`. Keep the origin variable unset for local development.

Terminate TLS at Uvicorn or a trusted proxy that preserves Host and forwards the original scheme. Restrict forwarded headers to that proxy. Configure Inspector with the public URL and a token from the same server. The smoke test creates sandbox accounts, places a simulated order and cancels it.

```powershell
backend/.venv/Scripts/python.exe scripts/smoke.py --base-url https://twiggy.example.org
# For private TLS, append --ca-file path/to/ca.pem
```
