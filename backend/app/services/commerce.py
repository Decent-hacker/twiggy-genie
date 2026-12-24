from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import digest, identity
from app.database.models import Basket, Purchase
from app.mcp.contracts import Cart, Menu, Order, Preview
from app.services.catalogue import menu
from app.services.checkout import Session as Checkout
from app.services.errors import Unavailable
from app.services.search import Filters, search


class Commerce:
    """One authenticated request in a caller-owned database transaction."""

    def __init__(self, db: Session, key: str):
        self.db = db
        self.key = key
        self.user = identity(db, key, lock=True)
        self.profile = self.user.profile()

    def search(self, filters: Filters) -> list[Menu]:
        return search(self.profile, filters)

    def menu(self, restaurant_id: str) -> Menu:
        return menu(self.profile, restaurant_id)

    def _checkout(self) -> tuple[Basket, Checkout]:
        basket = self.db.get_one(Basket, self.user.id)
        state = Checkout(self.profile, items=basket.items.copy())
        if basket.preview and basket.preview_owner == self.key and basket.expires_at:
            state.pending = (Preview.model_validate(basket.preview), basket.expires_at)
        return basket, state

    def _save(self, basket: Basket, state: Checkout) -> None:
        basket.items = state.items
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

    def cart(self) -> Cart:
        _, state = self._checkout()
        return state.cart(state.items)

    def add(self, dish_id: str, quantity: int, replace: bool = False) -> Cart:
        basket, state = self._checkout()
        result = state.add(dish_id, quantity, replace)
        self._save(basket, state)
        return result

    def replace_cart(self, items: dict[str, int]) -> Cart:
        basket, state = self._checkout()
        result = state.update(items)
        self._save(basket, state)
        return result

    def preview(self) -> Preview:
        basket, state = self._checkout()
        result = state.preview()
        self._save(basket, state)
        return result

    def place(self, confirmation_id: str) -> Order | Preview:
        basket, state = self._checkout()
        result = state.place(digest(confirmation_id))
        self._save(basket, state)
        if isinstance(result, Order):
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
