"""Genie decides what to ask. All commerce actions go through the MCP client."""

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from itertools import product
from time import monotonic
from uuid import UUID

from app.genie import taste, weather
from app.genie.daypart import meal_now, rank_for_meal
from app.genie.devanagari import romanize
from app.genie.hinglish import CLARIFY, affirms, normalize
from app.genie.intent import HINDI_YES, NO, WHICH_ALLERGEN, WHICH_BUDGET, YES, parse
from app.genie.language import (
    answer,
    asks,
    current,
    label,
    listing,
    plain,
    protect,
    reply_in,
    say,
    written_in,
)
from app.genie.limits import Limits
from app.genie.phrases import LABELS, AllergenQuestion, allergen_question, asks_eta
from app.genie.planner import Intent
from app.genie.replies import in_hinglish
from app.genie.weather_rank import COOL, HOT, RAIN, rank_for_weather
from app.mcp.contracts import Cart, Preferences, Profile
from app.services.catalogue import allowed, dishes, restaurants, travel
from app.services.errors import CommerceError
from app.services.match import Query, base, named, part_rank, relevance, understand

VOICE_LIMIT = 2000  # Rupees. Above this, an order needs a tap.


@dataclass
class Conversation:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: tuple[str, str, float] | None = None
    options: list[str] = field(default_factory=list)
    option_quantity: int = 1
    option_swap: str = ""
    order_id: str = ""
    touched: float = field(default_factory=monotonic)
    waiting: bool = False
    language: str = "en"
    turn: UUID | None = None  # The saved turn that ``pending`` came from.
    read_out: str = ""  # The preview that was read aloud, for a spoken yes.
    # Dishes that are not in the cart yet: [id, quantity, taste]. The taste is None
    # until the user has said how spicy or sweet it should be.
    asking: list[list] = field(default_factory=list)
    # The dishes added last, for "make it extra spicy".
    last: list[str] = field(default_factory=list)


def filters(i: Intent, name: str) -> Query:
    query = understand(name)
    if i.min_spice is None and i.max_spice is None:
        return query
    return replace(
        query,
        min_spice=i.min_spice or 0,
        max_spice=5 if i.max_spice is None else i.max_spice,
    )


def fits_diet(query: Query, dish: dict) -> bool:
    return (
        (not query.veg or dish["veg_type"] == "veg")
        and (not query.nonveg or dish["veg_type"] != "veg")
        and (not query.jain or dish["jain_friendly"])
    )


def cuisine_of(dish: dict) -> str:
    return restaurants[dish["restaurant_id"]]["cuisine"]


def told(dish: dict, query: Query) -> bool:
    """The message itself says how spicy, such as "add something mild"."""
    return taste.kind(dish) == "spicy" and (query.min_spice > 0 or query.max_spice < 5)


def taste_key(request: str) -> str:
    return "taste_" + request.replace(" ", "_")


def describe(cart: dict) -> str:
    lines = ", ".join(
        f"{line['quantity']} × {line['name']}"
        + (f" ({say(taste_key(how))})" if (how := line.get("taste")) else "")
        for line in cart["lines"]
    )
    if not lines:
        return say("cart_empty")
    return say("cart", lines=lines, total=cart["total"], eta=cart["eta_minutes"])


def forecast(city: str, condition: str, temperature: float) -> str:
    kind = {RAIN: "rain", HOT: "hot", COOL: "cool"}.get(condition, "mild")
    return say(f"weather_{kind}", city=city, degrees=f"{temperature:.0f}") + "\n"


def target(cart: dict, name: str) -> dict:
    key = name.lower().removeprefix("the ").strip()
    lines = [
        l
        for l in cart["lines"]
        if not key or key == l["dish_id"].lower() or key in l["name"].lower()
    ]
    # "Masala Dosa" is also part of "Mysore Masala Dosa". The full name wins.
    exact = [l for l in lines if key == l["name"].lower()]
    lines = exact or lines
    if len(lines) != 1:
        raise CommerceError(
            "Which dish should I change?"
            if cart["lines"]
            else "Which dish should I add first?"
        )
    return lines[0]


def order_status(order: dict, eta: int | None = None) -> str:
    status = say("status_" + order["status"].lower())
    if eta is None:
        return say("order_status", status=status)
    return say("order_status_eta", status=status, eta=eta)


def clash(cart: dict, profile: Profile) -> str:
    """Name the dishes in the cart that a new allergy or diet rules out."""
    found = []
    for line in cart["lines"]:
        dish = dishes[line["dish_id"]]
        if allowed(profile, dish):
            continue
        labels = sorted(set(dish["allergens"]) & set(profile.allergens))
        reason = (
            say(
                "clash_allergen",
                dish=line["name"],
                allergens=listing([label(key) for key in labels]),
            )
            if labels
            else say("clash_diet", dish=line["name"], diet=say(f"diet_{profile.diet}"))
        )
        found.append((line["name"], reason))
    if not found:
        return ""
    return say(
        "clash", reasons=listing([reason for _, reason in found]), dish=found[0][0]
    )


