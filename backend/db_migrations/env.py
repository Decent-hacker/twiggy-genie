from alembic import context

from app.config import make_engine
from app.database.models import Base

engine = make_engine()
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
