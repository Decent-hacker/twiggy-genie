"""Deployed-shape flow: HTTPS public origin behind a trusted reverse proxy.

The ASGI app is wrapped in uvicorn's proxy-headers middleware (as start.sh does
with --proxy-headers) and driven over plain-HTTP TestClient transport with
X-Forwarded-* headers, exactly what a TLS-terminating proxy would send. All
accounts and data are synthetic; nothing here needs credentials or .env files.
"""

import json
from http.cookies import SimpleCookie

import pytest
from fastapi.testclient import TestClient
from test_auth import PROFILE, SIGNUP, auth
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api import public_limits as pl
from app.api.auth import COOKIE
from app.main import create_app

HOST = "twiggy.example.test"
ORIGIN = "https://" + HOST
PROXY = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"}
WEB = {"X-Twiggy-Client": "web", **PROXY}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "synthetic", "version": "0"},
    },
}


@pytest.fixture(autouse=True)
def public_env(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("TWIGGY_SECURE_COOKIE", raising=False)
    for name in (
        "TWIGGY_CHAT_PER_IP_PER_MINUTE",
        "TWIGGY_CHAT_GLOBAL_PER_MINUTE",
        "TWIGGY_CHAT_MAX_TURNS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TWIGGY_PUBLIC_ORIGIN", ORIGIN)
    pl.reset()
    yield
    pl.reset()


def site(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>Twiggy</title>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    return tmp_path


def served(engine, tmp_path, trusted="*"):
    app = create_app(engine, site(tmp_path))
    return ProxyHeadersMiddleware(app, trusted_hosts=trusted)


@pytest.fixture
def client(engine, tmp_path):
    with TestClient(served(engine, tmp_path), base_url="http://" + HOST) as c:
        c.cookies.clear()
        yield c


def signup(c, body=SIGNUP):
    r = c.post("/api/auth/signup", headers=WEB, json=body)
    assert r.status_code == 201, r.text
    cookie = SimpleCookie()
    cookie.load(r.headers["set-cookie"])
    return r, cookie[COOKIE]


def cookie_header(morsel):
    # The jar would drop a Secure cookie on http transport, so replay it by hand
    # the way a browser on the https origin would.
    return {"Cookie": f"{COOKIE}={morsel.value}"}


def turn(c, morsel, message, preview=None, headers=None):
    r = c.post(
        "/api/genie",
        headers={**WEB, **cookie_header(morsel), **(headers or {})},
        json={"message": message, "preview_id": preview},
    )
    assert r.status_code == 200, r.text
    assert morsel.value not in r.text
    assert "confirmation_id" not in r.text
    events = [json.loads(line) for line in r.iter_lines()]
    assert not [e for e in events if e["type"] == "error"], events
    return {
        **{e["type"]: e for e in events},
        "reply": "".join(e["text"] for e in events if e["type"] == "text"),
        "tools": [e["name"] for e in events if e["type"] == "tool"],
    }


def test_static_frontend_and_https_enforcement(client):
    assert "Twiggy" in client.get("/", headers=PROXY).text
    assert client.get("/assets/app.js", headers=PROXY).text == "console.log(1)"
    assert client.get("/api/health", headers=PROXY).status_code == 200
    # Without the proxy's forwarded scheme the app sees http and refuses.
    assert client.get("/").status_code == 400
    assert client.get("/api/health").status_code == 400


def test_untrusted_peer_cannot_spoof_https(engine, tmp_path):
    app = served(engine, tmp_path, trusted="10.9.9.9")
    with TestClient(app, base_url="http://" + HOST) as c:
        r = c.post("/api/auth/signup", headers=WEB, json=SIGNUP)
        assert r.status_code == 400 and "set-cookie" not in r.headers


def test_signup_sets_secure_cookie_without_leaking_token(client):
    r, morsel = signup(client)
    assert r.headers["cache-control"] == "no-store"
    assert morsel["secure"] and morsel["httponly"]
    assert morsel["samesite"].lower() == "strict" and morsel["path"] == "/api"
    assert "token" not in r.json() and morsel.value not in r.text
    assert (
        client.get("/api/profile", headers={**WEB, **cookie_header(morsel)}).json()[
            "city"
        ]
        == PROFILE["city"]
    )


def test_genie_preview_decline_then_approve(client):
    _, morsel = signup(client)
    first = turn(client, morsel, "add D0001")
    assert first["preview"]["cart"]["total"] == 343
    handle = first["preview"]["preview_id"]
    assert "order" not in turn(client, morsel, "no", handle)
    assert "order" not in turn(client, morsel, "yes", handle)
    fresh = turn(client, morsel, "preview order")["preview"]["preview_id"]
    placed = turn(client, morsel, "yes", fresh)
    assert placed["order"]["order"]["status"] == "PLACED"
    assert "order" not in turn(client, morsel, "yes", fresh)


def test_cookie_requires_web_client_header_and_cross_site_replay_fails(client):
    _, morsel = signup(client)
    plain = {**PROXY, **cookie_header(morsel)}  # no X-Twiggy-Client marker
    assert (
        client.post("/api/genie", headers=plain, json={"message": "hi"}).status_code
        == 401
    )
    assert client.get("/api/profile", headers=plain).status_code == 401


def test_mcp_protected_across_origins(client):
    _, morsel = signup(client)
    token = client.post(
        "/api/eval/token", headers=PROXY, json={**PROFILE, "budget": 5000}
    ).json()["token"]
    base = {**MCP_HEADERS, **PROXY}

    # Cookie alone never authenticates MCP; bearer is mandatory.
    cookie_only = client.post(
        "/mcp", headers={**base, **cookie_header(morsel)}, json=INIT
    )
    assert cookie_only.status_code == 401
    assert client.post("/mcp", headers=base, json=INIT).status_code == 401

    # Same-origin bearer works.
    ok = client.post(
        "/mcp", headers={**base, **auth(token), "Origin": ORIGIN}, json=INIT
    )
    assert ok.status_code == 200, ok.text

    # Foreign Origin / rebound Host are rejected even with a valid token.
    evil = client.post(
        "/mcp",
        headers={**base, **auth(token), "Origin": "https://evil.example"},
        json=INIT,
    )
    assert evil.status_code in (400, 403, 421)
    rebound = client.post(
        "/mcp",
        headers={**base, **auth(token), "Host": "evil.example"},
        json=INIT,
    )
    assert rebound.status_code in (400, 403, 421)


def test_unauthenticated_requests_do_not_consume_chat_limiter(client, monkeypatch):
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "1")
    monkeypatch.setenv("TWIGGY_CHAT_GLOBAL_PER_MINUTE", "1")
    monkeypatch.setenv("TWIGGY_CHAT_MAX_TURNS", "1")
    body = {"message": "add D0001"}
    for headers in (
        WEB,
        {**PROXY},
        {**WEB, "Cookie": f"{COOKIE}=forged"},
        {**PROXY, **auth("forged")},
    ):
        assert client.post("/api/genie", headers=headers, json=body).status_code == 401
    assert not pl._global_hits and not pl._ip_hits and pl._total_calls == 0

    _, morsel = signup(client)
    turn(client, morsel, "add D0001")  # the single budgeted turn is still available
    assert pl._total_calls == 1


def test_chat_limiter_applies_after_auth_per_forwarded_client(client, monkeypatch):
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "1")
    _, morsel = signup(client)
    turn(client, morsel, "add D0001")

    limited = client.post(
        "/api/genie",
        headers={**WEB, **cookie_header(morsel)},
        json={"message": "hello"},
    )
    assert limited.status_code == 429
    assert 1 <= int(limited.headers["retry-after"]) <= 60
    assert morsel.value not in limited.text

    # Unauthenticated callers from the limited address still get 401, not 429.
    assert (
        client.post("/api/genie", headers=WEB, json={"message": "x"}).status_code == 401
    )

    # A different client address, as reported by the trusted proxy, has its own bucket.
    other = {**WEB, "X-Forwarded-For": "203.0.113.99"}
    assert turn(client, morsel, "view cart", headers=other)["reply"]
