from contextvars import ContextVar
from functools import wraps

from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.services.commerce import Commerce

access: ContextVar[tuple[Engine, str]] = ContextVar("access")
current: ContextVar[Commerce] = ContextVar("current")


def transactional(tool):
    """Run a complete tool in one worker and commit before returning to MCP."""

    @wraps(tool)
    async def execute(*args, **kwargs):
        return await run_in_threadpool(invoke, tool, args, kwargs)

    return execute


def invoke(tool, args, kwargs):
    engine, key = access.get()
    with Session(engine) as db, db.begin():
        marker = current.set(Commerce(db, key))
        try:
            return tool(*args, **kwargs)
        finally:
            current.reset(marker)
