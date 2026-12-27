import os
import re
from urllib.parse import urlsplit

from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.auth import credential, identity
from app.database.tools import access

RESOURCE = "/.well-known/oauth-protected-resource"


def transport_settings() -> TransportSecuritySettings | None:
    """Keep SDK loopback defaults unless an exact HTTPS origin is configured."""
    value = os.getenv("TWIGGY_PUBLIC_ORIGIN")
    if value is None:
        return None
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or not re.fullmatch(r"[a-z0-9.-]+", host)
        or parsed.port == 0
        or parsed.netloc != host + (f":{parsed.port}" if parsed.port else "")
        or value.rstrip("/") != f"https://{parsed.netloc}"
    ):
        raise ValueError(
            "TWIGGY_PUBLIC_ORIGIN must be an exact HTTPS origin without a path"
        )
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[parsed.netloc],
        allowed_origins=[f"https://{parsed.netloc}"],
    )


def origin(request: Request) -> str:
    """This server's own address. In public it never comes from the request."""
    return (os.getenv("TWIGGY_PUBLIC_ORIGIN") or str(request.base_url)).rstrip("/")


class BearerTransport:
    """Protect the mounted MCP app, including discovery, with a fresh identity per request."""

    def __init__(self, app: ASGIApp, engine: Engine):
        self.app = app
        self.engine = engine

    def check(self, key: str) -> None:
        with Session(self.engine) as db:
            identity(db, key)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        if request.url.path.rstrip("/") != "/mcp":
            await JSONResponse({"detail": "Not found"}, 404)(scope, receive, send)
            return
        try:
            if len(request.headers.getlist("authorization")) != 1:
                raise HTTPException(401)
            key = credential(request, browser=False)
            await run_in_threadpool(self.check, key)
        except HTTPException:
            # Tells an app without a token where its user can sign in.
            place = f"{origin(request)}{RESOURCE}/mcp"
            await JSONResponse(
                {"detail": "Bearer token required"},
                401,
                headers={
                    "WWW-Authenticate": f'Bearer resource_metadata="{place}"',
                    "Cache-Control": "no-store",
                },
            )(scope, receive, send)
            return
        marker = access.set((self.engine, key))
        try:
            await self.app(scope, receive, send)
        finally:
            access.reset(marker)
