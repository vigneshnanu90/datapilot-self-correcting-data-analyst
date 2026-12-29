"""Run migrations against the configured database."""
from alembic import context
from sqlalchemy import create_engine

from app.models import Base
from app.services.config import database_url


def run():
    url = context.config.attributes.get("url") or database_url()
    engine = create_engine(url, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
