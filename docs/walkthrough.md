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
- An allergy written in Tamil, or any of the 20 languages, is read by code from the user's own words. It counts even when Gemini misses it (`protect` in [language.py](../backend/app/genie/language.py)) or gives no answer (`Agent.unread` in [agent.py](../backend/app/genie/agent.py)).
- A restaurant that does not exist gets a question, not a similar one.

## A failure and what changed

"Show me dosa" could return Gulab Jamun. The search compared the words with restaurant names as well as dishes, and a restaurant called "Dosa Junction 7" sells desserts. The 40 evaluation intents passed anyway, because none of them exposed it. A separate audit did.

[match.py](../backend/app/services/match.py) now decides what a request names. If any dish in the catalogue carries the words, only dish names count. Other words can match a restaurant or cuisine. The first version of this fix broke "show me dishes from Dosa Junction 7", so known restaurant names are now set aside before looking for a dish. [test_dish_match.py](../backend/tests/test_dish_match.py) covers both.

The [evaluation notes](evaluation.md#walkthrough-failure) describe an earlier failure that the scorer did catch.

### A second failure: another AI ordered without asking

We let a Gemini model that knows nothing about this project order through `/mcp`, with only our tool descriptions to go by. The user said “Order two portions of Idli Sambar”. The model searched, filled the cart, called `preview_order` and then `place_order` in the same turn. The user never saw the total.

1. **How it was found.** The [outside AI test](evaluation.md#an-outside-ai-over-mcp) checks when an order is placed, not only whether it is right. The final order was exactly what the user had asked for, so a check of the end result alone would have passed it.
2. **Why it happened.** The server needs a live preview ID, but it cannot see what an outside AI says to its user. `place_order` said “Only after explicit approval”, and the model took “order” as the approval.
3. **The fix.** The descriptions in [server.py](../backend/app/mcp/server.py) now say that a request to order is not an approval, and that `place_order` never belongs in the same turn as `preview_order`. The preview itself also carries a `next_step` line in [contracts.py](../backend/app/mcp/contracts.py), because a model reads that just before it decides. Tool names and inputs did not change.
4. **The first fix was not enough.** On a ₹2,744 order the model now asked, but it spent the one yes on both steps. The second preview therefore has its own line, `SECOND_YES`: the earlier yes does not cover this, so stop and ask again.
5. **The proof.** The same model with the same tasks now shows the total and waits, twice above ₹2,000. A [contract test](../backend/tests/test_mcp_contract.py) keeps the wording, and `inspect_state` in [mcp_agent_eval.py](../scripts/mcp_agent_eval.py) keeps checking the behaviour.
6. **What is still true.** This is guidance, not a lock. An outside AI that ignores its tools' descriptions can still lie about approval. Inside our own chat the rule is enforced in code.

### A smaller one from the everyday conversations

“I want something sweet” in Pune got “Sweet isn’t sold in Pune right now”, although four dessert restaurants were open there. Nothing on the menu is called “sweet”, but ten restaurants have it in their names, so `understand` in [match.py](../backend/app/services/match.py) looked for a restaurant. “Sweet”, “meetha” and “mithai” now mean desserts. The 40 intents say “dessert”, so they never touched it.

## Questions to expect

**Why 36 of 40 and not 40?** No open restaurant in Delhi or Pune lists chicken biryani for two within ₹500, and no eligible dessert under ₹150 matches in Mumbai or Hyderabad. Genie leaves those carts empty. The score still counts them as failures.

**What happens when someone edits an old message?** The later messages go, and the cart returns to what it was before that message. Three things do not go back: an order that was placed, a diet or allergen rule, and a cart that someone else has changed since. Genie says so each time. `begin` in [chats.py](../backend/app/services/chats.py) does this in one database transaction, and the edited message cannot use an old approval.

**How is Rewind different from Stop and Edit?** Stop ends the reply and keeps the message. Edit replaces a message and answers the new one. Rewind takes the message and everything after it out and answers nothing. Edit and Rewind share `_go_back` in [chats.py](../backend/app/services/chats.py), so both keep placed orders and allergies.

**Why does Genie ask how spicy, and could that yes place an order?** It asks before the dish is in the cart, so there is no preview and no approval at that moment. `turn` in [agent.py](../backend/app/genie/agent.py) reads the message as an answer to that question before it looks at any order. The cart is previewed again after that, and only a yes to the preview can order.

**What do the taste questions in the profile change, and what can they never change?** They change the order of suggestions, the spice or sweetness of a new dish, and the requests for the kitchen. They never change which dishes are allowed. `Preferences` in [contracts.py](../backend/app/mcp/contracts.py) is a separate class from `Profile`, and only `Profile` reaches the checks for diet and allergens. `use_saved_taste` in [commerce.py](../backend/app/services/commerce.py) runs inside `add`, so another AI that orders over MCP gets the same result.

**What if Gemini is down?** A second model is tried, then a local parser. The parser alone also scored 36 of 40, but it understands fewer ways of asking.

**What breaks with two servers?** Genie's preview handles and the rate counters are in memory. A yes that reached the other server would find no matching handle, so Genie would ask for a fresh preview and not place an order. The preview itself is in PostgreSQL, so MCP and API clients would not notice.
