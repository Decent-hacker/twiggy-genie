import pytest
from fastapi.testclient import TestClient
from test_auth import PROFILE, SIGNUP, auth, call

from app.main import create_app

HEADERS = {"Accept": "application/json, text/event-stream"}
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


@pytest.fixture
def client(engine):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        yield c


@pytest.fixture
def token(client):
    profile = {**PROFILE, "budget": 1500}
    return (
        client.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    )


def raw(client, token, method, params=None):
    headers = {**HEADERS, **(auth(token) if token else {})}
    body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}}
    return client.post("/mcp", headers=headers, json=body)


def failed(response):
    """A tool failure is either a JSON-RPC error or an isError tool result."""
    body = response.json()
    return "error" in body or body["result"]["isError"]


def test_tools_list_schemas(client, token):
    response = raw(client, token, "tools/list")
    assert response.status_code == 200
    body = response.json()
    assert body["jsonrpc"] == "2.0" and body["id"] == 7
    tools = {t["name"]: t for t in body["result"]["tools"]}
    assert set(tools) == set(REQUIRED)
    for name, required in REQUIRED.items():
        tool = tools[name]
        assert tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert tool["annotations"]["readOnlyHint"] == (
            name in {"search_restaurants", "get_menu", "view_cart", "track_order"}
        )
        assert set(schema.get("required", [])) == set(required)
        assert set(required) <= set(schema["properties"])
        assert tool["outputSchema"]["type"] == "object"
        assert tool["outputSchema"]["properties"]


def test_another_ai_is_told_to_stop_and_ask(client, token):
    """A real AI previewed "order two idlis" and placed it in the same turn.

    The server cannot see that conversation, so the tools have to say it.
    """
    tools = {
        t["name"]: t["description"]
        for t in raw(client, token, "tools/list").json()["result"]["tools"]
    }
    assert "Nothing is ordered yet" in tools["preview_order"]
    assert "never in the same turn as preview_order" in tools["place_order"]
    profile = {**PROFILE, "budget": 5000}
    token = client.post("/api/eval/token", json=profile).json()["token"]
    call(client, token, "add_to_cart", dish_id="D0001", quantity=6)
    first = call(client, token, "preview_order")
    assert "wait for their yes" in first["next_step"]
    second = call(
        client, token, "place_order", confirmation_id=first["confirmation_id"]
    )
    # It used the first yes for both steps of a 2,744 rupee order.
    assert "order_id" not in second
    assert "earlier yes does not cover this" in second["next_step"]
    assert "second yes in a new message" in second["next_step"]


def test_structured_output_matches_schema(client, token):
    tools = {
        t["name"]: t for t in raw(client, token, "tools/list").json()["result"]["tools"]
    }
    result = raw(
        client,
        token,
        "tools/call",
        {"name": "view_cart", "arguments": {}},
    ).json()["result"]
    assert result["isError"] is False
    cart = result["structuredContent"]
    assert set(tools["view_cart"]["outputSchema"]["required"]) <= set(cart)
    assert cart["total"] == 0 and cart["quantities"] == {}


