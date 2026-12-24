"""A scoped link permits a signed-in guest to add to one restaurant cart."""

from secrets import token_urlsafe
from time import time

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.api.auth import Database, credential, digest, identity
from app.api.cart import AddItem
from app.api.commerce import Shop
from app.database.models import Basket, User
from app.mcp.contracts import Cart, Menu
from app.services.checkout import Session as Checkout
from app.services.errors import CommerceError, Unavailable
from app.services.group import contribute, shared_menu

router = APIRouter(prefix="/api/group", tags=["Group"])
TTL = 3600


class Shared(BaseModel):
    cart: Cart
    menu: Menu


def active(basket: Basket) -> bool:
    return bool(basket.invite_digest and (basket.invite_until or 0) > time())


@router.get("")
def status(shop: Shop):
    return {"active": active(shop.basket), "cart": shop.cart()}


@router.post("")
def start(shop: Shop):
    cart = shop.cart()
    if not cart.lines:
        raise CommerceError("Add a dish before inviting friends.")
    shop.check_limits(cart)
    invite = token_urlsafe(32)
    shop.basket.invite_digest = digest(invite)
    shop.basket.invite_until = time() + TTL
    return {"invite": invite, "expires_in_seconds": TTL}


@router.delete("", status_code=204)
def revoke(shop: Shop):
    shop.basket.stop_sharing()


def participants(request: Request, db: Database):
    key = credential(request)
    guest = identity(db, key)
    invite = request.headers.get("x-twiggy-invite", "")
    invalid = Unavailable("This group link is invalid or has expired.")
    if len(invite) != 43:
        raise invalid
    hashed = digest(invite)
    owner_id = db.scalar(select(Basket.user_id).where(Basket.invite_digest == hashed))
    if owner_id is None:
        raise invalid
    # Match Commerce's user lock. Order both locks consistently for reciprocal
    # invites. Re-read the link after waiting for checkout, rotation or revocation.
    users = db.scalars(
        select(User)
        .where(User.id.in_([owner_id, guest.id]))
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    people = {u.id: u for u in users}
    guest = identity(db, key)
    basket = db.get(Basket, owner_id)
    if not basket or basket.invite_digest != hashed or not active(basket):
        raise invalid
    return people[owner_id], basket, guest, db.get_one(Basket, guest.id)


@router.get("/shared")
def shared(request: Request, db: Database) -> Shared:
    owner, basket, guest, personal = participants(request, db)
    menu = shared_menu(owner, basket, guest, personal)
    cart = Checkout(owner.profile()).cart(basket.items)
    return Shared(cart=cart, menu=menu)


@router.post("/shared/items")
def add(body: AddItem, request: Request, db: Database) -> Cart:
    owner, basket, guest, personal = participants(request, db)
    return contribute(owner, basket, guest, personal, body.dish_id, body.quantity)
