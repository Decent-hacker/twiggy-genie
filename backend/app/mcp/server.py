import logging
from inspect import signature
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import Tool, ToolAnnotations
from pydantic import Field, StrictBool, ValidationError

from app.database.tools import current, transactional
from app.mcp.contracts import Cart, Menu, Order, Preview
from app.services.errors import CommerceError
from app.services.search import Filters

Price = Annotated[int, Field(strict=True, ge=0)]
Spice = Annotated[int, Field(strict=True, ge=0, le=5)]
OpaqueID = Annotated[str, Field(min_length=1, max_length=128)]


def search_restaurants(
    cuisine: Annotated[
        str, Field(max_length=100, description="Cuisine, e.g. Chinese.")
    ] = "",
    veg: Annotated[
        StrictBool, Field(description="Only vegetarian dishes if true.")
    ] = False,
    max_price: Annotated[
        Price | None, Field(description="Maximum INR per dish.")
    ] = None,
    min_rating: Annotated[
        float,
        Field(
            strict=True, ge=0, le=5, description="Minimum restaurant rating out of 5."
        ),
    ] = 0,
    max_eta_minutes: Annotated[
        int | None,
        Field(
            strict=True,
            ge=0,
            description="Maximum minutes for preparation and delivery.",
        ),
    ] = None,
    query: Annotated[
        str,
        Field(
            max_length=160,
            description="Dish, restaurant or cuisine. Join two dishes with 'and'. Try spicy, mild, veg, non-veg or Jain.",
        ),
    ] = "",
    min_spice: Annotated[
        Spice, Field(description="Minimum spice on a 0-5 scale. 4 or more is spicy.")
    ] = 0,
    max_spice: Annotated[
        Spice, Field(description="Maximum spice on a 0-5 scale. Use 2 for mild.")
    ] = 5,
    min_price: Annotated[Price, Field(description="Minimum INR per dish.")] = 0,
) -> list[Menu]:
    """Search open restaurants. Saved diet, allergens, city and budget always apply.

    Keep allergens out of the query. Prices are INR per dish. Spice ranges from
    0 to 5, with 4 or more spicy. Shows up to three dishes per restaurant.
    Use get_menu for the rest. An empty list means nothing matched.
    """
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


def get_menu(restaurant_id: Annotated[str, Field(pattern=r"^R[0-9]{3}$")]) -> Menu:
    """List dishes within the user's profile and budget."""
    return current.get().menu(restaurant_id)


def add_to_cart(
    dish_id: Annotated[str, Field(pattern=r"^D[0-9]{4}$")],
    quantity: Annotated[int, Field(strict=True, ge=0)] = 1,
    replace: StrictBool = False,
    swap_out: Annotated[str, Field(pattern=r"^D[0-9]{4}$")] | None = None,
    expected: dict[str, Annotated[int, Field(strict=True, gt=0)]] | None = None,
) -> Cart:
    """Increment, replace with an absolute quantity (zero removes), or atomically swap_out an old dish. Supply expected cart quantities to guard edits."""
    return current.get().add(dish_id, quantity, replace, swap_out, expected)


def view_cart() -> Cart:
    """Read the current cart and its total in INR."""
    return current.get().cart()


def preview_order() -> Preview:
    """Get the exact order and total to show the user. Nothing is ordered yet.

    Then stop and ask the user. "Order two idlis" is a request for a preview, not an
    approval, because the user has not seen the total.
    """
    return current.get().preview()


def place_order(confirmation_id: OpaqueID) -> Order | Preview:
    """Place the previewed order. Call this only after the user has seen that preview
    and said yes in a later message, never in the same turn as preview_order.

    Above 2,000 INR the first call orders nothing and returns a new preview. Show it,
    ask again and wait for a second yes before you submit its id.
    """
    return current.get().place(confirmation_id)


def track_order(order_id: OpaqueID) -> Order:
    """Read your simulated delivery status."""
    return current.get().track(order_id)


def cancel_order(order_id: OpaqueID) -> Order:
    """Cancel your order before preparation starts."""
    return current.get().track(order_id, True)


TOOLS = (
    search_restaurants,
    get_menu,
    add_to_cart,
    view_cart,
    preview_order,
    place_order,
    track_order,
    cancel_order,
)
ARGUMENTS = {fn.__name__: set(signature(fn).parameters) for fn in TOOLS}


class TwiggyMCP(FastMCP):
    """FastMCP normally ignores extra fields and echoes raw validation errors."""

    async def list_tools(self) -> list[Tool]:
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments):
        if name not in ARGUMENTS:
            raise ToolError("Unknown tool")
        if arguments.keys() - ARGUMENTS[name]:
            raise ToolError("Unexpected argument. Check the tool schema.")
        try:
            return await super().call_tool(name, arguments)
        except ToolError as error:
            cause = error.__cause__
            if isinstance(cause, CommerceError):
                raise ToolError(str(cause)) from None
            if isinstance(cause, ValidationError):
                raise ToolError(
                    "Invalid arguments. Check the tool schema and bounds."
                ) from None
            logging.getLogger(__name__).error(
                "Tool %s failed (%s)", name, type(cause).__name__
            )
            raise ToolError(
                "Tool unavailable. Check current state before retrying."
            ) from None


def create_server(settings: TransportSecuritySettings | None = None) -> FastMCP:
    server = TwiggyMCP(
        "Twiggy",
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        transport_security=settings,
        max_request_body_size=65536,
    )
    for tool in TOOLS:
        read = tool in (search_restaurants, get_menu, view_cart, track_order)
        server.add_tool(
            transactional(tool),
            structured_output=True,
            annotations=ToolAnnotations(
                readOnlyHint=read,
                destructiveHint=not read,
                idempotentHint=read or tool == cancel_order,
                openWorldHint=False,
            ),
        )
    return server
