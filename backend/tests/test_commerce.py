from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import auth, call

from app.database.models import Purchase
from app.main import create_app
from app.mcp.contracts import Preview, Profile
from app.services import checkout
from app.services.catalogue import dishes, menu, restaurants
from app.services.errors import CommerceError, Unavailable
from app.services.search import Filters, search
from app.services.simulator import tick


@pytest.fixture
def client(engine):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        yield c


def login(client, **overrides):
    profile = {
        "city": "Bengaluru",
        "diet": "nonveg",
        "budget": 5000,
        "latitude": 13.04221,
        "longitude": 77.61355,
        **overrides,
    }
    return (
        client.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    )


def test_filtered_search(client):
    token = login(client)
    headers = auth(token)
    query = {
        "cuisine": " sOUth ",
        "min_rating": 4.7,
        "veg": True,
        "query": "mysore masala",
        "min_price": 343,
        "max_price": 343,
        "max_eta_minutes": 10,
        "min_spice": 4,
    }

    def matches(**edits):
        return (
            client.get("/api/restaurants", headers=headers, params={**query, **edits})
            .raise_for_status()
            .json()
        )

    data = matches()
    assert data == call(client, token, "search_restaurants", **query)
    first = next(r for r in data if r["restaurant_id"] == "R001")
    assert first["travel_minutes"] == 0
    assert first["dishes"][0]["id"] == "D0001"
    for edits in (
        {"min_price": 0, "max_price": 342},
        {"min_rating": 4.71},
        {"max_eta_minutes": 9},
        {"cuisine": "North Indian"},
        {"min_spice": 5},
    ):
        assert all(r["restaurant_id"] != "R001" for r in matches(**edits))
    for invalid in (
        {"min_price": 344},
        {"min_rating": 5.01},
        {"max_eta_minutes": -1},
        {"min_spice": 6},
        {"unknown": "x"},
    ):
        assert (
            client.get(
                "/api/restaurants", headers=headers, params={**query, **invalid}
            ).status_code
            == 422
        )
    result = client.get(
        "/api/restaurants", headers=headers, params={"veg": True}
    ).json()
    assert result and all(d["veg_type"] == "veg" for r in result for d in r["dishes"])


def test_distance_and_budget(client):
    # 0.1 degrees latitude is about 11.12 km, hence 27 minutes at 25 km/h.
    token = login(client, latitude=13.14221, budget=343)
    menu = client.get("/api/restaurants/R001/menu", headers=auth(token)).json()
    assert menu == call(client, token, "get_menu", restaurant_id="R001")
    assert menu["travel_minutes"] == 27
    assert menu["dishes"][0]["id"] == "D0001"
    assert all(
        d["eta_minutes"] == d["prep_minutes"] + 27 and d["price"] <= 343
        for d in menu["dishes"]
    )
    assert call(client, token, "add_to_cart", dish_id="D0001")["eta_minutes"] == 37
    fallback = login(client, latitude=None, longitude=None)
    assert (
        call(client, fallback, "get_menu", restaurant_id="R001")["travel_minutes"] > 0
    )


