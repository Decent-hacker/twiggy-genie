from contextlib import asynccontextmanager
from secrets import token_urlsafe
from time import monotonic

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.mcp.contracts import Profile
from app.mcp.server import create_server, current
from app.services.catalogue import dishes, restaurants
from app.services.checkout import Session


def create_app() -> FastAPI:
    server = create_server()
    sessions: dict[str, Session] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with server.session_manager.run():
            yield

    app = FastAPI(title="Twiggy local sandbox", lifespan=lifespan)

    @app.get("/api/health")
    async def health():
        return {
            "restaurants": len(restaurants),
            "dishes": len(dishes),
            "cities": sorted({r["city"] for r in restaurants.values()}),
        }

    @app.post("/api/eval/token")
    async def issue(profile: Profile):
        for key in list(sessions):
            if sessions[key].expires <= monotonic():
                del sessions[key]
        if len(sessions) >= 1000:
            raise HTTPException(429, "Local session limit")
        token = token_urlsafe(32)
        sessions[token] = Session(profile)
        return JSONResponse({"token": token}, headers={"Cache-Control": "no-store"})

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.url.path.startswith("/api/") or request.url.path in (
            "/docs",
            "/openapi.json",
            "/redoc",
        ):
            return await call_next(request)
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        user = sessions.get(token)
        if scheme.lower() != "bearer" or user is None or user.expires <= monotonic():
            return JSONResponse(
                {"detail": "Bearer token required"},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        marker = current.set(user)
        try:
            return await call_next(request)
        finally:
            current.reset(marker)

    app.mount("/", server.streamable_http_app())
    return app


app = create_app()
