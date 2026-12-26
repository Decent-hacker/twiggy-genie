import asyncio
import json
import logging
import os
import re
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import COOKIE, credential, identity
from app.api.chats import BUSY, Reply
from app.api.public_limits import guard_chat
from app.database.models import Purchase
from app.genie.agent import Agent, Conversation
from app.genie.language import current, reply_in, say, say_error
from app.genie.limits import Limits
from app.genie.planner import Intent
from app.mcp.contracts import Preferences
from app.services import chats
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
    input: Literal["text", "voice"] = "text"  # "voice" was sent without a tap.
    read_turn_id: UUID | None = None  # The reply just read aloud to its end.
    chat_id: UUID | None = None  # Save this turn in a chat.
    edit_turn_id: UUID | None = None  # Replace that message and everything after it.
    ask_taste: bool = False  # Ask how spicy or sweet a dish should be before adding it.

    @model_validator(mode="after")
    def edits_a_chat(self):
        if self.edit_turn_id and not self.chat_id:
            raise ValueError("edit_turn_id needs a chat_id")
        return self


PATIENCE = 45  # Seconds. A reply has 30, and the step it is in may still finish.


@dataclass
class Track:
    """What this chat did to the cart, from its own tool results.

    The cart in the database may already hold a friend's dish.
    """

    items: dict[str, int]
    limits: Limits
    orders: list[str]
    events: list[dict] = field(default_factory=list)
    placed: list[dict] = field(default_factory=list)
    mixed: bool = False  # Someone else changed the cart during this turn.

    def tool(self, name: str, asked: dict, result: dict) -> None:
        if name == "place_order" and "order_id" in result:
            self.items = {}
            # The price limit was for this order. An allergy is for the whole chat.
            self.limits = Limits(allergens=self.limits.allergens, diet=self.limits.diet)
            self.orders.append(result["order_id"])
            self.placed.append(result)
        elif name in {"view_cart", "add_to_cart", "preview_order", "place_order"}:
            expected = dict(self.items)
            if name == "add_to_cart":
                expected.pop(asked.get("swap_out") or "", None)
                before = (
                    0 if asked.get("replace") else expected.get(asked["dish_id"], 0)
                )
                expected[asked["dish_id"]] = before + asked["quantity"]
            self.items = result["quantities"]
            self.mixed |= self.items != {k: n for k, n in expected.items() if n}


async def complete(work):
    """Stopping never cuts a change in half. It finishes first, then the turn ends."""
    task = asyncio.ensure_future(work)
    cancelled = None
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError as error:
            cancelled = error
    if cancelled:
        task.exception()  # Mark it as seen.
        raise cancelled
    return task.result()


async def stop_all(app) -> None:
    replies = list(app.state.replies.values())
    for reply in replies:
        reply.stop()
    await asyncio.gather(*(r.task for r in replies if r.task), return_exceptions=True)


def remember(engine, key: str, intent: Intent | None, text: str):
    with Session(engine) as db, db.begin():
        shop = Commerce(db, key)
        limits = shop.limits
        if intent is None:
            limits = Limits(tastes=limits.tastes)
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


def season(engine, key: str, tastes: dict[str, str]) -> None:
    with Session(engine) as db, db.begin():
        Commerce(db, key).season(tastes)


def likes(engine, key: str) -> Preferences:
    with Session(engine) as db:
        return identity(db, key).likes()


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
async def connect(app, token, emit, track: Track | None = None):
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

        async def run(name, kwargs):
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
            data = result.structuredContent.get("result", result.structuredContent)
            if track:
                track.tool(name, kwargs, data)
            return data

        async def call(name, **kwargs):
            return await (complete(run(name, kwargs)) if track else run(name, kwargs))

        yield call


async def run_turn(app, key, token, turn, state, emit, track: Track | None = None):
    async def save(intent, text):
        work = run_in_threadpool(remember, app.state.engine, key, intent, text)
        if not track:
            return await work
        result = await complete(work)
        track.limits = result[0]
        return result

    async def recall(usual):
        return await run_in_threadpool(history, app.state.engine, key, usual)

    async def note(tastes):
        work = run_in_threadpool(season, app.state.engine, key, tastes)
        await (complete(work) if track else work)

    liked = await run_in_threadpool(likes, app.state.engine, key)
    # An edited message must never use an approval from before the edit.
    handle = None if turn.edit_turn_id else turn.preview_id
    async with connect(app, token, emit, track) as call:
        try:
            agent = Agent(
                state,
                call,
                emit,
                save,
                recall,
                bool(track),
                note,
                turn.ask_taste,
                liked,
            )
            return await agent.turn(
                turn.message, handle, turn.language, turn.input == "voice"
            )
        except CommerceError as error:
            return say_error(str(error))


