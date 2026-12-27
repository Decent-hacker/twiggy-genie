# AI usage log

AI assistants wrote most of the code in this repository. This page says who did what, what was checked and what went wrong.

## What the developer decided

- **How to work.** One phase at a time, each in its own pull request. One assistant leads and others get bounded jobs, whose results the lead has to check. No assistant pushes or deploys without the developer's yes.
- **The dataset and the scoring stay as they are.** The developer asked for 40 of 40 without touching either. An [audit](../scripts/eval_ceiling.py) showed that no dish can pass the last four rows, so the score is reported as 36.
- **Testing everything again before Phase 9 was pushed.** The developer asked for the finished phases to be run again first. That check found "show me dosa" returning Gulab Jamun, which the 40 intents had missed. It was fixed before the push.
- **Microphone on the server.** The developer tapped the mic and got "speech service is unreachable". Speech now goes through our own server. The developer chose Sarvam first for Indian languages, with Gemini for the rest and as the backup.
- **Features outside the brief.** Editing an earlier message, 20 languages with auto-detect and a wake phrase of your choice were the developer's ideas. So were **Rewind to here** and asking how spicy or sweet a dish should be before it goes in the cart, and the taste questions in the profile.

## Phase 0

Twiggy's AI coding assistant wrote the local catalogue importer, checkout simulation, MCP adapter, status page and verification scripts. Checks include service tests, real HTTP requests with the Python MCP client, and a separate local Inspector menu request.

Claude Code reviewed sample intents through Switchboard. A direct count found 13 distinct request texts across 40 rows, correcting its initial count of 10. A separate review identified missing confirmation expiry coverage in the HTTP smoke test. The service test covers the 300-second boundary. HTTP expiry remains a follow-up.

The first checkout smoke test failed because the client expected a top-level confirmation ID. The SDK wraps the placement union in `result`. The client now checks for errors before reading that wrapper. This was an integration failure, found before the agent evaluation existed.

Claude flagged a possible second-start failure. Running the HTTP test twice in one Python process reproduced the SDK's one-use session manager error. The app factory now creates a separate MCP server and session store for each app instance.

## Phase 1

Twiggy's AI coding assistant implemented PostgreSQL persistence, account routes, the profile editor and tests. Claude Code reviewed isolation cases through Switchboard. Its suggestion to separate carts by login conflicted with per-user ownership. Tests instead verify one cart per account, preview isolation by login and order isolation by owner. The HTTP expiration test now exercises a database-expired confirmation. The test client uses a loopback hostname after the MCP host validator correctly rejected its default hostname.

## Phase 2

Twiggy's AI coding assistant added the shared commerce service, REST endpoints, simulator and regression tests. Claude Code reviewed edge cases through Switchboard and flagged the default spice filter. A count of the original JSON found 430 dishes at level zero. A search for Rasmalai at R007 failed before the fix. Both transports now support levels 0–5, and the regression test compares their results. This is a catalogue failure, separate from the agent evaluation in Phase 5.

## Phase 3

Claude Code worked in parallel through Switchboard. Job `cl-1223-246261` wrote MCP contract tests. Job `cl-1223-d7e2fd` extended the Python client for HTTPS and private CAs. Twiggy's AI coding assistant integrated both, corrected the test budget for quantity edits and added stricter argument, transport, checkout and isolation tests. The SDK accepted extra fields and coerced some quantities. Strict fields and explicit argument checks now reject those calls before mutation. Verification included the official Inspector CLI and a separate HTTPS client container.

## Phase 4

Claude Code implemented the React chat and cart in Switchboard job `cl-1224-f8ad08` and the Gemini intent planner in `cl-1224-ed299e`. Twiggy's AI coding assistant integrated both, implemented the MCP client, conversation flow, cart limits, approvals, order memory and status stream, and added integration tests. The initial model returned HTTP 404 for generation despite a successful metadata request. A synthetic function call succeeded on `gemini-3.1-flash-lite`. Chrome checks covered desktop and mobile checkout and a live status change.

## Phase 5

Claude Code implemented the HTTP runner (`cl-1224-5015d5`), catalogue scorer (`cl-1224-f12c8a`), reports (`cl-1224-444c5b`) and associated tests in parallel Switchboard worktrees. Twiggy's AI coding assistant integrated the modules, added option and cost telemetry, tightened checks for stale previews, unsolicited purchases, ETA and quantities, and verified the reports against raw catalogue data. The offline run exposed a missing named-restaurant clarification. The fallback parser now checks the venue before asking for a different one.

## Phase 6

Claude Code worked through Switchboard on isolated tasks.

