from contextvars import ContextVar
from functools import wraps

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import identity
from app.database.models import Basket, Purchase
from app.mcp.contracts import Order, Preview
from app.services.checkout import Session as Checkout

access: ContextVar[tuple[Engine, str]] = ContextVar("access")
current: ContextVar[Checkout] = ContextVar("current")


def transactional(tool):
    """Run a complete tool in one worker and commit before returning to MCP."""

    @wraps(tool)
    async def execute(*args, **kwargs):
        return await run_in_threadpool(invoke, tool, args, kwargs)

    return execute


def invoke(tool, args, kwargs):
    engine, key = access.get()
    with Session(engine) as db, db.begin():
        user = identity(db, key, lock=True)
        basket = db.get_one(Basket, user.id)
        state = Checkout(user.profile(), items=basket.items.copy())
        if basket.preview and basket.preview_owner == key and basket.expires_at:
            state.pending = (Preview.model_validate(basket.preview), basket.expires_at)
        order_id = kwargs.get("order_id")
        purchase = None
        if order_id:
            purchase = db.scalar(
                select(Purchase).where(
                    Purchase.id == order_id, Purchase.user_id == user.id
                )
            )
            if purchase:
                state.orders[order_id] = (
                    Order.model_validate(purchase.snapshot),
                    purchase.created_at,
                )
        marker = current.set(state)
        try:
            result = tool(*args, **kwargs)
        finally:
            current.reset(marker)
        if tool.__name__ in ("add_to_cart", "preview_order", "place_order"):
            basket.items = state.items
            if state.pending:
                preview, basket.expires_at = state.pending
                basket.preview = preview.model_dump()
                basket.preview_owner = key
            else:
                basket.preview = basket.preview_owner = basket.expires_at = None
        if isinstance(result, Order):
            if purchase:
                purchase.snapshot = result.model_dump()
            else:
                db.add(
                    Purchase(
                        id=result.order_id,
                        user_id=user.id,
                        snapshot=result.model_dump(),
                        created_at=state.orders[result.order_id][1],
                        address=user.address,
                        city=user.city,
                    )
                )
        return result
