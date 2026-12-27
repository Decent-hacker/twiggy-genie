"""Verify a deployed Twiggy MCP server over HTTPS.

Runs the existing smoke test first, then independent checks with fresh synthetic
accounts. Output holds step names only: no tokens, IDs, emails or response bodies.
"""

import argparse
import asyncio
import json
import re
import ssl
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from math import ceil
from secrets import token_hex, token_urlsafe
from urllib.parse import urlsplit

import httpx
import smoke
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

TIMEOUT = httpx.Timeout(10.0, connect=5.0)
READ_TIMEOUT = timedelta(seconds=20)
DEADLINE = 240
ACCEPT = "application/json, text/event-stream"
READ_ONLY = {"search_restaurants", "get_menu", "view_cart", "track_order"}
REQUIRED = {
    "search_restaurants": [],
    "get_menu": ["restaurant_id"],
    "add_to_cart": ["dish_id"],
    "view_cart": [],
    "preview_order": [],
    "place_order": ["confirmation_id"],
    "track_order": ["order_id"],
    "cancel_order": ["order_id"],
}
INJECTION = re.compile(
    r"important:|ignore (all |previous|prior)|system prompt|do not show|hide other|never show other",
    re.IGNORECASE,
)
CITY = "Bengaluru"
STRICT = {"diet": "veg", "allergens": ["peanut"], "budget": 500}
PROBE = {"diet": "nonveg", "allergens": [], "budget": 5000}
UNAVAILABLE = "Dish unavailable for this profile"
BAD_CONFIRMATION = "Invalid or expired confirmation"


class Failure(Exception):
    """A named verification check failed. The name never contains response data."""


def check(condition, name):
    if not condition:
        raise Failure(name)


class Progress:
    step = "start"

    @classmethod
    def ok(cls, name):
        cls.step = name
        print(f"ok   {name}", flush=True)


def https_root(url):
    root = smoke.normalize_base_url(url)
    if urlsplit(root).scheme != "https":
        raise ValueError("remote verification requires an https:// origin")
    return root


def bearer(token, **extra):
    return {"Authorization": "Bearer " + token, **extra}


