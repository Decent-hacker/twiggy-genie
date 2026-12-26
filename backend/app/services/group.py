"""Domain rules for a shared (group) cart.

Pure functions over already-loaded rows: no auth, locking, expiry, invite
handling or checkout authority lives here. The caller owns the transaction.
"""

from pydantic import ValidationError

from app.database.models import Basket, User
from app.genie.limits import Limits
from app.mcp.contracts import Cart, Menu, Profile
from app.services.catalogue import allowed, dishes, menu
from app.services.checkout import Session as Checkout
from app.services.errors import CommerceError, Unavailable


def _profile(user: User, who: str) -> Profile:
    try:
        return user.profile()
    except (ValidationError, ValueError, TypeError):
        raise CommerceError(f"The {who}'s profile is incomplete.") from None


def _limits(basket: Basket, who: str) -> Limits:
    try:
        return Limits.model_validate(basket.limits or {})
    except (ValidationError, ValueError, TypeError):
        raise CommerceError(f"The {who}'s restrictions are invalid.") from None


def _context(
    owner: User, basket: Basket, guest: User, guest_basket: Basket
) -> tuple[Profile, Limits, Profile, Checkout, Cart]:
    """Validate both people and the owner's cart; return what the rules need."""
    if owner.id == guest.id:
        raise CommerceError("You cannot join your own group cart.")
    profile = _profile(owner, "host")
    guest_profile = _profile(guest, "guest")
    if guest_profile.city != profile.city:
        raise CommerceError("The group cart is in a different city.")
    limits = _limits(basket, "host")
    guest_active = _limits(guest_basket, "guest").apply(guest_profile)
    if not isinstance(basket.items, dict) or not basket.items:
        raise CommerceError("The group cart is empty.")
    state = Checkout(
        profile,
        items=basket.items.copy(),
        tastes=limits.tastes,
        kitchen=owner.likes().kitchen,
    )
    cart = state.cart(state.items)  # one open restaurant in the host's city
    limits.validate_items(profile, cart.quantities, cart.total, cart.eta_minutes)
    return profile, limits, guest_active, state, cart


def shared_menu(owner: User, basket: Basket, guest: User, guest_basket: Basket) -> Menu:
    """The owner's restaurant menu, limited to dishes both people may have and
    that the owner's budget and ETA can still absorb."""
    profile, limits, guest_active, _, cart = _context(
        owner, basket, guest, guest_basket
    )
    if cart.restaurant_id is None:  # _context rejects empty carts
        raise CommerceError("The group cart is empty.")
    shown = menu(limits.apply(profile), cart.restaurant_id)
    room = limits.apply(profile).budget - cart.total
    dishes_ok = [
        dish
        for dish in shown.dishes
        if dish.price <= room
        and (limits.eta is None or dish.eta_minutes <= limits.eta)
        and allowed(guest_active, dishes[dish.id])
    ]
    return shown.model_copy(update={"dishes": dishes_ok})


def contribute(
    owner: User,
    basket: Basket,
    guest: User,
    guest_basket: Basket,
    dish_id: str,
    quantity: int,
) -> Cart:
    """Add `quantity` of a dish to the owner's cart on the guest's behalf.

    Only `basket.items` and the owner's preview are changed, and only on
    success. The guest basket is never modified, and neither person gains
    checkout authority.
    """
    if type(quantity) is not int or quantity <= 0:
        raise CommerceError("Invalid quantity")
    if type(dish_id) is not str or dish_id not in dishes:
        raise Unavailable("Dish unavailable")
    profile, limits, guest_active, state, _ = _context(
        owner, basket, guest, guest_basket
    )
    if not allowed(guest_active, dishes[dish_id]):
        raise CommerceError("That dish conflicts with your dietary restrictions.")
    result = state.add(dish_id, quantity, False)  # also checks the owner profile
    limits.validate_items(profile, result.quantities, result.total, result.eta_minutes)
    basket.items = state.items
    basket.preview = basket.expires_at = basket.preview_owner = None
    return result
