"""Genie decides what to ask. All commerce actions go through the MCP client."""

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from itertools import product
from time import monotonic

from app.genie import weather
from app.genie.daypart import meal_now, rank_for_meal
from app.genie.devanagari import romanize
from app.genie.hinglish import CLARIFY, affirms, normalize
from app.genie.intent import (
    AMBIGUOUS,
    HINDI_YES,
    NO,
    WHICH_ALLERGEN,
    WHICH_BUDGET,
    YES,
    parse,
)
from app.genie.limits import Limits
from app.genie.phrases import (
    LABELS,
    AllergenQuestion,
    allergen_question,
    asks_eta,
    listing,
)
from app.genie.planner import Intent
from app.genie.replies import in_hinglish
from app.genie.weather_rank import COOL, HOT, RAIN, rank_for_weather
from app.mcp.contracts import Cart, Profile
from app.services.catalogue import allowed, dishes, restaurants, travel
from app.services.errors import CommerceError
from app.services.match import Query, base, named, part_rank, relevance, understand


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


def describe(cart: dict) -> str:
    lines = ", ".join(f"{line['quantity']} × {line['name']}" for line in cart["lines"])
    return (
        f"{lines} · ₹{cart['total']} · {cart['eta_minutes']} min"
        if lines
        else "Your cart is empty."
    )


def forecast(city: str, condition: str, temperature: float) -> str:
    note = {
        RAIN: "raining. Warm snacks and comfort food first",
        HOT: "hot. Lighter and cooler dishes first",
        COOL: "cool. Warm, rich dishes first",
    }.get(condition, "mild. Top-rated dishes first")
    return f"{city} is {temperature:.0f}°C and {note} (Open-Meteo)\n"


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


def order_status(order: dict) -> str:
    return "Order status — " + order["status"].lower().replace("_", " ") + "."


def clash(cart: dict, profile: Profile) -> str:
    """Name the dishes in the cart that a new allergy or diet rules out."""
    found = []
    for line in cart["lines"]:
        dish = dishes[line["dish_id"]]
        if allowed(profile, dish):
            continue
        labels = sorted(set(dish["allergens"]) & set(profile.allergens))
        reason = (
            f"lists {listing([LABELS[key] for key in labels])}"
            if labels
            else f"doesn’t fit a {profile.diet} diet"
        )
        found.append((line["name"], reason))
    if not found:
        return ""
    return (
        "Heads up: "
        + listing([f"{name} in your cart {reason}" for name, reason in found])
        + f". I can’t check out with that. Say “remove {found[0][0]}” to take it out."
    )


