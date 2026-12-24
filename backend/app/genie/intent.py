"""Use deterministic controls for edits and consent. Gemini only proposes intent."""

import os
import re

from app.genie.planner import Intent, configured_model, plan
from app.services.catalogue import restaurants
from app.services.match import NAMES

NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "ten": 10,
    "ek": 1,
    "do": 2,
}
YES = {"yes", "yes please", "yes confirm", "haan", "हाँ", "हां"}
NO = {"no", "no thanks", "nope", "nahi", "नहीं", "stop", "cancel"}
AMBIGUOUS = "Which dish or cuisine would you like?"
_GENERIC = r"paneer biryani|chicken biryani|egg fried rice|prawn curry|biryani|paneer|dosa|pizza|chicken|dessert|chinese|north indian|south indian|dal|burger|pasta|idli|rice|thali|noodles|roti|kulfi|khichdi|salad|vada|upma|paratha|brownie|chaat|manchurian|custard"
# Full catalogue names come first so "paneer butter masala" is not cut to "paneer".
FOOD = "|".join([*map(re.escape, sorted(NAMES, key=len, reverse=True)), _GENERIC])
VENUE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(r["name"].casefold()) for r in restaurants.values())
    + r")\b"
)


def number(text):
    return int(text) if text.isdigit() else NUMBERS.get(text)


def control(text: str) -> Intent | None:
    # Exact phrases only, so common edits never wait for the model.
    text = text.replace("’", "'")
    text = re.sub(r"^(?:(?:actually|okay|ok|please|also|and)[, ]+)+", "", text)
    text = re.sub(r"(?:[, ]+(?:please|instead))+$", "", text)
    if m := re.fullmatch(r"(?:show|find|suggest) (d\d{4})", text):
        return Intent(action="search", query=m[1].upper())
    if text in {
        "my usual",
        "order my usual",
        "add my usual",
        "what's my usual",
        "my favourite",
    }:
        return Intent(action="usual")
    if re.fullmatch(
        r"(?:(?:what's|whats|what is|what do i have|show|show me|view|see|check) )?"
        r"(?:in )?(?:my |the )?cart",
        text,
    ):
        return Intent(action="cart")
    if text in {
        "preview",
        "preview order",
        "checkout",
        "check out",
        "place order",
        "order now",
        "place my order",
        "confirm",
    }:
        return Intent(action="preview")
    if text in {
        "track",
        "track order",
        "where is my order",
        "track my order",
        "order status",
    }:
        return Intent(action="track")
    if text in {"cancel order", "cancel my order", "cancel the order"}:
        return Intent(action="cancel")
    if text in {
        "something nice",
        "something",
        "anything",
        "food",
        "hi",
        "hello",
        "order food",
        "surprise me",
        "i am hungry",
        "i'm hungry",
    }:
        return Intent(action="clarify", question=AMBIGUOUS)
    if m := re.fullmatch(
        r"(?:set|make|change)\s+(.+?)\s+(?:to )?(\d+|one|two|three|four|five|six|ten)",
        text,
    ):
        return Intent(
            action="set",
            target=m[1] if m[1] not in ("it", "that", "this") else "",
            quantity=number(m[2]),
        )
    if m := re.fullmatch(
        r"(?:just|only) (\d+|one|two|three|four|five|six|ten)"
        r"(?: portions?| plates?| of (?:it|them|those))?",
        text,
    ):
        return Intent(action="set", quantity=number(m[1]))
    if m := re.fullmatch(
        r"(?:remove|delete) (?:the )?(.+?)(?: from (?:my )?cart)?", text
    ):
        return Intent(action="remove", target=m[1] if m[1] != "it" else "")
    if m := re.fullmatch(
        r"(?:swap|replace) (?:the )?(.+?) (?:for|with) (?:something )?(less spicy|milder|mild)",
        text,
    ):
        return Intent(action="swap", target=m[1] if m[1] != "it" else "")
    if m := re.fullmatch(r"(?:add|order|get) (?:(\d+) )?(d\d{4})", text):
        return Intent(action="add", query=m[2].upper(), quantity=int(m[1] or 1))
    return None