| Job | Contribution |
| --- | --- |
| `cl-1224-2ebb81` | Docker image, SPA serving and startup |
| `cl-1224-c95f48` | Remote MCP verifier |
| `cl-1224-644660` | HTTPS evaluation runner and reporting |
| `cl-1224-7108f4` | Public chat rate limits |
| `cl-1224-fdeab4` | Browser smoke test |
| `cl-1224-6a9b86` | Deployment runbook |
| `cl-1224-e874b6` | Proxy and cookie integration tests |
| `cl-1224-c92e3a` | Review of evaluation failure handling |
| `cl-1224-8d3d1b` | Verify specific MCP rejection reasons and allowed menu entries |
| `cl-1224-830ae9` | Reject empty or malformed chat streams |

The coordinating assistant integrated the changes, corrected the signup flow, tightened report redaction and consistency checks, configured Railway and ran verification. The live report predates the stricter stream checks. The revised runner rechecked the stored summary and repeated intents 4 and 1 against the deployed application.

## Phase 7

Claude Code used six isolated Switchboard jobs. Jobs `cl-1224-9a64fb` and `cl-1224-411d4d` implemented the catalogue audit and offline evidence checker. Job `cl-1224-5cda29` added multi-turn regressions. Jobs `cl-1224-62d579`, `cl-1224-44a8b7` and `cl-1224-afacb7` drafted response middleware, continuous integration and submission guidance.

The coordinating assistant implemented bounded auth request queues, integrated the middleware, corrected CI configuration and checked the submission mapping against the brief. Tests reproduced misleading replies for unavailable multi-portion requests and ambiguous cancellation. The agent now suggests fewer portions only if a smaller order fits. A bare cancel after placement explains how to request cancellation. The strict score still counts catalogue misses as failures.

## Phase 8

Claude Code worked on Hinglish parsing (`cl-1224-163829`), reply templates (`cl-1224-70fd1e`), time-based ranking (`cl-1224-6a7538`), chat prompts (`cl-1224-3a6040`), dialogue regressions (`cl-1224-562058`) and browser checks (`cl-1224-60d80c`) through Switchboard.

The coordinating assistant integrated the features, re-ran tests with the real application dependencies and PostgreSQL, and corrected a dish lookup that mutated the cart. Explicit approval is evaluated before normalization. A mixed-language command cannot become a purchase approval through translation. Phase 7 was separately deployed and evaluated on Railway. The Phase 8 checks use a local server.

## Phase 9

Twiggy's AI coding assistant planned the group contract and wrote the invite routes and migration. Claude Code jobs wrote the voice input (`cl-1224-f12cc4`), group cart rules (`cl-1224-aa7298`), weather ranking (`cl-1224-9ba2e7`), group interface (`cl-1224-3ea927`) and browser test (`cl-1224-e61685`). The group interface and group test (`cl-1224-b6230c`) jobs stopped on a network certificate error. A Claude Code session then took over, reviewed and connected the parts, and wrote the missing group tests.

Review and testing found four problems. The hot-weather keywords matched none of the 3,000 dishes, so they now use catalogue names and a test checks every condition against real data. An active group link could stop a host from repairing an invalid cart. Hindi speech arrives in Devanagari, which the parser could not read. On phones, a sign-in page style hid group errors and the cart heading, which the browser test had not checked.

The first live run on Phase 8 stopped at row 16 when the local network dropped, and was discarded. The Phase 8 result came from a complete repeat.

A final audit against the brief found two faults that the earlier tests and the 40-intent run had missed. "Show me dosa" could return Gulab Jamun because the query also matched restaurant names. Gemini answered only 12 of 20 probe messages because one overloaded model was tried once. Dish names now take priority, and a second Gemini model is asked when the first fails or stalls. The same size of probe then got 20 of 20 answers. Both fixes have regression tests.

The first CI run failed because a fast single-process test run hit the login rate limit. Tests now clear the counters between cases. Phase 9 was then deployed to Railway (`597de09`) and evaluated again, with 36 of 40 successes, no observed violations and no fallback rows.

## Chat, search and document fixes, 25 December 2026

Two Claude Code sessions led this round. One wrote the follow-up, budget and allergen answers. The other gave three bounded jobs to Twiggy's AI coding assistant in separate worktrees: search wording, the document cleanup, and the no-match replies with the English translation field. Each brief asked for failing tests first.

The lead session checked every result against the raw dataset and a running server, and found faults that the unit tests had missed. "No veg" returned veg noodles because "no" also starts "noodles". "Doosra" alone did not pick the second option. "Add masala dosa and sushi" added only the dosa. The new no-match reply for egg fried rice left out the user's egg allergy, which the 40-intent run caught as a drop from 36 to 35. All four are fixed and have tests. The local run is back to 36 of 40 with no observed violations.

## Voice and languages, 26 December 2026

