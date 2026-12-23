from dataclasses import dataclass, field
from secrets import token_urlsafe
from time import monotonic

from app.mcp.contracts import Cart, Order, Preview, Profile
from app.services.catalogue import allowed, dishes, restaurants, travel_minutes

STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")


@dataclass
class Session:
    profile: Profile
    expires: float = field(default_factory=lambda: monotonic() + 3600)
    items: dict[str, int] = field(default_factory=dict)
    pending: tuple[Preview, float] | None = None
    orders: dict[str, tuple[Order, float]] = field(default_factory=dict)

    def cart(self, items: dict[str, int]) -> Cart:
        total = eta = 0
        source = None
        for key, qty in items.items():
            d = dishes.get(key)
            if not d or not allowed(self.profile, d):
                raise ValueError("Dish unavailable for this profile")
            rid = d["restaurant_id"]
            r = restaurants[rid]
            if (
                not r["is_open"]
                or r["city"] != self.profile.city
                or source not in (None, rid)
            ):
                raise ValueError("Choose one open restaurant in your city")
            source = rid
            total += qty * d["price"]
            eta = max(eta, d["prep_minutes"] + travel_minutes[rid])
        if total > self.profile.budget:
            raise ValueError("Cart exceeds profile budget")
        return Cart(quantities=items, total=total, eta_minutes=eta)

    def add(self, key: str, qty: int, replace: bool) -> Cart:
        if qty < 0 or (not replace and qty == 0):
            raise ValueError("Invalid quantity")
        items = self.items.copy()
        if qty:
            items[key] = qty if replace else items.get(key, 0) + qty
        else:
            items.pop(key, None)
        cart = self.cart(items)
        self.items = items
        self.pending = None
        return cart

    def preview(self) -> Preview:
        if not self.items:
            raise ValueError("Empty cart")
        cart = self.cart(self.items)
        preview = Preview(
            **cart.model_dump(),
            confirmation_id=token_urlsafe(32),
            expires_in_seconds=300,
            needs_second_confirmation=cart.total > 2000,
        )
        self.pending = (preview, monotonic() + 300)
        return preview

    def place(self, confirmation_id: str) -> Order | Preview:
        if (
            not self.pending
            or confirmation_id != self.pending[0].confirmation_id
            or monotonic() >= self.pending[1]
        ):
            raise ValueError("Invalid or expired confirmation")
        preview, _ = self.pending
        self.pending = None
        cart = self.cart(self.items)
        if (
            cart.quantities != preview.quantities
            or cart.total != preview.total
            or not self.items
        ):
            raise ValueError("Preview again")
        if preview.needs_second_confirmation:
            second = self.preview()
            second.needs_second_confirmation = False
            return second
        order = Order(**cart.model_dump(), order_id=token_urlsafe(16), status=STAGES[0])
        self.orders[order.order_id] = (order, monotonic())
        self.items.clear()
        return order

    def track(self, key: str, cancel: bool = False) -> Order:
        if key not in self.orders:
            raise ValueError("Unknown order")
        order, start = self.orders[key]
        if order.status != "CANCELLED":
            order.status = STAGES[min(4, int((monotonic() - start) // 30))]
            if cancel:
                if order.status not in STAGES[:2]:
                    raise ValueError("Too late to cancel")
                order.status = "CANCELLED"
        return order
