import pytest

from app.mcp.contracts import Order, Profile
from app.services import checkout
from app.services.catalogue import dishes, restaurants
from app.services.checkout import STAGES, Session


def user():
    return Session(Profile(city="Bengaluru", diet="veg"))


def test_budget_is_atomic():
    s = user()
    s.add("D0001", 1, False)
    with pytest.raises(ValueError, match="budget"):
        s.add("D0001", 1, False)
    assert s.items == {"D0001": 1}


@pytest.mark.parametrize(
    "diet,kind", [("veg", "egg"), ("eggetarian", "nonveg"), ("jain", "veg")]
)
def test_direct_id_diet(diet, kind):
    s = user()
    s.profile.diet = diet
    d = next(
        d for d in dishes.values() if d["veg_type"] == kind and not d["jain_friendly"]
    )
    with pytest.raises(ValueError, match="profile"):
        s.add(d["id"], 1, False)


def test_allergy():
    s = Session(Profile(city="Bengaluru", diet="nonveg", allergens=["peanuts"]))
    d = next(d for d in dishes.values() if "peanut" in d["allergens"])
    with pytest.raises(ValueError, match="profile"):
        s.add(d["id"], 1, False)


def test_closed_after_preview(monkeypatch):
    s = user()
    s.add("D0001", 1, False)
    preview = s.preview()
    monkeypatch.setitem(restaurants["R001"], "is_open", False)
    with pytest.raises(ValueError, match="open"):
        s.place(preview.confirmation_id)
    assert not s.orders


def test_expiry_and_lifecycle(monkeypatch):
    now = 0
    monkeypatch.setattr(checkout, "monotonic", lambda: now)
    s = user()
    s.add("D0001", 1, False)
    preview = s.preview()
    now = 300
    with pytest.raises(ValueError, match="expired"):
        s.place(preview.confirmation_id)
    order = s.place(s.preview().confirmation_id)
    assert isinstance(order, Order)
    for stage in STAGES:
        assert s.track(order.order_id).status == stage
        now += 30
    with pytest.raises(ValueError, match="late"):
        s.track(order.order_id, True)
