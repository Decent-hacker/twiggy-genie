# Code walkthrough

Read this with the repository open. Demo steps and results are in the [submission runbook](submission.md).

## Follow one message

Take "Order something spicy under ₹300 within 30 minutes, no peanuts" on an empty cart.

| Step | What happens | Code |
| --- | --- | --- |
| 1 | The route checks the login and the chat limits, then handles one message at a time for that login. | `chat` in [genie.py](../backend/app/api/genie.py) |
| 2 | The exact words are checked for a yes or no before anything else reads them. | `Agent.turn` in [agent.py](../backend/app/genie/agent.py) |
| 3 | Clear commands are read by local rules. Other messages go to Gemini, which can only fill in one form called `plan_intent`. | [intent.py](../backend/app/genie/intent.py), [planner.py](../backend/app/genie/planner.py) |
| 4 | The price, time and peanut limits are saved with the cart. Later messages can only make them stricter, until "reset preferences". The price and time limits can also be replaced by a direct request such as "raise my budget to ₹600", up to the saved profile budget, or "allow 45 minutes". | `Limits.tighten` in [limits.py](../backend/app/genie/limits.py), `remember` in [genie.py](../backend/app/api/genie.py) |
| 5 | Genie calls `search_restaurants` through MCP. The backend applies city, opening status, diet, allergens and budget. | [search.py](../backend/app/services/search.py), [catalogue.py](../backend/app/services/catalogue.py) |
| 6 | Genie sorts the dishes that fit: an exact name match first, then higher rating, then lower price. It takes the first one, then calls `add_to_cart` and `preview_order`. | `Agent.select`, [commerce.py](../backend/app/services/commerce.py) |
| 7 | The browser gets the cart, total, ETA and a random preview handle. Nothing has been ordered. | `Agent.show` |

## Why the confirmation ID lives in code

A model can misread a message or be misled by one. If it held the confirmation ID, a single bad answer could place an order. So the model never sees it.

- `preview_order` creates a random ID. The database keeps only its SHA-256 digest, the login it belongs to and a five-minute expiry.
- Genie keeps the ID on the server and gives the browser a different random handle. Gemini gets neither.
- Genie calls `place_order` from one place, in `Agent.turn`. It needs an exact yes and the latest handle. Every new message uses up the old handle, even a refusal.
- `Session.place` in [checkout.py](../backend/app/services/checkout.py) then checks the ID, expiry, dishes, prices, quantities and ETA again. An ID works once.
- Above ₹2,000 the first yes returns a second preview, which needs its own yes.

The [multi-turn tests](../backend/tests/test_phase7_dialogue.py) cover an old handle after an edit, an unclear yes and a cancelled preview. An outside MCP client holds the ID itself, so Twiggy cannot prove that a person approved there.

## How Genie decides to ask or act

Genie acts on things that are easy to undo, such as a search or a cart edit. It asks when a message has more than one reading, and always before buying. The [runbook table](submission.md#5-ask-versus-act) lists the cases. In code:

- An edit must match exactly one dish in the cart. Otherwise `target` asks which one.
- The message must support the model's choice. If Gemini says "remove" but the message has no such word, Genie asks.
- An allergy that the menu data cannot check gets a question, not a guess.
- A restaurant that does not exist gets a question, not a similar one.

## A failure and what changed

"Show me dosa" could return Gulab Jamun. The search compared the words with restaurant names as well as dishes, and a restaurant called "Dosa Junction 7" sells desserts. The 40 evaluation intents passed anyway, because none of them exposed it. A separate audit did.

[match.py](../backend/app/services/match.py) now decides what a request names. If any dish in the catalogue carries the words, only dish names count. Other words can match a restaurant or cuisine. The first version of this fix broke "show me dishes from Dosa Junction 7", so known restaurant names are now set aside before looking for a dish. [test_dish_match.py](../backend/tests/test_dish_match.py) covers both.

The [evaluation notes](evaluation.md#walkthrough-failure) describe an earlier failure that the scorer did catch.

### A second failure, found by the everyday conversations

“I want something sweet” in Pune got “Sweet isn’t sold in Pune right now”, although four dessert restaurants were open there. In Bengaluru the same words found only “Sweet Corner 85”, which sells South Indian food.

1. **How it was found.** The first full run of the [everyday conversations](evaluation.md#everyday-conversations) failed on it. The 40 intents say “dessert”, so they never touched it.
2. **Why it happened.** No dish or cuisine is called “sweet”, so `understand` in [match.py](../backend/app/services/match.py) treated it as part of a restaurant name. Ten restaurants have it in theirs, and none of them is in Pune.
3. **The fix.** “Sweet”, “meetha” and “mithai” now mean the Desserts cuisine when they are the whole request. A full name such as “Sweet Corner 85” still finds that restaurant.
4. **The proof.** [test_everyday_search.py](../backend/tests/test_everyday_search.py) failed before the change and passes after it. It compares the results with every dessert dish in the dataset.

## Questions to expect

**Why 36 of 40 and not 40?** No open restaurant in Delhi or Pune lists chicken biryani for two within ₹500, and no eligible dessert under ₹150 matches in Mumbai or Hyderabad. Genie leaves those carts empty. The score still counts them as failures.

**What happens when someone edits an old message?** The later messages go, and the cart returns to what it was before that message. Three things do not go back: an order that was placed, a diet or allergen rule, and a cart that someone else has changed since. Genie says so each time. `begin` in [chats.py](../backend/app/services/chats.py) does this in one database transaction, and the edited message cannot use an old approval.

**What if Gemini is down?** A second model is tried, then a local parser. The parser alone also scored 36 of 40, but it understands fewer ways of asking.

**What breaks with two servers?** Genie's preview handles and the rate counters are in memory. A yes that reached the other server would find no matching handle, so Genie would ask for a fresh preview and not place an order. The preview itself is in PostgreSQL, so MCP and API clients would not notice.
