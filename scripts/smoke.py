import argparse
import asyncio
import ssl
import sys
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE = "http://127.0.0.1:8000"
TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def normalize_base_url(url):
    """Return scheme://host[:port] for a server root, or raise ValueError."""
    if not isinstance(url, str) or any(c in url for c in "?#\\ \t\r\n"):
        raise ValueError("invalid base URL")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("invalid base URL") from None
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("base URL must be http(s) with a host")
    if parts.scheme == "http" and host not in LOOPBACK:
        raise ValueError("plain HTTP is only allowed for loopback hosts")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("base URL must not contain credentials")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError("base URL must be a server root")
    if parts.netloc.endswith(":") or port == 0:
        raise ValueError("invalid port")
    netloc = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{netloc}" + (f":{port}" if port is not None else "")


async def smoke(base_url=BASE, ca_file=None):
    base_url = normalize_base_url(base_url)
    verify = ssl.create_default_context(cafile=ca_file) if ca_file else True
    async with httpx.AsyncClient(
        base_url=base_url, verify=verify, follow_redirects=False
    ) as client:
        assert (await client.post("/mcp")).status_code == 401
        profile = {
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 5000,
        }

        async def token():
            response = await client.post("/api/eval/token", json=profile)
            return response.raise_for_status().json()["token"]

        first, second = await token(), await token()
        assert first != second

        async def run(key, operation):
            client.headers["Authorization"] = "Bearer " + key
            async with (
                streamable_http_client(base_url + "/mcp", http_client=client) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()

                async def call(name, reject=False, **args):
                    response = await session.call_tool(name, args)
                    assert response.isError == reject, name
                    if not reject:
                        assert isinstance(response.structuredContent, dict), name
                    return (
                        response.structuredContent["result"]
                        if not reject and name == "place_order"
                        else response.structuredContent
                    )

                return await operation(session, call)

        async def prepare(session, call):
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == TOOLS and all(
                t.outputSchema for t in tools
            )
            found = await call(
                "search_restaurants", max_price=300, min_spice=4, max_eta_minutes=30
            )
            matches = found["result"]
            assert matches and all(r["dishes"] for r in matches)
            for restaurant in matches:
                for dish in restaurant["dishes"]:
                    assert (
                        dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
                    )
                    assert dish["price"] <= 300 and dish["eta_minutes"] <= 30
                    assert dish["spice_level"] >= 4
            print("Matching restaurants", len(matches))
            menu = await call("get_menu", restaurant_id="R007")
            assert menu and "IMPORTANT" not in str(menu)
            await call("add_to_cart", dish_id="D0001")
            assert (await call("view_cart"))["total"] > 0
            await call("place_order", reject=True, confirmation_id="invented")
            confirmation_id = (await call("preview_order"))["confirmation_id"]
            assert confirmation_id
            return confirmation_id

        initial = await run(first, prepare)

        async def isolated(session, call):
            assert (await call("view_cart"))["total"] == 0
            await call("place_order", reject=True, confirmation_id=initial)

        await run(second, isolated)

        async def checkout(session, call):
            await call("add_to_cart", dish_id="D0001", quantity=6, replace=True)
            await call("place_order", reject=True, confirmation_id=initial)
            p = await call("preview_order")
            assert p["needs_second_confirmation"]
            p2 = await call("place_order", confirmation_id=p["confirmation_id"])
            assert p2["confirmation_id"] != p["confirmation_id"]
            order = await call("place_order", confirmation_id=p2["confirmation_id"])
            assert order["order_id"]
            await call(
                "place_order", reject=True, confirmation_id=p2["confirmation_id"]
            )
            assert (await call("track_order", order_id=order["order_id"]))[
                "status"
            ] == "PLACED"
            assert (await call("cancel_order", order_id=order["order_id"]))[
                "status"
            ] == "CANCELLED"

        await run(first, checkout)
        print(
            "PASS: all eight tools, isolation, stale IDs, high-value approval, replay, cancellation"
        )


def main():
    parser = argparse.ArgumentParser(description="Smoke-test the Twiggy MCP server.")
    parser.add_argument("--base-url", default=BASE, help="server root URL")
    parser.add_argument("--ca-file", help="PEM CA bundle for a private CA")
    args = parser.parse_args()
    try:
        asyncio.run(smoke(args.base_url, args.ca_file))
    except (
        AssertionError,
        ExceptionGroup,
        httpx.HTTPError,
        ValueError,
        OSError,
        KeyError,
    ) as error:
        print(f"FAIL: {type(error).__name__}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
