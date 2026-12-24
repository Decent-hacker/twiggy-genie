from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.api.auth import digest
from app.database.models import Basket, Login, Purchase, User
from app.main import create_app

PROFILE = {
    "city": "Bengaluru",
    "diet": "veg",
    "budget": 500,
    "address": "Indiranagar",
    "allergens": ["peanut"],
}
ACCOUNT = {"email": "food@example.com", "password": "a-test-password"}
SIGNUP = {**ACCOUNT, "profile": PROFILE}


def auth(token):
    return {"Authorization": "Bearer " + token}


def rpc(client, token, name, **args):
    headers = {**auth(token), "Accept": "application/json, text/event-stream"}
    r = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        },
    )
    return r.raise_for_status().json()["result"]


def call(client, token, name, reject=False, **args):
    result = rpc(client, token, name, **args)
    assert result["isError"] == reject, result
    if not reject:
        value = result["structuredContent"]
        return value.get("result", value)
    return result


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval(engine, diet):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as client:
        body = {"diet": diet, "city": "Pune", "budget": 500, "allergens": ["peanuts"]}
        tokens = [
            client.post("/api/eval/token", json=body).json()["token"] for _ in range(2)
        ]
        assert tokens[0] != tokens[1]
        for token in tokens:
            p = client.get("/api/profile", headers=auth(token)).json()
            assert p["diet"] == diet and p["allergens"] == ["peanut"]
            assert (
                client.put(
                    "/api/profile", headers=auth(token), json=PROFILE
                ).status_code
                == 403
            )
        with engine.connect() as conn:
            assert len(set(conn.scalars(select(Login.user_id)))) == 2


def test_login_and_expiry(engine):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/profile").status_code == 401
        bad = c.post("/api/auth/signup", json={**SIGNUP, "password": "short"})
        assert bad.status_code == 422 and "short" not in bad.text
        assert c.post("/api/auth/signup", json=SIGNUP).status_code == 201
        assert (
            c.post(
                "/api/auth/signup", json={**SIGNUP, "email": "FOOD@example.com"}
            ).status_code
            == 409
        )
        assert (
            c.post(
                "/api/auth/login", json={**ACCOUNT, "password": "incorrect-password"}
            ).status_code
            == 401
        )
        token = c.post("/api/auth/login", json=ACCOUNT).json()["token"]
        with engine.begin() as db:
            assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
            assert token not in db.scalars(select(Login.digest)).all()
            db.execute(
                update(Login).where(Login.digest == digest(token)).values(expires_at=0)
            )
        assert c.get("/api/profile", headers=auth(token)).status_code == 401
        assert c.post("/mcp", headers=auth(token)).status_code == 401


def test_browser_cookie(engine):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        web = {"X-Twiggy-Client": "web"}
        response = c.post("/api/auth/signup", json=SIGNUP, headers=web)
        assert (
            "token" not in response.json()
            and "HttpOnly" in response.headers["set-cookie"]
        )
        assert c.get("/api/profile").status_code == 401
        assert c.get("/api/profile", headers=web).status_code == 200
        assert c.post("/mcp", headers=web).status_code == 401
        assert c.post("/api/auth/logout", headers=web).status_code == 204
        assert c.get("/api/profile", headers=web).status_code == 401


def test_restart_isolation_and_race(engine):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        a = c.post("/api/auth/signup", json=SIGNUP).json()["token"]
        b = c.post("/api/eval/token", json=PROFILE).json()["token"]
        call(c, a, "add_to_cart", dish_id="D0001")
        cid = call(c, a, "preview_order")["confirmation_id"]
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        other = c.post("/api/auth/login", json=ACCOUNT).json()["token"]
        assert call(c, other, "view_cart")["total"] == 343
        assert call(c, b, "view_cart")["total"] == 0
        for token in (b, other):
            call(c, token, "place_order", reject=True, confirmation_id=cid)

        def place(_):
            return rpc(c, a, "place_order", confirmation_id=cid)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(place, range(2)))
        success, failure = sorted(results, key=lambda r: r["isError"])
        assert not success["isError"] and failure["isError"]
        assert "Invalid or expired confirmation" in failure["content"][0]["text"]
        order_id = success["structuredContent"]["result"]["order_id"]
        with engine.connect() as db:
            assert db.scalars(select(Purchase.id)).all() == [order_id]
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        for tool in ("track_order", "cancel_order"):
            call(c, b, tool, reject=True, order_id=order_id)
        assert call(c, other, "track_order", order_id=order_id)["order_id"] == order_id
        assert c.post("/api/auth/logout", headers=auth(a)).status_code == 204
        assert c.post("/mcp", headers=auth(a)).status_code == 401
        assert c.get("/api/profile", headers=auth(other)).status_code == 200


def test_profile_and_preview_expiry(engine):
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        a = c.post("/api/auth/signup", json=SIGNUP).json()["token"]
        call(c, a, "add_to_cart", dish_id="D0001")
        old = call(c, a, "preview_order")["confirmation_id"]
        with engine.begin() as db:
            db.execute(update(Basket).values(expires_at=0))
        call(c, a, "place_order", reject=True, confirmation_id=old)
        cid = call(c, a, "preview_order")["confirmation_id"]
        for invalid in (
            {"budget": 0},
            {"allergens": ["unknown"]},
            {"latitude": 25},
            {"user_id": "other"},
        ):
            assert (
                c.put(
                    "/api/profile", headers=auth(a), json={**PROFILE, **invalid}
                ).status_code
                == 422
            )
        new = {**PROFILE, "diet": "jain", "budget": 300, "address": "Koramangala"}
        assert c.put("/api/profile", headers=auth(a), json=new).status_code == 200
        assert call(c, a, "view_cart")["total"] == 0
        call(c, a, "place_order", reject=True, confirmation_id=cid)
        call(c, a, "add_to_cart", reject=True, dish_id="D0001")
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/profile", headers=auth(a)).json()["address"] == "Koramangala"