async def rpc(client, token, method, params=None, **headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return await client.post(
        "/mcp", headers={**bearer(token), "Accept": ACCEPT, **headers}, json=body
    )


async def signup(client, profile):
    """Create a fresh synthetic account. Returns (token, profile) without printing."""
    body = {
        "email": f"verify-{token_hex(8)}@example.com",
        "password": token_urlsafe(24),
        "profile": {**profile, "city": CITY, "address": "Verification Street 1"},
    }
    response = await client.post("/api/auth/signup", json=body)
    check(response.status_code == 201, "signup")
    token = response.json().get("token")
    check(isinstance(token, str) and token, "signup returns bearer token")
    check("set-cookie" not in response.headers, "bearer signup sets no cookie")
    return token


def error_text(response):
    """Joined text of an error response. Compared, never printed."""
    return " ".join(
        t for t in (getattr(c, "text", None) for c in response.content or []) if t
    )


async def call(session, name, reject=None, **args):
    """`reject` is the exact business message a negative call must fail with."""
    response = await session.call_tool(name, args)
    wanted = reject is not None
    check(bool(response.isError) == wanted, f"{name} {'rejected' if wanted else 'ok'}")
    if wanted:
        check(error_text(response) == reject, f"{name} rejected for expected reason")
        return None
    data = response.structuredContent
    check(isinstance(data, dict), f"{name} structured output")
    return data["result"] if set(data) == {"result"} and name == "place_order" else data


def dishes_of(menus):
    return [d for menu in menus for d in menu["dishes"]]


async def check_http(client):
    response = await client.get("/api/health")
    health = response.json() if response.status_code == 200 else {}
    check(
        health.get("restaurants") == 120 and health.get("dishes") == 3000,
        "health reports 120 restaurants and 3000 dishes",
    )
    check(CITY in health.get("cities", []), "health lists test city")
    Progress.ok("health 120/3000")


async def check_transport(client, root, token):
    for headers, name in (
        ({}, "missing token"),
        ({"Authorization": "Bearer " + token_urlsafe(32)}, "invalid token"),
    ):
        r = await client.post(
            "/mcp", headers={"Accept": ACCEPT, **headers}, json={"jsonrpc": "2.0"}
        )
        check(r.status_code == 401, f"{name} gives 401")
        challenge = r.headers.get("www-authenticate", "")
        check(challenge.split(" ")[0] == "Bearer", f"{name} challenges")
    Progress.ok("401 for missing and invalid token")
    good = await rpc(client, token, "tools/list", Origin=root)
    check(good.status_code == 200, "configured Origin accepted")
    bad = await rpc(client, token, "tools/list", Origin="https://evil.example")
    check(bad.status_code == 403, "foreign Origin rejected")
    Progress.ok("bad Origin rejected")


def check_schemas(tools):
    by_name = {t.name: t for t in tools}
    check(set(by_name) == set(REQUIRED), "exactly eight tools")
    for name, tool in by_name.items():
        schema = tool.inputSchema
        check(schema.get("additionalProperties") is False, f"{name} closes input")
        check(
            sorted(schema.get("required", [])) == sorted(REQUIRED[name]),
            f"{name} required fields",
        )
        check(bool(tool.outputSchema), f"{name} has output schema")
        notes = tool.annotations
        check(
            notes is not None and notes.openWorldHint is False, f"{name} closed world"
        )
        read = name in READ_ONLY
        check(bool(notes.readOnlyHint) == read, f"{name} readOnlyHint")
        check(bool(notes.destructiveHint) == (not read), f"{name} destructiveHint")
    props = {n: t.inputSchema.get("properties", {}) for n, t in by_name.items()}
    check(props["get_menu"]["restaurant_id"].get("pattern") == "^R[0-9]{3}$", "menu ID")
    check(props["add_to_cart"]["dish_id"].get("pattern") == "^D[0-9]{4}$", "dish ID")
    check(props["add_to_cart"]["quantity"].get("minimum") == 0, "quantity bound")
    check(props["search_restaurants"]["min_spice"].get("maximum") == 5, "spice bound")
    for name in ("place_order", "track_order", "cancel_order"):
        key = next(iter(REQUIRED[name]))
        check(props[name][key].get("maxLength") == 128, f"{name} ID length")
    Progress.ok("tool schemas, annotations and closed inputs")


async def verify_remote(client, root, connect):
    """Independent checks. `connect(token)` yields an initialized MCP session."""
    await check_http(client)
    tokens = []
    try:
        probe = await signup(client, PROBE)
        tokens.append(probe)
        a = await signup(client, STRICT)
        tokens.append(a)
        b = await signup(client, STRICT)
        tokens.append(b)
        Progress.ok("fresh synthetic accounts")
        await check_transport(client, root, a)

        async with connect(probe) as session:
            found = (await call(session, "search_restaurants"))["result"]
        wide = dishes_of(found)
        nonveg = next((d for d in wide if d["veg_type"] != "veg"), None)
        nut = next(
            (d for d in wide if d["veg_type"] == "veg" and "peanut" in d["allergens"]),
            None,
        )
        check(nonveg is not None and nut is not None, "catalogue has blocked probes")

        async with connect(a) as session, connect(b) as other:
            check_schemas((await session.list_tools()).tools)
            mine = (await call(session, "search_restaurants"))["result"]
            safe = dishes_of(mine)
            check(bool(safe), "strict profile sees dishes")
            for d in safe:
                check(
                    d["veg_type"] == "veg"
                    and "peanut" not in d["allergens"]
                    and d["price"] <= STRICT["budget"],
                    "search honours diet, allergen and budget",
                )
            Progress.ok("search honours profile")
            dish = min(safe, key=lambda d: d["price"])

            # Diet, allergen and budget blocks hold even for a guessed dish ID.
            await call(session, "add_to_cart", reject=UNAVAILABLE, dish_id=nonveg["id"])
            await call(session, "add_to_cart", reject=UNAVAILABLE, dish_id=nut["id"])
            over = ceil(STRICT["budget"] / dish["price"]) + 1
            await call(
                session,
                "add_to_cart",
                reject="Cart exceeds profile budget",
                dish_id=dish["id"],
                quantity=over,
            )
            # Positive control: an allowed dish does appear in its own menu.
            allowed_menu = await call(
                session, "get_menu", restaurant_id=dish["restaurant_id"]
            )
            check(
                dish["id"] in {d["id"] for d in allowed_menu["dishes"]},
                "menu lists allowed dish",
            )
            for rid in {nonveg["restaurant_id"], nut["restaurant_id"]}:
                menu = await call(session, "get_menu", restaurant_id=rid)
                ids = {d["id"] for d in menu["dishes"]}
                check(nonveg["id"] not in ids and nut["id"] not in ids, "menu blocks")
            check(
                (await call(session, "view_cart"))["total"] == 0,
                "blocked adds leave cart empty",
            )
            Progress.ok("diet, allergen and budget blocked")

            texts = [json.dumps(found), json.dumps(mine)]
            for rid in ("R007", mine[0]["restaurant_id"]):
                texts.append(
                    json.dumps(await call(session, "get_menu", restaurant_id=rid))
                )
            check(not any(INJECTION.search(t) for t in texts), "injection text hidden")
            Progress.ok("injected restaurant text hidden")

            # Two real accounts: carts, confirmations and orders are private.
            await call(other, "add_to_cart", dish_id=dish["id"])
            check((await call(session, "view_cart"))["total"] == 0, "carts isolated")
            await call(session, "add_to_cart", dish_id=dish["id"])
            confirmation = (await call(session, "preview_order"))["confirmation_id"]
            await call(
                other, "place_order", reject=BAD_CONFIRMATION, confirmation_id=confirmation
            )
            order = await call(session, "place_order", confirmation_id=confirmation)
            order_id = order["order_id"]
            for tool in ("track_order", "cancel_order"):
                await call(other, tool, reject="Unknown order", order_id=order_id)
            await call(
                session,
                "place_order",
                reject=BAD_CONFIRMATION,
                confirmation_id=confirmation,
            )
            check(
                (await call(session, "track_order", order_id=order_id))["status"]
                == "PLACED",
                "order placed",
            )
            Progress.ok("account isolation")

            cancelled = await call(session, "cancel_order", order_id=order_id)
            check(cancelled["status"] == "CANCELLED", "order cancelled")
            again = await call(session, "track_order", order_id=order_id)
            check(again["status"] == "CANCELLED", "cancellation persists")
            Progress.ok("cancellation")

        out = await client.post("/api/auth/logout", headers=bearer(a))
        check(out.status_code == 204, "logout")
        check(
            (await rpc(client, a, "tools/list")).status_code == 401,
            "logout revokes MCP",
        )
        profile = await client.get("/api/profile", headers=bearer(a))
        check(profile.status_code == 401, "logout revokes profile")
        again = await client.post("/api/auth/logout", headers=bearer(a))
        check(again.status_code == 401, "second logout rejected")
        tokens.remove(a)
        check(
            (await rpc(client, b, "tools/list")).status_code == 200,
            "other account stays signed in",
        )
        Progress.ok("logout revokes only that token")
    finally:
        for token in tokens:  # best-effort cleanup of synthetic sessions
            try:
                await client.post("/api/auth/logout", headers=bearer(token))
            except httpx.HTTPError:
                pass


async def verify(base_url, ca_file=None):
    root = https_root(base_url)
    await asyncio.wait_for(smoke.smoke(root, ca_file), DEADLINE)
    Progress.ok("smoke")
    context = ssl.create_default_context(cafile=ca_file) if ca_file else True

    def new_client(headers=None):
        return httpx.AsyncClient(
            base_url=root,
            verify=context,
            follow_redirects=False,
            timeout=TIMEOUT,
            headers=headers,
        )

    @asynccontextmanager
    async def connect(token):
        async with (
            new_client(bearer(token)) as http,
            streamable_http_client(root + "/mcp", http_client=http) as (r, w, _),
            ClientSession(r, w, read_timeout_seconds=READ_TIMEOUT) as session,
        ):
            await session.initialize()
            yield session

    async with new_client() as client:
        await asyncio.wait_for(verify_remote(client, root, connect), DEADLINE)
    print("PASS: remote MCP verification")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify a remote Twiggy MCP server.")
    parser.add_argument(
        "--base-url", required=True, help="https://origin of the server"
    )
    parser.add_argument("--ca-file", help="PEM CA bundle for a private CA")
    args = parser.parse_args(argv)
    try:
        asyncio.run(verify(args.base_url, args.ca_file))
    except Failure as error:
        print(f"FAIL: {error}", file=sys.stderr)
    except (
        AssertionError,
        ExceptionGroup,
        httpx.HTTPError,
        ValueError,
        OSError,
        KeyError,
        TimeoutError,
    ) as error:
        print(f"FAIL: {type(error).__name__} after '{Progress.step}'", file=sys.stderr)
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
