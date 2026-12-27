import pytest
from fastapi.testclient import TestClient
from test_auth import PROFILE, auth
from test_mcp_contract import raw

from app.main import create_app
from app.mcp.auth import RESOURCE, transport_settings
from app.services.commerce import Commerce

ORIGIN = "https://mcp.twiggy.test:8443"


@pytest.mark.parametrize(
    "origin",
    [
        "http://twiggy.test",
        "https://*.test",
        ORIGIN + "/mcp",
        "https://user@twiggy.test",
        "https://twiggy.test:0",
    ],
)
def test_bad_origin(monkeypatch, origin):
    monkeypatch.setenv("TWIGGY_PUBLIC_ORIGIN", origin)
    with pytest.raises(ValueError):
        transport_settings()


def test_https_transport(monkeypatch, engine):
    monkeypatch.setenv("TWIGGY_PUBLIC_ORIGIN", ORIGIN)
    with TestClient(create_app(engine), base_url=ORIGIN) as client:
        assert client.get("http://mcp.twiggy.test:8443/api/health").status_code == 400
        token = client.post("/api/eval/token", json=PROFILE).json()["token"]
        for method in ("GET", "POST", "DELETE"):
            response = client.request(method, "/mcp")
            assert (
                response.status_code == 401
                and response.headers["www-authenticate"]
                == f'Bearer resource_metadata="{ORIGIN}{RESOURCE}/mcp"'
            )
        duplicate = list(auth(token).items()) * 2
        assert client.post("/mcp", headers=duplicate).status_code == 401
        client.headers["Origin"] = ORIGIN
        assert raw(client, token, "tools/list").status_code == 200
        assert (
            raw(client, token, "tools/list", {"padding": "x" * 65536}).status_code
            == 413
        )
        client.headers["Origin"] = "https://other.test"
        assert raw(client, token, "tools/list").status_code == 403
        client.headers["Origin"] = ORIGIN
        client.headers["Host"] = "other.test"
        assert raw(client, token, "tools/list").status_code == 421


def test_error_redaction(monkeypatch, engine):
    def broken_cart(self):
        raise RuntimeError("private-database-detail")

    monkeypatch.setattr(Commerce, "cart", broken_cart)
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as client:
        token = client.post("/api/eval/token", json=PROFILE).json()["token"]
        for name, args in [
            ("view_cart", {}),
            ("get_menu", {"restaurant_id": "private-invalid-value"}),
        ]:
            r = raw(client, token, "tools/call", {"name": name, "arguments": args})
            assert r.json()["result"]["isError"]
            assert "private-" not in r.text
