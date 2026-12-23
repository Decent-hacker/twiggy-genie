import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def make_engine():
    url = os.environ.get("DATABASE_URL")
    if url and url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    local = URL.create(
        "postgresql+psycopg",
        username="twiggy",
        password=os.getenv("TWIGGY_PASSWORD"),
        host="127.0.0.1",
        port=55432,
        database="twiggy",
    )
    return create_engine(url or local, pool_pre_ping=True, hide_parameters=True)
