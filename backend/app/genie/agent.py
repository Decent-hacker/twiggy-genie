"""Genie decides what to ask. All commerce actions go through the MCP client."""

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from time import monotonic

from app.genie import weather
from app.genie.daypart import meal_now, rank_for_meal
from app.genie.devanagari import romanize
from app.genie.hinglish import normalize
from app.genie.intent import AMBIGUOUS, NO, YES, parse
from app.genie.limits import Limits
from app.genie.planner import Intent
from app.genie.replies import in_hinglish
from app.genie.weather_rank import COOL, HOT, RAIN, rank_for_weather
from app.mcp.contracts import Cart, Profile
from app.services.errors import CommerceError
from app.services.match import relevance


@dataclass
class Conversation:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: tuple[str, str, float] | None = None
    options: list[str] = field(default_factory=list)
    order_id: str = ""
    touched: float = field(default_factory=monotonic)
    waiting: bool = False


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
    if len(lines) != 1:
        raise CommerceError(
            "Which dish should I change?"
            if cart["lines"]
            else "Which dish should I add first?"
        )
    return lines[0]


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
        if text in YES and "?" in raw:
            return "No order placed. Please preview again when you’re ready to confirm."
        if text in YES:
            if not pending or handle != pending[0] or monotonic() >= pending[2]:
                return "I need a fresh preview before checkout. Please choose Preview order."
            order = await self.call("place_order", confirmation_id=pending[1])
            if "order_id" not in order:
                return self.show(order, again=True)
            state.order_id = order["order_id"]
            state.options = []
            self.emit(type="order", order=order)
            reply = f"Order placed for ₹{order['total']}. Ask me to track your order."
            return in_hinglish(reply) if text in {"haan", "हाँ", "हां"} else reply
        if text in NO:
            state.waiting = False
            if not pending and state.order_id:
                if text == "cancel":
                    return "To cancel your last order, type “cancel my order”."
                return "No changes made to your existing order."
            return "No order placed. Your cart is unchanged."
        # Only the original message above can grant consent.
        normalized = normalize(romanize(text))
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
            intent = Intent(action="add", query=state.options[index - 1])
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
        limits, profile = await self.save(intent, text)
        action = intent.action
        if action == "clarify":
            state.waiting = True
            if intent.question == "Which listed allergen should I exclude?":
                return intent.question
            return AMBIGUOUS
        if action == "cart":
            return describe(cart)
        if action == "preview":
            return await self.preview(cart)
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
            return "Order status — " + order["status"].lower().replace("_", " ") + "."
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
            if action == "swap" and not re.search(
                r"\b(swap|replace|change|instead|badal)\w*", text
            ):
                return "Which dish should I replace?"
            if action == "set" and not re.search(
                r"\b(set|make|change|increase|decrease|portion|quantity|just|only|karo|kar)\w*",
                text,
            ):
                return "How many portions should I set?"
            old = target(cart, intent.target)
            if action != "swap":
                qty = 0 if action == "remove" else intent.quantity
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
                if (
                    qty
                    and old["unit_price"] * (qty - old["quantity"]) + cart["total"]
                    > profile.budget
                ):
                    return f"That exceeds your ₹{profile.budget} budget. Would you like fewer portions?"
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
            and intent.query
            and not re.search(r"show|suggest|find", text)
        ):
            intent.action = "add"
        state.waiting = False
        climate = None
        if outdoors and intent.action == "search":
            climate = await weather.current(profile.city)
        reply = await self.select(intent, cart, profile, limits, text, meal, climate)
        if outdoors and not climate and state.options and intent.action == "search":
            return (
                f"I couldn’t check the weather, so these are top-rated picks.\n{reply}"
            )
        return reply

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
        if "shellfish" in profile.allergens and re.search(
            r"\b(prawn|shrimp|crab)", text
        ):
            return "I can’t add shellfish with your allergy. Would you like a vegetarian alternative?"
        if "egg" in profile.allergens and re.search(r"\beggs?\b", query):
            return "That dish contains egg, which you avoid. Would you like an egg-free alternative?"
        if profile.diet in {"veg", "jain"} and re.search(
            r"\b(chicken|mutton|prawn|fish|egg)\b", query
        ):
            return "That conflicts with your diet. Would you like a vegetarian alternative?"
        room = profile.budget - cart["total"] + (swap["subtotal"] if swap else 0)
        minimum = i.min_spice or 0
        maximum = 5 if i.max_spice is None else i.max_spice
        rating = i.min_rating or 0
        if cart["restaurant_id"] or key or i.restaurant:
            if cart["restaurant_id"]:
                menus = [
                    await self.call("get_menu", restaurant_id=cart["restaurant_id"])
                ]
            elif key:
                from app.services.catalogue import dishes

                if key not in dishes:
                    return "I couldn’t find that dish. Which dish do you mean?"
                menus = [
                    await self.call(
                        "get_menu", restaurant_id=dishes[key]["restaurant_id"]
                    )
                ]
            else:
                menus = await self.call("search_restaurants", query=i.restaurant)
            if i.restaurant:
                menus = [
                    m for m in menus if m["name"].casefold() == i.restaurant.casefold()
                ]
                if not menus:
                    return "I couldn’t find that exact restaurant. Which restaurant did you mean?"
                menus = [
                    await self.call("get_menu", restaurant_id=menus[0]["restaurant_id"])
                ]
        else:
            menus = await self.call(
                "search_restaurants",
                query=query,
                min_spice=minimum,
                max_spice=maximum,
                min_rating=rating,
                max_eta_minutes=limits.eta,
                max_price=profile.budget,
            )
        if swap and re.search(r"less spicy|milder|mild|kam teekha", text):
            previous = next(
                (d for d in menus[0]["dishes"] if d["id"] == swap["dish_id"]), None
            )
            if not previous:
                return "I can’t verify the original spice level. Which dish should replace it?"
            maximum = min(maximum, previous["spice_level"] - 1)
            minimum = 0
        candidates = []
        rank = relevance("" if key else query)
        smaller_order_fits = False
        for menu in menus:
            for d in menu["dishes"]:
                if key and d["id"] != key or swap and d["id"] == swap["dish_id"]:
                    continue
                if rank(d["name"], menu["name"], menu["cuisine"]) is None:
                    continue
                if (
                    not minimum <= d["spice_level"] <= maximum
                    or menu["rating"] < rating
                ):
                    continue
                if limits.eta is not None and d["eta_minutes"] > limits.eta:
                    continue
                if quantity * d["price"] > room:
                    smaller_order_fits |= d["price"] <= room
                    continue
                candidates.append((d, menu["name"]))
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
        self.state.options = [d["id"] for d, _ in candidates[:3]]
        if not candidates:
            if smaller_order_fits:
                return f"I can’t fit {quantity} portions into your ₹{profile.budget} budget with those filters. Would you like fewer?"
            return f"I couldn’t find a match within ₹{profile.budget} and your restrictions. Which other dish should I try?"
        if i.action == "search":
            self.emit(
                type="options",
                dishes=[
                    {"id": d["id"], "eta_minutes": d["eta_minutes"]}
                    for d, _ in candidates[:3]
                ],
            )
            return (
                (f"Your {meal} picks (IST)\n" if meal else "")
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
