from typing import Annotated

from fastapi import APIRouter, Query

from app.api.commerce import Shop
from app.mcp.contracts import Menu
from app.services.search import Filters

router = APIRouter(prefix="/api")


@router.get("/restaurants", tags=["Restaurants"])
def search_restaurants(shop: Shop, filters: Annotated[Filters, Query()]) -> list[Menu]:
    """Open restaurants with up to three matching dishes each. Prices are INR per dish."""
    return shop.search(filters)


@router.get("/restaurants/{restaurant_id}/menu", tags=["Restaurants"])
def get_menu(restaurant_id: str, shop: Shop) -> Menu:
    return shop.menu(restaurant_id)
