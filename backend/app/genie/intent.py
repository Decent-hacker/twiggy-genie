"""Use deterministic controls for edits and consent. Gemini only proposes intent."""

import os
import re

from app.genie.limits import ALLERGENS
from app.genie.phrases import (
    missing_dish,
    new_budget,
    new_eta,
    number,
    one_more,
    several,
    wants_other,
)
from app.genie.planner import Intent, configured_model, plan
from app.services.catalogue import restaurants
from app.services.match import NAMES, understand

# Whole messages only. "Yes, but make it two" is not listed, so it buys nothing.
HINDI_YES = {
    "haan",
    "haan ji",
    "haanji",
    "ji haan",
    "हाँ",
    "हां",
    "हाँ जी",
    "हां जी",
    "जी हाँ",
    "जी हां",
}
YES = HINDI_YES | {
    "yes",
    "yep",
    "yup",
    "yes please",
    "yes confirm",
    "yes place the order",
    "yes place my order",
}
NO = {"no", "no thanks", "nope", "nahi", "नहीं", "stop", "cancel"}
AMBIGUOUS = "Which dish or cuisine would you like?"
WHICH_ALLERGEN = "Which listed allergen should I exclude?"
WHICH_BUDGET = (
    "What should your new budget be? For example, say “raise my budget to ₹600”."
)
_GENERIC = r"paneer biryani|chicken biryani|egg fried rice|prawn curry|biryani|paneer|dosa|pizza|chicken|dessert|chinese|north indian|south indian|dal|burger|pasta|idli|rice|thali|noodles|roti|kulfi|khichdi|salad|vada|upma|paratha|brownie|chaat|manchurian|custard"
# Full catalogue names come first so "paneer butter masala" is not cut to "paneer".
FOOD = "|".join([*map(re.escape, sorted(NAMES, key=len, reverse=True)), _GENERIC])
VENUE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(r["name"].casefold()) for r in restaurants.values())
    + r")\b"
)


def control(text: str) -> Intent | None:
    # Exact phrases only, so common edits never wait for the model.
    text = text.replace("’", "'")
    text = re.sub(r"^(?:(?:actually|okay|ok|please|also|and)[, ]+)+", "", text)
    text = re.sub(r"(?:[, ]+(?:please|instead))+$", "", text)
    if eta := new_eta(text):
        return Intent(action="clarify", new_eta=eta)
    budget = new_budget(text)
    if budget is not None:
        return Intent(
            action="clarify",
            question="" if budget else WHICH_BUDGET,
            new_budget=budget or None,
        )
    if more := one_more(text):
        return Intent(action="set", quantity=more[0], target=more[1], more=True)
    if wants_other(text):
        return Intent(action="clarify", question=AMBIGUOUS)
    if unknown := missing_dish(text):
        return Intent(action="clarify", missing_dish=unknown)
    if items := several(text):
        venue = VENUE.search(text)
        # An unknown restaurant still needs the usual question about its name.
        if venue or " from " not in text:
            place = venue[0] if venue else ""
            intent = Intent(action="add", items=items, restaurant=place)
            constrain(intent, text)
            return intent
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
    if m := re.fullmatch(r"(?:add|order|get) (?:(\d+) )?(?:dish )?(d\d{4})", text):
        return Intent(action="add", query=m[2].upper(), quantity=int(m[1] or 1))
    return None


def constrain(intent: Intent, text: str) -> None:
    """Read the price, time and spice limits stated in the message."""
    if m := re.search(
        r"(?:under|below|within|budget(?: of)?|less than|max(?:imum)?|up to|₹)\s*(?:rs\.?|₹)?\s*(\d+(?:,\d+)*)(?!\d|\s*min)",
        text,
    ):
        intent.max_price = int(m[1].replace(",", ""))
    if m := re.search(r"(\d+)\s*(?:min|minute)", text):
        intent.max_eta_minutes = int(m[1])
    if re.search(
        r"\b(mild|not too spicy|not spicy|non[ -]spicy|no spicy|no spice|less spicy|kam teekha)\b",
        text,
    ):
        intent.min_spice = 0
        intent.max_spice = 2
    elif re.search(r"\b(spicy|teekha|teekhi)\b", text):
        intent.min_spice = 4
        intent.max_spice = None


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
        if not model or intent.action == "search":
            # Keep all requested dishes and modifiers when the whole query is known.
            words = re.sub(
                r"^(?:show|find|suggest|recommend|list|search|add|order|get me|i want)(?: me| for)? ",
                "",
                wanted,
            ).strip()
            query_words = understand(words)
            partial = len(query_words.parts) > 1 and (
                not query or query in query_words.parts
            )
            if (
                query_words.valid
                and (query_words.parts or query_words.veg or query_words.nonveg)
                and (not buy or food)
                and (not model or partial)
            ):
                intent.query = words
                intent.action = "add" if buy else "search"
            elif (
                not model
                and browse
                and not food
                and not venue
                and re.fullmatch(r"[a-z]+", words)
                and not query_words.valid
                and words != "options"
            ):
                intent.query = words
        if m := re.search(r"\bfrom ([^,]+)", text):
            intent.restaurant = m[1].strip()
            # A named venue with no resolved dish still warrants a menu lookup.
            if not model and intent.action == "clarify" and buy:
                intent.action = "search"
        if m := re.search(
            r"\b(?:order|add|get me|for) (\d+|one|two|three|four|five|six|ten)\b", text
        ):
            intent.quantity = number(m[1])
    constrain(intent, text)
    english = intent.english.casefold()
    if english:
        translated = Intent(action="clarify")
        constrain(translated, english)
        for field in ("max_price", "max_eta_minutes"):
            value = getattr(translated, field)
            previous = getattr(intent, field)
            if value is not None and (previous is None or value < previous):
                setattr(intent, field, value)
        if intent.min_spice is None and intent.max_spice is None:
            intent.min_spice, intent.max_spice = (
                translated.min_spice,
                translated.max_spice,
            )
    # "One more for my brother" names no dish, so it means the one in the cart.
    if (
        intent.action == "add"
        and re.search(r"\b(?:more|another|extra)\b", text)
        and not (food or intent.query or intent.restaurant)
        and intent.min_spice is None
        and intent.max_spice is None
        and intent.max_price is None
    ):
        intent.action, intent.more = "set", True
        intent.quantity = intent.quantity or 1
    check = (
        text if not model else re.sub(r"\bno (?:spice|thanks|onions?)\b", "", english)
    )
    if (
        not intent.allergens
        and re.search(r"\b(allergic|allergy|allergies|without|avoid|no|free)\b", check)
        and not any(
            re.search(rf"\b(?:{pattern})\b", check) for pattern in ALLERGENS.values()
        )
    ):
        intent.action = "clarify"
        intent.question = WHICH_ALLERGEN
    return intent
