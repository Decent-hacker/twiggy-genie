from contextvars import ContextVar

from mcp.server.fastmcp import FastMCP

from app.mcp.contracts import Cart, Menu, Order, Preview
from app.services.catalogue import menu, restaurants
from app.services.checkout import Session

current: ContextVar[Session] = ContextVar("current")


async def search_restaurants(
    cuisine: str = "",
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float = 0,
    max_eta_minutes: int | None = None,
    query: str = "",
    min_spice: int = 1,
) -> list[Menu]:
    """Find open restaurants with matching safe dishes. Price is INR per dish."""
    profile = current.get().profile
    results = []
    for key, r in restaurants.items():
        if (
            not r["is_open"]
            or r["city"] != profile.city
            or cuisine.casefold() not in r["cuisine"].casefold()
            or r["rating"] < min_rating
        ):
            continue
        result = menu(profile, key)
        result.dishes = [
            d
            for d in result.dishes
            if (not veg or d.veg_type == "veg")
            and (max_price is None or d.price <= max_price)
            and (max_eta_minutes is None or d.eta_minutes <= max_eta_minutes)
            and d.spice_level >= min_spice
            and query.casefold() in (result.name + " " + d.name).casefold()
        ]
        if result.dishes:
            result.dishes = sorted(result.dishes, key=lambda d: (-d.rating, d.price))[
                :3
            ]
            results.append(result)
    return sorted(results, key=lambda r: -r.rating)


async def get_menu(restaurant_id: str) -> Menu:
    """List dishes within the user's profile and budget."""
    return menu(current.get().profile, restaurant_id)


async def add_to_cart(dish_id: str, quantity: int = 1, replace: bool = False) -> Cart:
    """Increment quantity. Use replace for absolute quantity, including zero to remove."""
    return current.get().add(dish_id, quantity, replace)


async def view_cart() -> Cart:
    """Read the current cart and its total in INR."""
    user = current.get()
    return user.cart(user.items)


async def preview_order() -> Preview:
    """Review cart and show the user before asking for confirmation."""
    return current.get().preview()


async def place_order(confirmation_id: str) -> Order | Preview:
    """Only after explicit approval. If a new preview is returned ask again before submitting its id."""
    return current.get().place(confirmation_id)


async def track_order(order_id: str) -> Order:
    """Read your simulated delivery status."""
    return current.get().track(order_id)


async def cancel_order(order_id: str) -> Order:
    """Cancel your order before preparation starts."""
    return current.get().track(order_id, True)


def create_server() -> FastMCP:
    server = FastMCP(
        "Twiggy", stateless_http=True, json_response=True, streamable_http_path="/mcp"
    )
    for tool in (
        search_restaurants,
        get_menu,
        add_to_cart,
        view_cart,
        preview_order,
        place_order,
        track_order,
        cancel_order,
    ):
        server.add_tool(tool)
    return server