def allergen_answer(question: AllergenQuestion, ids: list[str]) -> str:
    """Report what the menu labels say, and what they cannot say."""
    if question.subject:
        ids = [key for key in ids if named(question.subject, dishes[key]["name"])]
        if not ids:
            return say("label_depends", dish=question.subject)
    if not ids:
        return say("cart_empty_check")
    if not question.checkable:
        return say("label_unknown", allergens=listing([label(a) for a in LABELS]))
    several = len({dishes[key]["restaurant_id"] for key in ids}) > 1
    groups: dict[tuple[str, ...], list[str]] = {}
    for key in dict.fromkeys(ids):
        dish = dishes[key]
        name = dish["name"]
        if several:
            place = restaurants[dish["restaurant_id"]]["name"]
            name = say("label_from", dish=name, restaurant=place)
        asked = question.asked or list(LABELS)
        hits = tuple(label(a) for a in sorted(asked) if a in dish["allergens"])
        if name not in groups.setdefault(hits, []):
            groups[hits].append(name)
    clear = groups.pop((), [])
    parts = [
        say("label_yes", allergens=listing(list(hits)), dishes=listing(names))
        for hits, names in groups.items()
    ]
    if clear:
        missing = listing([label(a) for a in sorted(question.asked)], "or")
        parts.append(
            say(
                "label_no",
                allergens=missing or say("any_allergens"),
                dishes=listing(clear),
            )
        )
    return " ".join(parts)