def allergen_answer(question: AllergenQuestion, ids: list[str]) -> str:
    """Report what the menu labels say, and what they cannot say."""
    if question.subject:
        ids = [key for key in ids if named(question.subject, dishes[key]["name"])]
        if not ids:
            return (
                f"That depends on the restaurant. Say “show {question.subject}”, "
                "then ask me about the options."
            )
    if not ids:
        return "Your cart is empty. Which dish should I check?"
    if not question.checkable:
        labels = listing(sorted(LABELS.values()))
        return f"The menu only labels {labels}, so I can’t check that ingredient."
    several = len({dishes[key]["restaurant_id"] for key in ids}) > 1
    groups: dict[tuple[str, ...], list[str]] = {}
    for key in dict.fromkeys(ids):
        dish = dishes[key]
        name = dish["name"]
        if several:
            name += f" from {restaurants[dish['restaurant_id']]['name']}"
        asked = question.asked or list(LABELS)
        hits = tuple(LABELS[a] for a in sorted(asked) if a in dish["allergens"])
        if name not in groups.setdefault(hits, []):
            groups[hits].append(name)
    clear = groups.pop((), [])
    parts = [
        f"The menu lists {listing(list(hits))} in {listing(names)}."
        for hits, names in groups.items()
    ]
    if clear:
        missing = [LABELS[a] for a in sorted(question.asked)]
        parts.append(
            f"The menu doesn’t list {listing(missing, 'or') or 'any allergens'} "
            f"in {listing(clear)}. It can’t rule out traces, so ask the restaurant "
            "if your allergy is serious."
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
    ):
        self.state = state
        self.call = call
        self.emit = emit
        self.save = save
        self.recall = recall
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
        ask = (
            "This is above ₹2,000. Please say yes again to place it."
            if again
            else "Say yes to confirm or no to keep editing."
        )
        return f"{describe(cart)}. {ask}"

    async def preview(self, cart: dict) -> str:
        if not cart["lines"]:
            return "Your cart is empty. Which dish would you like?"
        p = await self.call("preview_order")
        if cart["quantities"] != p["quantities"]:
            raise CommerceError("Your cart changed. Please preview it again.")
        return self.show(p)

    async def turn(self, text: str, handle: str | None) -> str:
        state = self.state
        pending, state.pending = state.pending, None
        raw = text.strip().casefold()
        text = raw.rstrip("!.? ").strip()
        # "Yes, please" and "yes please" are the same words.
        answer = re.sub(r"[\s,]+", " ", text)
        if answer in YES and "?" in raw:
            return "No order placed. Please preview again when you’re ready to confirm."
        if answer in YES:
            if not pending or handle != pending[0] or monotonic() >= pending[2]:
                return "I need a fresh preview before checkout. Please choose Preview order."
            order = await self.call("place_order", confirmation_id=pending[1])
            if "order_id" not in order:
                return self.show(order, again=True)
            state.order_id = order["order_id"]
            state.options = []
            self.emit(type="order", order=order)
            reply = f"Order placed for ₹{order['total']}. Ask me to track your order."
            return in_hinglish(reply) if answer in HINDI_YES else reply
        if text in NO:
            state.waiting = False
            if not pending and state.order_id:
                if text == "cancel":
                    return "To cancel your last order, type “cancel my order”."
                return "No changes made to your existing order."
            return "No order placed. Your cart is unchanged."
        # Only the original message above can grant consent.
        normalized = normalize(romanize(text))
        # "do kar do" uses the same words but is an edit, so a rewrite wins.
        if pending and affirms(text) and normalized in {text, CLARIFY}:
            # Close to a yes, but not clear enough to spend money. Show it again.
            cart = await self.call("view_cart")
            self.emit(type="cart", cart=cart)
            reply = await self.preview(cart)
            return in_hinglish(reply) if normalized != text else reply
        if normalized != text and normalized in YES | {
            "cancel order",
            "cancel my order",
            "cancel the order",
            "reset preferences",
        }:
            return "Which action did you mean? Your cart is unchanged."
        reply = await self.respond(normalized, weather.mentioned(romanize(text)))
        return in_hinglish(reply) if normalized != text else reply

    async def respond(self, text: str, outdoors: bool = False) -> str:
        state = self.state
        cart = await self.call("view_cart")
        self.emit(type="cart", cart=cart)
        if text == "reset preferences":
            await self.save(None, text)
            state.options = []
            state.waiting = False
            return "Chat filters cleared. Your saved profile still applies."
        if asks_eta(text):
            return await self.arrival(text, cart)
        if question := allergen_question(text):
            ids = [l["dish_id"] for l in cart["lines"]] + state.options
            return allergen_answer(question, ids)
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
                return "Which of the listed options should I add?"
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
        limits, profile, self.saved_budget = await self.save(intent, text)
        if intent.new_budget is not None:
            return self.budget_changed(intent.new_budget, profile, cart)
        if intent.new_eta is not None:
            return f"Your time limit for this chat is now {intent.new_eta} minutes."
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
                return intent.question
            state.waiting = True
            if intent.question == WHICH_ALLERGEN:
                return intent.question
            if intent.missing_dish:
                return (
                    f"I couldn’t find {intent.missing_dish} on any menu, so I added "
                    "nothing. Which dish would you like instead?"
                )
            return AMBIGUOUS
        if action == "cart":
            return f"{describe(cart)}. {warning}" if warning else describe(cart)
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
                return "There’s no order in this chat to track or cancel."
            if action == "cancel" and text not in {
                "cancel order",
                "cancel my order",
                "cancel the order",
            }:
                return "To cancel this order, type “cancel my order”."
            order = await self.call(action + "_order", order_id=state.order_id)
            self.emit(type="order", order=order)
            self.emit(type="cart", cart=cart)
            return order_status(order)
        if action == "usual":
            dish = await self.recall(True)
            if not dish:
                return (
                    "I don’t have a past order to use yet. Which dish would you like?"
                )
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
                return "Which dish should I replace?"
            if (
                action == "set"
                and not intent.more
                and not re.search(
                    r"\b(set|make|change|increase|decrease|portion|quantity|just|only|karo|kar)\w*",
                    text,
                )
            ):
                return "How many portions should I set?"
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
                    return "How many portions would you like?"
                if action == "remove" and not re.search(
                    r"\b(remove|delete|hata|nikal)\w*", text
                ):
                    return "Which item should I remove?"
                total = cart["total"] + old["unit_price"] * (
                    (qty or 0) - old["quantity"]
                )
                if qty and total > profile.budget:
                    return (
                        f"That exceeds your ₹{profile.budget} budget. Would you like fewer portions?"
                        + self.way_out(limits, profile, total)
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
            reply = (
                f"I couldn’t check the weather, so these are top-rated picks.\n{reply}"
            )
        return f"{warning}\n{reply}" if warning and action == "search" else reply

    def way_out(self, limits: Limits, profile: Profile, need: int) -> str:
        """How to lift a chat limit, but only if the saved profile would allow it."""
        if limits.budget != profile.budget or not (
            profile.budget < need <= self.saved_budget
        ):
            return ""
        return (
            f" You set a ₹{limits.budget} limit in this chat. "
            f"Say “raise my budget to ₹{need}” to change it."
        )

    def budget_changed(self, wanted: int, profile: Profile, cart: dict) -> str:
        if profile.budget < wanted:
            return (
                f"Your saved profile budget is ₹{profile.budget}, so I can’t go above "
                "that in chat. You can change it in your profile."
            )
        reply = f"Your budget for this chat is now ₹{wanted}."
        if cart["total"] > wanted:
            reply += f" Your cart is ₹{cart['total']}, so it needs a smaller order before checkout."
        if not cart["lines"]:
            self.state.waiting = True
            reply += f" {AMBIGUOUS}"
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
                return f"{order_status(order)} The estimate at checkout was {order['eta_minutes']} min."
        if cart["lines"]:
            return f"About {cart['eta_minutes']} min after you order. Say “checkout” when you’re ready."
        return "Your cart is empty, so there’s no delivery time yet. Which dish would you like?"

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
                where = " at your cart’s restaurant" if here else ""
                return (
                    f"I couldn’t find {name}{where} within ₹{profile.budget} and your "
                    "restrictions, so I added nothing. Which dish would you like instead?"
                )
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
                for (quantity, _), dish in zip(i.items, picked, strict=True):
                    cart = await self.call(
                        "add_to_cart",
                        dish_id=dish["id"],
                        quantity=quantity,
                        expected=cart["quantities"],
                    )
                    self.emit(type="cart", cart=cart)
                self.state.options = []
                return await self.preview(cart)
        if lowest:
            total = cart["total"] + lowest
            return (
                f"That comes to at least ₹{total}, above your ₹{profile.budget} budget. "
                "Would you like fewer portions?" + self.way_out(limits, profile, total)
            )
        return (
            "Each order comes from one restaurant, and none that’s open has all of "
            "those within your limits. Which dish should I start with?"
        )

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
        missing = f"I couldn’t find a match within ₹{profile.budget} and your restrictions. Which other dish should I try?"
        # A milder swap from level zero has no possible spice level.
        if not query.valid and not (swap_id and query.max_spice < 0):
            if re.fullmatch(r"[a-z]+(?: [a-z]+){0,3}", query.unknown):
                return f"I couldn’t find {query.unknown} on any menu.", []
            return missing, []
        food = base(dishes[key]["name"]) if key else " and ".join(query.parts)
        words = set(food.split()) - {"and", "veg", "non", "jain"}
        label = food or "dish"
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
            names = listing([LABELS[a] for a in sorted(unsafe)])
            why = f" It lists {names}, which you avoid."
        if not sold:
            if here:
                where = f"on {restaurants[here]['name']}’s menu"
                if not i.restaurant:
                    where += ", where your cart is from"
            else:
                where = f"sold in {profile.city} right now"
            reason = f"{label.title()} isn’t {where}.{why}"
            anyone = profile.model_copy(update={"allergens": []})
            if listed and not any(allowed(anyone, d) for d in listed):
                reason += " It also conflicts with your diet."
            if not related:
                return f"{reason} {missing}", []
            if quantity > 1:
                reason += f" I couldn’t find a match within ₹{profile.budget} and your restrictions."
            return reason, related
        if not safe:
            reason = f"{label.title()} doesn’t fit your diet or allergy restrictions."
            return reason + why, related
        if spice:
            level = "spicy" if query.min_spice else "mild"
            return f"No {label} here is that {level}. These are the closest.", spice
        if time:
            need = max(cart_eta, min(d["eta_minutes"] for d, _ in time))
            return (
                (
                    f"The quickest {label} takes {need} min, over your {limits.eta} min limit. "
                    f"Say “allow {need} minutes” to change it."
                ),
                time,
            )
        if price:
            lowest = min(d["price"] for d, _ in price)
            need = spent + quantity * lowest
            subject = (
                label
                if quantity == 1 and not spent
                else f"total with {quantity} × {label}"
            )
            if need > self.saved_budget:
                reason = f"The cheapest {subject} is ₹{need}, over your saved profile budget of ₹{self.saved_budget}."
                if spent + lowest <= profile.budget:
                    return (
                        reason
                        + " "
                        + f"I can’t fit {quantity} portions into your ₹{profile.budget} budget with those filters. Would you like fewer?",
                        [],
                    )
                return reason, []
            return (
                f"The cheapest {subject} is ₹{need}, over your ₹{profile.budget} limit."
                + self.way_out(limits, profile, need),
                [
                    (d, r)
                    for d, r in price
                    if spent + quantity * d["price"] <= self.saved_budget
                ],
            )
        return (
            "Nothing fits all your limits together. Which one would you like to change?",
            [],
        )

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
            return "How many portions would you like?"
        query = i.query.strip().lower()
        key = query.upper() if re.fullmatch(r"d\d{4}", query) else ""
        if (
            "shellfish" in profile.allergens
            and re.search(r"\b(prawn|shrimp|crab)", text)
            and "prawn" not in query
        ):
            return "I can’t add shellfish with your allergy. Would you like a vegetarian alternative?"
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
            return "I couldn’t find that dish. Which dish do you mean?"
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
                return "I couldn’t find that exact restaurant. Which restaurant did you mean?"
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
                return "I can’t verify the original spice level. Which dish should replace it?"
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
                return (
                    reason
                    if reason.endswith("?")
                    else reason + " Which other dish should I try?"
                )
        candidates.sort(
            key=lambda pair: (
                rank(pair[0]["name"], pair[1], "") != 0,  # exact dish first
                -pair[0]["rating"],
                pair[0]["price"],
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
                        cuisine = restaurants[d["restaurant_id"]]["cuisine"]
                        if matches(d["name"], name, cuisine) is None:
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
            return (
                (reason + "\n" if reason else "")
                + (f"Your {meal} picks (IST)\n" if meal else "")
                + (forecast(profile.city, *climate) if climate else "")
                + "\n".join(
                    f"{n}. {d['name']} from {r} · ₹{d['price']} · {d['eta_minutes']} min · spice {d['spice_level']}/5"
                    for n, (d, r) in enumerate(candidates[:3], 1)
                )
                + "\nWhich option would you like?"
            )
        selected = candidates[0][0]
        updated = await self.call(
            "add_to_cart",
            dish_id=selected["id"],
            quantity=quantity,
            swap_out=swap["dish_id"] if swap else None,
            expected=cart["quantities"],
        )
        self.emit(type="cart", cart=updated)
        self.state.options = []
        return await self.preview(updated)