def test_all_routes_require_auth(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert paths["/api/restaurants"]["get"]["security"] == [{"HTTPBearer": []}]
    for method, path, body in [
        ("GET", "/restaurants", None),
        ("GET", "/restaurants/R001/menu", None),
        ("GET", "/cart", None),
        ("PUT", "/cart", {"quantities": {}}),
        ("POST", "/cart/items", {"dish_id": "D0001"}),
        ("PUT", "/cart/items/D0001", {"quantity": 1}),
        ("DELETE", "/cart/items/D0001", None),
        ("DELETE", "/cart", None),
        ("POST", "/orders/preview", None),
        ("POST", "/orders", {"confirmation_id": "x"}),
        ("GET", "/orders", None),
        ("GET", "/orders/abc", None),
        ("POST", "/orders/abc/cancel", None),
    ]:
        assert client.request(method, "/api" + path, json=body).status_code == 401, path


def test_cart_edits_and_conflicts(client):
    token = login(client, budget=1000)
    h = auth(token)

    def post(dish, quantity=1):
        return client.post(
            "/api/cart/items", headers=h, json={"dish_id": dish, "quantity": quantity}
        )

    assert post("D0001").json()["total"] == 343
    assert post("D0001").json()["total"] == 686
    for qty in (0, -1, 1.5, True):
        assert post("D0001", qty).status_code == 422
    assert post("D0001").status_code == 409
    assert post("D0151").status_code == 409
    assert post("D0501").status_code == 409
    assert call(client, token, "view_cart")["quantities"] == {"D0001": 2}
    assert (
        client.put("/api/cart/items/D0001", headers=h, json={"quantity": 1}).json()[
            "total"
        ]
        == 343
    )
    cart = post("D0005", 2).json()
    assert cart["total"] == 915 and cart["eta_minutes"] == 30
    assert sum(item["subtotal"] for item in cart["lines"]) == 915
    cid = call(client, token, "preview_order")["confirmation_id"]
    assert client.delete("/api/cart/items/D0001", headers=h).json()["total"] == 572
    assert (
        client.post("/api/orders", headers=h, json={"confirmation_id": cid}).status_code
        == 409
    )
    assert client.delete("/api/cart", headers=h).json()["total"] == 0
    assert client.post("/api/orders/preview", headers=h).status_code == 409


def test_closed_and_foreign_restaurants(client, monkeypatch):
    token = login(client)
    h = auth(token)
    available = client.get("/api/restaurants", headers=h).json()
    assert available and all(
        restaurants[r["restaurant_id"]]["is_open"] for r in available
    )
    for rid in ("R013", "R021", "R999"):
        assert client.get(f"/api/restaurants/{rid}/menu", headers=h).status_code == 404
    assert (
        client.post("/api/cart/items", headers=h, json={"dish_id": "D0301"}).status_code
        == 409
    )
    call(client, token, "add_to_cart", dish_id="D0001")
    cid = call(client, token, "preview_order")["confirmation_id"]
    monkeypatch.setitem(restaurants["R001"], "is_open", False)
    assert (
        client.post("/api/orders", headers=h, json={"confirmation_id": cid}).status_code
        == 409
    )
    assert client.get("/api/orders", headers=h).json() == []
    assert client.delete("/api/cart", headers=h).status_code == 200


def test_atomic_swap_and_rejected_cart_mutations(client):
    token = login(client, diet="veg", budget=500)
    h = auth(token)
    old = client.post("/api/cart/items", headers=h, json={"dish_id": "D0001"}).json()
    for bad in (
        {"D0002": 1},
        {"D0001": 2},
        {"D9999": 1},
        {"D0001": -1},
        {"D0001": True},
    ):
        assert client.put(
            "/api/cart", headers=h, json={"quantities": bad}
        ).status_code in (409, 422)
        assert call(client, token, "view_cart") == old
    swapped = (
        client.put("/api/cart", headers=h, json={"quantities": {"D0004": 1}})
        .raise_for_status()
        .json()
    )
    assert swapped["quantities"] == {"D0004": 1}
    assert swapped["total"] == 286
    assert client.delete("/api/cart/items/D0001", headers=h).status_code == 404


def test_rest_mcp_checkout_owner_and_double_confirmation(client):
    token = login(client)
    h = auth(token)
    other = auth(login(client))
    assert client.post("/api/orders", headers=h, json={}).status_code == 422
    call(client, token, "add_to_cart", dish_id="D0001", quantity=6)
    initial = client.post("/api/orders/preview", headers=h).json()
    assert initial["total"] == 2058 and initial["needs_second_confirmation"]
    first = {"confirmation_id": initial["confirmation_id"]}
    assert client.post("/api/orders", headers=other, json=first).status_code == 409
    again = client.post("/api/orders", headers=h, json=first).raise_for_status().json()
    assert not again["needs_second_confirmation"]
    assert client.get("/api/orders", headers=h).json() == []
    assert client.post("/api/orders", headers=h, json=first).status_code == 409
    order = call(client, token, "place_order", confirmation_id=again["confirmation_id"])
    url = "/api/orders/" + order["order_id"]
    assert client.get(url, headers=h).json() == order
    assert client.get("/api/orders", headers=h).json() == [order]
    assert client.get("/api/orders", headers=other).json() == []
    assert client.get(url, headers=other).status_code == 404
    assert client.post(url + "/cancel", headers=other).status_code == 404
    assert client.get("/api/cart", headers=h).json()["total"] == 0


def test_simulator_persists_without_tracking(client, engine, monkeypatch):
    now = 2_500_000_000
    monkeypatch.setattr(checkout, "time", lambda: now)
    token = login(client)
    h = auth(token)
    client.post(
        "/api/cart/items", headers=h, json={"dish_id": "D0001"}
    ).raise_for_status()
    cid = client.post("/api/orders/preview", headers=h).json()["confirmation_id"]
    order = (
        client.post("/api/orders", json={"confirmation_id": cid}, headers=h)
        .raise_for_status()
        .json()
    )
    assert order["status"] == "PLACED"
    assert tick(engine, now + 29.99) == 0
    for status in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        now += 30
        assert tick(engine, now) == 1
        with engine.connect() as db:
            assert db.scalar(select(Purchase.snapshot))["status"] == status
        assert tick(engine, now) == 0
        assert tick(engine, now - 30) == 0
    assert (
        call(client, token, "track_order", order_id=order["order_id"])["status"]
        == "DELIVERED"
    )


@pytest.mark.parametrize(
    ("seconds", "expected"), [(0, 200), (30, 200), (59.99, 200), (60, 409), (120, 409)]
)
def test_cancellation_cutoff(client, monkeypatch, seconds, expected):
    now = 2_500_000_000
    monkeypatch.setattr(checkout, "time", lambda: now)
    token = login(client)
    h = auth(token)
    call(client, token, "add_to_cart", dish_id="D0001")
    cid = call(client, token, "preview_order")["confirmation_id"]
    order = call(client, token, "place_order", confirmation_id=cid)
    url = "/api/orders/" + order["order_id"]
    now += seconds
    assert client.post(url + "/cancel", headers=h).status_code == expected
    now += 300
    if expected == 200:
        assert client.post(url + "/cancel", headers=h).json()["status"] == "CANCELLED"
    status = client.get(url, headers=h).json()["status"]
    assert status == ("CANCELLED" if expected == 200 else "DELIVERED")


def test_concurrent_adds(client):
    token = login(client)

    def add(_):
        return (
            client.post(
                "/api/cart/items", headers=auth(token), json={"dish_id": "D0001"}
            )
            .raise_for_status()
            .json()["total"]
        )

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(add, range(2))) == [343, 686]
    assert call(client, token, "view_cart")["quantities"] == {"D0001": 2}


