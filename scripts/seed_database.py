import json
import sqlite3
from contextlib import closing

from download_dataset import ROOT
from validate_dataset import validate


def seed():
    restaurants, dishes = validate()
    with closing(sqlite3.connect(ROOT / "data/catalogue.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS restaurants(id TEXT PRIMARY KEY, city TEXT, payload TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS dishes(id TEXT PRIMARY KEY, restaurant_id TEXT REFERENCES restaurants(id), payload TEXT)"
        )
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM dishes")
        db.execute("DELETE FROM restaurants")
        for r in restaurants:
            r.pop("description")
            db.execute(
                "INSERT INTO restaurants VALUES(?,?,?)",
                (r["id"], r["city"], json.dumps(r)),
            )
        db.executemany(
            "INSERT INTO dishes VALUES(?,?,?)",
            [(d["id"], d["restaurant_id"], json.dumps(d)) for d in dishes],
        )
        db.execute("CREATE INDEX IF NOT EXISTS menu ON dishes(restaurant_id)")


if __name__ == "__main__":
    seed()
