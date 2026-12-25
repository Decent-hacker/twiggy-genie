from uuid import uuid4

import pytest
from sqlalchemy.schema import CreateSchema, DropSchema

from app.api import auth, voice
from app.config import make_engine
from app.database.models import Base


@pytest.fixture(autouse=True)
def fresh_auth_limits():
    """The limiters live as long as the process, so a fast full run would hit them."""
    voice.reset()
    for throttle in (auth.limit, auth.eval_limit, auth.demo_limit):
        with throttle.lock:
            throttle.hits.clear()
            throttle.window.clear()


@pytest.fixture
def engine():
    name = "test_" + uuid4().hex
    db = make_engine().execution_options(schema_translate_map={None: name})
    with db.begin() as connection:
        connection.execute(CreateSchema(name))
        Base.metadata.create_all(connection)
    try:
        yield db
    finally:
        with db.begin() as connection:
            connection.execute(DropSchema(name, cascade=True))
        db.dispose()


@pytest.fixture
def client(engine, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(create_app(engine), base_url="http://127.0.0.1:8000") as c:
        yield c
