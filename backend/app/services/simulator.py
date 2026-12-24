import asyncio
import logging
from time import time

from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.database.models import Purchase
from app.mcp.contracts import OrderStatus
from app.services.errors import CommerceError

STAGES: tuple[OrderStatus, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)
STAGE_SECONDS = 30


def status_at(
    previous: OrderStatus, created: float, now: float, cancel: bool = False
) -> OrderStatus:
    if previous == "CANCELLED":
        return previous
    # Persisted progress never moves backwards after a clock adjustment.
    index = max(STAGES.index(previous), int((now - created) // STAGE_SECONDS))
    if cancel:
        if index >= 2:
            raise CommerceError("Too late to cancel")
        return "CANCELLED"
    return STAGES[min(index, len(STAGES) - 1)]


def tick(engine: Engine, now: float | None = None) -> int:
    """Catch up active orders, skipping rows locked by checkout or another worker."""
    now = time() if now is None else now
    status = Purchase.snapshot["status"].astext
    due = (
        select(Purchase)
        .where(status.in_(STAGES[:-1]), Purchase.created_at <= now - STAGE_SECONDS)
        .with_for_update(skip_locked=True)
    )
    changed = 0
    with Session(engine) as db, db.begin():
        for row in db.scalars(due):
            previous = row.snapshot["status"]
            updated = status_at(previous, row.created_at, now)
            if updated != previous:
                row.snapshot = {**row.snapshot, "status": updated}
                changed += 1
    return changed


async def simulate(engine: Engine, stop: asyncio.Event):
    while not stop.is_set():
        try:
            await run_in_threadpool(tick, engine)
        except SQLAlchemyError:
            logging.getLogger(__name__).exception("Order simulator database error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            continue