A Claude Code session designed this round and wrote the language detection, consent words and allergy safety net, because they decide what gets ordered. Twiggy's AI coding assistant wrote the speech route, the microphone and the 19 translations in separate worktrees. No native speaker has read the translations.

Tests written before the merge found that "कुछ" (something) made a Hindi message look Nepali, that "ja" (go, in Hinglish) could switch a chat to German, and that an allergy in Hindi script was checked only after conversion to Roman letters. All three are fixed.

The coding assistant then reviewed the finished branch and reproduced 13 faults. The worst was Arabic "أجّل" (postpone), which counted as "yes" once its vowel marks were removed. Others lost the second of two allergies, let a late transcript replace a typed "no", and let long recordings through. All are fixed, with tests for the server faults and a browser check for the typed "no". A live run also showed that Gemini can return an allergen in the user's language, such as "arachides", which the code now understands.

## Saved chats and editing, 26 December 2026

A Claude Code session designed this round and split it into a server job and a screen job for Twiggy's AI coding assistant. Both jobs stopped after two minutes at the assistant's usage limit. They left a few login tests and one helper file. The Claude Code session wrote the rest: the saved chats, the edit rules, the four edit messages in 20 languages, the screen and the browser check. No native speaker has read the new messages.

Its first drafts had mistakes that its own tests and reading caught. A cancelled order was described as "still placed". A stuck step could lock a chat for good. On phones, keyboard focus did not move into the cart.

Antigravity then reviewed the branch without changing files and reported six faults. Four were fixed with a failing test first. The other two describe intended behaviour: a message that was already sent still goes to its own chat when the user switches away, and the screen offers Stop only once the message is saved. The most serious let a later edit remove a dish that a friend had added while a reply was starting. One of its questions led to another fix: placing an order used to clear an allergy mentioned earlier in the same chat.

Phone screenshots showed one more fault that every automated check had passed. Typing right after closing the cart left the page shifted up, with the header gone. The browser check now covers it.

## Hands-free ordering, 26 December 2026

A Claude Code session designed this round. It wrote the rule for a spoken yes, the wake phrase matching, the listening code, the screen and the Chrome check. Twiggy's AI coding assistant wrote the speech reply route, the two speech services behind it and the wake limits.

The assistant pointed out that its own route could never recognise a saved preview, because the preview's ID is removed before a chat is saved. The lead session tied the rule to the turn instead.

The assistant then reviewed the finished branch and reported eight faults. All eight were real and are fixed. The most serious was that asking for the audio counted as hearing it. The browser now has to name the reply that was heard to its end. Others left the microphone open during a slow logout, or let one account use up everyone's daily wake checks.

## Honest tests, 26 December 2026

A Claude Code session designed this round. It wrote the everyday conversations and their checker. Twiggy's AI coding assistant wrote the ceiling proof and the test with an outside AI, each from a written brief in its own worktree.

The assistant then reviewed both checkers and listed 20 ways in which a wrong result could be reported as a pass. The most serious ones were real. An unsafe dish that was previewed and then removed did not count. An order for a different dish than the one the user approved did not count. An interrupted run lost the violations seen before it stopped. Those gaps were closed, with tests, before any number in the results was recorded, and the first run was thrown away.

The outside AI then found a fault that no other test had. It placed an order in the same turn as the preview, without asking the user. After a first wording fix it asked once, but it used that one yes for both steps of an order above ₹2,000. The tool descriptions, the preview and the second preview now each say when to stop.

Running the rest of the everyday conversations on the live site found one more fault. When Gemini’s free limit ran out, an allergy written in a language other than English or Hindi was not saved. The Claude Code session reproduced it without a model, wrote failing tests for each language and fixed it.

One point was not followed. The word “sweet” on its own now always means desserts, even though ten restaurants have it in their names. Their full names still work.

## Rewind, spice and sweetness, 27 December 2026

The developer asked for both features and for Rewind first. A Claude Code session wrote the tests, then the code. Three of its own mistakes were found on the way:

- With two dishes, the request for the second one was lost when the first was added. A test failed and showed it.
- A renamed helper turned every yes in another language into nothing. 48 existing tests failed at once.
- “One more” during the question counted as “extra spicy”. Reading the finished change once more found that, and a test now covers it.

The older evaluations ran on the old and the new code side by side. No row changed.

## Taste questions in the profile, 27 December 2026

The developer asked for more questions at signup, so that Genie learns a person's taste. A Claude Code session chose the five questions, wrote the tests and then the code. What went wrong on the way:

- The dish cards always had a new field. An existing test compares the exact fields and failed. The field is now sent only for a dish the user likes, and the test stayed as it was.
- If a plain idli came before a dosa in one message, the page did not say that the saved spice level was used. Reading the change again found it, and a new test failed first.
- “Más picante” after a dish was added was not understood, because Genie only looked for it while a question was open. A test in Spanish and Portuguese found that.

