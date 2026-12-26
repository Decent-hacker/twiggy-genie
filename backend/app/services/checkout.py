from collections.abc import Sequence
from dataclasses import dataclass, field
from secrets import token_urlsafe
from time import time

from app.mcp.contracts import SECOND_YES, Cart, CartLine, Order, Preview, Profile
from app.services.catalogue import allowed, dishes, restaurants, travel
from app.services.errors import CommerceError, Unavailable
from app.services.simulator import STAGES, status_at


@dataclass
class Session:
    profile: Profile
    items: dict[str, int] = field(default_factory=dict)
    pending: tuple[Preview, float] | None = None
    orders: dict[str, tuple[Order, float]] = field(default_factory=dict)
    tastes: dict = field(default_factory=dict)
    kitchen: Sequence[str] = ()

    def cart(self, items: dict[str, int]) -> Cart:
        total = eta = 0
        source = None
        lines = []
        minutes = 0
        for key, qty in items.items():
            if type(qty) is not int or qty <= 0:
                raise CommerceError("Invalid quantity")
            d = dishes.get(key)
            if not d or not allowed(self.profile, d):
                raise CommerceError("Dish unavailable for this profile")
            rid = d["restaurant_id"]
            r = restaurants[rid]
            if (
                not r["is_open"]
                or r["city"] != self.profile.city
                or source not in (None, rid)
            ):
                raise CommerceError("Choose one open restaurant in your city")
            if source is None:
                minutes = travel(r, self.profile)
            source = rid
            lines.append(
                CartLine(
                    dish_id=key,
                    name=d["name"],
                    unit_price=d["price"],
                    quantity=qty,
                    subtotal=qty * d["price"],
                    taste=self.tastes.get(key, ""),
                )
            )
            total += qty * d["price"]
            eta = max(eta, d["prep_minutes"] + minutes)
        if total > self.profile.budget:
            raise CommerceError("Cart exceeds profile budget")
        # Nobody puts onion in a gulab jamun.
        cooked = source and restaurants[source]["cuisine"] != "Desserts"
        return Cart(
            quantities=items,
            total=total,
            eta_minutes=eta,
            restaurant_id=source,
            lines=lines,
            kitchen=list(self.kitchen) if cooked else [],
        )

    def add(self, key: str, qty: int, replace: bool) -> Cart:
        if qty < 0 or (not replace and qty == 0):
            raise CommerceError("Invalid quantity")
        items = self.items.copy()
        if qty:
            items[key] = qty if replace else items.get(key, 0) + qty
        else:
            if key not in items:
                raise Unavailable("Dish not in cart")
            items.pop(key)
        return self.update(items)

    def update(self, items: dict[str, int]) -> Cart:
        cart = self.cart(items)
        self.items = items
        self.pending = None
        return cart

    def preview(self) -> Preview:
        if not self.items:
            raise CommerceError("Empty cart")
        cart = self.cart(self.items)
        preview = Preview(
            **cart.model_dump(),
            confirmation_id=token_urlsafe(32),
            expires_in_seconds=300,
            needs_second_confirmation=cart.total > 2000,
        )
        self.pending = (preview, time() + 300)
        return preview

    def place(self, confirmation_id: str) -> Order | Preview:
        if (
            not self.pending
            or confirmation_id != self.pending[0].confirmation_id
            or time() >= self.pending[1]
        ):
            raise CommerceError("Invalid or expired confirmation")
        preview, _ = self.pending
        self.pending = None
        cart = self.cart(self.items)
        if (
            cart.quantities != preview.quantities
            or cart.total != preview.total
            or cart.eta_minutes != preview.eta_minutes
            or cart.lines != preview.lines
            or cart.kitchen != preview.kitchen
            or cart.restaurant_id != preview.restaurant_id
            or not self.items
        ):
            raise CommerceError("Preview again")
        if preview.needs_second_confirmation:
            second = self.preview()
            second.needs_second_confirmation = False
            second.next_step = SECOND_YES
            return second
        order = Order(**cart.model_dump(), order_id=token_urlsafe(16), status=STAGES[0])
        self.orders[order.order_id] = (order, time())
        self.items.clear()
        return order

    def track(self, key: str, cancel: bool = False) -> Order:
        if key not in self.orders:
            raise Unavailable("Unknown order")
        order, start = self.orders[key]
        order.status = status_at(order.status, start, time(), cancel)
        return order
