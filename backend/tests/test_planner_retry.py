"""Gemini is often busy. One failed or stalled model must not end the attempt."""

import asyncio
import logging

import httpx
import pytest
from test_genie import login, turn

from app.genie import intent, planner

MAIN, BACKUP = "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"


def answer(args=None):
    call = {"name": "plan_intent", "args": args or {"action": "cart"}}
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"functionCall": call}]}}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10},
        },
    )


@pytest.fixture
def gemini(monkeypatch):
    """Script each model's replies in order. A number means hang that long."""
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.delenv("TWIGGY_GENIE_MODEL", raising=False)
    monkeypatch.setattr(planner, "_HEDGE", 0.1)
    monkeypatch.setattr(planner, "_PAUSE", 0.01)
    monkeypatch.setattr(planner, "_DEADLINE", 60.0)
    sent, cancelled = [], []

    def run(**script):
        replies = {MAIN: list(script["main"]), BACKUP: list(script["backup"])}

        async def post(self, url, **kwargs):
            model = str(url).split("/")[-1].split(":")[0]
            sent.append(model)
            step = replies[model].pop(0)
            if isinstance(step, (int, float)):
                try:
                    await asyncio.sleep(step)
                except asyncio.CancelledError:
                    cancelled.append(model)
                    raise
                return answer()
            if isinstance(step, Exception):
                raise step
            return step

        monkeypatch.setattr(httpx.AsyncClient, "post", post)
        return asyncio.run(planner.plan("secret words", "{}"))

    run.sent, run.cancelled = sent, cancelled
    return run


def busy(code=503):
    return httpx.Response(code, json={"error": {"message": "busy"}})


def test_healthy_model_is_asked_once(gemini):
    result = gemini(main=[answer()], backup=[])
    assert result.model == MAIN and gemini.sent == [MAIN]
    assert result.cost_usd == pytest.approx(0.00004)


@pytest.mark.parametrize("code", [503, 500, 429, 404])
def test_busy_model_hands_over_at_once(gemini, code):
    result = gemini(main=[busy(code)], backup=[answer()])
    assert result.mode == "gemini" and result.model == BACKUP
    assert gemini.sent == [MAIN, BACKUP]
    assert result.cost_usd == pytest.approx(0.000055)


def test_stalled_model_does_not_block_the_backup(gemini):
    result = gemini(main=[600], backup=[answer()])
    assert result.model == BACKUP
    # The abandoned request may be billed, so the cost is unknown.
    assert gemini.cancelled == [MAIN] and result.cost_usd is None


def test_slow_first_answer_still_wins(gemini):
    assert gemini(main=[0.5], backup=[600]).model == MAIN
    assert gemini.cancelled == [BACKUP]


def test_both_busy_then_second_round_succeeds(gemini):
    assert gemini(main=[busy(), answer()], backup=[busy()]).model == MAIN
    assert gemini.sent == [MAIN, BACKUP, MAIN]


def test_network_error_is_retried_without_a_price(gemini):
    result = gemini(main=[httpx.ReadTimeout("x")], backup=[answer()])
    assert result.model == BACKUP and result.cost_usd is None


def test_attempts_are_bounded_and_the_reason_is_logged(gemini, caplog):
    with caplog.at_level(logging.WARNING):
        assert gemini(main=[busy()] * 9, backup=[busy()] * 9) is None
    assert gemini.sent == [MAIN, BACKUP] * 2
    assert f"{MAIN}=http_503" in caplog.text
    assert "secret words" not in caplog.text and "synthetic-key" not in caplog.text


def test_placeholder_values_are_dropped(gemini):
    args = {
        "action": "add",
        "query": "masala dosa",
        "restaurant": "null",
        "diet": "None",
        "allergens": ["none", "peanut"],
    }
    result = gemini(main=[answer(args)], backup=[])
    assert (result.query, result.restaurant, result.diet) == ("masala dosa", "", "")
    assert result.allergens == ["peanut"]


def test_dish_repeated_as_restaurant_is_dropped(gemini):
    args = {"action": "add", "query": "masala dosa", "restaurant": "Masala Dosa"}
    assert gemini(main=[answer(args)], backup=[]).restaurant == ""
    args = {"action": "search", "query": "dosa", "restaurant": "Chaat Hub 1"}
    assert gemini(main=[answer(args)], backup=[]).restaurant == "Chaat Hub 1"


def test_spent_quota_is_not_retried(gemini):
    assert gemini(main=[busy(429)], backup=[busy(429)]) is None
    assert gemini.sent == [MAIN, BACKUP]


def test_deadline_cancels_everything(gemini, monkeypatch):
    monkeypatch.setattr(planner, "_DEADLINE", 0.5)
    assert gemini(main=[600, 600], backup=[600, 600]) is None
    assert gemini.sent and len(gemini.cancelled) == len(gemini.sent)


@pytest.fixture
def no_model(monkeypatch):
    async def plan(text, context):
        raise AssertionError(f"asked Gemini about {text!r}")

    monkeypatch.setattr(intent, "plan", plan)


@pytest.mark.parametrize(
    ("message", "quantity"),
    [
        ("make that three please", 3),
        ("Actually, make it two", 2),
        ("please make it 4", 4),
        ("actually just one", 1),
        ("only two of them please", 2),
    ],
)
def test_quantity_edits_work_without_gemini(client, no_model, message, quantity):
    t = login(client, diet="nonveg", allergens=[], budget=2000)
    turn(client, t, "add 2 D0001" if quantity != 2 else "add D0001")
    lines = turn(client, t, message)["preview"]["cart"]["lines"]
    assert [(l["dish_id"], l["quantity"]) for l in lines] == [("D0001", quantity)]


@pytest.mark.parametrize(
    "message",
    [
        "what's in my cart?",
        "What’s in my cart",
        "what is in the cart",
        "show me my cart",
    ],
)
def test_cart_questions_work_without_gemini(client, no_model, message):
    t = login(client, diet="nonveg", allergens=[], budget=2000)
    turn(client, t, "add D0001")
    r = turn(client, t, message)
    assert "Mysore Masala Dosa" in r["reply"] and "add_to_cart" not in r["tools"]


def test_polite_add_and_remove_work_without_gemini(client, no_model):
    t = login(client, diet="nonveg", allergens=[], budget=2000)
    turn(client, t, "please add D0001")
    both = turn(client, t, "also add D0005")["preview"]["cart"]["lines"]
    assert {l["dish_id"] for l in both} == {"D0001", "D0005"}
    # Two dishes: a bare number must ask which one, not guess.
    assert "preview" not in turn(client, t, "just one")
    left = turn(client, t, "remove D0005 please")
    assert "add_to_cart" in left["tools"] or "Which" in left["reply"]


@pytest.mark.parametrize("message", ["yes please actually", "ok yes", "please confirm"])
def test_politeness_never_becomes_consent(client, monkeypatch, message):
    t = login(client, diet="nonveg", allergens=[], budget=2000)
    pid = turn(client, t, "add D0001")["preview"]["preview_id"]
    assert "order" not in turn(client, t, message, pid)