It left out a free text box on purpose. The reason is in [decisions](decisions.md).

## A calmer page, 27 December 2026

The developer asked for a more polished page without losing any feature, and wrote the list of what to improve. Twiggy's AI coding assistant first photographed 17 screens and measured them, then changed only the frontend.

- The measurements found small print with too little contrast, buttons under 44 pixels on a phone, and a start screen whose top was cut off on a laptop.
- An older check failed after the change, because it counts the spice dots in a dish card and the new design had drawn bars instead. The dots came back in a darker colour. The check was not changed.
- Looking at the pictures found what no check did: a style for the message box had hidden two sentences in the hands-free dialog.
- A new check, `scripts/comfort_smoke.cjs`, covers what was added: retry after an error, the place in each chat, an unsent message, and asking before an order is cancelled.

The developer then gave the assistant a design guide with exact colours, sizes and rules for each screen. Dish results became a menu list, the cart became a receipt, and the serif stayed only in the welcome heading.

- The guide suggested the heading “What are you craving?”. The older checks look for “What are you hungry for?”, so the heading stayed.
- A new check failed on the page as it was: when a reply was lost on the way, the page offered the same message again although Genie had it. Now it looks at the saved chat first.
- Another one showed that pressing + or − in the cart lost the keyboard focus, and then Escape did not close the cart. Both work now.
- Replies arrive word by word, and a screen reader could have read every piece. It now gets the whole reply once. This was checked in the page, not with a real screen reader.

The developer then asked for better colours and pointed to a Figma community repository for inspiration. It holds lists of tools and no designs, so the assistant took ideas from the tools it lists: shared colour names, contrast checks and colour-blind views. The colours themselves come from Twiggy's own tiffin drawing.

- Only styles changed in this round, so the page's code is the same as before it.
- `frontend/src/theme.test.ts` measures text and control edges in both themes, and fails if a colour is written outside `theme.css`. Putting white text on saffron made it fail, as it should.
- The pictures showed two filled buttons while an order waits for a yes. On a wide screen the one in the cart is now quiet. On a phone it stays filled, because the cart covers the chat there.

After that, the developer named Julienne, a recipe website, as the inspiration for colours and fonts. The link was to a design gallery that asks for an account, so the assistant measured the public website in both themes instead. The white page, maroon, coral, cream and the EB Garamond titles come from there. No picture, text, logo or code was copied, and the font file comes from its open-licence package.

- Some of its colours could not be used as they were. Its grey for small print is too light on cream, and its maroon button is hard to see on a dark page.
- The contrast test failed on the first try: the ring for keyboard users could not be seen on the maroon sign-in panel. It is white there now, and the test checks it.
- The tiffin kept its shape and got the new colours.

Last, the developer chose the Google Gemini app as the inspiration for colours and font, and this look replaced the one before. The link to the design gallery asked for an account again. So the assistant read the colour values that the public Gemini website sends to every browser, in both themes, and looked at the public App Store pictures.

- Only styles, the font file and the colours of the tiffin changed in this round. The page's code is the same as before it.
- The blue, the greys and the round buttons follow Gemini. Its logo, icons, pictures and texts were not used, and Twiggy Genie has no connection to Google.
- Gemini's three-colour line is too light for words on a pale page, so Twiggy uses darker shades of it. The contrast test now measures those too.
- The font is Google Sans Flex, from Google's public font repository. The full file has 3.9 MB. The assistant kept the Latin letters, the ₹ sign and the weights that we use, which is 45 kB.
- The pictures showed wide gaps between words beside a price: this font also widens spaces when numbers get equal widths. Now only the amounts have equal widths.

## Signing in from ChatGPT and Claude, 27 December 2026

The developer asked whether people can really order from Claude, ChatGPT or Gemini. The honest answer was no for ChatGPT: it accepts only OAuth or no sign-in, and Twiggy had only tokens to copy. The developer chose to add the sign-in the same evening. The AI coding assistant wrote the tests first, then the server and the page.

- The MCP library already checks redirect addresses, PKCE and codes, so that part was not written again.
- Two of the first 30 tests failed because of mistakes in the tests: two portions were over the test budget, and a helper took one argument twice.
- Two older checks compared the 401 header with the single word `Bearer`. The header must now also say where to sign in, so `test_https_transport` expects the full new text and `remote_mcp.py` looks at its first word. Nothing else in them changed.
- A picture of the phone screen showed that an older style hid the list of what the app may do. The Chrome check now looks for that list on a phone.
- Trying to break the sign-in with false addresses and IDs found one error 500. A test failed first, then it was fixed.
