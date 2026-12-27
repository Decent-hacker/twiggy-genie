# Design decisions

The main choices, why they were made and what each one costs. [ARCHITECTURE.md](../ARCHITECTURE.md) describes how the parts work.

| Decision | Why | Cost |
| --- | --- | --- |
| REST and MCP share one commerce service | Diet, allergen, budget and checkout rules exist once, so neither path can skip them. | Every rule change affects both paths. |
| Genie uses the same MCP server as outside clients | Our own app depends on the tools that outside clients call, so a broken tool shows up quickly. | Each turn opens an MCP session. It runs in the same process, so it adds no network trip. |
| The model proposes and code decides | Gemini returns one validated form. It cannot call a tool, place an order or give consent. | A new kind of request needs new code as well as a new prompt. |
| The confirmation ID stays on the server | A wrong model answer cannot buy anything. See the [walkthrough](walkthrough.md#why-the-confirmation-id-lives-in-code). | A restart loses the chat's link to a pending preview, so a Genie user needs a fresh one. The preview itself is in PostgreSQL, so an MCP or API client can still use its ID until it expires. |
| Consent is a short list of exact words | "Yes, but remove the rice" must not place an order. | Some natural approvals, such as "go ahead", are not accepted. Genie shows the preview again so the user can say "yes". |
| A chat budget or time limit can be raised by asking, diet and allergens cannot | A price cap is a preference, so being stuck behind an old one helps nobody. A wrong allergen change could hurt someone. | The new amount must be stated, and it cannot pass the saved profile budget. |
| Close dishes are sent as their own event, `close_options` | They break one stated limit, so they must not count as a match. The evaluation scorer accepts `options` as evidence of a correct result. | A client has to read two event types. |
| Allergen questions are answered from menu labels by code | A model could guess an ingredient. | Only the seven labels in the dataset can be checked, and Genie says so. |
| Local rules run before Gemini | "Make it two" and "what's in my cart" are instant, free and work during an outage. | Two readers of language to keep in step. |
| A second Gemini model is asked after 2.5 seconds or a failure | One busy model answered only 12 of 20 probe messages. | Some messages use two requests, and their cost is unknown. |
| Dish names win over restaurant names | "Dosa" must not return desserts from "Dosa Junction 7". | A request for "biryani" in a city without one finds nothing, even if a restaurant is named after it. |
| Restaurant descriptions are dropped at import | Eight of the 120 contain instructions aimed at an AI assistant. | Genie cannot describe a restaurant's style. |
| One lock per user for each request | Two tabs or a guest cannot change a cart in the middle of checkout. | One user's requests run one after another. |
| Speech is read by our server, not the browser | The browser's service failed on some computers with no way to recover, and covered one language at a time. | Recordings leave for Sarvam or Google. Each clip can cost money, so it needs a login and limits. |
| Replies are fixed text in one file per language | A model translating each reply could change a price or soften an allergy warning. | 19 files to keep in step. A test checks every key, value and typed command. The wording has not been checked by native speakers. |
| Order status comes from elapsed time | It survives a restart and cannot move backwards. | The stages are simulated and unrelated to the ETA. |
| Group guests can only add dishes | Only the host's approval can spend the host's budget. | Guests cannot fix their own mistakes. The host does it. |
| Hands-free finds speech in the browser and checks the phrase on the server | Silence stays on the device, and any phrase in any of the 20 languages works. | A 17 MB first download, and short clips of nearby talk are sent. |
| A spoken yes has a stricter rule than a tap | The user may not be looking at the screen, and a microphone can mishear. | Orders above ₹2,000 need a hand. |
| Editing a message puts the cart back | The chat and the cart must tell the same story. | Every message stores a small copy of the cart and limits. |
| Editing never loosens a diet or allergen rule | Someone who removed the message did not lose the allergy. | A mistyped allergy stays until the user types “reset preferences”. |
| An edit leaves a cart that someone else changed | Overwriting a friend's dish is worse than a cart that does not go back. | The user has to fix the cart by hand, and Genie says so. |
| Rewind uses the same rules as an edit | Two ways back that behave differently would confuse people. | Taking a message out cannot undo an order either, and Genie says so. |
| Spice and sweetness are asked on the website only | People like the choice. A script that says “add D0001” expects the dish in the cart. | One more tap for each new dish. |
| The answer is a request, not a filter | The menu has fixed spice levels and nothing about sugar. Pretending that the dish changes would be wrong. | The kitchen in this sandbox is simulated, so nobody acts on it. |
| Taste answers are separate from diet and allergens | One is a wish and the other is a safety rule. Code that checks a dish never sees the wishes. | Two places in the form that look alike, so the form says which one is for allergies. |
| No free text for the kitchen | Someone could write “no peanuts” there and believe that we check it. | Only five requests to choose from. |
| A new taste answer keeps the cart | It cannot make a dish unsafe or too expensive. | The user has to approve the order again. |
| One filled button for the next step | Try the demo, Preview order and Yes stand out, and everything else is quiet. Colours, sizes and spaces are in one file, `theme.css`. | A new screen has to follow the rule. |
| Quiet blue-grey page, one blue | Blue can be pressed, pale blue is chosen, green is good news, and red is trouble. The three-colour line is only for the two welcome headings, the message box and the waiting dots. | The brand is less warm than food apps often are. The tiffin and the food marks bring the warmth. A test measures the contrast in both themes. |
| One font file of our own | Google Sans Flex is made for screens and has the ₹ sign. It has an open licence, and we serve it ourselves, so no other company sees who opens the page. | 45 kB more on the first visit. Indian scripts still use the font of the device. |
| Dishes are a list, like a menu | Names line up under names and prices under prices, so three dishes are quick to compare. It is the same on a phone and a laptop. | It takes more height than cards side by side. |
| After a lost connection the page reads the chat before it gives the message back | The message may have arrived. Sending it twice could add a dish twice. | One more request, and a short wait. |
| An unsent message is kept only while the page is open | It survives a lost connection and a visit to the profile, and signing out clears it. | A reload loses it. |
| An app signs in with OAuth, and tokens still work | ChatGPT takes only OAuth or no sign-in at all. With it, an app uses the person's own account and nobody copies a token. | More code at a sensitive place, so the MCP library does the protocol and we only decide who may ask. |
| Only known apps may ask | A code opens an account, so it must not go to an unknown address. | Another web app cannot connect until we add its address. A token still works there. |
| An app's ID is its own address | Nothing is stored and a restart loses nothing, so the database did not change. | Two apps at one address look the same to us. |
| An app's access ends after a week | A forgotten app does not keep its access. | The user has to sign in again. |
| One server process | Approval handles, open sign-in questions, running replies and rate counters can stay in memory. | Adding a second one needs shared storage first. |

## Left out on purpose

- Real payments. This is a sandbox, and all orders are simulated.
- Fees and taxes. The dataset has none, so the total is the sum of the dishes.
- A vegan promise. The data has no vegan label, so Genie says it cannot guarantee one.
