from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import public_limits as pl


def req(host="1.1.1.1", headers=None):
    return SimpleNamespace(
        client=SimpleNamespace(host=host) if host else None,
        headers=headers or {},
    )


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in (
        "TWIGGY_PUBLIC_ORIGIN",
        "TWIGGY_CHAT_PER_IP_PER_MINUTE",
        "TWIGGY_CHAT_GLOBAL_PER_MINUTE",
        "TWIGGY_CHAT_MAX_TURNS",
    ):
        monkeypatch.delenv(name, raising=False)
    pl.reset()
    yield
    pl.reset()


def public(monkeypatch):
    monkeypatch.setenv("TWIGGY_PUBLIC_ORIGIN", "https://example.test")


def test_inactive_without_origin(monkeypatch):
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "1")
    for _ in range(5):
        pl.guard_chat(req())


def test_per_ip_limit_and_retry_after(monkeypatch):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "2")
    pl.guard_chat(req())
    pl.guard_chat(req())
    with pytest.raises(HTTPException) as e:
        pl.guard_chat(req())
    assert e.value.status_code == 429
    assert 1 <= int(e.value.headers["Retry-After"]) <= 60
    pl.guard_chat(req("2.2.2.2"))


def test_forwarded_headers_ignored(monkeypatch):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "1")
    pl.guard_chat(req(headers={"x-forwarded-for": "9.9.9.9"}))
    with pytest.raises(HTTPException):
        pl.guard_chat(req(headers={"x-forwarded-for": "8.8.8.8"}))


def test_global_limit(monkeypatch):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_GLOBAL_PER_MINUTE", "2")
    pl.guard_chat(req("1.1.1.1"))
    pl.guard_chat(req("2.2.2.2"))
    with pytest.raises(HTTPException) as e:
        pl.guard_chat(req("3.3.3.3"))
    assert e.value.status_code == 429 and "Retry-After" in e.value.headers


def test_window_expires(monkeypatch):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "1")
    now = [1000.0]
    monkeypatch.setattr(pl.time, "monotonic", lambda: now[0])
    pl.guard_chat(req())
    with pytest.raises(HTTPException):
        pl.guard_chat(req())
    now[0] += 61
    pl.guard_chat(req())


def test_max_turns(monkeypatch):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_MAX_TURNS", "2")
    pl.guard_chat(req("1.1.1.1"))
    pl.guard_chat(req("2.2.2.2"))
    with pytest.raises(HTTPException) as e:
        pl.guard_chat(req("3.3.3.3"))
    assert e.value.status_code == 429


def test_rejected_calls_not_counted(monkeypatch):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_PER_IP_PER_MINUTE", "1")
    monkeypatch.setenv("TWIGGY_CHAT_MAX_TURNS", "2")
    pl.guard_chat(req("1.1.1.1"))
    for _ in range(5):
        with pytest.raises(HTTPException):
            pl.guard_chat(req("1.1.1.1"))
    pl.guard_chat(req("2.2.2.2"))  # budget not burned by rejections


@pytest.mark.parametrize("bad", ["0", "-1", "abc"])
def test_bad_config_fails_closed(monkeypatch, bad):
    public(monkeypatch)
    monkeypatch.setenv("TWIGGY_CHAT_MAX_TURNS", bad)
    with pytest.raises(HTTPException) as e:
        pl.guard_chat(req())
    assert e.value.status_code == 503


def test_tracked_ips_bounded(monkeypatch):
    public(monkeypatch)
    monkeypatch.setattr(pl, "MAX_TRACKED_IPS", 3)
    monkeypatch.setenv("TWIGGY_CHAT_GLOBAL_PER_MINUTE", "1000")
    for i in range(3):
        pl.guard_chat(req(f"10.0.0.{i}"))
    with pytest.raises(HTTPException) as e:
        pl.guard_chat(req("10.0.0.99"))
    assert e.value.status_code == 429
    assert len(pl._ip_hits) == 3


def test_missing_client(monkeypatch):
    public(monkeypatch)
    pl.guard_chat(req(None))
