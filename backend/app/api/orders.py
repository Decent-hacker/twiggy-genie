from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.commerce import Shop
from app.mcp.contracts import Order, Preview

router = APIRouter(prefix="/api")


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(min_length=1, max_length=128)


@router.post("/orders/preview", tags=["Orders"])
def preview_order(shop: Shop) -> Preview:
    return shop.preview()


@router.post("/orders", tags=["Orders"])
def place_order(body: Confirmation, shop: Shop) -> Order | Preview:
    """A second preview requires fresh approval before resubmitting its ID."""
    return shop.place(body.confirmation_id)


@router.get("/orders", tags=["Orders"])
def list_orders(
    shop: Shop, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[Order]:
    return shop.history(limit)


@router.get("/orders/{order_id}", tags=["Orders"])
def track_order(order_id: str, shop: Shop) -> Order:
    return shop.track(order_id)


@router.post("/orders/{order_id}/cancel", tags=["Orders"])
def cancel_order(order_id: str, shop: Shop) -> Order:
    return shop.track(order_id, cancel=True)
