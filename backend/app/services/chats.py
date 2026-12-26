"""Saved chats, and the rules for editing an earlier message.

Every function is one database transaction. ``key`` is the login digest.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from time import time
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.auth import identity
from app.database.models import Chat, ChatTurn, Purchase
from app.genie.limits import DIETS, Limits
from app.services.commerce import Commerce
from app.services.errors import CommerceError, Unavailable

NEW = "New chat"
MAX_CHATS = 200
MAX_TURNS = 200
# What Genie remembers between two messages. A waiting approval is never saved.
FRESH = {
    "options": [],
    "option_quantity": 1,
    "option_swap": "",
    "waiting": False,
    "language": "en",
    "order_id": "",
    "asking": [],
    "last": [],
}


@dataclass
class Start:
    """What a reply needs to know before it runs."""

    turn_id: UUID
    items: dict[str, int]
    limits: Limits
    memory: dict
    orders: list[str]
    notes: list[str] = field(default_factory=list)  # Keys of fixed replies.
    kept: list[dict] = field(default_factory=list)  # Orders an edit left in place.


def _chat(db: Session, user_id: UUID, chat_id: UUID) -> Chat:
    chat = db.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id))
    if chat is None:
        raise Unavailable("This chat does not exist.")
    return chat


def _turn(db: Session, chat: Chat, turn_id: UUID) -> ChatTurn:
    turn = db.scalar(
        select(ChatTurn).where(ChatTurn.id == turn_id, ChatTurn.chat_id == chat.id)
    )
    if turn is None:
        raise Unavailable("That message was already changed. Open the chat again.")
    return turn


def _title(message: str) -> str:
    return " ".join(message.split())[:60]


def _summary(chat: Chat) -> dict:
    return {"id": str(chat.id), "title": chat.title, "updated_at": chat.updated_at}


def check(engine, key: str, chat_id: UUID, turn_id: UUID | None = None) -> None:
    with Session(engine) as db:
        chat = _chat(db, identity(db, key).id, chat_id)
        if turn_id:
            _turn(db, chat, turn_id)


def listed(engine, key: str, query: str) -> list[dict]:
    with Session(engine) as db:
        stmt = select(Chat).where(Chat.user_id == identity(db, key).id)
        if query:
            said = (
                select(ChatTurn.chat_id)
                .where(ChatTurn.chat_id == Chat.id)
                .where(ChatTurn.message.icontains(query, autoescape=True))
            )
            stmt = stmt.where(
                or_(Chat.title.icontains(query, autoescape=True), said.exists())
            )
        rows = db.scalars(stmt.order_by(Chat.updated_at.desc(), Chat.id).limit(100))
        return [_summary(chat) for chat in rows]


def create(engine, key: str) -> dict:
    with Session(engine) as db, db.begin():
        user = identity(db, key, lock=True)
        used = db.scalars(select(Chat.id).where(Chat.user_id == user.id)).all()
        if len(used) >= MAX_CHATS:
            raise CommerceError("You have 200 chats. Delete an old one first.")
        now = time()
        chat = Chat(user_id=user.id, title=NEW, created_at=now, updated_at=now)
        db.add(chat)
        db.flush()
        return _summary(chat)


def read(engine, key: str, chat_id: UUID, replying: Callable[[], bool]) -> dict:
    # Asked before and after, because a reply can start or end during the query.
    running = replying()
    with Session(engine) as db:
        user = identity(db, key)
        chat = _chat(db, user.id, chat_id)
        turns = db.scalars(
            select(ChatTurn)
            .where(ChatTurn.chat_id == chat.id)
            .order_by(ChatTurn.position)
        ).all()
        running = running or replying()
        ids = {
            event["order"]["order_id"]
            for turn in turns
            for event in turn.events
            if event["type"] == "order"
        }
        orders = {
            row.id: row.snapshot
            for row in db.scalars(
                select(Purchase).where(
                    Purchase.id.in_(ids), Purchase.user_id == user.id
                )
            )
        }

        def shown(event: dict) -> dict:
            if event["type"] != "order":
                return event
            old = event["order"]
            return {**event, "order": orders.get(old["order_id"], old)}

        return {
            **_summary(chat),
            "running": running,
            "turns": [
                {
                    "id": str(turn.id),
                    "message": turn.message,
                    "language": turn.language,
                    # The server restarted in the middle of this reply.
                    "status": "stopped"
                    if turn.status == "running" and not running
                    else turn.status,
                    "created_at": turn.created_at,
                    "events": [shown(event) for event in turn.events],
                }
                for turn in turns
            ],
        }


def rename(engine, key: str, chat_id: UUID, title: str) -> dict:
    with Session(engine) as db, db.begin():
        chat = _chat(db, identity(db, key).id, chat_id)
        chat.title = title
        return _summary(chat)


def delete(engine, key: str, chat_id: UUID) -> None:
    with Session(engine) as db, db.begin():
        db.delete(_chat(db, identity(db, key).id, chat_id))


def _put_back(shop: Commerce, removed: list[ChatTurn]) -> list[str]:
    """Return the cart to where it was before the first removed message."""
    items = removed[0].before["items"]
    if shop.basket.items == items:
        return []
    last = removed[-1].after
    # A gap between two messages, or after the last one, is somebody else's change.
    unbroken = all(
        a.after and a.after["items"] == b.before["items"] for a, b in pairwise(removed)
    ) and not any(turn.after and turn.after["mixed"] for turn in removed)
    if not unbroken or not last or last["items"] != shop.basket.items:
        return ["edit_cart_kept"]
    try:
        shop.replace_cart(items)
    except CommerceError:
        return ["edit_cart_blocked"]
    return []


def _go_back(
    shop: Commerce, removed: list[ChatTurn], memory: dict
) -> tuple[Limits, list[str], list[str]]:
    """Put limits and cart back to ``memory``. Allergies and orders stay."""
    # Price and time belong to the chat. Diet and allergens only get stricter,
    # so an allergy in a removed message still counts.
    own = Limits.model_validate(memory["limits"])
    said: list[Limits] = []
    for old in removed:
        if old.after:
            said.append(Limits.model_validate(old.after["limits"]))
            if not said[-1].allergens and said[-1].diet == DIETS[0]:
                said = []  # Only "reset preferences" empties them.
    rules = [shop.limits, own, *said]
    limits = Limits(
        budget=own.budget,
        eta=own.eta,
        allergens=sorted({a for rule in rules for a in rule.allergens}),
        diet=max((rule.diet for rule in rules), key=DIETS.index),
        tastes=shop.limits.tastes,  # They belong to the cart, not to the chat.
    )
    basket = shop.basket
    if removed or limits != shop.limits:
        # An approval given for the old chat must not reach the new one.
        basket.preview = basket.preview_owner = basket.expires_at = None
    if limits != shop.limits:
        shop.limits = limits
        basket.limits = limits.model_dump()

    notes = _put_back(shop, removed) if removed else []
    if removed and basket.items == removed[0].before["items"]:
        shop.set_tastes(own.tastes)
    limits = shop.limits
    if removed and (limits.allergens, limits.diet) != (
        sorted(own.allergens),
        own.diet,
    ):
        notes.append("edit_rules_kept")
    orders = list(dict.fromkeys(o for turn in removed for o in turn.orders))
    return limits, notes, orders


def begin(
    engine,
    key: str,
    chat_id: UUID,
    edit_id: UUID | None,
    message: str,
    language: str | None,
) -> Start:
    """Save the message and, for an edit, put the chat back to that point first."""
    with Session(engine) as db, db.begin():
        shop = Commerce(db, key)  # Locks the user, so two requests cannot mix.
        chat = _chat(db, shop.user.id, chat_id)
        thread = select(ChatTurn).where(ChatTurn.chat_id == chat.id)
        removed: list[ChatTurn] = []
        position = 0
        memory: dict = {**FRESH, "limits": {}}
        if edit_id:
            position = _turn(db, chat, edit_id).position
            later = thread.where(ChatTurn.position >= position)
            removed = list(db.scalars(later.order_by(ChatTurn.position)))
            memory = removed[0].before
        elif last := db.scalar(thread.order_by(ChatTurn.position.desc()).limit(1)):
            position = last.position + 1
            if position >= MAX_TURNS:
                raise CommerceError("This chat is full. Start a new chat.")
            # Without "after", the server stopped during the last reply.
            memory = last.after or {**last.before, "limits": shop.basket.limits}

        limits, notes, orders = _go_back(shop, removed, memory)
        basket = shop.basket
        kept = [shop.track(order).model_dump() for order in orders]

        if position == 0 and chat.title in {
            NEW,
            _title(removed[0].message) if removed else NEW,
        }:
            chat.title = _title(message)
        chat.updated_at = time()
        for old in removed:
            db.delete(old)
        db.flush()
        memory = {name: memory.get(name, empty) for name, empty in FRESH.items()}
        if orders:
            memory["order_id"] = orders[-1]
        turn = ChatTurn(
            chat_id=chat.id,
            position=position,
            message=message,
            language=language,
            events=[],
            before={
                "items": dict(basket.items),
                "limits": limits.model_dump(),
                **memory,
            },
            orders=orders,
            status="running",
            created_at=time(),
        )
        db.add(turn)
        db.flush()
        return Start(turn.id, dict(basket.items), limits, memory, orders, notes, kept)


@dataclass
class Rewound:
    """What a rewind could not take back, and the language to say so in."""

    notes: list[str]
    kept: list[dict]
    language: str


def rewind(engine, key: str, chat_id: UUID, turn_id: UUID) -> Rewound:
    """Take this message and everything after it out of the chat."""
    with Session(engine) as db, db.begin():
        shop = Commerce(db, key)
        chat = _chat(db, shop.user.id, chat_id)
        position = _turn(db, chat, turn_id).position
        thread = select(ChatTurn).where(ChatTurn.chat_id == chat.id)
        later = thread.where(ChatTurn.position >= position)
        removed = list(db.scalars(later.order_by(ChatTurn.position)))
        before = removed[0].before
        _, notes, orders = _go_back(shop, removed, before)
        kept = [shop.track(order).model_dump() for order in orders]
        last = db.scalar(
            thread.where(ChatTurn.position < position)
            .order_by(ChatTurn.position.desc())
            .limit(1)
        )
        if last and orders:
            # The order cards move to the message that is now the last one.
            shown = {
                e["order"]["order_id"] for e in last.events if e["type"] == "order"
            }
            last.events = last.events + [
                {"type": "order", "order": order, "kept": True}
                for order in kept
                if order["order_id"] not in shown
            ]
            last.orders = list(dict.fromkeys(last.orders + orders))
            if last.after:
                last.after = {**last.after, "order_id": orders[-1]}
        if not last and chat.title == _title(removed[0].message):
            chat.title = NEW
        chat.updated_at = time()
        for old in removed:
            db.delete(old)
        return Rewound(notes, kept, before["language"])


def clean(events: list[dict]) -> list[dict]:
    """The reply as the user saw it, without anything that could approve an order."""
    saved: list[dict] = []
    for event in events:
        kind = event["type"]
        if kind in {"turn", "usage", "cart", "stopped"}:
            continue
        if kind == "preview":
            event = {"type": kind, "cart": event["cart"]}
        if kind == "text" and saved and saved[-1]["type"] == "text":
            saved[-1] = {**event, "text": saved[-1]["text"] + event["text"]}
        else:
            saved.append(event)
    return saved


def finish(
    engine, turn_id: UUID, events: list[dict], after: dict, orders: list[str], status
) -> None:
    with Session(engine) as db, db.begin():
        turn = db.get(ChatTurn, turn_id)
        if turn is None:
            return  # The account is gone.
        turn.events = clean(events)
        turn.after = after
        turn.orders = orders
        turn.status = status
