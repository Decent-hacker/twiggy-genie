import asyncio
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient

from app.response_headers import CSP, HSTS, ResponseHeaders
from app.web import mount_frontend

BASE = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
}


def build(tmp_path: Path) -> FastAPI:
    app = FastAPI()

    @app.get("/api/thing")
    def thing():
        return JSONResponse({"ok": 1}, headers={"Cache-Control": "public, max-age=600"})

    @app.post("/api/auth/login")
    def token():
        return {"token": "secret"}

    @app.get("/api/boom")
    def boom():
        raise HTTPException(409, "nope")

    @app.get("/api/stream")
    def stream():
        def chunks():
            yield "data: a\n\n"
            yield "data: b\n\n"

        return StreamingResponse(chunks(), media_type="text/event-stream")

    @app.get("/mcp")
    def mcp():
        return {"jsonrpc": "2.0"}

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>Twiggy</title>")
    (tmp_path / "tiffin.svg").write_text("<svg/>")
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)")
    mount_frontend(app, tmp_path)
    app.add_middleware(ResponseHeaders)
    return app


@pytest.fixture
def client(tmp_path):
    return TestClient(build(tmp_path))


def test_normal_api_response(client):
    r = client.get("/api/thing")
    assert r.status_code == 200
    for name, value in BASE.items():
        assert r.headers[name] == value
    assert r.headers["cache-control"] == "no-store"  # handler's "public" overridden
    assert r.headers["pragma"] == "no-cache"
    assert r.headers["content-security-policy"] == CSP
    assert "strict-transport-security" not in r.headers  # plain http


def test_token_and_mcp_never_cached(client):
    for r in (client.post("/api/auth/login"), client.get("/mcp"), client.get("/mcp/")):
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"


def test_error_responses_are_hardened(client):
    for path, status in (("/api/boom", 409), ("/api/missing", 404), ("/nope", 404)):
        r = client.get(path)
        assert r.status_code == status
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-frame-options"] == "DENY"
        assert "content-security-policy" in r.headers
    assert client.get("/api/thing", params={"x": "y"}).status_code == 200
    assert client.post("/api/thing").status_code == 405


def test_headers_not_duplicated(client):
    r = client.get("/api/thing")
    raw = [k.lower() for k, _ in r.headers.raw]
    assert raw.count(b"cache-control") == 1
    assert raw.count(b"x-content-type-options") == 1


def test_handler_set_security_header_is_kept(tmp_path):
    app = FastAPI()

    @app.get("/x")
    def x():
        return JSONResponse({}, headers={"Referrer-Policy": "same-origin"})

    app.add_middleware(ResponseHeaders)
    assert TestClient(app).get("/x").headers["referrer-policy"] == "same-origin"


def test_hsts_only_over_https_without_preload(tmp_path):
    r = TestClient(build(tmp_path), base_url="https://testserver").get("/api/thing")
    assert r.headers["strict-transport-security"] == HSTS
    assert "preload" not in HSTS.lower() and "includesubdomains" not in HSTS.lower()


def test_csp_fits_built_frontend():
    directives = dict(d.split(" ", 1) for d in CSP.split("; "))
    # WebAssembly for the hands-free speech detector. eval() stays blocked.
    assert directives["script-src"] == "'self' 'wasm-unsafe-eval'"
    assert directives["style-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["connect-src"] == "'self'"
    for banned in ("'unsafe-eval'", "'unsafe-inline'", "*", "blob:", "data: "):
        assert banned not in CSP
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "index.html"
    if not dist.is_file():
        pytest.skip("frontend not built")
    html = dist.read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)  # no inline scripts
    assert "<style" not in html and "style=" not in html
    assert not re.search(r"(src|href)=[\"']https?://", html)


def test_streaming_is_not_buffered(client):
    with client.stream("GET", "/api/stream") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "".join(r.iter_text()) == "data: a\n\ndata: b\n\n"


def test_streaming_chunks_pass_through_unchanged():
    sent = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        for i in range(3):
            await send(
                {"type": "http.response.body", "body": b"%d" % i, "more_body": True}
            )
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def run():
        async def send(message):
            sent.append(message)

        scope = {"type": "http", "path": "/mcp", "scheme": "http", "headers": []}
        await ResponseHeaders(app)(scope, None, send)

    asyncio.run(run())
    assert [m["type"] for m in sent] == ["http.response.start"] + [
        "http.response.body"
    ] * 4
    assert [m["body"] for m in sent[1:]] == [b"0", b"1", b"2", b""]
    assert sent[1]["more_body"] is True and sent[-1]["more_body"] is False
    assert (b"cache-control", b"no-store") in sent[0]["headers"]


def test_non_http_scopes_pass_through():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    async def run():
        for kind in ("lifespan", "websocket"):
            await ResponseHeaders(app)({"type": kind}, None, None)

    asyncio.run(run())
    assert seen == ["lifespan", "websocket"]


def test_docs_keep_working_without_csp():
    app = FastAPI()
    app.add_middleware(ResponseHeaders)
    c = TestClient(app)
    for path in ("/docs", "/redoc"):
        r = c.get(path)
        assert r.status_code == 200
        assert "content-security-policy" not in r.headers
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "no-store" not in r.headers.get("cache-control", "")
    spec = c.get("/openapi.json")
    assert spec.status_code == 200 and spec.json()["info"]["title"]
    assert "content-security-policy" in spec.headers


def test_static_site_keeps_its_caching(client):
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers["cache-control"] == "no-cache"  # set by mount_frontend
    assert home.headers["content-security-policy"] == CSP
    assert home.headers["x-content-type-options"] == "nosniff"

    asset = client.get("/assets/app-abc123.js")
    assert asset.status_code == 200
    assert "cache-control" not in asset.headers
    assert asset.headers["etag"] and asset.headers["last-modified"]
    assert client.get("/tiffin.svg").status_code == 200
    assert "cache-control" not in client.get("/tiffin.svg").headers

    cached = client.get(
        "/assets/app-abc123.js", headers={"If-None-Match": asset.headers["etag"]}
    )
    assert cached.status_code == 304

    missing = client.get("/assets/missing.js")
    assert missing.status_code == 404
    assert missing.headers["cache-control"] == "no-store"
