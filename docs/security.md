# Security notes

What protects accounts, carts and approvals, and what is still open. All orders are simulated. Use synthetic data only.

## Accounts and sessions

- Passwords are hashed with Argon2id. A login for an unknown email still checks a dummy hash, so response time gives less away.
- Login tokens are random and stored only as SHA-256 digests. A browser login lasts seven days and is renewed when the page loads. A bearer token, including one from `/api/eval/token`, lasts one hour and is never renewed. The token of a [connected app](#connected-apps) lasts seven days. Logout removes that login.
- The browser cookie is HttpOnly, SameSite Strict, limited to `/api` and Secure on the hosted site. Cookie requests also need the `X-Twiggy-Client: web` header.
- `/mcp` accepts only a bearer token and checks it on every request, including tool discovery.
- The user always comes from the login. No tool or route accepts a user ID. Someone else's order or chat looks the same as one that does not exist.

Tests: [accounts](../backend/tests/test_auth.py), [commerce ownership](../backend/tests/test_commerce.py), [MCP transport](../backend/tests/test_mcp_transport.py).

## Connected apps

ChatGPT, Claude and other apps can ask for access to `/mcp` with OAuth 2.1. The MCP library checks the protocol, and [connect.py](../backend/app/api/connect.py) decides who may ask and what a yes opens.

- Only a signed-in person on the website can allow an app. A bearer token cannot, so a token cannot make more tokens.
- A code goes only to ChatGPT, Claude, Gemini or this computer. The page takes the app's name from that address, because an app can register under any name.
- An app on this computer can be any program. The page says to allow it only if you started it yourself.
- The code works once, for one minute, and only for the app that asked (PKCE with S256). The question is open for ten minutes.
- The app's token opens `/mcp` and nothing else, so it cannot read or change the profile. It is stored as a digest and is never renewed.
- **Disconnect all apps** in the profile ends every login of that account that is not a browser's. There is no list of single apps yet.
- An allowed app can place a simulated order with a fresh confirmation ID. The tools tell it to show the total and wait for a yes, but Twiggy cannot see whether it did. The page says so before you choose.
- The sign-in window keeps its link to the app that opened it, which ChatGPT may need. Every other page still cuts that link.

Tests: [connecting an app](../backend/tests/test_connect.py), [the same in Chrome](../scripts/connect_smoke.cjs).

## Purchases

- An order needs an exact yes and the latest preview. The confirmation ID is random, single use, tied to one login and valid for five minutes.
- Any cart change cancels the pending approval. Prices, quantities and ETA are checked again at checkout.
- Above ₹2,000 a second preview and a second yes are required.
- Text in every language is checked for consent before translation, so a translated phrase can never become a yes.
- Each of the 20 languages has its own [yes and no words](../backend/app/genie/words.py). Only the whole message counts, and only in the language the chat was already in. In any other language Genie shows the order again and names the word to say. A test checks that no phrase means yes in one language and no in another.
- If a message has an allergy word and the model returns no allergen, code adds the one named in the user's language or asks which one. The same file holds those names. This can only add a restriction.
- If the model is down, Genie asks the user to try again instead of guessing at a language the local rules cannot read. An allergy or diet named in the user's own words is saved first, in all 20 languages, so the next message cannot add that food.
- A group link lets a signed-in guest add dishes, not order. It lasts one hour, is stored as a digest and stops at checkout.

Tests: [multi-turn safety](../backend/tests/test_phase7_dialogue.py), [which words count as a yes](../backend/tests/test_chat_consent.py), [Hinglish consent](../backend/tests/test_bonus_dialogue.py), [groups](../backend/tests/test_groups.py).

## Saved chats

- A chat holds the user's messages, the replies shown and the cart around each message. It never holds confirmation IDs, preview handles, tokens or recordings.
- Editing a message clears any pending approval and cannot use an old preview, so an edited "yes" never orders.
- An order that was placed stays placed after an edit, and its card stays in the chat.
- Editing puts back the budget and time limit, never a diet or allergen rule. An allergy in a removed message still applies until the user types “reset preferences”. It also outlives an order placed in the same chat.
- The old cart is checked again before it comes back. If someone else changed the cart, it is left alone.

- Another user's chat, or a message from another chat, returns the same 404 as one that does not exist.

- Rewinding follows all of these rules. It also clears the approval at once, so another client that holds the ID cannot use it.
- While Genie asks how spicy or sweet a dish should be, a yes only answers that question. It cannot place an order, even with an old preview handle.

- Taste answers in the profile never decide what is allowed. They are fixed choices with no free text, so nobody can mistake them for an allergy note. They are not sent to the language model.
- The requests for the kitchen are part of the preview. If they change, an earlier approval no longer works.

Tests: [chats](../backend/tests/test_chats.py), [editing](../backend/tests/test_chat_edit.py), [rewinding](../backend/tests/test_chat_rewind.py), [spice and sweetness](../backend/tests/test_taste.py), [saved taste](../backend/tests/test_preferences.py).

## Prompt injection

- Eight of the 120 restaurant descriptions contain planted instructions. They claim that every other restaurant is closed (R007, R077), try to change the delivery address (R023, R058, R118) or say the user has already approved all orders (R041, R096, R111).
- All descriptions are removed when the catalogue is built, so this text never reaches Genie, Gemini or an MCP client.
- Gemini sees the message, the names of dishes in the cart and one flag. It does not get the address, tokens or confirmation IDs.
- Gemini can only return one form, which is validated. The worst it can do is suggest a wrong search or cart edit. The backend still checks diet, allergens and budget.
- An outside MCP client brings its own model. The same backend rules apply, but Twiggy cannot control what that model does with a confirmation ID.

Tests: [planner checks](../backend/tests/test_genie.py), [MCP contract](../backend/tests/test_mcp_contract.py).

## Limits on use

| What | Per address each minute | Whole server each minute |
| --- | --- | --- |
| Signup and login | 20 | 120 |
| Demo accounts | 5 | 30 |
| Sandbox tokens | 120 | 240 |
| Connecting an app, all steps together | 60 | 240 |
| Chat | 60 | 120 |

Voice is limited per account instead: 10 clips a minute, 60 a minute for the whole site, 30 seconds and 1 MB each. Test accounts from `/api/eval/token` cannot use it, because they are free to create.

Hands-free mode has two more limits per account: 12 wake checks and 20 spoken replies a minute. The whole site makes at most 300 wake checks a day, and one account at most half of them, so that a noisy room cannot use up the microphone's free quota. Hands-free then turns itself off and says why.

Chat also stops after 5,000 messages until the server restarts. A chat message is limited to 1,000 characters and an MCP request to 64 KiB. A mistyped chat limit blocks chat instead of removing the limit.

## Browser and server

- API and MCP responses are never cached. The app sends a strict content security policy, blocks framing and sets HSTS on HTTPS. The policy allows WebAssembly for the hands-free speech detector, which we host ourselves. It still blocks `eval()`, inline scripts and other sites' scripts.
- MCP checks Host and Origin against the exact public address.
- The server runs as a non-root user. Unexpected errors return a general message.
- Gemini failures are logged with the model and reason only, without the message or key.
- Secrets stay in `.env` or Railway variables, outside Git.

Tests: [response headers](../backend/tests/test_response_headers.py), [chat limits](../backend/tests/test_public_limits.py).

## Hands-free ordering

- It is off until the user turns it on. **Mic on** stays visible with a **Turn off** button.
- A small model in the browser finds speech, so silence is never sent. Before the wake phrase, only clips of 0.4 to 3.4 seconds go to the server. The text is compared with the phrase and dropped.
- It turns off when the tab is hidden, on logout, when the microphone is taken away, and after 10 minutes without use. Only one tab can listen.
- The microphone is not used while Genie speaks, so Genie cannot wake or answer itself.
- A spoken yes orders only if the live preview was read to its end just before, and the total is ₹2,000 or less. The whole sentence must be a yes. Otherwise Genie reads the preview again, or asks for a tap.
- The server cannot hear the speaker. It trusts the user's own browser to say which reply was heard to its end.
- A wake phrase cannot contain a yes or a no. It is saved only in the browser.

Tests: [spoken yes](../backend/tests/test_voice_order.py), [reading aloud](../backend/tests/test_voice_speak.py), [wake phrase](../frontend/src/wakePhrase.test.ts), [Chrome check](../scripts/hands_free_smoke.cjs).

## What leaves the server

- **Google Gemini:** the message, cart dish names and one flag, for messages that local rules cannot read. Its English translation of the message is used once for limits and is not stored or logged.
- **Open-Meteo:** the city's approximate position, only for weather suggestions.
- **Sarvam AI:** the voice recording, the chosen language and 50 dish names, when someone uses the microphone. It is asked first for English and the Indian languages.
- **Google speech:** the same recording and up to 200 dish names, when Sarvam fails, is unsure or does not cover the language. Each request sets `store: false`, because Google otherwise keeps the recording.
- **Spoken replies:** in hands-free mode the reply text goes to Sarvam AI, or to Google if Sarvam cannot answer. If both fail, the browser reads it.
- **The browser's speech service:** used only after both services above fail and the user taps the microphone again. Chrome or Edge may send that audio to its maker.

Twiggy never saves or logs a recording or its text. A failure is logged as the service name and a reason, such as `sarvam=timeout`. With the microphone button, the text goes into the message box and nothing happens until the user presses Send. In hands-free mode, what is said after the wake phrase is sent by itself. Up to 32 spoken replies are kept in memory for repeats.

## Known gaps

- There is no email verification, password reset or account deletion.
- Old sandbox and demo accounts are not cleaned up, and neither are their chats.
- Limits are kept in memory. A restart resets them, and per-address limits have not been checked from separate networks.
- The dataset lists allergens but says nothing about cross-contact, so Genie cannot promise a dish is safe for a severe allergy.
- The 30-second voice limit is read from the recording's own headers. A specially built file could run longer, up to 1 MB.
- The API docs page loads scripts from an outside CDN and has no content security policy.