class Agent:
    def __init__(
        self,
        state: Conversation,
        call: Callable[..., Awaitable],
        emit: Callable,
        save: Callable,
        recall: Callable,
        cards: bool = False,
        note: Callable[[dict[str, str]], Awaitable] | None = None,
        ask_taste: bool = False,
        likes: Preferences | None = None,
    ):
        self.state = state
        self.call = call
        self.emit = emit
        self.save = save
        self.recall = recall
        self.cards = cards
        self.note = note
        self.ask_taste = ask_taste
        self.likes = likes or Preferences()
        self.asked = False  # This reply asks how a dish should taste.
        self.saved_budget = 0

    def show(self, p: dict, again=False) -> str:
        handle = secrets.token_urlsafe(24)
        self.state.pending = (
            handle,
            p["confirmation_id"],
            monotonic() + p["expires_in_seconds"],
        )
        cart = Cart.model_validate(p).model_dump()
        self.emit(type="preview", preview_id=handle, cart=cart)
        return say("preview_ask_again" if again else "preview_ask", cart=describe(cart))

    async def preview(self, cart: dict) -> str:
        if not cart["lines"]:
            return say("cart_empty_which")
        p = await self.call("preview_order")
        if cart["quantities"] != p["quantities"]:
            raise CommerceError("Your cart changed. Please preview it again.")
        return self.show(p)

    async def turn(
        self,
        text: str,
        handle: str | None,
        hint: str | None = None,
        voice: bool = False,
    ) -> str:
        """``hint`` is the language the user picked or spoke, if the page knows it.

        ``voice`` means that nobody touched the screen to send this.
        """
        state = self.state
        # Direction marks come along when text is copied from an Urdu reply.
        text = re.sub("[\u200e\u200f\u2066-\u2069]", "", text)
        pending, state.pending = state.pending, None
        previous = state.language
        if (kind := self.about()) and not hint:
            # "Menos picante" is Spanish and Portuguese. It answers what we asked.
            current.set(previous)
            hint = previous if self.offered(text, kind) else None
        written = written_in(text, hint, previous)
        state.language = reply_in(text, hint, previous)
        current.set(state.language)
        if state.language != "en":
            self.emit(type="language", language=state.language)
        roman = state.language == "en"  # Hinglish is answered in Roman Hindi.
        raw = text.strip().casefold()
        said = answer(raw, written, previous)
        text = raw.rstrip("!.?।॥。！？؟ ").strip()
        # "Yes, please" and "yes please" are the same words.
        agreed = re.sub(r"[\s,]+", " ", text)
        if state.asking:
            # Nothing is in the cart yet, so a yes or a no here is about the dish.
            romanized = normalize(romanize(text)) != text

            def reply_with(reply: str) -> str:
                return in_hinglish(reply) if roman and romanized else reply

            if (
                said == "no"
                or text in NO
                or taste.DROP.fullmatch(plain(romanize(text)))
            ):
                state.asking = []
                return reply_with(say("taste_dropped"))
            if said == "question" or asks(raw) and agreed in YES:
                return reply_with(self.ask(state.asking))
            level = "menu" if said == "yes" or agreed in YES else self.level(raw)
            if level:
                return reply_with(await self.tasted(level))
        elif reply := await self.taste_again(raw):
            return in_hinglish(reply) if roman and normalize(text) != text else reply
        if said == "question" or (agreed in YES and asks(raw)):
            return say("yes_was_a_question")
        if said == "yes" or agreed in YES:
            if not pending or handle != pending[0] or monotonic() >= pending[2]:
                return say("preview_expired")
            if voice and (question := await self.spoken_yes(pending[0])):
                return question
            order = await self.call("place_order", confirmation_id=pending[1])
            if "order_id" not in order:
                return self.show(order, again=True)
            state.order_id = order["order_id"]
            state.options = []
            self.emit(type="order", order=order)
            reply = say("order_placed", total=order["total"])
            return in_hinglish(reply) if roman and agreed in HINDI_YES else reply
        if said == "no" or text in NO:
            state.waiting = False
            if not pending and state.order_id:
                reply = say("cancel_last" if text == "cancel" else "no_changes")
            else:
                reply = say("not_placed")
            return in_hinglish(reply) if roman and normalize(text) != text else reply
        # Only the original message above can grant consent.
        foreign = written not in ("", "en", "hi")
        normalized = text if foreign else normalize(romanize(text))
        roman = roman and normalized != text
        if said == "unsure" and not pending:
            return say("preview_expired")
        # "do kar do" uses the same words but is an edit, so a rewrite wins.
        if pending and (
            said == "unsure" or (affirms(text) and normalized in {text, CLARIFY})
        ):
            # Close to a yes, but not clear enough to spend money. Show it again.
            cart = await self.call("view_cart")
            self.emit(type="cart", cart=cart)
            reply = await self.preview(cart)
            return in_hinglish(reply) if roman else reply
        if normalized != text and normalized in YES | {
            "cancel order",
            "cancel my order",
            "cancel the order",
            "reset preferences",
        }:
            return say("which_action")
        if state.asking and (other := taste.CHANGE.fullmatch(normalized)):
            state.asking = []
            normalized = "add " + other[1]
        waiting = state.asking
        reply = await self.respond(
            normalized, weather.mentioned(romanize(text)), written, raw
        )
        parts = [reply]
        if waiting and state.asking and not self.asked:
            if state.pending:
                # A yes can only mean one thing, so the question ends here.
                parts.insert(0, self.leave())
            else:
                parts.append(self.ask(waiting))
        return "\n".join(in_hinglish(part) if roman else part for part in parts)

    # --- how spicy or how sweet ---------------------------------------------

    def wants_taste(self, dish: dict, cart: dict, query: Query) -> bool:
        """Ask only if there is something to choose and nobody has said it yet."""
        kind = taste.kind(dish)
        return bool(
            self.ask_taste
            and kind
            and self.likes.level(kind) == "ask"
            and not told(dish, query)
            and dish["id"] not in cart["quantities"]
        )

    async def by_profile(self, picked: list[tuple[dict, Query]], cart: dict) -> dict:
        """What to show if these dishes get the answer that is saved in the profile.

        The shop applies it, for every client. "Add something spicy" is stronger than
        "less spicy" in the profile, so for that dish the shop is told not to.
        """
        new = [(d, q) for d, q in picked if d["id"] not in cart["quantities"]]
        # One restaurant, so one kind. A plain idli next to a dosa has none.
        kind = next((k for d, _ in picked if (k := taste.kind(d))), "")
        level = self.likes.level(kind)
        if not kind or level == "ask":
            return {}

        def against(query: Query) -> bool:
            return kind == "spicy" and (
                query.min_spice > 0 if level == "less" else query.max_spice < 5
            )

        if other := {d["id"]: "" for d, q in new if against(q)}:
            await self.keep(other)
        names = [d["name"] for d, q in new if taste.kind(d) and not against(q)]
        if not names:
            return {}
        return {
            "type": "seasoned",
            "kind": kind,
            "dish": listing(names),
            "level": level,
        }

    def added(self, ids: list[str], seasoned: dict) -> None:
        self.state.last = [key for key in ids if taste.kind(dishes[key])]
        if seasoned:
            self.emit(**seasoned)

    async def keep(self, tastes: dict[str, str]) -> None:
        if self.note:
            await self.note(tastes)

    async def taste_again(self, text: str) -> str:
        """ "Extra spicy" after a dish was added changes that dish."""
        kind = self.about()
        if not self.ask_taste or not kind:
            return ""
        level = self.offered(text, kind) or taste.change(text, kind)
        if not level:
            return ""
        cart = await self.call("view_cart")
        here = [key for key in self.state.last if key in cart["quantities"]]
        if not here:
            return ""
        await self.keep(dict.fromkeys(here, taste.request(level, kind)))
        cart = await self.call("view_cart")
        self.emit(type="cart", cart=cart)
        return await self.preview(cart)

    def ask(self, asking: list[list]) -> str:
        """Ask about the next dish. Nothing is added until every dish has an answer."""
        dish = dishes[next(key for key, _, how in asking if how is None)]
        kind = taste.kind(dish)
        self.state.asking = asking
        self.state.options = []
        self.state.waiting = False
        self.asked = True
        self.emit(type="taste", kind=kind, dish=dish["name"])
        return say(
            f"taste_ask_{kind}",
            dish=dish["name"],
            less=say(taste_key(f"less {kind}")),
            menu=say("taste_menu"),
            extra=say(taste_key(f"extra {kind}")),
        )

    def leave(self) -> str:
        """Drop the dishes that were waiting for an answer, and say so."""
        names = [dishes[key]["name"] for key, _, _ in self.state.asking]
        self.state.asking = []
        return say("taste_left", dish=listing(names))

    def open_dish(self) -> list:
        return next(item for item in self.state.asking if item[2] is None)

    def about(self) -> str:
        """Spicy or sweet, for the dish that an answer such as "less" is about."""
        state = self.state
        keys = [self.open_dish()[0]] if state.asking else state.last
        return taste.kind(dishes[keys[0]]) if keys else ""

    def offered(self, text: str, kind: str) -> str:
        """The level, if this is one of the three answers in our own question."""
        answers = {
            "less": say(taste_key(f"less {kind}")),
            "menu": say("taste_menu"),
            "extra": say(taste_key(f"extra {kind}")),
        }
        return next((k for k, v in answers.items() if plain(v) == plain(text)), "")

    def level(self, text: str) -> str:
        kind = taste.kind(dishes[self.open_dish()[0]])
        return self.offered(text, kind) or taste.level(text, kind)

    async def tasted(self, level: str) -> str:
        """The user answered for one dish. Ask about the next one or add them all."""
        now = self.open_dish()
        how = taste.request(level, taste.kind(dishes[now[0]]))
        asking = [
            [key, quantity, how if key == now[0] else old]
            for key, quantity, old in self.state.asking
        ]
        if any(old is None for _, _, old in asking):
            return self.ask(asking)
        self.state.asking = asking
        return await self.preview(await self.add_asked())

    async def add_asked(self) -> dict:
        """Put the waiting dishes in the cart. No answer means as on the menu."""
        asking, self.state.asking = self.state.asking, []
        cart = await self.call("view_cart")
        # The cart, the budget or an allergy may have changed since the question.
        _, profile, self.saved_budget = await self.save(Intent(action="cart"), "")
        if any(not allowed(profile, dishes[key]) for key, _, _ in asking):
            raise CommerceError("That dish conflicts with your dietary restrictions.")
        cost = sum(quantity * dishes[key]["price"] for key, quantity, _ in asking)
        if cart["total"] + cost > profile.budget:
            raise CommerceError(f"That exceeds your ₹{profile.budget} budget.")
        for key, quantity, how in asking:
            if key not in cart["quantities"]:
                await self.keep({key: how or ""})
            cart = await self.call(
                "add_to_cart",
                dish_id=key,
                quantity=quantity,
                expected=cart["quantities"],
            )
            self.emit(type="cart", cart=cart)
        self.added([key for key, _, _ in asking], {})
        return cart

    async def meanwhile(
        self, intent: Intent, text: str, cart: dict, profile: Profile
    ) -> tuple[str, dict]:
        """The user said something else while a dish waits for an answer.

        Returns a complete reply, or nothing if the message is handled as usual.
        """
        state = self.state
        waiting = self.open_dish()
        dish = dishes[waiting[0]]
        if any(not allowed(profile, dishes[key]) for key, _, _ in state.asking):
            left = self.leave()
            warning = clash(cart, profile)
            return f"{left} {warning or say('which_dish')}", cart
        looks = re.search(r"\b(?:show|suggest|find|recommend|options)\b", text)
        if not looks and not understand(intent.query).parts and not intent.items:
            level = taste.level(text, taste.kind(dish))
            if not level and taste.kind(dish) == "spicy":
                level = "less" if intent.max_spice is not None else ""
                level = level or ("extra" if intent.min_spice else "")
            if level:
                return await self.tasted(level), cart
        about = not intent.target or (
            intent.target.upper() == dish["id"] or named(intent.target, dish["name"])
        )
        if (
            intent.action == "clarify"
            and intent.question not in {WHICH_ALLERGEN, WHICH_BUDGET}
            and not intent.missing_dish
        ):
            return self.ask(state.asking), cart
        if intent.action == "remove" and about:
            state.asking = []
            return say("taste_dropped"), cart
        if intent.action == "set" and about and intent.quantity:
            quantity = intent.quantity + (waiting[1] if intent.more else 0)
            return self.ask(
                [
                    [key, quantity if key == dish["id"] else old, how]
                    for key, old, how in state.asking
                ]
            ), cart
        if intent.action == "swap" and about:
            state.asking = []
            intent.action, intent.target = "add", ""
        elif intent.action == "preview":
            return await self.preview(await self.add_asked()), cart
        elif intent.action == "add":
            if intent.query.lower() in {dish["id"].lower(), dish["name"].lower()}:
                return self.ask(state.asking), cart
            return "", await self.add_asked()  # They want both.
        return "", cart

    async def spoken_yes(self, handle: str) -> str:
        """Why a spoken yes is not enough here, or nothing if it is."""
        cart = await self.call("view_cart")
        heard = self.state.read_out == handle
        if heard and cart["total"] <= VOICE_LIMIT:
            return ""
        self.emit(type="cart", cart=cart)
        question = await self.preview(cart)
        if cart["total"] > VOICE_LIMIT:
            return say("voice_tap", total=f"{cart['total']:,}")
        return question

    async def unread(self, intent: Intent, cart: dict) -> str:
        """No model answered, and the local rules only read English and Hindi.

        An allergy or diet named in the user's own words is still saved, so the next
        message cannot add that food.
        """
        if intent.question == WHICH_ALLERGEN:
            self.state.waiting = True
            return say("which_allergen")
        if not intent.allergens and not intent.diet:
            return say("try_again")
        rules = Intent(action="clarify", allergens=intent.allergens, diet=intent.diet)
        _, profile, self.saved_budget = await self.save(rules, "")
        kept = f"{say('try_again')} {say('edit_rules_kept')}"
        return f"{kept} {clash(cart, profile)}".strip()

    async def respond(
        self, text: str, outdoors: bool = False, written: str = "en", raw: str = ""
    ) -> str:
        state = self.state
        foreign = written not in ("", "en", "hi")
        cart = await self.call("view_cart")
        self.emit(type="cart", cart=cart)
        if text == "reset preferences":
            await self.save(None, text)
            state.options = []
            state.waiting = False
            return say("filters_cleared")
        if asks_eta(text):
            return await self.arrival(text, cart)
        if question := allergen_question(text):
            return allergen_answer(question, self.in_view(cart))
        choice = re.fullmatch(
            r"(?:add |get |order |choose )?(?:the )?(?:option )?(first|second|third|[123])(?: one)?",
            text,
        )
        meal = (
            meal_now() if text in {"suggest for now", "what should i eat now"} else None
        )
        if meal or text in {"suggest for the weather", "suggest for this weather"}:
            intent = Intent(action="search")
        elif choice and state.options:
            index = {"first": 1, "second": 2, "third": 3}.get(choice[1]) or int(
                choice[1]
            )
            if index > len(state.options):
                return say("which_listed")
            intent = Intent(
                action="swap" if state.option_swap else "add",
                target=state.option_swap,
                quantity=state.option_quantity,
                query=state.options[index - 1],
            )
        else:
            context = json.dumps(
                {
                    "cart": [l["name"] for l in cart["lines"]],
                    "awaiting_dish": state.waiting,
                }
            )
            intent = await parse(text, context)
            protect(intent, raw, written, "" if foreign else text)
            if outdoors and intent.action in {"add", "search", "clarify"}:
                intent.query = weather.food_only(intent.query)
                # An unverified allergy still needs an answer before any search.
                if not intent.query and not intent.question.startswith("Which listed"):
                    intent.action = "search"
        if intent.mode != "local":
            self.emit(
                type="usage",
                mode=intent.mode,
                model=intent.model,
                cost_usd=intent.cost_usd,
                input_tokens=intent.input_tokens,
                output_tokens=intent.output_tokens,
            )
        if foreign:
            if intent.mode != "gemini":
                return await self.unread(intent, cart)
            # The translation may steer a search or an edit. It never confirms one.
            text = intent.english.casefold().rstrip("!.? ") or text
        limits, profile, self.saved_budget = await self.save(intent, text)
        if foreign and intent.question != WHICH_ALLERGEN:
            # Saved first, because the same message may name an allergy.
            reply = ""
            if asks_eta(text):
                reply = await self.arrival(text, cart)
            elif question := allergen_question(text):
                reply = allergen_answer(question, self.in_view(cart))
            if reply:
                return f"{reply} {clash(cart, profile)}".strip()
        if intent.new_budget is not None:
            return self.budget_changed(intent.new_budget, profile, cart)
        if intent.new_eta is not None:
            return say("time_set", eta=intent.new_eta)
        left = ""
        if state.asking:
            reply, cart = await self.meanwhile(intent, text, cart, profile)
            if reply:
                return reply
            if state.asking and (meal or intent.action in {"search", "usual"}):
                left = self.leave() + "\n"
        action = intent.action
        warning = clash(cart, profile)
        browsing = intent.query or re.search(
            r"\b(?:show|suggest|find|recommend|options)\b", text
        )
        if warning and (
            action in {"clarify", "preview", "add"}
            or (action == "search" and not browsing)
        ):
            state.waiting = False
            return warning
        if action == "clarify":
            if intent.question == WHICH_BUDGET:
                return say("which_budget")
            state.waiting = True
            if intent.question == WHICH_ALLERGEN:
                return say("which_allergen")
            if intent.missing_dish:
                return say("unknown_added_nothing", dish=intent.missing_dish)
            return say("which_dish")
        if action == "cart":
            return f"{describe(cart)}\n{warning}".strip()
        if action == "preview":
            return await self.preview(cart)
        if intent.items:
            state.waiting = False
            return await self.add_several(intent, cart, profile, limits)
        if intent.more:
            # Without this dish in the cart, "one more dosa" is a normal request.
            lines = [
                l
                for l in cart["lines"]
                if not intent.target or named(intent.target, l["name"])
            ]
            if intent.target and not lines:
                intent = Intent(
                    action="add", query=intent.target, quantity=intent.quantity
                )
                action = "add"
            elif len(lines) == 1:
                intent.target = lines[0]["dish_id"]
        if action in ("track", "cancel"):
            if not state.order_id and action == "track":
                state.order_id = await self.recall(False) or ""
            if not state.order_id:
                return say("no_order")
            # A translation of the user's words is not enough to cancel an order.
            if action == "cancel" and (
                foreign
                or text not in {"cancel order", "cancel my order", "cancel the order"}
            ):
                return say("cancel_this")
            order = await self.call(action + "_order", order_id=state.order_id)
            self.emit(type="order", order=order)
            self.emit(type="cart", cart=cart)
            return order_status(order)
        if action == "usual":
            dish = await self.recall(True)
            if not dish:
                return say("no_usual")
            intent = Intent(
                action="add"
                if text in {"order my usual", "add my usual"}
                else "search",
                query=dish,
            )
        if action in ("set", "remove", "swap"):
            if (
                action == "swap"
                and not (choice and state.options)
                and not re.search(r"\b(swap|replace|change|instead|badal)\w*", text)
            ):
                return say("which_replace")
            if (
                action == "set"
                and not intent.more
                and not re.search(
                    r"\b(set|make|change|increase|decrease|portion|quantity|just|only|karo|kar)\w*",
                    text,
                )
            ):
                return say("how_many_set")
            old = target(cart, intent.target)
            if action != "swap":
                qty = 0 if action == "remove" else intent.quantity
                if qty and intent.more:
                    qty += old["quantity"]
                if (
                    qty is None
                    or qty < 0
                    or (qty == 0 and action == "set" and "0" not in text)
                ):
                    return say("how_many")
                if action == "remove" and not re.search(
                    r"\b(remove|delete|hata|nikal)\w*", text
                ):
                    return say("which_remove")
                total = cart["total"] + old["unit_price"] * (
                    (qty or 0) - old["quantity"]
                )
                if qty and total > profile.budget:
                    return say("over_budget", budget=profile.budget) + self.way_out(
                        limits, profile, total
                    )
                updated = await self.call(
                    "add_to_cart",
                    dish_id=old["dish_id"],
                    quantity=qty,
                    replace=True,
                    expected=cart["quantities"],
                )
                self.emit(type="cart", cart=updated)
                return await self.preview(updated)
        if (
            state.waiting
            and action == "search"
            and understand(intent.query).parts  # "Spicy" alone names no dish to add.
            and not re.search(r"show|suggest|find", text)
        ):
            intent.action = "add"
        state.waiting = False
        climate = None
        if outdoors and intent.action == "search":
            climate = await weather.current(profile.city)
        if warning and intent.action == "add":
            return warning
        reply = await self.select(intent, cart, profile, limits, text, meal, climate)
        if outdoors and not climate and state.options and intent.action == "search":
            reply = f"{say('no_weather')}\n{reply}"
        reply = f"{warning}\n{reply}" if warning and action == "search" else reply
        return left + reply

    def in_view(self, cart: dict) -> list[str]:
        """The dishes a question such as "does it have nuts?" can be about."""
        waiting = [key for key, _, _ in self.state.asking]
        return [l["dish_id"] for l in cart["lines"]] + self.state.options + waiting

    def way_out(self, limits: Limits, profile: Profile, need: int) -> str:
        """How to lift a chat limit, but only if the saved profile would allow it."""
        if limits.budget != profile.budget or not (
            profile.budget < need <= self.saved_budget
        ):
            return ""
        return " " + say("limit_hint", budget=limits.budget, need=need)

    def budget_changed(self, wanted: int, profile: Profile, cart: dict) -> str:
        if profile.budget < wanted:
            return say("budget_profile_cap", budget=profile.budget)
        reply = say("budget_set", budget=wanted)
        if cart["total"] > wanted:
            reply += " " + say("budget_cart_over", total=cart["total"])
        if not cart["lines"]:
            self.state.waiting = True
            reply += " " + say("which_dish")
        return reply

    async def arrival(self, text: str, cart: dict) -> str:
        """Delivery time: the placed order if that is meant, else the current cart."""
        state = self.state
        order_id = state.order_id or await self.recall(False) or ""
        if order_id and ("order" in text or not cart["lines"]):
            order = await self.call("track_order", order_id=order_id)
            finished = order["status"] in {"DELIVERED", "CANCELLED"}
            if not finished or not cart["lines"]:
                state.order_id = order_id
                self.emit(type="order", order=order)
                self.emit(type="cart", cart=cart)
                if finished:
                    return order_status(order)
                return order_status(order, order["eta_minutes"])
        if cart["lines"]:
            return say("cart_eta", eta=cart["eta_minutes"])
        return say("cart_empty_eta")

    async def add_several(
        self, i: Intent, cart: dict, profile: Profile, limits: Limits
    ) -> str:
        """Add every requested dish from one restaurant, or change nothing."""
        here = cart["restaurant_id"]
        room = profile.budget - cart["total"]

        def choices(menu: dict, name: str) -> list[dict]:
            query = filters(i, name)
            rank = relevance(name)
            return sorted(
                (
                    d
                    for d in menu["dishes"]
                    if rank(d["name"], "", "") is not None
                    and fits_diet(query, d)
                    and query.min_spice <= d["spice_level"] <= query.max_spice
                    and (limits.eta is None or d["eta_minutes"] <= limits.eta)
                ),
                key=lambda d: (
                    rank(d["name"], "", "") != 0,  # exact dish first
                    -d["rating"],
                    d["price"],
                    d["id"],
                ),
            )

        # Best rating at each restaurant that has the dish, for each dish.
        offers: list[dict[str, float]] = []
        menus = [await self.call("get_menu", restaurant_id=here)] if here else []
        for _, name in i.items:
            if not here:
                query = filters(i, name)
                menus = await self.call(
                    "search_restaurants",
                    query=name,
                    min_spice=query.min_spice,
                    max_spice=query.max_spice,
                    max_eta_minutes=limits.eta,
                    max_price=profile.budget,
                )
            found = {
                m["restaurant_id"]: best[0]["rating"]
                for m in menus
                if (not i.restaurant or m["name"].casefold() == i.restaurant.casefold())
                and (best := choices(m, name))
            }
            if not found:
                key = "several_missing_here" if here else "several_missing"
                return say(key, dish=name, budget=profile.budget)
            offers.append(found)
        shared = set.intersection(*(set(found) for found in offers))
        lowest = 0
        for rid in sorted(shared, key=lambda r: (-sum(o[r] for o in offers), r)):
            menu = menus[0] if here else await self.call("get_menu", restaurant_id=rid)
            options = [choices(menu, name)[:6] for _, name in i.items]
            # Lists are in order of preference, so the first basket that fits is best.
            for basket in sorted(
                product(*(enumerate(o) for o in options)),
                key=lambda b: sum(position for position, _ in b),
            ):
                picked = [d for _, d in basket]
                if len({d["id"] for d in picked}) < len(picked):
                    continue  # "Dosa and masala dosa" asks for two different dishes.
                cost = sum(
                    n * d["price"] for (n, _), d in zip(i.items, picked, strict=True)
                )
                if cost > room:
                    lowest = min(lowest or cost, cost)
                    continue
                asking = [
                    [
                        d["id"],
                        n,
                        None if self.wants_taste(d, cart, filters(i, name)) else "",
                    ]
                    for (n, name), d in zip(i.items, picked, strict=True)
                ]
                if any(how is None for _, _, how in asking):
                    return self.ask(asking)
                names = [filters(i, name) for _, name in i.items]
                pairs = list(zip(picked, names, strict=True))
                seasoned = await self.by_profile(pairs, cart)
                for (quantity, _), dish in zip(i.items, picked, strict=True):
                    cart = await self.call(
                        "add_to_cart",
                        dish_id=dish["id"],
                        quantity=quantity,
                        expected=cart["quantities"],
                    )
                    self.emit(type="cart", cart=cart)
                self.added([d["id"] for d in picked], seasoned)
                self.state.options = []
                return await self.preview(cart)
        if lowest:
            total = cart["total"] + lowest
            return say(
                "several_over", total=total, budget=profile.budget
            ) + self.way_out(limits, profile, total)
        return say("several_none")

    def no_match(
        self,
        i: Intent,
        profile: Profile,
        limits: Limits,
        query: Query,
        key: str,
        here: str | None,
        swap_id: str,
        quantity: int,
        spent: int,
        cart_eta: int,
    ) -> tuple[str, list[tuple[dict, str]]]:
        """Check the unfiltered catalogue because menus hide unsafe and costly dishes."""
        none = say("no_match", budget=profile.budget)
        missing = f"{none} {say('which_other')}"
        # A milder swap from level zero has no possible spice level.
        if not query.valid and not (swap_id and query.max_spice < 0):
            if re.fullmatch(r"[a-z]+(?: [a-z]+){0,3}", query.unknown):
                return say("unknown_dish", dish=query.unknown), []
            return missing, []
        food = base(dishes[key]["name"]) if key else " and ".join(query.parts)
        words = set(food.split()) - {"and", "veg", "non", "jain"}
        dish = food or say("a_dish")
        rank = relevance(food)
        sold = safe = False
        listed: list[dict] = []  # Every dish of this name, in any city.
        related = []
        spice = []
        time = []
        price = []
        for d in dishes.values():
            r = restaurants[d["restaurant_id"]]
            match = (
                d["id"] == key
                if key
                else rank(d["name"], r["name"], r["cuisine"]) is not None
            )
            if match and food:
                listed.append(d)
            if (
                not r["is_open"]
                or r["city"] != profile.city
                or (here and r["id"] != here)
                or d["id"] == swap_id
            ):
                continue
            sold |= match
            if not allowed(profile, d) or not fits_diet(query, d):
                continue
            safe |= match
            if r["rating"] < (i.min_rating or 0) or (
                not match and not words.intersection(base(d["name"]).split())
            ):
                continue
            eta = d["prep_minutes"] + travel(r, profile)
            pair = ({**d, "eta_minutes": eta}, r["name"])
            hot = query.min_spice <= d["spice_level"] <= query.max_spice
            quick = limits.eta is None or max(cart_eta, eta) <= limits.eta
            affordable = spent + quantity * d["price"] <= profile.budget
            if not match:
                if hot and quick and affordable:
                    related.append(pair)
            elif quick and affordable and not hot:
                spice.append(pair)
            elif hot and affordable and not quick:
                time.append(pair)
            elif hot and quick and not affordable:
                price.append(pair)

        # Say so even when the dish isn't sold here, or the user may look elsewhere.
        why = ""
        unsafe = set(profile.allergens).intersection(*(d["allergens"] for d in listed))
        if listed and unsafe:
            names = listing([label(a) for a in sorted(unsafe)])
            why = " " + say("lists_allergen", allergens=names)
        if not sold:
            if here:
                reason = say(
                    "not_on_menu" if i.restaurant else "not_on_cart_menu",
                    dish=dish.title(),
                    restaurant=restaurants[here]["name"],
                )
            else:
                reason = say("not_sold", dish=dish.title(), city=profile.city)
            reason += why
            anyone = profile.model_copy(update={"allergens": []})
            if listed and not any(allowed(anyone, d) for d in listed):
                reason += " " + say("diet_conflict")
            if not related:
                return f"{reason} {missing}", []
            if quantity > 1:
                reason += " " + none
            return reason, related
        if not safe:
            return say("unsafe", dish=dish.title()) + why, related
        if spice:
            return say("not_spicy" if query.min_spice else "not_mild", dish=dish), spice
        if time:
            need = max(cart_eta, min(d["eta_minutes"] for d, _ in time))
            return say("too_slow", dish=dish, need=need, eta=limits.eta), time
        if price:
            lowest = min(d["price"] for d, _ in price)
            need = spent + quantity * lowest
            total = "" if quantity == 1 and not spent else "_total"
            facts = {"dish": dish, "quantity": quantity, "need": need}
            if need > self.saved_budget:
                reason = say(
                    f"too_costly_profile{total}", **facts, budget=self.saved_budget
                )
                if spent + lowest <= profile.budget:
                    reason += " " + say(
                        "too_many_portions", quantity=quantity, budget=profile.budget
                    )
                return reason, []
            return (
                say(f"too_costly{total}", **facts, budget=profile.budget)
                + self.way_out(limits, profile, need),
                [
                    (d, r)
                    for d, r in price
                    if spent + quantity * d["price"] <= self.saved_budget
                ],
            )
        return say("nothing_fits"), []

    async def select(
        self,
        i: Intent,
        cart: dict,
        profile: Profile,
        limits: Limits,
        text: str,
        meal: str | None = None,
        climate: tuple[str, float] | None = None,
    ) -> str:
        swap = target(cart, i.target) if i.action == "swap" else None
        quantity = (
            i.quantity if i.quantity is not None else (swap["quantity"] if swap else 1)
        )
        if quantity < 1:
            return say("how_many")
        query = i.query.strip().lower()
        key = query.upper() if re.fullmatch(r"d\d{4}", query) else ""
        if (
            "shellfish" in profile.allergens
            and re.search(r"\b(prawn|shrimp|crab)", text)
            and "prawn" not in query
        ):
            return say("no_shellfish")
        spent = cart["total"] - (swap["subtotal"] if swap else 0)
        swap_id = swap["dish_id"] if swap else ""
        here = cart["restaurant_id"]
        cart_eta = cart["eta_minutes"]
        if swap:
            prep = [
                dishes[line["dish_id"]]["prep_minutes"]
                for line in cart["lines"]
                if line["dish_id"] != swap_id
            ]
            cart_eta = max(prep) + travel(restaurants[here], profile) if prep else 0
        parsed = filters(i, "" if key else query)
        rating = i.min_rating or 0
        if key and key not in dishes:
            return say("unknown_id")
        if i.restaurant:
            # Search omits restaurants when every dish is filtered out.
            places = (
                [restaurants[here]]
                if here
                else await self.call("search_restaurants", query=i.restaurant)
            )
            exact = next(
                (r for r in places if r["name"].casefold() == i.restaurant.casefold()),
                None,
            )
            if not exact and not here:
                exact = next(
                    (
                        r
                        for r in restaurants.values()
                        if r["is_open"]
                        and r["city"] == profile.city
                        and r["name"].casefold() == i.restaurant.casefold()
                    ),
                    None,
                )
            here = (exact.get("restaurant_id") or exact["id"]) if exact else None
            if not here:
                return say("unknown_restaurant")
        if here or key:
            menus = [
                await self.call(
                    "get_menu", restaurant_id=here or dishes[key]["restaurant_id"]
                )
            ]
        else:
            menus = await self.call(
                "search_restaurants",
                query=query,
                min_spice=i.min_spice or 0,
                max_spice=5 if i.max_spice is None else i.max_spice,
                min_rating=rating,
                max_eta_minutes=limits.eta,
                max_price=max(0, (profile.budget - spent) // quantity),
            )
        if swap and re.search(r"less spicy|milder|mild|kam teekha", text):
            previous = next(
                (d for d in menus[0]["dishes"] if d["id"] == swap["dish_id"]), None
            )
            if not previous:
                return say("unknown_spice")
            parsed = replace(
                parsed,
                min_spice=0,
                max_spice=min(parsed.max_spice, previous["spice_level"] - 1),
            )
        candidates = []
        rank = relevance("" if key else query)
        for menu in menus:
            for d in menu["dishes"]:
                if key and d["id"] != key or swap and d["id"] == swap["dish_id"]:
                    continue
                if rank(d["name"], menu["name"], menu["cuisine"]) is None:
                    continue
                if (
                    not parsed.min_spice <= d["spice_level"] <= parsed.max_spice
                    or not fits_diet(parsed, d)
                    or menu["rating"] < rating
                ):
                    continue
                if (
                    limits.eta is not None
                    and max(cart_eta, d["eta_minutes"]) > limits.eta
                ):
                    continue
                if spent + quantity * d["price"] > profile.budget:
                    continue
                candidates.append((d, menu["name"]))
        reason = ""
        if not candidates:
            reason, candidates = self.no_match(
                i,
                profile,
                limits,
                parsed,
                key,
                here,
                swap_id,
                quantity,
                spent,
                cart_eta,
            )
            if not candidates:
                self.state.options = []
                if reason.endswith(("?", "？", "؟")):
                    return reason
                return f"{reason} {say('which_other')}"
        candidates.sort(
            key=lambda pair: (
                rank(pair[0]["name"], pair[1], "") != 0,  # exact dish first
                *self.likes.order(
                    cuisine_of(pair[0]),
                    pair[0]["rating"],
                    pair[0]["price"],
                    pair[0]["eta_minutes"],
                ),
                pair[0]["id"],
            )
        )
        if meal:
            candidates = rank_for_meal(candidates, meal)
        if climate:
            candidates = rank_for_weather(candidates, climate[0])
        if i.action == "search" or reason:
            if len(parsed.parts) > 1 and not reason:
                # Reserve a spot for each dish across restaurants, too.
                first = []
                for part in parsed.parts:
                    matches = part_rank(part)
                    for d, name in candidates:
                        if matches(d["name"], name, cuisine_of(d)) is None:
                            continue
                        if (d, name) not in first:
                            first.append((d, name))
                        break
                candidates = first + [pair for pair in candidates if pair not in first]
            self.state.options = [d["id"] for d, _ in candidates[:3]]
            self.state.option_quantity = quantity
            self.state.option_swap = swap_id
            self.emit(
                type="close_options" if reason else "options",
                **({"reason": reason} if reason else {}),
                dishes=[
                    {"id": d["id"], "eta_minutes": d["eta_minutes"]}
                    for d, _ in candidates[:3]
                ],
            )
            if self.cards:
                self.emit(
                    type="cards",
                    swap=bool(swap_id),
                    quantity=quantity,
                    dishes=[
                        {
                            "id": d["id"],
                            "name": d["name"],
                            "restaurant": r,
                            "price": d["price"],
                            "eta_minutes": d["eta_minutes"],
                            "spice_level": d["spice_level"],
                            "diet": d["veg_type"],
                        }
                        | (
                            {"favourite": True}
                            if cuisine_of(d) in self.likes.cuisines
                            else {}
                        )
                        for d, r in candidates[:3]
                    ],
                )
            return (
                (reason + "\n" if reason else "")
                + (say("meal_picks", meal=say(f"meal_{meal}")) + "\n" if meal else "")
                + (forecast(profile.city, *climate) if climate else "")
                + "\n".join(
                    say(
                        "option",
                        n=n,
                        dish=d["name"],
                        restaurant=r,
                        price=d["price"],
                        eta=d["eta_minutes"],
                        spice=d["spice_level"],
                    )
                    for n, (d, r) in enumerate(candidates[:3], 1)
                )
                + "\n"
                + say("which_option")
            )
        selected = candidates[0][0]
        if not swap and self.wants_taste(selected, cart, parsed):
            return self.ask([[selected["id"], quantity, None]])
        seasoned = await self.by_profile([(selected, parsed)], cart)
        updated = await self.call(
            "add_to_cart",
            dish_id=selected["id"],
            quantity=quantity,
            swap_out=swap["dish_id"] if swap else None,
            expected=cart["quantities"],
        )
        self.emit(type="cart", cart=updated)
        self.added([selected["id"]], seasoned)
        self.state.options = []
        return await self.preview(updated)