def conversation(app, key: str) -> Conversation:
    conversations: dict[str, Conversation] = app.state.conversations
    now = monotonic()
    for name, entry in list(conversations.items()):
        if not entry.lock.locked() and now - entry.touched > 3600:
            conversations.pop(name)
    return conversations.setdefault(key, Conversation())


async def run_saved(app, key, token, turn: Turn, reply: Reply, emit):
    """One turn of a saved chat: put it in the database, run it, save the result."""
    engine = app.state.engine
    assert turn.chat_id
    start = await run_in_threadpool(
        chats.begin,
        engine,
        key,
        turn.chat_id,
        turn.edit_turn_id,
        turn.message,
        turn.language,
    )
    track = Track(start.items, start.limits, start.orders)
    name = f"{key} {turn.chat_id}"
    state = conversation(app, name)
    state.touched = monotonic()
    for remembered, value in start.memory.items():
        setattr(state, remembered, value)
    if not turn.read_turn_id or turn.read_turn_id != state.turn:
        state.read_out = ""
    state.turn = start.turn_id
    if turn.edit_turn_id:
        state.pending = None

    def send(**event):
        track.events.append(event)
        emit(**event)

    async def work():
        async with asyncio.timeout(30):
            text = await run_turn(app, key, token, turn, state, send, track)
        for chunk in re.findall(r"\S+\s*", text):
            send(type="text", text=chunk)
            await asyncio.sleep(0)

    send(type="turn", turn_id=str(start.turn_id))
    current.set(reply_in(turn.message, turn.language, state.language))
    for order in start.kept:
        if order["status"] != "CANCELLED":
            send(type="note", text=say("edit_order_kept", total=order["total"]))
        send(type="order", order=order, kept=True)
    for note in start.notes:
        send(type="note", text=say(note))
    reply.work = asyncio.create_task(work())
    if reply.stopped:
        reply.work.cancel()
    finished, _ = await asyncio.wait({reply.work}, timeout=PATIENCE)
    status = "done"
    error: BaseException | None
    if not finished:
        # A step is stuck. Let go of it, and of the memory it could still write to.
        reply.work.cancel()
        app.state.conversations.pop(name, None)
        error = TimeoutError()
    elif reply.work.cancelled():
        error = asyncio.CancelledError()
    else:
        error = reply.work.exception()
    if error:
        state.pending = None
        if reply.stopped and finished:
            status = "stopped"
        else:
            failed(error)
            send(type="error", text=say("error_unfinished"))
    # The order went through, but the reply ended before it could say so.
    shown = {e["order"]["order_id"] for e in track.events if e["type"] == "order"}
    for order in track.placed:
        if order["order_id"] not in shown:
            send(type="order", order=order)
    after = {
        "items": track.items,
        "mixed": track.mixed,
        "limits": track.limits.model_dump(),
        **{remembered: getattr(state, remembered) for remembered in chats.FRESH},
    }
    if track.placed:
        after["order_id"] = track.placed[-1]["order_id"]
    await run_in_threadpool(
        chats.finish, engine, start.turn_id, track.events, after, track.orders, status
    )
    if status == "stopped":
        emit(type="stopped")


def failed(error):
    logging.getLogger(__name__).warning("Genie turn failed (%s)", type(error).__name__)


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
    if turn.chat_id:
        await run_in_threadpool(
            chats.check, app.state.engine, key, turn.chat_id, turn.edit_turn_id
        )
        return saved(app, key, token, turn)
    state = conversation(app, key)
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
            failed(exc)
            emit(
                type="error",
                text=say("error_unfinished"),
            )
        finally:
            queue.put_nowait(None)

    async def stream():
        task = asyncio.create_task(produce())
        try:
            async for line in lines(queue):
                yield line
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return ndjson(stream())


async def lines(queue):
    while (event := await queue.get()) is not None:
        yield json.dumps(event, ensure_ascii=False) + "\n"


def ndjson(stream):
    return StreamingResponse(
        stream,
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def saved(app, key, token, turn: Turn):
    """Start the reply here, so a refresh or a closed tab does not lose it."""
    replies: dict[UUID, Reply] = app.state.replies
    chat_id = turn.chat_id
    assert chat_id
    # Nothing is awaited between this check and the next line, so of two requests
    # at the same moment only one gets through.
    if chat_id in replies:
        raise HTTPException(409, BUSY)
    reply = replies[chat_id] = Reply()
    queue: asyncio.Queue = asyncio.Queue()

    def emit(**event):
        queue.put_nowait(event)

    async def run():
        try:
            await run_saved(app, key, token, turn, reply, emit)
        except CommerceError as error:
            emit(type="error", text=say_error(str(error)))
        except (HTTPException, SQLAlchemyError, RuntimeError, ValueError) as error:
            failed(error)
            emit(type="error", text=say("error_unfinished"))
        finally:
            replies.pop(chat_id)
            queue.put_nowait(None)

    reply.task = asyncio.create_task(run())
    return ndjson(lines(queue))
