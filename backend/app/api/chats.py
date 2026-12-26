import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from app.api.auth import credential
from app.genie.language import current, say
from app.services import chats

router = APIRouter(prefix="/api/chats")
BUSY = "Genie is still answering in this chat. Stop it or wait."


class Reply:
    """A running reply in a saved chat. It belongs to the server, not to the page."""

    def __init__(self) -> None:
        self.stopped = False
        self.work: asyncio.Task | None = None
        self.task: asyncio.Task | None = None

    def stop(self) -> None:
        self.stopped = True
        if self.work:
            self.work.cancel()


class NewChat(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]


class Rewind(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn_id: UUID


@router.get("")
def list_chats(request: Request, q: Annotated[str, Field(max_length=100)] = ""):
    found = chats.listed(request.app.state.engine, credential(request), q.strip())
    return {"chats": found}


@router.post("", status_code=201)
def create_chat(body: NewChat, request: Request):
    return chats.create(request.app.state.engine, credential(request))


@router.get("/{chat_id}")
def read_chat(chat_id: UUID, request: Request):
    state = request.app.state
    return chats.read(
        state.engine, credential(request), chat_id, lambda: chat_id in state.replies
    )


@router.patch("/{chat_id}")
def rename_chat(chat_id: UUID, body: Rename, request: Request):
    return chats.rename(
        request.app.state.engine, credential(request), chat_id, body.title
    )


@router.delete("/{chat_id}", status_code=204)
async def delete_chat(chat_id: UUID, request: Request):
    app, key = request.app, credential(request)
    await run_in_threadpool(chats.check, app.state.engine, key, chat_id)
    if chat_id in app.state.replies:
        raise HTTPException(409, BUSY)
    app.state.replies[chat_id] = Reply()  # No reply can start until this is done.
    try:
        await run_in_threadpool(chats.delete, app.state.engine, key, chat_id)
    finally:
        app.state.replies.pop(chat_id)


@router.post("/{chat_id}/rewind")
async def rewind_chat(chat_id: UUID, body: Rewind, request: Request):
    """Stop the reply, then remove this message and everything after it."""
    app, key = request.app, credential(request)
    engine, replies = app.state.engine, app.state.replies
    await run_in_threadpool(chats.check, engine, key, chat_id, body.turn_id)
    if (reply := replies.get(chat_id)) and reply.task:
        reply.stop()
        await asyncio.wait({reply.task})  # A step that has started still finishes.
    if chat_id in replies:
        raise HTTPException(409, BUSY)
    replies[chat_id] = Reply()  # No reply can start until this is done.
    try:
        back = await run_in_threadpool(chats.rewind, engine, key, chat_id, body.turn_id)
        app.state.conversations.pop(f"{key} {chat_id}", None)  # And its approval.
    finally:
        replies.pop(chat_id)
    current.set(back.language)
    notes = [
        say("order_kept", total=order["total"])
        for order in back.kept
        if order["status"] != "CANCELLED"
    ] + [say(note) for note in back.notes]
    chat = await run_in_threadpool(chats.read, engine, key, chat_id, lambda: False)
    return {**chat, "notes": notes}


@router.post("/{chat_id}/stop", status_code=204)
async def stop_reply(chat_id: UUID, request: Request):
    app = request.app
    await run_in_threadpool(chats.check, app.state.engine, credential(request), chat_id)
    if reply := app.state.replies.get(chat_id):
        reply.stop()
