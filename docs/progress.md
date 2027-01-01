# Progress

The first ten phases were merged by 24 December 2026. The recorded Railway run used revision `39bbcd0` on 26 December 2026.

| Phase | What it added | Pull request |
| --- | --- | --- |
| 0 | Dataset import, eight MCP tools and simulated checkout | [#1](https://github.com/Decent-hacker/twiggy-genie/pull/1) |
| 1 | Accounts, food profiles and PostgreSQL | [#2](https://github.com/Decent-hacker/twiggy-genie/pull/2) |
| 2 | Shared commerce service, REST API and order simulator | [#3](https://github.com/Decent-hacker/twiggy-genie/pull/3) |
| 3 | Strict MCP schemas, bearer login and HTTPS checks | [#4](https://github.com/Decent-hacker/twiggy-genie/pull/4) |
| 4 | Genie chat, approvals, live cart and order tracking | [#5](https://github.com/Decent-hacker/twiggy-genie/pull/5) |
| 5 | Evaluation of all 40 intents | [#6](https://github.com/Decent-hacker/twiggy-genie/pull/6) |
| 6 | Railway deployment and remote checks | [#7](https://github.com/Decent-hacker/twiggy-genie/pull/7) |
| 7 | Request limits, evidence checks and multi-turn safety tests | [#8](https://github.com/Decent-hacker/twiggy-genie/pull/8) |
| 8 | Hinglish and meal suggestions by Indian time | [#9](https://github.com/Decent-hacker/twiggy-genie/pull/9) |
| 9 | Voice, group orders and weather suggestions, plus the wrong-dish and Gemini fixes | [#10](https://github.com/Decent-hacker/twiggy-genie/pull/10) |
| Follow-ups | Budget changes, allergen questions and follow-up messages | [#12](https://github.com/Decent-hacker/twiggy-genie/pull/12) |
| Search | Everyday requests, reasons for empty results and shorter docs | [#13](https://github.com/Decent-hacker/twiggy-genie/pull/13) |
| Languages | Server speech recognition and replies in 20 languages | [#14](https://github.com/Decent-hacker/twiggy-genie/pull/14) |
| Chat | Saved chats, message editing, dish cards, themes and a demo account | [#15](https://github.com/Decent-hacker/twiggy-genie/pull/15) |
| Hands-free | Wake phrase, spoken replies and spoken approval | [#16](https://github.com/Decent-hacker/twiggy-genie/pull/16) |
| Evaluation | Everyday conversations, an outside AI over MCP and proof of the 36 ceiling | [#17](https://github.com/Decent-hacker/twiggy-genie/pull/17) |

## Local checks by phase

Phase 1 included browser signup, login and a food profile editor. PostgreSQL stores users, login sessions, carts and simulated orders. Eight authenticated MCP tools use the seeded local catalogue. There are no real purchases.

Phase 2 added an authenticated commerce API and an order simulator. REST and MCP use the same cart and checkout rules. Try the commerce endpoints in the [local API docs](http://127.0.0.1:8000/docs) or use the [API examples](api.md#commerce-api).

Phase 3 added strict input and structured output schemas, bearer authentication for discovery and calls, and an HTTPS configuration for remote MCP clients.

Phase 4 added Genie chat, multi-turn cart edits, approval checks, a live cart, tool activity, past-order suggestions and order updates. The [agent tests](../backend/tests/test_genie.py) exercise the complete chat-to-MCP path with a local database.

In Phase 3, MCP Inspector CLI 2.20.0 discovered and called all eight tools locally. The official Python SDK client also passed on loopback and across two containers on a private Docker network with certificate verification enabled.

## Try the chat

1. Create a Bengaluru vegetarian account with a ₹1,500 budget. Try “Order something spicy under ₹300 within 30 minutes, no peanuts”. Check the cart, ETA and tool activity.
2. Say “no” to leave the cart unpurchased. Use “reset preferences” to clear the extra chat limits while keeping your saved profile. Try “make it two” or “swap it for something less spicy”.
3. Review the latest preview and answer “yes”. Above ₹2,000, review and approve the second preview separately. All orders are simulated.
4. Watch the order card change, or ask “track order”. Use “cancel my order” before preparation. “My usual” suggests the most frequently ordered eligible dish if it is still available.

## Phase 8 examples

- **Hinglish.** Try “₹300 ke andar kuch teekha dikhao, moongfali nahi”. Select a numbered option and inspect the preview. In a separate Bengaluru session with a ₹1,500 budget, try “D0001 dikhao”, “D0001 add karo”, “do kar do” and “cart dikhao”. Ask for a fresh preview before saying “haan”. “Order kahan hai” checks the last order. Roman Hindi support covers common phrases and selected reply templates. Unsupported wording can still require clarification or get an English response.
- **Meal suggestions.** Choose **Suggest for now** or type “what should I eat now”. Genie ranks eligible dish names for breakfast (05–11 IST), lunch (11–15), snacks (15–19), dinner (19–23) and late night (23–05). It keeps the original rating order within each group and never adds an item just because it was suggested.

## Phase 9 examples

On an older Windows setup, run `./scripts/start-db.ps1` first to apply the migration. 
- **Voice.** Press the microphone and speak. Auto-detect covers 20 languages, and the menu beside it lets you pick one. Recording stops when you do. “Heard: हिन्दी” shows the detected language, and **Change** reads the same recording again in another one. What you say becomes an editable draft. Nothing is sent until you press Send, including a spoken “yes”. Common Hindi-script phrases such as “₹300 के अंदर कुछ तीखा दिखाओ, मूंगफली नहीं” work without the model. **Read replies aloud** is off by default and uses the browser's own voice.
- **Group orders.** Add a dish, choose **Start group order** and share the link with a signed-in friend in the same city. They add dishes from the same restaurant to your cart. Both people's diet and allergens and your budget apply. Each addition cancels a pending approval. Only the host can preview or place the order. The link lasts one hour and ends on checkout, revocation, a profile change, an emptied cart or a change of restaurant.
- **Weather suggestions.** Choose **Suggest for the weather outside**, or add “for this weather” or “mausam ke hisaab se” to a request. Genie looks up the city's current conditions from [Open-Meteo](https://open-meteo.com/) and moves fitting dishes to the top of the eligible results. Only the city's approximate position is sent. If the lookup fails, Genie says so and shows top-rated dishes.

## Saved chats and editing

- **Try the demo.** One tap on the sign-in page makes a fresh Bengaluru account with an ₹800 budget.
- **Edit.** Send “show vegetarian food under 300”, press **Add** on a dish, then **Make it two**. Point at the second message, choose the pencil and send “option 1”. The later message goes and the cart holds one portion of the first dish.
- **Edit after an order.** Place an order, then edit an earlier message. The order stays, with a “Still placed” card. Editing a message to “yes” orders nothing.
- **Rewind.** Press the arrow under one of your messages. It and everything after it leave the chat, the cart goes back, and the text returns to the box. If later messages would go too, Genie asks first. It also works while Genie is answering.
- **Spice and sweetness.** Send “add D0001”. Genie asks how spicy before adding it. Tap an answer, type “kam teekha”, or say it. Desserts get a question about sweetness, and a dish without spice gets none.
- **Your taste.** Choose **Tell Genie your taste** or **Profile**. Pick “Less spicy”, “South Indian” and “No onion”, save, then send “add D0001”. Genie does not ask. The dish is less spicy, the cart shows “For the kitchen: no onion”, and two buttons change this dish only.
- **Stop.** Press **Stop** while Genie is answering. Changes already made stay, and an approval that was waiting is gone.
- **History.** Rename, search and delete chats on the left. Deleting a chat does not touch its orders. Refresh the page and the chat is still open.

## Hands-free ordering

Choose **Hands-free** above the message box, keep “Hey Genie” or pick your own phrase, and allow the microphone.

- Say “Hey Genie”, wait for the sound, then “add D0001”. Genie reads the order aloud and listens for eight seconds.
- Say “yes”. The order is placed if it is ₹2,000 or less.
- “Hey Genie, show my cart” also works in one breath.
- “Stop”, “repeat”, “cancel”, “show cart”, “the first one”, “make it two” and “track order” all work.
- While Genie is speaking it cannot hear you. Choose **Skip** or press Esc.

## Browser checks

With Playwright available to Node and Chrome installed, run the browser check against the built app. Build the frontend before starting the backend so that it serves the new assets. The smoke test creates a synthetic user and declines the preview.

```powershell
npm.cmd --prefix frontend run build
# Start the API in a second terminal, then run these commands
$env:BASE_URL = 'http://127.0.0.1:8000'
node scripts/bonus_smoke.cjs
node scripts/phase9_smoke.cjs
node scripts/chat_smoke.cjs
node scripts/hands_free_smoke.cjs
node scripts/taste_smoke.cjs
node scripts/comfort_smoke.cjs
node scripts/connect_smoke.cjs
node scripts/phone_smoke.cjs
```

The hands-free check makes its spoken clips with the voice built into Windows. `npm --prefix frontend test` checks the wake phrase rules and the contrast of the colours.

The comfort check cuts the connection on purpose. It looks that an unsent message, the place in a chat and the cart survive, that nothing is sent twice, and that cancelling an order asks first.

The connect check plays an outside app that waits on this computer. It covers signing in, Allow, Cancel, an order through the tools and disconnecting.

The phone check uses touch and screens from 320 pixels wide, also on its side. Chrome has no on-screen keyboard there, so the check makes the page smaller, as Android does, or covers a part of it, as an iPhone does.

The Phase 9 check uses two synthetic accounts and a simulated microphone. The chat check uses a demo account and also tests a 360 px wide phone screen, the keyboard and the dark theme.

## Checked locally for voice and languages

On 26 December 2026, with the real Gemini services and synthetic voices:

- Chrome recorded an English clip, stopped by itself and drafted the right text. Hindi, Bengali, Spanish, French and Japanese clips were detected and transcribed correctly through the same route.
- In all 19 languages other than English, a peanut allergy with a ₹300 limit was respected and the reply came in that language. Each language's own “yes” placed only the previewed order, and its “no” placed nothing.
- 36 of 40 evaluation intents passed with no observed violations, as before.

## Checked locally for saved chats

On 26 December 2026, with the built site, a local database and the real Gemini service:

- All four Chrome checks passed. The new one covers the demo account, dish cards, Copy, Try again, Read aloud, refresh, editing before and after an order, Stop, chat history, the dark theme, and a 360 px screen used with the keyboard only.
- 36 of 40 evaluation intents passed with no observed violations, as before. One earlier run got 35 because Gemini misread “jain food, gluten free” once. The same sentence was then understood 28 times out of 28.
- Asking for food and placing an order worked in all 19 languages other than English. Some questions first met the Gemini free limit and passed when repeated.
- The database change was applied, removed and applied again without errors.

Not checked: a real phone, a screen reader, and any browser except Chrome.

## Checked locally for hands-free ordering

On 26 December 2026, with synthetic voices played into Chrome's microphone and the real Gemini speech services:

- “Hey Genie”, “add dish D0001” and “yes” placed an order with no tap. The reply was a real spoken voice.
- Thirty ordinary sentences in just over two minutes gave no wrong wake-up, no message and no cart change. They included “Hey Danny”, “Hey genius” and “Yes, place the order”.
- Silence sent nothing, and Genie did not hear its own voice.
- Turning off, leaving the tab, logging out and ten minutes without use each closed the microphone.

Not checked: a real person's voice, a noisy room, a real phone, a wake phrase in another language, and any browser except Chrome. “Card” is sometimes heard for “cart”, which Genie understands.

## Checked locally for Rewind, spice and sweetness

On 27 December 2026, with the built site and a local database, before any release:

- All 1,818 backend tests passed, including 13 for Rewind and 96 for spice and sweetness. Every one of the 20 languages asks the question and understands its own three answers.
- All five Chrome checks passed, 81 steps in all. A running reply was rewound in about a quarter of a second with nothing else running, and the spice question was answered by voice.
- The 40 intents and the 114 everyday conversations gave the same result on every row as the version before, 36 of 40 and 0 violations. Both ran without a language model, because the test key had reached its daily limit.
- The version before (`a9dd366`) opened a cart, a chat and an open question that this version had saved, so going back needs no database change.

Not checked at that point: free wording through the real Gemini service, a real phone, and the wording of the new sentences by native speakers.

## Checked locally for the taste questions

On 27 December 2026, with the built site and a local database, before any release:

- All 1,863 backend tests passed, including 45 for the taste questions.
- All six Chrome checks passed, 88 steps in all. The new one signs up with answers, orders without being asked, changes one dish and then the profile.
- The 40 intents and the 114 everyday conversations gave the same result on every row as the version before, 36 of 40 and 0 violations. Both ran without a language model, because the test key had reached its daily limit.
- The commit to go back to (`28601fb`) opened a profile, a chat and a cart that this version had saved, and placed the order. The answers were still there afterwards.
- The form and the chat were looked at on a phone-sized screen in the light and the dark theme.

Not checked: a real phone, a change in free wording through the real Gemini service, and the live site.

## Checked locally for the new look

On 27 December 2026, with the built site and a local database, before the release:

- All 1,863 backend tests passed. The backend is the same as before.
- All seven Chrome checks passed, 102 steps in all. Three of them needed a second run, because the computer was busy with other work: hands-free stopped at one step, and two others passed every step but closed too late.
- 17 screens were looked at in six sizes from 360 to 1920 pixels, in both themes. Nothing was cut off, every button on a phone is at least 44 pixels tall, and all text has enough contrast.
- The Tab key reached 24 controls in the chat, each with a name and a visible ring.

Not checked: a real phone, a real screen reader, and free wording through the real Gemini service with this look.

## Checked locally for connecting an app

On 27 December 2026, with the built site and a local database, before any release:

- All 1,899 backend tests passed, including 36 for connecting an app.
- All eight Chrome checks passed, 110 steps in all. The new one signs in, allows, cancels, orders through the tools and disconnects.
- Claude Code signed in by itself with `claude mcp login` and showed “Connected”. The official MCP client library did the same, found the eight tools and filled the cart.
- The window that ChatGPT would open was tried on a phone-sized screen in the dark theme. The script played ChatGPT, and nothing was sent there.
- 14 false addresses, such as `https://chatgpt.com@evil.example`, were all refused. An ID made of 30,000 brackets first gave an error 500. It is refused now, and a test covers it.
- The version before (`88f99b7`) opened the same account and cart from the same database.

Not checked: ChatGPT, the Claude app and the Gemini app themselves, a real phone, and the live site.

## Checked locally for phones

On 29 December 2026, with the built site and a local database, before any release:

- The new phone check failed 13 of its 15 steps on the version before, and passes all of them now.
- On a phone on its side with the keyboard open, the chat had 24 pixels. It has 105 now, and the message box is one line.
- On a slow connection and a slow phone, both simulated, something is on the screen after 1.3 seconds instead of 2.7. The app itself is ready as late as before.
- The other eight Chrome checks and all 1,899 backend tests passed too. Only the frontend changed.

Not checked: a real phone. The Back button of Android and the keyboard of an iPhone were only simulated in Chrome.

## Checked locally for friendlier replies

On 2 January 2027, before any release. Genie's fixed replies in English, Hindi and Hinglish read like a person now. “1 × Kadai Paneer (Combo) · ₹184 · 44 min” became “1 × Kadai Paneer (Combo). That’s ₹184 in all, and it takes about 44 minutes to reach you.”

- Only wording changed, except that “nahi” after a preview is now answered in Hinglish instead of English. The rules for a yes, the budget, diet and allergens did not change.
- The old and the new version were run side by side without Gemini. Both pass 36 of 40 intents, and 93 of the 114 everyday conversations. Neither had a violation. The other 21 conversations need Gemini.
- All 1,960 backend tests passed, 61 of them new and about wording. All nine Chrome checks passed too.
- Six test files quoted the old sentences and were updated. Their checks on the cart, the order and the tools used stay the same.

Not checked: the new Hindi and Hinglish sentences by a native speaker, how they sound when read aloud, and the live site. The other 18 languages keep their old wording.

## Checked on the live site

On 24 December 2026, after the Phase 9 deployment:

- 36 of 40 evaluation intents passed with no observed violations. The other four have no eligible dish in the catalogue.
- The Python SDK exercised all eight tools over HTTPS. MCP Inspector listed tools and called `get_menu` on an earlier revision.
- All three Chrome checks passed, covering chat checkout, Hinglish and meal suggestions, and Phase 9 features with a simulated microphone.

On 26 December 2026, after the languages release (`f8d4b71`):

- 36 of 40 evaluation intents passed with no observed violations and no fallbacks.
- Allergy and ordering messages worked in all 19 languages other than English.
- Hindi, Bengali, Tamil and Spanish clips on Auto-detect became correct text in about two seconds, all through Gemini.
- A recorded English clip worked in Chrome at laptop and phone size. The MCP check and all three Chrome checks passed.

On 26 December 2026, after the saved chats release (`c323cd5`):

- 36 of 40 evaluation intents passed with no observed violations and no fallbacks.
- The MCP check and all four Chrome checks passed. Existing accounts were still there after the database change.

On 26 December 2026, after the hands-free and evaluation release (`39bbcd0`):

- 36 of 40 evaluation intents passed with no observed violations. The mean response was 1,212 ms and p95 was 3,328 ms, against 2,631 ms and 4,875 ms on 24 December. Three rows used the local rules, because the runner passed Gemini’s limit of 15 requests a minute. See the [live report](live-evaluation.md).
- 102 of 114 everyday conversations passed. Ten failed after the free Gemini limit ran out, because an allergy written in another language was not saved. They count as 20 violations. The fault is [fixed](everyday-results.md#on-the-live-site).
- An outside AI passed all 7 of the 19 ordering tasks that could run over `/mcp`, with no violations. Claude Code also connected, added a dosa and showed the cart.
- One Chrome session followed an order from PLACED to DELIVERED in 133 seconds without a refresh. It also checked an order above ₹2,000, a Hinglish request, a blocked microphone, and a phone-sized screen in light and dark.
- Recorded English, Hindi, Tamil and Bengali clips became text through the microphone button on Auto-detect. The Tamil one was cut short once.
- The MCP check and all five Chrome checks passed, 77 steps in all.
- An English reply was spoken by the site and correctly written down again from that audio. Hindi used the browser’s voice, because Gemini’s free tier allows 10 spoken replies a day and Sarvam has no credits.
- After one restart, the same login, profile, cart, chat and order were still there.
- Going back to `c323cd5` was rehearsed on a local database. The older version opened carts, chats and an approved order that this version had saved.

On 26 December 2026, after the allergy fix (`c3215b5`), while Gemini’s free limit was used up:

- Someone named a peanut allergy in each of 19 languages, then asked for a peanut dish by number. Before the release, 18 of the 19 let it into the cart. Afterwards none did.
- A hands-free order with recorded speech worked from the wake phrase to the spoken yes, without the language model.
- The MCP check and all five Chrome checks passed again, 77 steps in all.
- The same login, profile, cart, chat and order were still there after the deployment.

On 27 December 2026, on the same version (`c3215b5`):

- In a private Chrome window, the demo login, two portions for ₹686, the preview and a “No” all worked, and no order was placed. The repository and its documents opened without a login.
- `/mcp` listed exactly the eight tool names in the brief, each with an input and an output schema. `/api/eval/token` accepted all four diets.
- An invented confirmation ID, a used one, a peanut dish and a cart over the budget were all refused. A simulated order was placed after its preview and then cancelled.
- Gemini answered two messages again, although the limit of the day before had been reached. The 12 outside-AI tasks that have not run live still have not, because the test’s own key had reached its daily limit.

On 27 December 2026, after the Rewind and spice release (`d4692dd`), while Gemini’s free daily limit was used up:

- 36 of 40 evaluation intents passed with no observed violations. Gemini refused the 34 requests that were sent to it, so the local rules answered them.
- The MCP check and all five Chrome checks passed, 81 steps in all.
- Rewind put the cart back, kept a placed order and refused another user’s chat. A yes to the spice question placed no order. A client that does not ask for the question got the dish at once.
- A chat, a cart, an order and an allergy saved before the deployment were still there after it. The new version answered 37 seconds after the deployment started, and one health check failed during the change.
- Six answers in free wording were tried on the live site. Gemini refused all six, and Genie changed nothing and left the question open. On a local copy Gemini answered one of the six, “மிகவும் காரமாக வேண்டும்”, and it was understood as extra spicy.

On 27 December 2026, after the taste questions release (`b709345`), while Gemini’s free daily limit was still used up:

- 36 of 40 evaluation intents passed with no observed violations. Gemini did not answer for 34 of them, so the local rules did.
- The MCP check and all six Chrome checks passed, 88 steps in all. The chat check failed once and passed when repeated: three replies in a row finished before it could press **Stop**. Stop was then tried four times on its own. It ended three replies, and the fourth had already finished.
- A chat, a cart, an order and an allergy saved before the deployment were still there after it. The new version answered 28 seconds after the deployment started, and three checks of the page failed during the change.

On 27 December 2026, after the release of the new look (`88f99b7`):

- The MCP check and all seven Chrome checks passed on the first run, 102 steps in all.
- The style sheet, the script and the font on the live site are byte for byte the ones that were tested locally.
- 18 screens were measured in a phone size in the dark theme, and 17 in a laptop size in the light theme. Nothing was cut off and all text had enough contrast.
- One request in free wording was answered by Gemini with three dishes.
- A chat, a cart, an order and an allergy saved before the deployment were still there after it. The new page came 23 seconds after the deployment started, and two looks at the site failed during the change.
- The 40 evaluation intents were not run again, because the backend did not change.

On 27 December 2026, after the release of the sign-in for other apps (`d222d9e`):

- Claude Code signed in on the live page with `claude mcp login` and showed “Connected”. The official MCP client library signed in too, found the eight tools and filled the cart.
- The MCP check and all eight Chrome checks passed on the first run, 110 steps in all. The new one also placed and cancelled a simulated order through the tools.
- The window that ChatGPT would open was tried again with a script in the place of ChatGPT. ChatGPT, the Claude app and the Gemini app themselves have not been tried.
- An account, a chat, a cart and an order saved before the deployment were still there after it. The new page came 25 seconds after the deployment started, and three looks at the site failed during the change.
- The 40 evaluation intents were not run again, because the code of the chat and of the cart did not change.

The first Chrome check covered signup, secure cookie flags, quantity edits, declining a preview, confirming a fresh preview, live progression from PLACED to ACCEPTED, cancellation and logout. See the [deployment runbook](deployment.md) for repeatable checks.

## Commit IDs

The commit messages were edited on 27 December 2026, which gave the commits since Phase 9 new IDs. Files, authors and dates did not change. The reports keep the ID that ran at the time:

| In the reports | Now | Version |
| --- | --- | --- |
| `597de09` | `9d68b86` | Phase 9 |
| `59b4358` | `d389eb9` | Search and documents |
| `f8d4b71` | `f8d8bce` | Voice and 20 languages |
| `c323cd5` | `ba8511a` | Saved chats |
| `39bbcd0` | `e17aca0` | Hands-free and evaluations |
| `c3215b5` | `7faeb36` | Allergy fix |
| `a9dd366` | `3aa385d` | Submission documents |
| `d4692dd` | `adde197` | Rewind and spice |

## Evaluation history

The [raw Railway report](live-evaluation.json) names `39bbcd0`. An earlier run on 24 December, on Phase 9 (`597de09`), also passed 36 of 40, with 2,631 ms mean latency and 4,875 ms p95.

The run before that, on Phase 8 (`450442d`) before the second model was added, used the fallback parser on four rows, with 2,364 ms mean latency and 8,453 ms p95. Each is a single run, so the latency difference is an observation and not a controlled comparison.

## Still open

- Voice input has not been tried with a real person's voice. Sarvam accepts the key but has no credits, so Gemini answers instead. Tamil and Urdu speech picked by hand do not work until it has credits.
- The translated replies have not been read by native speakers.
- The Gemini key is on the free tier, which allows 15 requests per minute and 500 per day per model for the whole site. Testing on 26 December used up both models. Until the limit resets at 13:30 IST on 27 December, messages in languages other than English and Hindi mostly get “I can’t read that language right now”, and long free sentences are matched by the local rules. Spoken replies are limited to 10 a day. Billing should be enabled before judging.
- Railway credit has to last until 31 January 2027.
- The [signed-out checks](submission.md#7-signed-out-checks) should be repeated just before submitting.
