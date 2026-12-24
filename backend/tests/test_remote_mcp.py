"""Offline tests for scripts/remote_mcp.py. Nothing here touches a network."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
import remote_mcp

ROOT = "https://mcp.twiggy.test"
NOTES = {"openWorldHint": False}
DISHES = {
    "D0001": {
        "id": "D0001",
        "restaurant_id": "R001",
        "veg_type": "veg",
        "allergens": [],
        "price": 300,
    },
    "D0002": {
        "id": "D0002",
        "restaurant_id": "R001",
        "veg_type": "nonveg",
        "allergens": [],
        "price": 250,
    },
    "D0003": {
        "id": "D0003",
        "restaurant_id": "R002",
        "veg_type": "veg",
        "allergens": ["peanut"],
        "price": 200,
    },
}


def tool(name):
    read = name in remote_mcp.READ_ONLY
    props = {k: {} for k in remote_mcp.REQUIRED[name]}
    if name == "get_menu":
        props["restaurant_id"]["pattern"] = "^R[0-9]{3}$"
    if name == "add_to_cart":
        props["dish_id"] = {"pattern": "^D[0-9]{4}$"}
        props["quantity"] = {"minimum": 0}
    if name == "search_restaurants":
        props["min_spice"] = {"maximum": 5}
    if name in ("place_order", "track_order", "cancel_order"):
        props[remote_mcp.REQUIRED[name][0]] = {"maxLength": 128}
    return SimpleNamespace(
        name=name,
        inputSchema={
            "properties": props,
            "required": remote_mcp.REQUIRED[name],
            "additionalProperties": False,
        },
        outputSchema={"type": "object"},
        annotations=SimpleNamespace(
            readOnlyHint=read, destructiveHint=not read, openWorldHint=False
        ),
    )


class Remote:
    """A tiny in-memory stand-in for the deployed server and its accounts."""

    def __init__(self, **faults):
        self.faults = faults
        self.accounts = {}
        self.orders = {}
        self.count = 0
        self.log = []

    # -- HTTP --------------------------------------------------------------
    def handler(self, request):
        self.log.append((request.method, request.url.path))
        path = request.url.path
        auth = request.headers.get("authorization", "").removeprefix("Bearer ")
        if path == "/api/health":
            return httpx.Response(
                200,
                json={
                    "restaurants": 120,
                    "dishes": self.faults.get("dishes", 3000),
                    "cities": ["Bengaluru"],
                },
            )
        if path == "/api/auth/signup":
            self.count += 1
            token = f"token-{self.count}"
            self.accounts[token] = {
                "profile": json.loads(request.content)["profile"],
                "cart": {},
                "preview": None,
            }
            return httpx.Response(201, json={"token": token})
        if path == "/api/auth/logout":
            if auth not in self.accounts:
                return httpx.Response(401)
            if not self.faults.get("logout_keeps_token"):
                del self.accounts[auth]
            return httpx.Response(204)
        if path == "/api/profile":
            return httpx.Response(200 if auth in self.accounts else 401, json={})
        if path == "/mcp":
            if auth not in self.accounts:
                return httpx.Response(401, headers={"WWW-Authenticate": "Bearer"})
            origin = request.headers.get("origin")
            if origin not in (None, ROOT) and not self.faults.get("any_origin"):
                return httpx.Response(403)
            return httpx.Response(200, json={"result": {}})
        return httpx.Response(404)

    # -- MCP ---------------------------------------------------------------
    def allowed(self, profile, dish):
        if self.faults.get("no_diet_block"):
            return True
        return dish["veg_type"] == "veg" and not set(profile["allergens"]) & set(
            dish["allergens"]
        )

    @asynccontextmanager
    async def connect(self, token):
        yield Session(self, token)


class Session:
    def __init__(self, remote, token):
        self.remote, self.token = remote, token

    @property
    def account(self):
        return self.remote.accounts[self.token]

    async def list_tools(self):
        return SimpleNamespace(tools=[tool(n) for n in remote_mcp.REQUIRED])

    def reply(self, data=None, error=None):
        if error and self.remote.faults.get("wrong_reason"):
            error = "Tool unavailable. Check current state before retrying."
        content = [SimpleNamespace(text=error)] if error else []
        return SimpleNamespace(
            isError=bool(error), structuredContent=data, content=content
        )

    def menus(self, profile):
        out = {}
        for d in DISHES.values():
            if (profile["diet"] == "nonveg" or self.remote.allowed(profile, d)) and d[
                "price"
            ] <= profile["budget"]:
                out.setdefault(d["restaurant_id"], []).append(d)
        return [{"restaurant_id": r, "dishes": ds} for r, ds in out.items()]

    async def call_tool(self, name, args):
        remote, account = self.remote, self.account
        profile = account["profile"]
        if name == "search_restaurants":
            return self.reply({"result": self.menus(profile)})
        if name == "get_menu":
            menus = {m["restaurant_id"]: m for m in self.menus(profile)}
            if remote.faults.get("empty_menus"):
                menus = {}
            empty = {"restaurant_id": args["restaurant_id"], "dishes": []}
            return self.reply(menus.get(args["restaurant_id"], empty))
        if name == "view_cart":
            return self.reply(
                {
                    "total": sum(
                        DISHES[k]["price"] * q for k, q in account["cart"].items()
                    )
                }
            )
        if name == "add_to_cart":
            dish = DISHES.get(args["dish_id"])
            quantity = args.get("quantity", 1)
            if not dish or not remote.allowed(profile, dish):
                return self.reply(error="Dish unavailable for this profile")
            if dish["price"] * quantity > profile["budget"]:
                return self.reply(error="Cart exceeds profile budget")
            account["cart"][dish["id"]] = quantity
            return self.reply({"total": 0})
        if name == "preview_order":
            account["preview"] = f"c-{self.token}"
            return self.reply({"confirmation_id": account["preview"]})
        if name == "place_order":
            if account["preview"] != args["confirmation_id"]:
                return self.reply(error="Invalid or expired confirmation")
            account["preview"] = None
            order_id = f"o-{self.token}"
            remote.orders[order_id] = [self.token, "PLACED"]
            return self.reply({"result": {"order_id": order_id, "status": "PLACED"}})
        owner = remote.orders.get(args["order_id"])
        if not owner or (
            owner[0] != self.token and not remote.faults.get("leaky_orders")
        ):
            return self.reply(error="Unknown order")
        if name == "cancel_order":
            owner[1] = "CANCELLED"
        return self.reply({"order_id": args["order_id"], "status": owner[1]})


def run(remote):
    async def go():
        transport = httpx.MockTransport(remote.handler)
        async with httpx.AsyncClient(base_url=ROOT, transport=transport) as client:
            await remote_mcp.verify_remote(client, ROOT, remote.connect)

    asyncio.run(go())


def test_verification_passes(capsys):
    remote = Remote()
    run(remote)
    out = capsys.readouterr().out
    assert "ok   logout revokes only that token" in out
    assert not any(t in out for t in ("token-", "o-token", "c-token", "example.com"))
    assert [a for a in remote.accounts] == ["token-3"] or remote.accounts == {}


@pytest.mark.parametrize(
    "fault,expected",
    [
        ({"dishes": 2999}, "health"),
        ({"no_diet_block": True}, "search honours"),
        ({"any_origin": True}, "foreign Origin"),
        ({"leaky_orders": True}, "rejected"),
        ({"logout_keeps_token": True}, "logout revokes"),
        ({"wrong_reason": True}, "rejected for expected reason"),
        ({"empty_menus": True}, "menu lists allowed dish"),
    ],
)
def test_each_fault_is_detected(fault, expected):
    with pytest.raises(remote_mcp.Failure, match=expected):
        run(Remote(**fault))


def test_cleanup_logs_out_leftover_accounts():
    remote = Remote(any_origin=False, leaky_orders=True)
    with pytest.raises(remote_mcp.Failure):
        run(remote)
    assert remote.accounts == {}


def test_failure_never_prints_response_text(capsys):
    with pytest.raises(remote_mcp.Failure) as caught:
        run(Remote(wrong_reason=True))
    out = capsys.readouterr()
    assert "Tool unavailable" not in out.out + out.err + str(caught.value)


def test_call_checks_exact_reason_and_success():
    async def go(reply, reject):
        class S:
            async def call_tool(self, name, args):
                return reply

        return await remote_mcp.call(S(), "add_to_cart", reject=reject)

    err = SimpleNamespace(isError=True, structuredContent=None)
    err.content = [SimpleNamespace(text="Unknown order")]
    assert asyncio.run(go(err, "Unknown order")) is None
    with pytest.raises(remote_mcp.Failure, match="expected reason"):
        asyncio.run(go(err, "Invalid or expired confirmation"))
    err.content = []  # error with no text must not pass
    with pytest.raises(remote_mcp.Failure, match="expected reason"):
        asyncio.run(go(err, "Unknown order"))
    ok = SimpleNamespace(isError=False, structuredContent={}, content=[])
    with pytest.raises(remote_mcp.Failure, match="rejected"):
        asyncio.run(go(ok, "Unknown order"))


def test_schema_rejects_open_input():
    tools = [tool(n) for n in remote_mcp.REQUIRED]
    remote_mcp.check_schemas(tools)
    tools[0].inputSchema["additionalProperties"] = True
    with pytest.raises(remote_mcp.Failure, match="closes input"):
        remote_mcp.check_schemas(tools)


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:8000", "ftp://x.test", "https://u@x.test", "https://x.test/mcp"],
)
def test_https_root_rejects(url):
    with pytest.raises(ValueError):
        remote_mcp.https_root(url)


def test_main_runs_smoke_first_and_fails_nonzero(monkeypatch, capsys):
    order = []

    async def failing_smoke(url, ca_file=None):
        order.append("smoke")
        raise AssertionError("secret-token-value")

    async def never(*args):
        order.append("verify")

    monkeypatch.setattr(remote_mcp.smoke, "smoke", failing_smoke)
    monkeypatch.setattr(remote_mcp, "verify_remote", never)
    assert remote_mcp.main(["--base-url", ROOT]) == 1
    assert order == ["smoke"]
    captured = capsys.readouterr()
    assert "secret-token-value" not in captured.out + captured.err


def test_main_success_and_failure_codes(monkeypatch, capsys):
    async def fine(url, ca_file=None):
        pass

    monkeypatch.setattr(remote_mcp.smoke, "smoke", fine)

    async def passing(client, root, connect):
        pass

    monkeypatch.setattr(remote_mcp, "verify_remote", passing)
    assert remote_mcp.main(["--base-url", ROOT + "/"]) == 0

    async def failing(client, root, connect):
        raise remote_mcp.Failure("named check")

    monkeypatch.setattr(remote_mcp, "verify_remote", failing)
    assert remote_mcp.main(["--base-url", ROOT]) == 1
    assert "FAIL: named check" in capsys.readouterr().err
    assert remote_mcp.main(["--base-url", "http://127.0.0.1:8000"]) == 1


def test_network_error_is_nonzero(monkeypatch, capsys):
    async def down(url, ca_file=None):
        raise httpx.ConnectError("https://host/?token=abc")

    monkeypatch.setattr(remote_mcp.smoke, "smoke", down)
    assert remote_mcp.main(["--base-url", ROOT]) == 1
    assert "abc" not in capsys.readouterr().err