def test_unauthorized(client, token):
    assert raw(client, None, "tools/list").status_code == 401
    assert raw(client, "not-a-real-token", "tools/list").status_code == 401
    call_params = {"name": "view_cart", "arguments": {}}
    assert raw(client, None, "tools/call", call_params).status_code == 401
    assert client.post("/api/auth/logout", headers=auth(token)).status_code == 204
    assert raw(client, token, "tools/list").status_code == 401


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("get_menu", {}),
        ("add_to_cart", {}),
        ("add_to_cart", {"dish_id": "D0001", "quantity": "many"}),
        ("add_to_cart", {"dish_id": "D0001", "quantity": True}),
        ("add_to_cart", {"dish_id": "D0001", "quantity": "2"}),
        ("add_to_cart", {"dish_id": "D0001", "user_id": "other"}),
        ("view_cart", {"user_id": "other"}),
        ("place_order", {"confirmation_id": ""}),
        ("add_to_cart", {"dish_id": 1}),
        ("place_order", {}),
        ("track_order", {"order_id": None}),
        ("cancel_order", {}),
        ("search_restaurants", {"min_rating": "high"}),
        ("no_such_tool", {}),
    ],
)
def test_invalid_arguments(client, token, name, arguments):
    response = raw(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert failed(response)
    # Failed calls must not corrupt the session's state.
    assert call(client, token, "view_cart")["total"] == 0


def test_preview_rotation_and_replay(client, token):
    call(client, token, "add_to_cart", dish_id="D0001")
    first = call(client, token, "preview_order")["confirmation_id"]
    second = call(client, token, "preview_order")["confirmation_id"]
    assert first != second
    call(client, token, "place_order", reject=True, confirmation_id=first)
    order = call(client, token, "place_order", confirmation_id=second)
    assert order["order_id"] and order["status"]
    call(client, token, "place_order", reject=True, confirmation_id=second)
    assert call(client, token, "view_cart")["total"] == 0
    assert call(client, token, "track_order", order_id=order["order_id"])


@pytest.mark.parametrize(
    "mutate", ["add_to_cart", "replace_to_cart", "remove_from_cart"]
)
def test_stale_id_after_cart_mutation(client, token, mutate):
    call(client, token, "add_to_cart", dish_id="D0001")
    stale = call(client, token, "preview_order")["confirmation_id"]
    args = {
        "add_to_cart": {"dish_id": "D0001"},
        "replace_to_cart": {"dish_id": "D0001", "quantity": 3, "replace": True},
        "remove_from_cart": {"dish_id": "D0001", "quantity": 0, "replace": True},
    }[mutate]
    call(client, token, "add_to_cart", **args)
    call(client, token, "place_order", reject=True, confirmation_id=stale)
    assert client.get("/api/orders", headers=auth(token)).json() == []


def test_stale_id_after_profile_edit(client):
    token = (
        client.post("/api/auth/signup", json=SIGNUP).raise_for_status().json()["token"]
    )
    call(client, token, "add_to_cart", dish_id="D0001")
    stale = call(client, token, "preview_order")["confirmation_id"]
    new = {**PROFILE, "address": "Koramangala"}
    assert client.put("/api/profile", headers=auth(token), json=new).status_code == 200
    call(client, token, "place_order", reject=True, confirmation_id=stale)
    assert client.get("/api/orders", headers=auth(token)).json() == []


def test_confirmation_digest_and_price_drift(client, engine, token, monkeypatch):
    from sqlalchemy import select

    from app.api.auth import digest
    from app.database.models import Basket
    from app.services.catalogue import dishes

    for dish in ("D0001", "D0003"):
        call(client, token, "add_to_cart", dish_id=dish)
    preview = call(client, token, "preview_order")
    key = preview["confirmation_id"]
    with engine.connect() as conn:
        stored = conn.scalar(
            select(Basket.preview).where(Basket.preview_owner == digest(token))
        )
        assert stored["confirmation_id"] == digest(key)
    call(client, token, "place_order", reject=True, confirmation_id=digest(key))
    for dish, change in [("D0001", 1), ("D0003", -1)]:
        monkeypatch.setitem(dishes[dish], "price", dishes[dish]["price"] + change)
    assert call(client, token, "view_cart")["total"] == preview["total"]
    call(client, token, "place_order", reject=True, confirmation_id=key)
    assert client.get("/api/orders", headers=auth(token)).json() == []


def test_direct_dish_ids_cannot_bypass_profile(client, token):
    before = call(client, token, "add_to_cart", dish_id="D0001")
    # Non-veg, peanut, then a safe dish whose quantity breaches the cart cap.
    for key, quantity in [("D0002", 1), ("D0010", 1), ("D0001", 4)]:
        call(client, token, "add_to_cart", reject=True, dish_id=key, quantity=quantity)
        assert call(client, token, "view_cart") == before


def test_second_approval_is_mandatory_and_single_use(client):
    token = client.post("/api/eval/token", json={**PROFILE, "budget": 2500}).json()[
        "token"
    ]
    call(client, token, "add_to_cart", dish_id="D0001", quantity=6)
    preview = call(client, token, "preview_order")
    assert preview["total"] == 2058 and preview["needs_second_confirmation"]
    first = preview["confirmation_id"]
    second = call(client, token, "place_order", confirmation_id=first)
    assert not second["needs_second_confirmation"]
    assert second["confirmation_id"] != first
    call(client, token, "place_order", reject=True, confirmation_id=first)
    assert client.get("/api/orders", headers=auth(token)).json() == []
    key = second["confirmation_id"]
    assert call(client, token, "place_order", confirmation_id=key)["status"] == "PLACED"
    call(client, token, "place_order", reject=True, confirmation_id=key)
    assert len(client.get("/api/orders", headers=auth(token)).json()) == 1