def test_zero_spice_and_cuisine_query(client):
    token = login(client)
    h = auth(token)
    desserts = call(client, token, "search_restaurants", query="Rasmalai")
    assert any(r["restaurant_id"] == "R007" for r in desserts)
    mild = (
        client.get("/api/restaurants", headers=h, params={"max_spice": 0})
        .raise_for_status()
        .json()
    )
    assert mild and all(d["spice_level"] == 0 for r in mild for d in r["dishes"])
    assert mild == call(client, token, "search_restaurants", max_spice=0)
    chinese = call(client, token, "search_restaurants", query="chinese")
    assert any(r["restaurant_id"] == "R019" for r in chinese)


def test_complete_catalogue_visibility():
    observed = set()
    closed = set()
    for city in {r["city"] for r in restaurants.values()}:
        profile = Profile(city=city, diet="nonveg", budget=5000)
        found = search(profile, Filters())
        assert {r.restaurant_id for r in found} == {
            key for key, r in restaurants.items() if r["city"] == city and r["is_open"]
        }
        for r in found:
            full = menu(profile, r.restaurant_id)
            assert len(full.dishes) == 25
            observed.update(d.id for d in full.dishes)
        for key, r in restaurants.items():
            if r["city"] != city or r["is_open"]:
                continue
            closed.add(key)
            with pytest.raises(Unavailable):
                menu(profile, key)
            dish = next(d for d in dishes.values() if d["restaurant_id"] == key)
            with pytest.raises(CommerceError, match="open"):
                checkout.Session(profile).add(dish["id"], 1, False)
    assert len(closed) == 9
    assert observed == {
        key for key, d in dishes.items() if d["restaurant_id"] not in closed
    }


@pytest.mark.parametrize(("price", "extra"), [(2000, False), (2001, True)])
def test_confirmation_threshold(monkeypatch, price, extra):
    monkeypatch.setitem(dishes["D0001"], "price", price)
    state = checkout.Session(Profile(city="Bengaluru", diet="veg", budget=price))
    state.add("D0001", 1, False)
    preview = state.preview()
    assert preview.needs_second_confirmation is extra
    result = state.place(preview.confirmation_id)
    assert isinstance(result, Preview) is extra
    assert bool(state.orders) is not extra
