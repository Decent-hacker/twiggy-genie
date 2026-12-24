# Progress

All phases were merged by 24 December 2026. The live site runs Phase 9 at revision `597de09`.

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

## Checked on the live site

On 24 December 2026, after the Phase 9 deployment:

- 36 of 40 evaluation intents passed with no observed violations. The other four have no eligible dish in the catalogue. See the [live report](live-evaluation.md).
- The MCP client check passed over HTTPS.
- All three Chrome checks passed, covering chat checkout, Hinglish and meal suggestions, and Phase 9 features with a simulated microphone.

## Still open

- Voice input has not been tried with a real voice and microphone.
- The Gemini key is on the free tier, which allows 15 requests per minute per model for the whole site. Billing should be enabled before judging.
- Railway credit has to last until 31 January 2027.
- The [signed-out checks](submission.md#7-signed-out-checks) should be repeated just before submitting.
