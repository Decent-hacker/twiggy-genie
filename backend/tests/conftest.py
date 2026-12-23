from uuid import uuid4

import pytest
from sqlalchemy.schema import CreateSchema, DropSchema

from app.config import make_engine
from app.database.models import Base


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
