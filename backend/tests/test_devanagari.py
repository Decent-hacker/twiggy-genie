import pytest
from test_genie import login, turn

from app.genie.devanagari import romanize
from app.genie.hinglish import normalize
from app.services.catalogue import dishes


@pytest.mark.parametrize(
    ("spoken", "english"),
    [
        ("कार्ट दिखाओ", "show my cart"),
        ("ऑर्डर कहाँ है", "where is my order"),
        ("ऑर्डर कहां है", "where is my order"),
        ("दो कर दो", "make it 2"),
        ("पनीर बिरयानी दिखाओ", "show paneer biryani"),
        ("मूंगफली नहीं", "no peanut"),
        ("मूँगफली नहीं", "no peanut"),
        ("तीखा नहीं चाहिए", "not spicy"),
        ("₹३०० के अंदर", "under 300"),
    ],
)
def test_known_phrases(spoken, english):
    assert normalize(romanize(spoken)) == english


@pytest.mark.parametrize("text", ["show biryani", "कुछ अनजाना दिखाओ", "मूंगफली नाही", ""])
def test_unknown_or_english_text_is_untouched(text):
    assert romanize(text) == text


def test_spoken_filters_reach_the_menu(client):
    t = login(client, allergens=[])
    r = turn(client, t, "₹300 के अंदर कुछ तीखा दिखाओ, मूंगफली नहीं")
    assert r["options"]["dishes"]
    for option in r["options"]["dishes"]:
        dish = dishes[option["id"]]
        assert dish["price"] <= 300 and dish["spice_level"] >= 4
        assert "peanut" not in dish["allergens"]


@pytest.mark.parametrize("yes", ["हाँ", "हां"])
def test_spoken_yes_needs_the_current_preview(client, yes):
    t = login(client)
    assert "order" not in turn(client, t, yes)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    assert "order" not in turn(client, t, yes + "?", handle)
    handle = turn(client, t, "preview order")["preview"]["preview_id"]
    assert turn(client, t, yes, handle)["order"]["order"]["status"] == "PLACED"


@pytest.mark.parametrize("text", ["हां मत करो", "ऑर्डर कैंसल करो", "रुको", "हां कर दो"])
def test_other_hindi_never_approves(client, text):
    t = login(client)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    r = turn(client, t, text, handle)
    assert "order" not in r and "place_order" not in r["tools"]
