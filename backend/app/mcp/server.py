from mcp.server.fastmcp import FastMCP

from app.database.tools import current, transactional
from app.mcp.contracts import Cart, Menu, Order, Preview
from app.services.search import Filters


def search_restaurants(
    cuisine: str = "",
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float = 0,
    max_eta_minutes: int | None = None,
    query: str = "",
    min_spice: int = 0,
    max_spice: int = 5,
    min_price: int = 0,
) -> list[Menu]:
    """Search open restaurants by name, cuisine or dish. INR per dish, spice 0–5, rating per restaurant."""
    return current.get().search(
        Filters(
            cuisine=cuisine,
            veg=veg,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            max_eta_minutes=max_eta_minutes,
            query=query,
            min_spice=min_spice,
            max_spice=max_spice,
        )
    )


def get_menu(restaurant_id: str) -> Menu:
    """List dishes within the user's profile and budget."""
    return current.get().menu(restaurant_id)


def add_to_cart(dish_id: str, quantity: int = 1, replace: bool = False) -> Cart:
    """Increment quantity. Use replace for absolute quantity, including zero to remove."""
    return current.get().add(dish_id, quantity, replace)


def view_cart() -> Cart:
    """Read the current cart and its total in INR."""
    return current.get().cart()


def preview_order() -> Preview:
    """Review cart and show the user before asking for confirmation."""
    return current.get().preview()


def place_order(confirmation_id: str) -> Order | Preview:
    """Only after explicit approval. If a new preview is returned ask again before submitting its id."""
    return current.get().place(confirmation_id)


def track_order(order_id: str) -> Order:
    """Read your simulated delivery status."""
    return current.get().track(order_id)


def cancel_order(order_id: str) -> Order:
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
        server.add_tool(transactional(tool))
    return server
