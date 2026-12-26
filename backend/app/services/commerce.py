from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import digest, identity
from app.database.models import Basket, Purchase
from app.genie import taste
from app.genie.limits import Limits
from app.mcp.contracts import Cart, Menu, Order, Preview
from app.services.catalogue import dishes, menu
from app.services.checkout import Session as Checkout
from app.services.errors import CommerceError, Unavailable
from app.services.search import Filters, search


class Commerce:
    """One authenticated request in a caller-owned database transaction."""

    def __init__(self, db: Session, key: str):
        self.db = db
        self.key = key
        self.user = identity(db, key, lock=True)
        self.profile = self.user.profile()
        self.likes = self.user.likes()
        self.basket = db.get_one(Basket, self.user.id)
        self.limits = Limits.model_validate(self.basket.limits)

    def search(self, filters: Filters) -> list[Menu]:
        return search(self.limits.apply(self.profile), filters, self.likes)

    def menu(self, restaurant_id: str) -> Menu:
        return menu(self.limits.apply(self.profile), restaurant_id)

    def _checkout(self) -> tuple[Basket, Checkout]:
        basket = self.basket
        state = Checkout(
            self.profile,
            items=basket.items.copy(),
            tastes=self.limits.tastes,
            kitchen=self.likes.kitchen,
        )
        if basket.preview and basket.preview_owner == self.key and basket.expires_at:
            state.pending = (Preview.model_validate(basket.preview), basket.expires_at)
        return basket, state

    def _save(self, basket: Basket, state: Checkout) -> None:
        # Compare IDs directly. The old cart may no longer validate, and that must
        # not stop its owner from repairing it.
        if basket.invite_digest and (
            {dishes[key]["restaurant_id"] for key in state.items}
            != {dishes[key]["restaurant_id"] for key in basket.items}
        ):
            basket.stop_sharing()
        basket.items = state.items
        self.set_tastes(
            {key: how for key, how in self.limits.tastes.items() if key in state.items}
        )
        if state.pending:
            preview, basket.expires_at = state.pending
            # Persist only a digest. The raw ID is returned once to the caller.
            basket.preview = {
                **preview.model_dump(),
                "confirmation_id": digest(preview.confirmation_id),
            }
            basket.preview_owner = self.key
        else:
            basket.preview = basket.expires_at = basket.preview_owner = None

    def set_tastes(self, tastes: dict[str, str]) -> None:
        if tastes != self.limits.tastes:
            self.limits = self.limits.model_copy(update={"tastes": tastes})
            self.basket.limits = self.limits.model_dump()

    def season(self, tastes: dict[str, str]) -> None:
        """How the user wants these dishes. Nothing means as on the menu.

        For a new dish this is called just before it is added. An empty answer is
        kept, because it also says not to use the one in the profile.
        """
        self.set_tastes({**self.limits.tastes, **tastes})
        # A yes was for the dish as it was shown.
        self.basket.preview = self.basket.preview_owner = self.basket.expires_at = None

    def use_saved_taste(self, dish_id: str) -> None:
        """The answer in the profile, unless the user said something for this dish."""
        kind = taste.kind(dishes[dish_id])
        level = self.likes.level(kind)
        if kind and level != "ask" and dish_id not in self.limits.tastes:
            how = taste.request(level, kind)
            self.set_tastes({**self.limits.tastes, dish_id: how})

    def cart(self) -> Cart:
        _, state = self._checkout()
        return state.cart(state.items)

    def check_limits(self, cart: Cart) -> None:
        self.limits.validate_items(
            self.profile, cart.quantities, cart.total, cart.eta_minutes
        )

    def add(
        self,
        dish_id: str,
        quantity: int,
        replace: bool = False,
        swap_out: str | None = None,
        expected: dict[str, int] | None = None,
    ) -> Cart:
        basket, state = self._checkout()
        if expected is not None and expected != state.items:
            raise CommerceError("Your cart changed. Please check it again.")
        if swap_out:
            if (
                swap_out not in state.items
                or quantity <= 0
                or replace
                or swap_out == dish_id
            ):
                raise CommerceError("Invalid replacement")
            state.items.pop(swap_out)
        if quantity and dish_id in dishes and dish_id not in state.items:
            self.use_saved_taste(dish_id)
            state.tastes = self.limits.tastes
        result = state.add(dish_id, quantity, replace)
        if quantity:
            self.check_limits(result)
        self._save(basket, state)
        return result

    def replace_cart(self, items: dict[str, int]) -> Cart:
        basket, state = self._checkout()
        result = state.update(items)
        self.check_limits(result)
        self._save(basket, state)
        return result

    def preview(self) -> Preview:
        basket, state = self._checkout()
        result = state.preview()
        self.check_limits(result)
        self._save(basket, state)
        return result

    def place(self, confirmation_id: str) -> Order | Preview:
        basket, state = self._checkout()
        result = state.place(digest(confirmation_id))
        self.check_limits(result)
        self._save(basket, state)
        if isinstance(result, Order):
            basket.limits = {}
            self.db.add(
                Purchase(
                    id=result.order_id,
                    user_id=self.user.id,
                    snapshot=result.model_dump(),
                    created_at=state.orders[result.order_id][1],
                    address=self.user.address,
                    city=self.user.city,
                )
            )
        return result

    def _order(self, row: Purchase, cancel: bool = False) -> Order:
        state = Checkout(self.profile)
        order = Order.model_validate(row.snapshot)
        state.orders[row.id] = (order, row.created_at)
        result = state.track(row.id, cancel)
        if row.snapshot["status"] != result.status:
            row.snapshot = result.model_dump()
        return result

    def track(self, order_id: str, cancel: bool = False) -> Order:
        stmt = select(Purchase).where(
            Purchase.id == order_id, Purchase.user_id == self.user.id
        )
        row = self.db.scalar(stmt.with_for_update())
        if row is None:
            raise Unavailable("Unknown order")
        return self._order(row, cancel)

    def history(self, limit: int) -> list[Order]:
        stmt = (
            select(Purchase)
            .where(Purchase.user_id == self.user.id)
            .order_by(Purchase.created_at.desc(), Purchase.id)
            .limit(limit)
        )
        return [self._order(row) for row in self.db.scalars(stmt.with_for_update())]
