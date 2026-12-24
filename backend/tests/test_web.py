from fastapi.testclient import TestClient

from app.main import create_app


def site(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>Twiggy</title>")
    (tmp_path / "tiffin.svg").write_text("<svg/>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("secret")
    return tmp_path


def test_frontend_routes(engine, tmp_path):
    client = TestClient(create_app(engine, site(tmp_path)))
    root = client.get("/")
    assert root.status_code == 200 and "Twiggy" in root.text
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/tiffin.svg").text == "<svg/>"
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/api/health").json()["restaurants"] > 0


def test_no_path_traversal(engine, tmp_path):
    client = TestClient(create_app(engine, site(tmp_path)))
    for path in (
        "/assets/../../secret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/assets/..%2f..%2fsecret.txt",
        "/assets//etc/passwd",
        "/index.html",
        "/secret.txt",
    ):
        response = client.get(path)
        assert "secret" not in response.text
        assert response.status_code in (404, 400, 401)


def test_mcp_and_api_stay_protected(engine, tmp_path):
    client = TestClient(create_app(engine, site(tmp_path)))
    assert client.get("/mcp").status_code == 401
    assert client.post("/mcp", json={}).status_code == 401
    assert client.get("/nope").status_code == 404


def test_missing_frontend_is_skipped(engine, tmp_path):
    client = TestClient(create_app(engine, tmp_path / "absent"))
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_head_matches_get(tmp_path):
    client = TestClient(create_app(frontend=site(tmp_path)))
    for path in ("/", "/tiffin.svg", "/api/health"):
        get = client.get(path)
        head = client.head(path)
        assert head.status_code == get.status_code == 200
        assert head.content == b""
        assert head.headers == get.headers


def test_head_keeps_mcp_protected(tmp_path):
    client = TestClient(create_app(frontend=site(tmp_path)))
    assert client.head("/mcp").status_code == 401
    assert client.head("/nope").status_code == 404
