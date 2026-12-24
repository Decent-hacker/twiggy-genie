import pytest
from fastapi import HTTPException, Request

from app.api import auth


def client(address):
    return Request({"type": "http", "client": (address, 5000)})


def test_throttle_bounds_active_clients_and_recovers(monkeypatch):
    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    throttle = auth.Throttle(2, global_attempts=3)
    throttle(client("a"))
    now += 1
    throttle(client("a"))
    with pytest.raises(HTTPException) as error:
        throttle(client("a"))
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "59"
    throttle(client("b"))
    for addr in ("c", "d", "e"):
        with pytest.raises(HTTPException) as error:
            throttle(client(addr))
        assert error.value.status_code == 429
    assert set(throttle.hits) == {"a", "b"}
    now += 60
    throttle(client("c"))
    assert set(throttle.hits) == {"c"}


def test_auth_and_eval_limits_are_independent():
    login = auth.Throttle(1, global_attempts=1)
    evaluation = auth.Throttle(120, global_attempts=240)
    login(client("a"))
    for _ in range(40):
        evaluation(client("a"))
    with pytest.raises(HTTPException):
        login(client("b"))