async def parse(text: str, context: str) -> Intent:
    direct = control(text)
    if direct:
        return direct
    model = await plan(text, context)
    intent = model or Intent(action="clarify")
    if model is None and os.getenv("GEMINI_API_KEY", "").strip():
        intent.mode = "fallback"
        intent.model = configured_model()
        intent.cost_usd = None
    browse = re.search(
        r"\b(suggest|find|recommend|show|options|list|batao|search)\b", text
    )
    buy = re.search(
        r"\b(order|add|get me|i want|i'd like|bring|chahiye|manga|mangwa)\b", text
    )
    negated = re.search(
        r"\b(don't|do not|don't want|never|no need to|mat)\s+(?:\w+\s+){0,2}(?:add|order|buy|place|change|remove)\b",
        text,
    )
    if negated:
        intent.action = "clarify"
        return intent
    if browse and not buy and intent.action in {"set", "swap", "remove", "add"}:
        intent.action = "search"
    # "Dosa Junction 7" names a restaurant. It is not a request for dosa.
    venue = VENUE.search(text)
    wanted = VENUE.sub(" ", text)
    food = re.search(rf"\b({FOOD})(?:s|es)?\b", wanted.replace("biryanis", "biryani"))
    query = intent.query.casefold()
    if venue and query and query in venue[0] and query not in wanted:
        intent.query = ""
        intent.restaurant = intent.restaurant or venue[0]
    if not model and (
        food or re.search(r"\b(spicy|mild|jain|vegetarian|teekha|teekhi|light)\b", text)
    ):
        intent.action = "add" if buy else "search"
        intent.query = food[1] if food else ""
    if intent.action in ("add", "search", "clarify"):
        if (
            buy or re.search(r"\bfor (?:two|three|four|\d+)\b", text) and not browse
        ) and (food or "spicy" in text or "jain" in text or "teekha" in text):
            intent.action = "add"
        elif browse and not buy:
            intent.action = "search"
        if food and (not intent.query or not model):
            intent.query = food[1]
        if intent.query.lower() in {
            "food",
            "meal",
            "lunch",
            "dinner",
            "veg",
            "vegetarian",
            "light",
            "jain",
            "spicy",
            "something spicy",
            "jain food",
            "light lunch",
            "light jain lunch",
            "mild",
        }:
            intent.query = ""
        if m := re.search(r"\bfrom ([^,]+)", text):
            intent.restaurant = m[1].strip()
            # A named venue with no resolved dish still warrants a menu lookup.
            if not model and intent.action == "clarify" and buy:
                intent.action = "search"
        if m := re.search(
            r"\b(?:order|add|get me|for) (\d+|one|two|three|four|five|six|ten)\b", text
        ):
            intent.quantity = number(m[1])
    if m := re.search(
        r"(?:under|below|within|budget(?: of)?|less than|max(?:imum)?|up to|₹)\s*(?:rs\.?|₹)?\s*(\d+(?:,\d+)*)(?!\d|\s*min)",
        text,
    ):
        intent.max_price = int(m[1].replace(",", ""))
    if m := re.search(r"(\d+)\s*(?:min|minute)", text):
        intent.max_eta_minutes = int(m[1])
    if re.search(r"\b(mild|not spicy|no spice|less spicy|kam teekha)\b", text):
        intent.min_spice = 0
        intent.max_spice = 2
    elif re.search(r"\b(spicy|teekha|teekhi)\b", text):
        intent.min_spice = 4
    if not model and re.search(r"\b(allergic|allergy|without|avoid|no|free)\b", text):
        from app.genie.limits import ALLERGENS

        if not any(
            re.search(rf"\b(?:{pattern})\b", text) for pattern in ALLERGENS.values()
        ):
            intent.action = "clarify"
            intent.question = "Which listed allergen should I exclude?"
    return intent
