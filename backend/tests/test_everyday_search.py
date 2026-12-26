import asyncio

import pytest
from test_auth import call
from test_genie import login

from app.mcp.contracts import Profile
from app.mcp.server import create_server
from app.services.catalogue import dishes, menu, restaurants
from app.services.match import NAMES, base, known, relevance
from app.services.search import Filters, search

CITIES = sorted({r["city"] for r in restaurants.values()})


@pytest.fixture(params=CITIES)
def profile(request):
    return Profile(city=request.param, diet="nonveg", budget=5000)


def open_menus(profile):
    for key, r in restaurants.items():
        if r["city"] == profile.city and r["is_open"]:
            yield menu(profile, key)


def expected(profile, accepts):
    return {
        m.restaurant_id: {d.id for d in m.dishes if accepts(m, d)}
        for m in open_menus(profile)
    }


def check_results(found, eligible):
    assert {m.restaurant_id for m in found} == {k for k, ids in eligible.items() if ids}
    for m in found:
        ids = eligible[m.restaurant_id]
        assert len(m.dishes) == min(3, len(ids))
        assert {d.id for d in m.dishes} <= ids


@pytest.mark.parametrize(
    ("query", "accepts"),
    [
        ("chinese food", lambda m, d: m.cuisine == "Chinese"),
        ("south indian food", lambda m, d: m.cuisine == "South Indian"),
        ("street food", lambda m, d: m.cuisine == "Street Food"),
        ("Dosa Junction 7", lambda m, d: m.name == "Dosa Junction 7"),
        ("spicy", lambda m, d: d.spice_level >= 4),
        ("sweet", lambda m, d: m.cuisine == "Desserts"),
        ("something sweet", lambda m, d: m.cuisine == "Desserts"),
        ("sweets", lambda m, d: m.cuisine == "Desserts"),
        ("something meetha", lambda m, d: m.cuisine == "Desserts"),
        ("jain food", lambda m, d: d.veg_type == "veg" and d.jain_friendly),
        ("light lunch", lambda m, d: True),
        ("dosa", lambda m, d: "Dosa" in d.name),
        ("spicy dosa", lambda m, d: "Dosa" in d.name and d.spice_level >= 4),
        ("veg dosa", lambda m, d: "Dosa" in d.name and d.veg_type == "veg"),
        ("veg dum biryani", lambda m, d: base(d.name) == "veg dum biryani"),
        ("veg biryani", lambda m, d: "Biryani" in d.name and d.veg_type == "veg"),
        ("non veg biryani", lambda m, d: "Biryani" in d.name and d.veg_type != "veg"),
        ("prawn curry", lambda m, d: base(d.name) == "prawn curry"),
    ],
)
def test_search(profile, query, accepts):
    check_results(search(profile, Filters(query=query)), expected(profile, accepts))


def test_protect_full_names():
    from app.services.match import understand

    for name in NAMES:
        parsed = understand(f"please {name} food")
        assert not parsed.veg
        assert relevance(f"please {name} food")(name, "", "") == 0
    assert understand("veg dum biryanis").parts == ("veg dum biryani",)
    assert understand("street food").parts == ("street food",)
    assert understand("Dosa Junction 7").parts == ("dosa junction 7",)
    assert understand("veg dosa").veg
    assert understand("non-veg dosa").nonveg
    assert understand("jain food").jain


def test_filler_and_known_names():
    for query in ("", "food", "spicy", "light lunch", "jain food"):
        assert not known(query)
        assert relevance(query)("Masala Dosa", "", "") == 1
    for word in ("foods", "meals", "snacks", "lunch", "something", "please", "very"):
        assert relevance(f"{word} masala dosas")("Masala Dosa", "", "") == 0
    assert known("spicy dosa") and known("chinese food")
    assert relevance("spicy dosa")("Rasmalai", "Dosa Junction 7", "") is None
    assert relevance("chinese food")("Veg Manchurian", "", "Chinese") == 1


def test_filter_phrases(profile):
    for word in (
        "mild",
        "less spicy",
        "not spicy",
        "not too spicy",
        "non spicy",
        "no spice",
        "no spicy",
    ):
        assert search(profile, Filters(query=word)) == search(
            profile, Filters(max_spice=2)
        )
    assert search(profile, Filters(query="very spicy")) == search(
        profile, Filters(min_spice=4)
    )
    for word in ("veg", "vegetarian", "pure veg"):
        assert search(profile, Filters(query=word)) == search(
            profile, Filters(veg=True)
        )
    eligible = expected(profile, lambda m, d: d.veg_type != "veg")
    for word in ("non veg", "non-veg", "nonveg", "non vegetarian"):
        check_results(search(profile, Filters(query=word)), eligible)


