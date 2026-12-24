from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, update
from test_auth import PROFILE, auth, call
from test_genie import login, turn

from app.database.models import Basket
from app.services.catalogue import dishes

HOST = {"allergens": [], "budget": 5000}


def add(c, token, dish="D0001", quantity=1):
    body = {"dish_id": dish, "quantity": quantity}
    return c.post("/api/cart/items", headers=auth(token), json=body)


def start(c, token):
    r = c.post("/api/group", headers=auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["expires_in_seconds"] == 3600
    return r.json()["invite"]


def look(c, token, invite):
    headers = {**auth(token), "X-Twiggy-Invite": invite}
    return c.get("/api/group/shared", headers=headers)


def give(c, token, invite, dish="D0001", quantity=1):
    return c.post(
        "/api/group/shared/items",
        headers={**auth(token), "X-Twiggy-Invite": invite},
        json={"dish_id": dish, "quantity": quantity},
    )


def cart(c, token):
    return c.get("/api/cart", headers=auth(token)).json()


@pytest.fixture
def group(client):
    host = login(client, **HOST)
    assert add(client, host).status_code == 200
    return host, login(client, **HOST), start(client, host)


def test_requires_login_and_items(client):
    for method, path in (
        ("GET", "/api/group"),
        ("POST", "/api/group"),
        ("DELETE", "/api/group"),
        ("GET", "/api/group/shared"),
    ):
        assert client.request(method, path).status_code == 401
    empty = login(client, **HOST)
    assert client.post("/api/group", headers=auth(empty)).status_code == 409
    assert not client.get("/api/group", headers=auth(empty)).json()["active"]


def test_guest_adds_to_host_cart_only(client, group):
    host, guest, invite = group
    r = give(client, guest, invite, quantity=2)
    assert r.status_code == 200
    assert r.json()["quantities"] == {"D0001": 3}
    assert cart(client, host)["quantities"] == {"D0001": 3}
    assert cart(client, guest)["quantities"] == {}
    shared = look(client, guest, invite)
    assert set(shared.json()) == {"cart", "menu"}
    # No address, email, budget or token of the host reaches the guest.
    for secret in ("address", "email", "budget", "Indiranagar", invite, "allergies"):
        assert secret not in shared.text


def test_invite_is_stored_as_digest(client, engine, group):
    with engine.connect() as db:
        stored = db.scalars(select(Basket.invite_digest)).all()
    assert group[2] not in stored


def test_bad_rotated_and_revoked_links(client, group):
    host, guest, invite = group
    for bad in ("", "x", "x" * 43):
        assert look(client, guest, bad).status_code == 404
        assert give(client, guest, bad).status_code == 404
    fresh = start(client, host)
    assert look(client, guest, invite).status_code == 404
    assert look(client, guest, fresh).status_code == 200
    # A guest cannot revoke the host's link.
    assert client.delete("/api/group", headers=auth(guest)).status_code == 204
    assert look(client, guest, fresh).status_code == 200
    assert client.delete("/api/group", headers=auth(host)).status_code == 204
    assert look(client, guest, fresh).status_code == 404
    assert give(client, guest, fresh).status_code == 404
    assert cart(client, host)["quantities"] == {"D0001": 1}


def test_link_expires(client, engine, group):
    host, guest, invite = group
    with engine.begin() as db:
        db.execute(update(Basket).values(invite_until=1.0))
    assert look(client, guest, invite).status_code == 404
    assert not client.get("/api/group", headers=auth(host)).json()["active"]


def test_guest_add_voids_host_approval(client, group):
    host, guest, invite = group
    preview = call(client, host, "preview_order")["confirmation_id"]
    assert give(client, guest, invite).status_code == 200
    call(client, host, "place_order", reject=True, confirmation_id=preview)
    assert client.get("/api/orders", headers=auth(host)).json() == []


def test_guest_add_voids_chat_approval(client, group):
    host, guest, invite = group
    handle = turn(client, host, "preview order")["preview"]["preview_id"]
    assert give(client, guest, invite).status_code == 200
    assert "order" not in turn(client, host, "yes", handle)


def test_checkout_ends_group_and_guest_cannot_check_out(client, group):
    host, guest, invite = group
    call(client, guest, "preview_order", reject=True)
    preview = call(client, host, "preview_order")["confirmation_id"]
    call(client, guest, "place_order", reject=True, confirmation_id=preview)
    assert "order_id" in call(client, host, "place_order", confirmation_id=preview)
    assert look(client, guest, invite).status_code == 404
    assert give(client, guest, invite).status_code == 404
    assert client.get("/api/orders", headers=auth(guest)).json() == []


def test_new_restaurant_or_cleared_cart_ends_group(client, group):
    host, guest, invite = group
    other = next(
        d["id"]
        for d in dishes.values()
        if d["restaurant_id"] != "R001"
        and d["veg_type"] == "veg"
        and client.get(
            f"/api/restaurants/{d['restaurant_id']}/menu", headers=auth(host)
        ).status_code
        == 200
    )
    r = client.put("/api/cart", headers=auth(host), json={"quantities": {other: 1}})
    assert r.status_code == 200
    assert look(client, guest, invite).status_code == 404
    invite = start(client, host)
    assert client.delete("/api/cart", headers=auth(host)).status_code < 300
    assert look(client, guest, invite).status_code == 404


def test_both_peoples_restrictions_apply(client):
    host = login(client, allergens=["gluten"], budget=5000)
    add(client, host)
    invite = start(client, host)
    guest = login(client, diet="nonveg", allergens=["peanut"], budget=5000)
    menu = look(client, guest, invite).json()["menu"]["dishes"]
    assert menu
    for dish in menu:
        assert dish["veg_type"] == "veg"
        assert not {"gluten", "peanut"} & set(dish["allergens"])
    # D0002 is non-veg, D0004 has gluten (host), D0010 has peanut (guest).
    for dish in ("D0002", "D0004", "D0010"):
        assert give(client, guest, invite, dish).status_code == 409
    assert give(client, guest, invite, "D9999").status_code == 404
    assert cart(client, host)["quantities"] == {"D0001": 1}


def test_host_budget_caps_guest(client):
    host = login(client, allergens=[], budget=700)
    add(client, host)
    invite = start(client, host)
    guest = login(client, allergens=[], budget=5000)
    assert give(client, guest, invite, quantity=2).status_code == 409
    assert give(client, guest, invite, quantity=1).status_code == 200
    assert look(client, guest, invite).json()["menu"]["dishes"] == []


@pytest.mark.parametrize("quantity", [0, -1, 1.5, "2"])
def test_invalid_quantities(client, group, quantity):
    host, guest, invite = group
    assert give(client, guest, invite, quantity=quantity).status_code in {409, 422}
    assert cart(client, host)["quantities"] == {"D0001": 1}


def test_wrong_city_and_self_join(client, group):
    host, _, invite = group
    far = login(client, city="Mumbai", **HOST)
    assert look(client, far, invite).status_code == 409
    assert give(client, far, invite).status_code == 409
    assert look(client, host, invite).status_code == 409


def test_concurrent_adds_are_all_kept(client, group):
    host, _, invite = group
    guests = [login(client, **HOST) for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda g: give(client, g, invite).status_code, guests))
    assert codes == [200] * 4
    assert cart(client, host)["quantities"] == {"D0001": 5}


