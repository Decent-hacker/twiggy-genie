import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api import cart, orders
from app.api import restaurants as restaurant_api
from app.api.auth import credential, identity, router
from app.config import make_engine
from app.database.tools import access
from app.mcp.server import create_server
from app.services.catalogue import dishes, restaurants
from app.services.errors import CommerceError, Unavailable
from app.services.simulator import simulate


def create_app(engine: Engine | None = None) -> FastAPI:
    server = create_server()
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
                    stop.set()
                    await simulator
        finally:
            if engine is None:
                database.dispose()

    app = FastAPI(title="Twiggy", lifespan=lifespan)
    app.state.engine = database
    app.include_router(router)
    app.include_router(restaurant_api.router)
    app.include_router(cart.router)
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

    @app.get("/api/health")
    def health():
        return {
            "restaurants": len(restaurants),
            "dishes": len(dishes),
            "cities": sorted({r["city"] for r in restaurants.values()}),
        }

    def check(key):
        with Session(database) as db:
            identity(db, key)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.url.path.rstrip("/") != "/mcp":
            return await call_next(request)
        try:
            key = credential(request, browser=False)
            await run_in_threadpool(check, key)
        except HTTPException:
            return JSONResponse(
                {"detail": "Bearer token required"},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        marker = access.set((database, key))
        try:
            return await call_next(request)
        finally:
            access.reset(marker)

    app.mount("/", server.streamable_http_app())
    return app


app = create_app()