def test_explicit_filters_win(profile):
    for query, bounds in [
        ("min", {"min_spice": 2}),
        ("max", {"max_spice": 3}),
    ]:
        word = "mild" if query == "min" else "spicy"
        assert search(profile, Filters(query=word, **bounds)) == search(
            profile, Filters(**bounds)
        )
    assert search(profile, Filters(query="non veg", veg=True)) == search(
        profile, Filters(veg=True)
    )


def test_profile_still_applies(profile):
    restricted = Profile(
        city=profile.city, diet="veg", allergens=["peanut", "dairy"], budget=250
    )
    assert not search(restricted, Filters(query="non veg"))
    check_results(
        search(restricted, Filters(query="spicy")),
        expected(restricted, lambda m, d: d.spice_level >= 4),
    )


def test_reject_unknown_or_conflicting_parts(profile):
    for query in (
        "sushi",
        "vegan dosa",
        "peanut free dosa",
        "no peanut dosa",
        "no veg",
        "no noodles",
        "veg non veg",
        "spicy mild",
        "masala dosa and sushi",
        "sushi + idli",
        "dosa, peanut free idli",
        "dosa & vegan idli",
    ):
        assert not known(query)
        assert relevance(query)("Masala Dosa", "Dosa Junction 7", "") is None
        assert not search(profile, Filters(query=query))


def test_cuisine(profile):
    for cuisine in ("chinese", "south indian", "street food"):
        assert search(profile, Filters(cuisine=f"{cuisine} food")) == search(
            profile, Filters(cuisine=cuisine)
        )
    assert not search(profile, Filters(cuisine="sushi food"))


def test_multiple_dishes(profile):
    found = search(profile, Filters(query="masala dosa and idli"))
    order = []
    for m in open_menus(profile):
        best = []
        for word in ("Masala Dosa", "Idli"):
            options = [d for d in m.dishes if word in d.name]
            if options:
                best.append(
                    min(
                        options,
                        key=lambda d: (
                            base(d.name) != word.lower(),
                            -d.rating,
                            d.price,
                            d.id,
                        ),
                    )
                )
        if best:
            order.append((len(best) != 2, -m.rating, m.restaurant_id))
            shown = next(
                result.dishes
                for result in found
                if result.restaurant_id == m.restaurant_id
            )
            assert {d.id for d in shown[: len(best)]} == {d.id for d in best}
            assert all("Masala Dosa" in d.name or "Idli" in d.name for d in shown)
    assert [m.restaurant_id for m in found] == [key for _, _, key in sorted(order)]
    for sep in ("and", "&", "+", ","):
        query = f"masala dosa {sep} idli"
        assert search(profile, Filters(query=query)) == found
        rank = relevance(query)
        assert rank("Masala Dosa", "", "") == 0
        assert rank("Idli Sambar", "", "") == 1
        assert rank("Rasmalai", "", "") is None
        assert search(profile, Filters(query=f"mild {query}")) == search(
            profile, Filters(query=query, max_spice=2)
        )


def test_tool_describes_search():
    tool = next(
        t
        for t in asyncio.run(create_server().list_tools())
        if t.name == "search_restaurants"
    )
    assert all(p.get("description") for p in tool.inputSchema["properties"].values())
    assert "get_menu" in tool.description and "allergen" in tool.description


@pytest.mark.parametrize("query", ["chinese food", "spicy"])
def test_mcp_everyday_search(client, query):
    token = login(client, city="Bengaluru", diet="nonveg", allergens=[], budget=5000)
    found = call(client, token, "search_restaurants", query=query)
    eligible = {
        d["id"]
        for d in dishes.values()
        if (
            restaurants[d["restaurant_id"]]["cuisine"] == "Chinese"
            if query == "chinese food"
            else d["spice_level"] >= 4
        )
        and restaurants[d["restaurant_id"]]["city"] == "Bengaluru"
        and restaurants[d["restaurant_id"]]["is_open"]
        and d["price"] <= 5000
    }
    assert found
    assert {m["restaurant_id"] for m in found} == {
        dishes[key]["restaurant_id"] for key in eligible
    }
    assert all(d["id"] in eligible for m in found for d in m["dishes"])
