from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.commerce import Shop
from app.mcp.contracts import Cart

router = APIRouter(prefix="/api")


class Quantity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quantity: int = Field(gt=0)


class AddItem(Quantity):
    dish_id: str = Field(min_length=1)
    quantity: int = Field(default=1, gt=0)


class Replacement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quantities: dict[str, Annotated[int, Field(gt=0)]]


@router.get("/cart", tags=["Cart"])
def view_cart(shop: Shop) -> Cart:
    return shop.cart()


@router.post("/cart/items", tags=["Cart"])
def add_item(body: AddItem, shop: Shop) -> Cart:
    return shop.add(body.dish_id, body.quantity)


@router.put("/cart/items/{dish_id}", tags=["Cart"])
def set_quantity(dish_id: str, body: Quantity, shop: Shop) -> Cart:
    return shop.add(dish_id, body.quantity, replace=True)


@router.delete("/cart/items/{dish_id}", tags=["Cart"])
def remove_item(dish_id: str, shop: Shop) -> Cart:
    return shop.add(dish_id, 0, replace=True)


@router.put("/cart", tags=["Cart"])
def replace_cart(body: Replacement, shop: Shop) -> Cart:
    """Validate the complete replacement before committing a swap."""
    return shop.replace_cart(body.quantities)


@router.delete("/cart", tags=["Cart"])
def clear_cart(shop: Shop) -> Cart:
    return shop.replace_cart({})
