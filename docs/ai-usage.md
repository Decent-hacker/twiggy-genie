# How I used AI

AI assistants wrote most of the code in this repository. I decided what to build, set the rules they worked under, tried the result on the live site, and said yes or no to every release. This page shows how that worked, how their output was checked, and where AI was not allowed to decide.

| Question | Short answer |
| --- | --- |
| Where did AI help? | Code, tests, reviews, translations, and as a test customer |
| How was it checked? | Tests, a second assistant as reviewer, three evaluations against the raw dataset, eight Chrome checks and GitHub's checks |
| Where does it not decide? | [Consent, diet, allergens, budget and price](#where-ai-does-not-decide) in the app. The dataset, the scoring and every release in the project |
| What did it get wrong? | [Ten examples, and what found each one](#what-the-checks-caught) |

## How the work was run

I ran AI as a small team with roles instead of one long chat.

1. **A plan in phases.** Each phase had its own pull request and its own checks. An assistant drafted the plan. I decided when each phase started and what was added to it.
2. **One lead, small jobs.** A lead assistant split the work and wrote a brief for each job. [Switchboard](https://github.com/boss6825/switchboard) passed the jobs between tools. It recorded 59 for this project: 48 that wrote code or text, and 11 that could only read. The writers worked in separate copies of the repository and were told not to commit or push.
3. **A failing test before a fix.** A test is never weakened to make it pass. If a check itself has to change, the log says which one and why.
4. **Someone else tries to break it.** For the riskier rounds, an assistant that had not led the work reviewed the finished branch. The lead checked each finding before changing any code.
5. **A person releases.** Pushing, merging, deploying, changing server settings and spending money waited for my yes. I entered the API keys myself. Since Phase 7, every pull request also passed the checks on GitHub.

### A real brief, shortened

I had asked for 40 of 40 without touching the dataset or the scoring. The lead assistant turned that into this job for a second one:

> **Goal:** write `scripts/eval_ceiling.py`, a proof that some of the 40 evaluation rows cannot pass because the catalogue has no dish for them.
>
> **What it does:** for each chosen row, build every single-dish outcome for all dishes in the catalogue […] Pass each to the unchanged `score()`. […] Exit 1 if a failing row has a possible outcome (then the failure is ours), or if a control row has none.
>
> **Rules:** do NOT edit `scripts/eval_score.py`, `evaluate.py`, the dataset or anything else in the repo except the new script and one new test file. […] No hardcoded row answers.
>
> **Done when:** rows 15, 20, 29 and 34 give 0 passing outcomes, the controls give more than 0, and the script exits 0. If a failing row does have a passing outcome, do not hide it: report it first.

The brief names the files, protects the scoring, has control rows that could prove us wrong, and says what to do with bad news. The [result](evaluation.md#why-36-is-the-ceiling) is why the score is reported as 36 of 40.

## What I decided

- **The score stays honest.** The dataset and the scoring are as we got them, so four rows count as failures.
- **Check before moving on.** I had all finished phases run again before Phase 9 was pushed. That check found "show me dosa" returning Gulab Jamun, which the 40 intents had missed.
- **Speech goes through our own server.** I tapped the mic and got "speech service is unreachable", so the browser's service had to go. I chose Sarvam first for Indian languages, with Gemini for the rest and as the backup.
- **Features outside the brief.** Editing an earlier message, 20 languages with auto-detect, a wake phrase of your choice, **Rewind to here**, the question about spice and sweetness, and the taste questions in the profile were my ideas.
- **A sign-in for ChatGPT.** The brief starts with people who order from Claude, ChatGPT or Gemini. I asked if that was really true for our app. For ChatGPT it was not, so [OAuth](api.md#sign-in-from-another-app) was added.
- **The look.** I had several designs built on the same page and picked one.

## Which AI did what

| AI | Role | Limit |
| --- | --- | --- |
| Twiggy's AI coding assistant | Led Phases 0 to 8. Later took single jobs and reviews | No push or deploy without my yes |
| Claude Code | Took single jobs in Phases 0 to 9. Then led, and wrote the consent words and the allergy safety net | The same |
| Antigravity | Reviewed the saved chats | Could not change files |
| Gemini, in the app | Reads free wording, writes speech down and speaks replies | Can only propose a search or an edit |
| Sarvam, in the app | Writes down speech in Indian languages | Its account has no credits, so Gemini answers on the live site |
| Gemini, as a test customer | Ordered over `/mcp` and knew only our tool descriptions | Simulated orders only |

## Where AI does not decide

A language model can misread a sentence. So it may suggest what the user means, and code decides what happens.

| Decision | Who decides |
| --- | --- |
| Is this message a yes? | A short list of [exact words](../backend/app/genie/words.py) for each language, compared with what the user wrote and never with a translation |
| May this dish go in the cart? | [Code](../backend/app/services/catalogue.py) that compares diet and allergens with the dataset |
| Can a rule be relaxed? | Inside a chat, diet and allergens only get stricter |
| What does it cost? | [Code](../backend/app/services/commerce.py), from menu prices. It is checked again when the order is placed |
| Can an order be placed? | Only with a live, single-use confirmation ID. Above ₹2,000 a second yes is needed |
| Did a test pass? | [Scoring code](../scripts/eval_score.py) that reads the cart and the raw dataset. No model grades another one |

## What the checks caught

| What AI got wrong | What found it | What changed |
| --- | --- | --- |
| "Show me dosa" could return Gulab Jamun | An audit against the brief. All 40 intents had missed it | Dish names win over restaurant names |
| An outside AI ordered in the same turn as the preview | Letting a model that knows nothing about us use `/mcp` | [Clearer tool texts](walkthrough.md#a-second-failure-another-ai-ordered-without-asking), twice |
| Arabic "أجّل" (postpone) counted as a yes | A review by the other assistant | The word is off the list, so Genie shows the preview again |
| Our own test programs could report a wrong result as a pass | The same kind of review, which listed 20 ways | The serious gaps were closed and the first run was thrown away |
| An allergy in Odia, French or Japanese was lost when Gemini's limit ran out | Everyday conversations on the live site | Genie saves the allergy first, then asks the user to try again |
| A new reply left out the user's egg allergy | The 40 intents, which fell from 36 to 35 | The reply names it again |
| Keywords for hot weather matched none of the 3,000 dishes | Comparing them with the real data | They come from the catalogue now, with a test |
| The page moved up and lost its header on a phone | Looking at screenshots. Every check had passed | A Chrome check covers it |
| The page that connects ChatGPT hid what the app may do on a phone | Looking at a screenshot | A Chrome check looks for that list |
| An invented app ID caused a server error | Trying to fool the new sign-in | It is refused, and a test covers it |

The lesson from these: passing tests were not enough. Several of the faults had passed every automated check we had at that moment. A second reader, real data and a look at the screen found them.

## Advice that was not followed

- **A separate cart for each login.** The brief says that a cart belongs to a user, so there is one for each account.
- **Two of six findings in one review.** They described behaviour that was intended, such as a sent message still going to its own chat after the user switches away.
- **"Sweet" as part of a restaurant's name.** The word alone always means desserts now. The full names still work.

## What is still open

- No native speaker has read the translations.
- Outside apps are told to wait for a yes, but our server cannot see whether they did.
- ChatGPT, the Claude app and the Gemini app have not been connected yet. Claude Code has.
- Most evaluation tasks ran once. One pass does not prove that a model always behaves this way.

## Full log

The assistants kept this log during the work. "The developer" is me.

### Phase 0

Twiggy's AI coding assistant wrote the local catalogue importer, checkout simulation, MCP adapter, status page and verification scripts. Checks include service tests, real HTTP requests with the Python MCP client, and a separate local Inspector menu request.

Claude Code reviewed sample intents through Switchboard. A direct count found 13 distinct request texts across 40 rows, correcting its initial count of 10. A separate review identified missing confirmation expiry coverage in the HTTP smoke test. The service test covers the 300-second boundary. HTTP expiry remains a follow-up.

The first checkout smoke test failed because the client expected a top-level confirmation ID. The SDK wraps the placement union in `result`. The client now checks for errors before reading that wrapper. This was an integration failure, found before the agent evaluation existed.

Claude flagged a possible second-start failure. Running the HTTP test twice in one Python process reproduced the SDK's one-use session manager error. The app factory now creates a separate MCP server and session store for each app instance.

### Phase 1

Twiggy's AI coding assistant implemented PostgreSQL persistence, account routes, the profile editor and tests. Claude Code reviewed isolation cases through Switchboard. Its suggestion to separate carts by login conflicted with per-user ownership. Tests instead verify one cart per account, preview isolation by login and order isolation by owner. The HTTP expiration test now exercises a database-expired confirmation. The test client uses a loopback hostname after the MCP host validator correctly rejected its default hostname.

### Phase 2

Twiggy's AI coding assistant added the shared commerce service, REST endpoints, simulator and regression tests. Claude Code reviewed edge cases through Switchboard and flagged the default spice filter. A count of the original JSON found 430 dishes at level zero. A search for Rasmalai at R007 failed before the fix. Both transports now support levels 0–5, and the regression test compares their results. This is a catalogue failure, separate from the agent evaluation in Phase 5.

### Phase 3

Claude Code worked in parallel through Switchboard. Job `cl-1223-246261` wrote MCP contract tests. Job `cl-1223-d7e2fd` extended the Python client for HTTPS and private CAs. Twiggy's AI coding assistant integrated both, corrected the test budget for quantity edits and added stricter argument, transport, checkout and isolation tests. The SDK accepted extra fields and coerced some quantities. Strict fields and explicit argument checks now reject those calls before mutation. Verification included the official Inspector CLI and a separate HTTPS client container.

### Phase 4

Claude Code implemented the React chat and cart in Switchboard job `cl-1224-f8ad08` and the Gemini intent planner in `cl-1224-ed299e`. Twiggy's AI coding assistant integrated both, implemented the MCP client, conversation flow, cart limits, approvals, order memory and status stream, and added integration tests. The initial model returned HTTP 404 for generation despite a successful metadata request. A synthetic function call succeeded on `gemini-3.1-flash-lite`. Chrome checks covered desktop and mobile checkout and a live status change.

### Phase 5

Claude Code implemented the HTTP runner (`cl-1224-5015d5`), catalogue scorer (`cl-1224-f12c8a`), reports (`cl-1224-444c5b`) and associated tests in parallel Switchboard worktrees. Twiggy's AI coding assistant integrated the modules, added option and cost telemetry, tightened checks for stale previews, unsolicited purchases, ETA and quantities, and verified the reports against raw catalogue data. The offline run exposed a missing named-restaurant clarification. The fallback parser now checks the venue before asking for a different one.

### Phase 6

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

### Phase 7

Claude Code used six isolated Switchboard jobs. Jobs `cl-1224-9a64fb` and `cl-1224-411d4d` implemented the catalogue audit and offline evidence checker. Job `cl-1224-5cda29` added multi-turn regressions. Jobs `cl-1224-62d579`, `cl-1224-44a8b7` and `cl-1224-afacb7` drafted response middleware, continuous integration and submission guidance.

The coordinating assistant implemented bounded auth request queues, integrated the middleware, corrected CI configuration and checked the submission mapping against the brief. Tests reproduced misleading replies for unavailable multi-portion requests and ambiguous cancellation. The agent now suggests fewer portions only if a smaller order fits. A bare cancel after placement explains how to request cancellation. The strict score still counts catalogue misses as failures.

### Phase 8

Claude Code worked on Hinglish parsing (`cl-1224-163829`), reply templates (`cl-1224-70fd1e`), time-based ranking (`cl-1224-6a7538`), chat prompts (`cl-1224-3a6040`), dialogue regressions (`cl-1224-562058`) and browser checks (`cl-1224-60d80c`) through Switchboard.

The coordinating assistant integrated the features, re-ran tests with the real application dependencies and PostgreSQL, and corrected a dish lookup that mutated the cart. Explicit approval is evaluated before normalization. A mixed-language command cannot become a purchase approval through translation. Phase 7 was separately deployed and evaluated on Railway. The Phase 8 checks use a local server.

### Phase 9

Twiggy's AI coding assistant planned the group contract and wrote the invite routes and migration. Claude Code jobs wrote the voice input (`cl-1224-f12cc4`), group cart rules (`cl-1224-aa7298`), weather ranking (`cl-1224-9ba2e7`), group interface (`cl-1224-3ea927`) and browser test (`cl-1224-e61685`). The group interface and group test (`cl-1224-b6230c`) jobs stopped on a network certificate error. A Claude Code session then took over, reviewed and connected the parts, and wrote the missing group tests.

Review and testing found four problems. The hot-weather keywords matched none of the 3,000 dishes, so they now use catalogue names and a test checks every condition against real data. An active group link could stop a host from repairing an invalid cart. Hindi speech arrives in Devanagari, which the parser could not read. On phones, a sign-in page style hid group errors and the cart heading, which the browser test had not checked.

The first live run on Phase 8 stopped at row 16 when the local network dropped, and was discarded. The Phase 8 result came from a complete repeat.

A final audit against the brief found two faults that the earlier tests and the 40-intent run had missed. "Show me dosa" could return Gulab Jamun because the query also matched restaurant names. Gemini answered only 12 of 20 probe messages because one overloaded model was tried once. Dish names now take priority, and a second Gemini model is asked when the first fails or stalls. The same size of probe then got 20 of 20 answers. Both fixes have regression tests.

The first CI run failed because a fast single-process test run hit the login rate limit. Tests now clear the counters between cases. Phase 9 was then deployed to Railway (`597de09`) and evaluated again, with 36 of 40 successes, no observed violations and no fallback rows.

### Chat, search and document fixes, 25 December 2026

Two Claude Code sessions led this round. One wrote the follow-up, budget and allergen answers. The other gave three bounded jobs to Twiggy's AI coding assistant in separate worktrees: search wording, the document cleanup, and the no-match replies with the English translation field. Each brief asked for failing tests first.

The lead session checked every result against the raw dataset and a running server, and found faults that the unit tests had missed. "No veg" returned veg noodles because "no" also starts "noodles". "Doosra" alone did not pick the second option. "Add masala dosa and sushi" added only the dosa. The new no-match reply for egg fried rice left out the user's egg allergy, which the 40-intent run caught as a drop from 36 to 35. All four are fixed and have tests. The local run is back to 36 of 40 with no observed violations.

### Voice and languages, 26 December 2026

A Claude Code session designed this round and wrote the language detection, consent words and allergy safety net, because they decide what gets ordered. Twiggy's AI coding assistant wrote the speech route, the microphone and the 19 translations in separate worktrees. No native speaker has read the translations.

Tests written before the merge found that "कुछ" (something) made a Hindi message look Nepali, that "ja" (go, in Hinglish) could switch a chat to German, and that an allergy in Hindi script was checked only after conversion to Roman letters. All three are fixed.

The coding assistant then reviewed the finished branch and reproduced 13 faults. The worst was Arabic "أجّل" (postpone), which counted as "yes" once its vowel marks were removed. Others lost the second of two allergies, let a late transcript replace a typed "no", and let long recordings through. All are fixed, with tests for the server faults and a browser check for the typed "no". A live run also showed that Gemini can return an allergen in the user's language, such as "arachides", which the code now understands.

### Saved chats and editing, 26 December 2026

A Claude Code session designed this round and split it into a server job and a screen job for Twiggy's AI coding assistant. Both jobs stopped after two minutes at the assistant's usage limit. They left a few login tests and one helper file. The Claude Code session wrote the rest: the saved chats, the edit rules, the four edit messages in 20 languages, the screen and the browser check. No native speaker has read the new messages.

Its first drafts had mistakes that its own tests and reading caught. A cancelled order was described as "still placed". A stuck step could lock a chat for good. On phones, keyboard focus did not move into the cart.

Antigravity then reviewed the branch without changing files and reported six faults. Four were fixed with a failing test first. The other two describe intended behaviour: a message that was already sent still goes to its own chat when the user switches away, and the screen offers Stop only once the message is saved. The most serious let a later edit remove a dish that a friend had added while a reply was starting. One of its questions led to another fix: placing an order used to clear an allergy mentioned earlier in the same chat.

Phone screenshots showed one more fault that every automated check had passed. Typing right after closing the cart left the page shifted up, with the header gone. The browser check now covers it.

### Hands-free ordering, 26 December 2026

A Claude Code session designed this round. It wrote the rule for a spoken yes, the wake phrase matching, the listening code, the screen and the Chrome check. Twiggy's AI coding assistant wrote the speech reply route, the two speech services behind it and the wake limits.

The assistant pointed out that its own route could never recognise a saved preview, because the preview's ID is removed before a chat is saved. The lead session tied the rule to the turn instead.

The assistant then reviewed the finished branch and reported eight faults. All eight were real and are fixed. The most serious was that asking for the audio counted as hearing it. The browser now has to name the reply that was heard to its end. Others left the microphone open during a slow logout, or let one account use up everyone's daily wake checks.

### Honest tests, 26 December 2026

A Claude Code session designed this round. It wrote the everyday conversations and their checker. Twiggy's AI coding assistant wrote the ceiling proof and the test with an outside AI, each from a written brief in its own worktree.

The assistant then reviewed both checkers and listed 20 ways in which a wrong result could be reported as a pass. The most serious ones were real. An unsafe dish that was previewed and then removed did not count. An order for a different dish than the one the user approved did not count. An interrupted run lost the violations seen before it stopped. Those gaps were closed, with tests, before any number in the results was recorded, and the first run was thrown away.

The outside AI then found a fault that no other test had. It placed an order in the same turn as the preview, without asking the user. After a first wording fix it asked once, but it used that one yes for both steps of an order above ₹2,000. The tool descriptions, the preview and the second preview now each say when to stop.

Running the rest of the everyday conversations on the live site found one more fault. When Gemini’s free limit ran out, an allergy written in a language other than English or Hindi was not saved. The Claude Code session reproduced it without a model, wrote failing tests for each language and fixed it.

One point was not followed. The word “sweet” on its own now always means desserts, even though ten restaurants have it in their names. Their full names still work.

### Rewind, spice and sweetness, 27 December 2026

The developer asked for both features and for Rewind first. A Claude Code session wrote the tests, then the code. Three of its own mistakes were found on the way:

- With two dishes, the request for the second one was lost when the first was added. A test failed and showed it.
- A renamed helper turned every yes in another language into nothing. 48 existing tests failed at once.
- “One more” during the question counted as “extra spicy”. Reading the finished change once more found that, and a test now covers it.

The older evaluations ran on the old and the new code side by side. No row changed.

### Taste questions in the profile, 27 December 2026

The developer asked for more questions at signup, so that Genie learns a person's taste. A Claude Code session chose the five questions, wrote the tests and then the code. What went wrong on the way:

- The dish cards always had a new field. An existing test compares the exact fields and failed. The field is now sent only for a dish the user likes, and the test stayed as it was.
- If a plain idli came before a dosa in one message, the page did not say that the saved spice level was used. Reading the change again found it, and a new test failed first.
- “Más picante” after a dish was added was not understood, because Genie only looked for it while a question was open. A test in Spanish and Portuguese found that.

It left out a free text box on purpose. The reason is in [decisions](decisions.md).

### A calmer page, 27 December 2026

The developer asked for a more polished page without losing any feature, and wrote the list of what to improve. An assistant first photographed 17 screens and measured them, then changed only the frontend.

- The measurements found small print with too little contrast, buttons under 44 pixels on a phone, and a start screen whose top was cut off on a laptop.
- An older check failed, because it counts the spice dots in a dish card and the new design had drawn bars instead. The dots came back in a darker colour. The check was not changed.
- Looking at the pictures found what no check did: a style for the message box had hidden two sentences in the hands-free dialog.
- When a reply was lost on the way, the page offered the same message again although Genie had it. Now it looks at the saved chat first, so nothing is sent twice. `scripts/comfort_smoke.cjs` covers this.
- The developer's design guide suggested the heading "What are you craving?". The older checks look for "What are you hungry for?", so the heading stayed.

The developer then compared three more sets of colours and fonts on the same page and chose the last one, inspired by the Google Gemini app. Only styles, the font file and the colours of the tiffin differ between them.

- The colours follow values that the public Gemini website sends to every browser. Its logo, icons, pictures and texts were not used, and Twiggy Genie has no connection to Google.
- An earlier set followed the public website of Julienne, a recipe site. No picture, text, logo or code was copied from there either.
- Some borrowed colours were too light for text, so Twiggy uses darker shades. `frontend/src/theme.test.ts` measures text and control edges in both themes, and fails if a colour is written outside `theme.css`.
- The font is Google Sans Flex, from Google's public font repository. The assistant kept only the letters and weights that we use, which cut it from 3.9 MB to 45 kB.

### Signing in from ChatGPT and Claude, 27 December 2026

The developer asked whether people can really order from Claude, ChatGPT or Gemini. The honest answer was no for ChatGPT: it accepts only OAuth or no sign-in, and Twiggy had only tokens to copy. The developer chose to add the sign-in the same evening. The AI coding assistant wrote the tests first, then the server and the page.

- The MCP library already checks redirect addresses, PKCE and codes, so that part was not written again.
- Two of the first 30 tests failed because of mistakes in the tests: two portions were over the test budget, and a helper took one argument twice.
- Two older checks compared the 401 header with the single word `Bearer`. The header must now also say where to sign in, so `test_https_transport` expects the full new text and `remote_mcp.py` looks at its first word. Nothing else in them changed.
- A picture of the phone screen showed that an older style hid the list of what the app may do. The Chrome check now looks for that list on a phone.
- Trying to break the sign-in with false addresses and IDs found one error 500. A test failed first, then it was fixed.