def test_reciprocal_invites_do_not_deadlock(client, group):
    first, second, invite = group
    add(client, second)
    other = start(client, second)
    jobs = [(second, invite), (first, other)] * 4
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda j: give(client, *j).status_code, jobs))
    assert codes == [200] * 8


def test_profile_change_ends_group(client):
    account = {"email": "host@example.com", "password": "a-test-password"}
    profile = {**PROFILE, **HOST}
    r = client.post("/api/auth/signup", json={**account, "profile": profile})
    host = r.json()["token"]
    add(client, host)
    invite = start(client, host)
    guest = login(client, **HOST)
    # Saving identical details keeps the cart, so the link keeps working too.
    for budget, expected in ((5000, 200), (4000, 404)):
        r = client.put(
            "/api/profile", headers=auth(host), json={**profile, "budget": budget}
        )
        assert r.status_code == 200
        assert look(client, guest, invite).status_code == expected


def test_host_can_repair_cart_that_no_longer_validates(client, engine, group):
    host, _, _ = group
    with engine.begin() as db:
        db.execute(
            update(Basket)
            .where(Basket.invite_digest.is_not(None))
            .values(items={"D0001": 1, "D0002": 1})  # D0002 breaks the veg profile
        )
    r = client.delete("/api/cart/items/D0002", headers=auth(host))
    assert r.status_code < 300, r.text
    assert client.get("/api/group", headers=auth(host)).json()["active"]
