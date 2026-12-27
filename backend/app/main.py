import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine

from app.api import cart, chats, connect, genie, group, orders, voice
from app.api import restaurants as restaurant_api
from app.api.auth import router
from app.config import make_engine
from app.mcp.auth import BearerTransport, transport_settings
from app.mcp.server import create_server
from app.response_headers import ResponseHeaders
from app.services.catalogue import dishes, restaurants
from app.services.errors import CommerceError, Unavailable
from app.services.simulator import simulate
from app.web import mount_frontend


def create_app(engine: Engine | None = None, frontend: Path | None = None) -> FastAPI:
    settings = transport_settings()
    server = create_server(settings)
    database = engine or make_engine()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            async with server.session_manager.run():
                stop = asyncio.Event()
                simulator = asyncio.create_task(simulate(database, stop))
                try:
                    yield
                finally:
                    await genie.stop_all(app)
                    stop.set()
                    await simulator
        finally:
            if engine is None:
                database.dispose()

    app = FastAPI(title="Twiggy", lifespan=lifespan)
    app.state.engine = database
    app.state.conversations = {}
    app.state.replies = {}
    app.state.apps = connect.Apps(database)
    app.include_router(genie.router)
    app.include_router(chats.router)
    app.include_router(voice.router)
    app.include_router(router)
    app.include_router(connect.router)
    app.include_router(restaurant_api.router)
    app.include_router(cart.router)
    app.include_router(group.router)
    app.include_router(orders.router)

    @app.exception_handler(CommerceError)
    async def rejected(request: Request, error: CommerceError):
        return JSONResponse(
            {"detail": str(error)}, 404 if isinstance(error, Unavailable) else 409
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError):
        # Never echo password input or full signup bodies.
        return JSONResponse(
            {
                "detail": [
                    {"loc": item["loc"], "msg": item["msg"]} for item in error.errors()
                ]
            },
            422,
        )

    @app.head("/api/health", include_in_schema=False)
    @app.get("/api/health")
    def health():
        return {
            "restaurants": len(restaurants),
            "dishes": len(dishes),
            "cities": sorted({r["city"] for r in restaurants.values()}),
        }

    if settings:

        @app.middleware("http")
        async def require_https(request: Request, call_next):
            if request.scope["scheme"] != "https":
                return JSONResponse({"detail": "HTTPS required"}, 400)
            return await call_next(request)

    app.add_middleware(ResponseHeaders)
    mount_frontend(app, frontend)
    app.router.routes.extend(connect.oauth_routes(app.state.apps))
    app.mount("/", BearerTransport(server.streamable_http_app(), database))
    return app


app = create_app()
