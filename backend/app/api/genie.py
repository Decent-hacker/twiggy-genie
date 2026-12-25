import asyncio
import json
import logging
import os
import re
from collections import Counter
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import COOKIE, credential, identity
from app.api.public_limits import guard_chat
from app.database.models import Purchase
from app.genie.agent import Agent, Conversation
from app.genie.language import say, say_error
from app.genie.limits import Limits
from app.genie.planner import Intent
from app.services.commerce import Commerce
from app.services.errors import CommerceError

router = APIRouter(prefix="/api")
TRACE = {
    "view_cart": "Checked your cart",
    "search_restaurants": "Searched eligible menus",
    "get_menu": "Read the restaurant menu",
    "add_to_cart": "Updated your cart",
    "preview_order": "Checked prices and ETA",
    "place_order": "Submitted confirmation",
    "track_order": "Checked order status",
    "cancel_order": "Cancelled order",
}


Language = Literal[
    "en", "hi", "bn", "mr", "te", "ta", "gu", "ur", "kn", "or",
    "ml", "pa", "as", "ne", "es", "fr", "ar", "de", "pt", "ja",
]  # fmt: skip


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=1000)
    preview_id: str | None = Field(default=None, max_length=128)
    language: Language | None = None


def remember(engine, key: str, intent: Intent | None, text: str):
    with Session(engine) as db, db.begin():
        shop = Commerce(db, key)
        limits = shop.limits
        if intent is None:
            limits = Limits()
        else:
            limits.tighten(
                text,
                intent.allergens,
                intent.diet,
                intent.max_price,
                intent.max_eta_minutes,
            )
            if intent.english:
                english = intent.english.casefold()
                if re.search(
                    r"\bveg(?:etarian)?\b", re.sub(r"non[ -]?veg(?:etarian)?", "", text)
                ):
                    english = re.sub(r"\bvegan\b", "veg", english)
                limits.tighten(english, [], "", None, None)
            # Only direct requests can raise either cap.
            if intent.new_budget is not None:
                limits.budget = intent.new_budget
            if intent.new_eta is not None:
                limits.eta = intent.new_eta
        if shop.basket.limits != limits.model_dump():
            shop.basket.limits = limits.model_dump()
            shop.basket.preview = shop.basket.preview_owner = shop.basket.expires_at = (
                None
            )
        return limits, limits.apply(shop.profile), shop.profile.budget


def history(engine, key, usual):
    with Session(engine) as db:
        user = identity(db, key)
        rows = list(
            db.scalars(
                select(Purchase.snapshot)
                .where(Purchase.user_id == user.id)
                .order_by(Purchase.created_at.desc())
                .limit(20)
            )
        )
        if not usual:
            return rows[0]["order_id"] if rows else None
        counts = Counter(
            dish
            for row in rows
            if row["status"] != "CANCELLED"
            for dish in row["quantities"]
        )
        return counts.most_common(1)[0][0] if counts else None


@asynccontextmanager
async def connect(app, token, emit):
    origin = os.getenv("TWIGGY_PUBLIC_ORIGIN", "http://127.0.0.1:8000").rstrip("/")

    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            headers={"Authorization": "Bearer " + token},
        ) as client,
        streamable_http_client(origin + "/mcp", http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        async def call(name, **kwargs):
            result = await session.call_tool(name, kwargs)
            emit(
                type="tool",
                name=name,
                summary="Request declined" if result.isError else TRACE[name],
            )
            if result.isError or result.structuredContent is None:
                reason = (
                    getattr(result.content[0], "text", "") if result.content else ""
                )
                raise CommerceError(
                    reason
                    or "I couldn’t complete that request. Please check your cart."
                )
            return result.structuredContent.get("result", result.structuredContent)

        yield call


async def run_turn(app, key, token, turn, state, emit):
    async def save(intent, text):
        return await run_in_threadpool(remember, app.state.engine, key, intent, text)

    async def recall(usual):
        return await run_in_threadpool(history, app.state.engine, key, usual)

    async with connect(app, token, emit) as call:
        try:
            return await Agent(state, call, emit, save, recall).turn(
                turn.message, turn.preview_id, turn.language
            )
        except CommerceError as error:
            return say_error(str(error))


def authorize(engine, key):
    with Session(engine) as db:
        identity(db, key)


def bearer(request):
    return (
        request.headers.get("authorization", "").partition(" ")[2]
        or request.cookies[COOKIE]
    )


@router.get("/genie/orders/{order_id}/events")
async def events(request: Request, order_id: str):
    key = credential(request)
    await run_in_threadpool(authorize, request.app.state.engine, key)
    token = bearer(request)

    async def stream():
        last = None
        for _ in range(50):
            try:
                async with connect(request.app, token, lambda **_: None) as call:
                    order = await call("track_order", order_id=order_id)
            except (ExceptionGroup, httpx.HTTPError, CommerceError):
                return
            status = order["status"]
            if status != last:
                yield f"data: {status}\n\n"
                last = status
            if status in {"CANCELLED", "DELIVERED"}:
                return
            await asyncio.sleep(3)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/genie")
async def chat(turn: Turn, request: Request):
    app = request.app
    key = credential(request)
    await run_in_threadpool(authorize, app.state.engine, key)
    guard_chat(request)
    token = bearer(request)
    conversations: dict[str, Conversation] = app.state.conversations
    now = monotonic()
    for name, entry in list(conversations.items()):
        if not entry.lock.locked() and now - entry.touched > 3600:
            conversations.pop(name)
    state = conversations.setdefault(key, Conversation())
    queue: asyncio.Queue = asyncio.Queue()

    async def produce():
        def emit(**event):
            queue.put_nowait(event)

        try:
            async with asyncio.timeout(30), state.lock:
                state.touched = monotonic()
                reply = await run_turn(app, key, token, turn, state, emit)
                for chunk in re.findall(r"\S+\s*", reply):
                    emit(type="text", text=chunk)
                    await asyncio.sleep(0)
        except (
            TimeoutError,
            ExceptionGroup,
            httpx.HTTPError,
            RuntimeError,
            ValueError,
        ) as exc:
            logging.getLogger(__name__).warning(
                "Genie turn failed (%s)", type(exc).__name__
            )
            emit(
                type="error",
                text=say("error_unfinished"),
            )
        finally:
            queue.put_nowait(None)

    async def stream():
        task = asyncio.create_task(produce())
        try:
            while (event := await queue.get()) is not None:
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
