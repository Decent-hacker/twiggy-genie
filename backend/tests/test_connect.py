"""Signing in to /mcp from ChatGPT, Claude and other apps, with the user's own account."""

from base64 import urlsafe_b64encode
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session
from test_auth import PROFILE, auth
from test_mcp_contract import raw

from app.api import connect
from app.api.auth import digest
from app.database.models import Login
from app.main import create_app

WEB = {"X-Twiggy-Client": "web"}
CHATGPT = "https://chatgpt.com/connector/oauth/abc123"
VERIFIER = "v" * 64
CHALLENGE = urlsafe_b64encode(sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


@pytest.fixture(autouse=True)
def fresh_limit():
    with connect.limit.lock:
        connect.limit.hits.clear()
        connect.limit.window.clear()


def signup(client, email="connect@example.com"):
    body = {
        "email": email,
        "password": "a long password",
        "profile": {**PROFILE, "address": "12 MG Road"},
    }
    assert client.post("/api/auth/signup", json=body, headers=WEB).status_code == 201


def register(client, *uris, **extra):
    body = {
        "redirect_uris": list(uris or [CHATGPT]),
        "client_name": "An app",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        **extra,
    }
    return client.post("/register", json=body)


def ask(client, app, **changes):
    """What the app opens in the user's browser."""
    params = {
        "response_type": "code",
        "client_id": app,
        "redirect_uri": CHATGPT,
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "their-state",
        "resource": "http://127.0.0.1:8000/mcp",
        **changes,
    }
    params = {name: value for name, value in params.items() if value is not None}
    return client.get("/authorize", params=params, follow_redirects=False)


def waiting(client, app, **changes):
    """The id of the question that the Allow page shows."""
    response = ask(client, app, **changes)
    assert response.status_code == 302, response.text
    path, _, key = response.headers["location"].partition("#")
    assert path == "/connect"
    return key


def answer(client, key, allow=True, headers=WEB):
    return client.post(f"/api/connect/{key}", json={"allow": allow}, headers=headers)


def sent_back(response):
    assert response.status_code == 200, response.text
    url = urlsplit(response.json()["redirect"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == CHATGPT
    return {name: values[0] for name, values in parse_qs(url.query).items()}


def exchange(client, app, code, **changes):
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": app,
        "redirect_uri": CHATGPT,
        "code_verifier": VERIFIER,
        "resource": "http://127.0.0.1:8000/mcp",
        **changes,
    }
    return client.post("/token", data=form)


def connected(client):
    app = register(client).json()["client_id"]
    code = sent_back(answer(client, waiting(client, app)))["code"]
    return exchange(client, app, code).json()["access_token"]


def test_an_app_finds_out_how_to_sign_in(client):
    refused = client.post("/mcp")
    place = "http://127.0.0.1:8000/.well-known/oauth-protected-resource/mcp"
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"] == f'Bearer resource_metadata="{place}"'
    for path in ("", "/mcp"):
        about = client.get("/.well-known/oauth-protected-resource" + path).json()
        assert about["resource"] == "http://127.0.0.1:8000/mcp"
        assert about["authorization_servers"] == ["http://127.0.0.1:8000"]
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == "http://127.0.0.1:8000"
    assert server["authorization_endpoint"] == "http://127.0.0.1:8000/authorize"
    assert server["token_endpoint"] == "http://127.0.0.1:8000/token"
    assert server["registration_endpoint"] == "http://127.0.0.1:8000/register"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["token_endpoint_auth_methods_supported"] == ["none"]


def test_public_addresses_use_the_public_origin(monkeypatch, engine):
    origin = "https://mcp.twiggy.test:8443"
    monkeypatch.setenv("TWIGGY_PUBLIC_ORIGIN", origin)
    with TestClient(create_app(engine), base_url=origin) as client:
        server = client.get(
            "/.well-known/oauth-authorization-server", headers={"Host": "evil.test"}
        ).json()
    assert server["issuer"] == origin
    assert server["token_endpoint"] == origin + "/token"


def test_the_app_uses_the_account_of_the_user_who_allowed_it(client):
    signup(client)
    item = {"dish_id": "D0001", "quantity": 1}
    assert client.post("/api/cart/items", json=item, headers=WEB).status_code == 200
    app = register(client).json()["client_id"]
    key = waiting(client, app)
    question = client.get(f"/api/connect/{key}").json()
    assert question == {"app": "ChatGPT", "host": "chatgpt.com"}
    back = sent_back(answer(client, key))
    assert back["state"] == "their-state"
    reply = exchange(client, app, back["code"])
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    body = reply.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 7 * 24 * 3600
    cart = raw(
        client,
        body["access_token"],
        "tools/call",
        {"name": "view_cart", "arguments": {}},
    )
    assert cart.json()["result"]["structuredContent"]["quantities"] == {"D0001": 1}


def test_no_code_without_a_signed_in_yes(client):
    app = register(client).json()["client_id"]
    key = waiting(client, app)
    assert answer(client, key).status_code == 401
    signup(client)
    # Another site cannot send this header, and a token must not make more tokens.
    assert answer(client, key, headers={}).status_code == 401
    token = client.post("/api/eval/token", json=PROFILE).json()["token"]
    assert answer(client, key, headers={**WEB, **auth(token)}).status_code == 401
    back = sent_back(answer(client, key, allow=False))
    assert back == {"error": "access_denied", "state": "their-state"}
    assert answer(client, key).status_code == 404


def test_a_code_works_once_for_the_app_that_asked(client):
    signup(client)
    app = register(client).json()["client_id"]
    other = register(client, "https://claude.ai/api/mcp/auth_callback").json()
    code = sent_back(answer(client, waiting(client, app)))["code"]
    wrong = [
        {"code_verifier": "x" * 64},
        {"redirect_uri": "https://chatgpt.com/connector/oauth/other"},
        {"client_id": other["client_id"]},
    ]
    for change in wrong:
        assert exchange(client, app, code, **change).status_code == 400, change
    assert exchange(client, app, "invented").status_code == 400
    assert exchange(client, app, code).status_code == 200
    assert exchange(client, app, code).json()["error"] == "invalid_grant"


def test_questions_and_codes_expire(client, monkeypatch):
    signup(client)
    app = register(client).json()["client_id"]
    key = waiting(client, app)
    code = sent_back(answer(client, waiting(client, app)))["code"]
    now = connect.time()
    monkeypatch.setattr(connect, "time", lambda: now + connect.ASK_FOR + 1)
    assert client.get(f"/api/connect/{key}").status_code == 404
    assert answer(client, key).status_code == 404
    assert exchange(client, app, code).json()["error"] == "invalid_grant"


@pytest.mark.parametrize(
    "uri",
    [
        "https://evil.test/callback",
        "https://chatgpt.com.evil.test/callback",
        "https://evil.test@chatgpt.com/callback",
        "https://chatgpt.com:8443/callback",
        "http://chatgpt.com/callback",
        "https://chatgpt.com/callback#part",
        "http://127.0.0.1.evil.test/callback",
        "javascript://chatgpt.com/%0aalert(1)",
        "data:text/html,hello",
    ],
)
def test_codes_only_go_to_known_apps(client, uri):
    refused = register(client, CHATGPT, uri)
    assert refused.status_code == 400
    assert refused.json()["error"] == "invalid_redirect_uri"
    # The same check runs again on an id that this server did not make.
    made_up = connect.client_id([uri])
    assert ask(client, made_up, redirect_uri=uri).status_code == 400


@pytest.mark.parametrize(
    ("uri", "app", "host"),
    [
        ("https://claude.ai/api/mcp/auth_callback", "Claude", "claude.ai"),
        ("https://claude.com/api/mcp/auth_callback", "Claude", "claude.com"),
        (
            "https://oauth-redirect.googleusercontent.com/r/project",
            "Gemini",
            "oauth-redirect.googleusercontent.com",
        ),
        ("http://localhost:33418/callback", "an app on this computer", "localhost"),
        ("http://127.0.0.1:9/callback", "an app on this computer", "127.0.0.1"),
        ("http://[::1]:9/callback", "an app on this computer", "[::1]"),
    ],
)
def test_the_page_names_the_app_by_its_address(client, uri, app, host):
    # Anyone can register with any name, so the name in the request is never shown.
    made = register(client, uri, client_name="ChatGPT by OpenAI").json()
    key = waiting(client, made["client_id"], redirect_uri=uri)
    assert client.get(f"/api/connect/{key}").json() == {"app": app, "host": host}


def test_bad_requests_never_reach_the_page(client):
    app = register(client).json()["client_id"]
    assert ask(client, "unknown").status_code == 400
    assert ask(client, app + "x").status_code == 400
    other = "https://chatgpt.com/connector/oauth/other"
    assert ask(client, app, redirect_uri=other).status_code == 400
    for change in (
        {"code_challenge": None},
        {"code_challenge_method": "plain"},
        {"response_type": "token"},
        {"resource": "https://another.test/mcp"},
    ):
        response = ask(client, app, **change)
        assert response.status_code == 302, change
        assert response.headers["location"].startswith(CHATGPT + "?error="), change


@pytest.mark.parametrize("made_up", ["x", "[]", "5", '"abc"', "[null]", "[" * 30000])
def test_an_invented_id_is_refused(client, made_up):
    app = "app." + urlsafe_b64encode(made_up.encode()).decode().rstrip("=")
    assert ask(client, app).status_code == 400


def test_an_app_that_asks_for_a_secret_gets_none(client):
    signup(client)
    made = register(client, token_endpoint_auth_method="client_secret_post").json()
    assert made["token_endpoint_auth_method"] == "none"
    assert not made.get("client_secret")
    asked = waiting(client, made["client_id"], scope="anything")
    code = sent_back(answer(client, asked))["code"]
    assert exchange(client, made["client_id"], code).status_code == 200


def test_a_registered_app_survives_a_restart(engine):
    base = "http://127.0.0.1:8000"
    with TestClient(create_app(engine), base_url=base) as client:
        app = register(client).json()["client_id"]
    with TestClient(create_app(engine), base_url=base) as client:
        signup(client)
        code = sent_back(answer(client, waiting(client, app)))["code"]
        assert exchange(client, app, code).status_code == 200


def test_the_token_opens_the_tools_and_nothing_else(client):
    signup(client)
    token = connected(client)
    assert raw(client, token, "tools/list").status_code == 200
    client.cookies.clear()
    # The app must not be able to change the diet or the allergens.
    for method, path in (
        ("GET", "/api/profile"),
        ("PUT", "/api/profile"),
        ("GET", "/api/cart"),
        ("GET", "/api/chats"),
        ("POST", "/api/auth/logout"),
    ):
        body = {**PROFILE, "address": "x"} if method == "PUT" else None
        response = client.request(method, path, headers=auth(token), json=body)
        assert response.status_code == 401, path


def test_the_token_ends_after_a_week(client, engine):
    signup(client)
    token = connected(client)
    with Session(engine) as db, db.begin():
        db.execute(
            update(Login).where(Login.digest == digest(token)).values(expires_at=1)
        )
    assert raw(client, token, "tools/list").status_code == 401


def test_the_user_can_disconnect_every_app(client):
    signup(client, "other@example.com")
    others = connected(client)
    client.cookies.clear()
    signup(client)
    first, second = connected(client), connected(client)
    assert client.delete("/api/connect", headers=auth(first)).status_code == 401
    assert client.delete("/api/connect", headers=WEB).status_code == 204
    for token in (first, second):
        assert raw(client, token, "tools/list").status_code == 401
    assert raw(client, others, "tools/list").status_code == 200
    assert client.get("/api/profile", headers=WEB).status_code == 200


def test_the_token_of_the_evaluation_still_works(client):
    token = client.post("/api/eval/token", json=PROFILE).json()["token"]
    assert raw(client, token, "tools/list").status_code == 200
    assert client.get("/api/profile", headers=auth(token)).status_code == 200


def test_signing_in_is_limited(client):
    codes = [register(client).status_code for _ in range(connect.limit.attempts + 1)]
    assert codes[-2:] == [201, 429]


def test_the_page_can_answer_the_window_that_opened_it(engine, tmp_path):
    (tmp_path / "index.html").write_text("<title>Twiggy</title>")
    client = TestClient(create_app(engine, tmp_path), base_url="http://127.0.0.1:8000")
    page = client.get("/connect")
    assert page.status_code == 200 and "Twiggy" in page.text
    assert page.headers["cross-origin-opener-policy"] == "unsafe-none"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/").headers["cross-origin-opener-policy"] == "same-origin"
