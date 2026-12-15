"""Migrations connect as app_migrator and act as app_owner, which owns the schema."""

import os

from alembic import context
from sqlalchemy import create_engine, text

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", version_table_schema="app", transactional_ddl=True)
    with context.begin_transaction():
        context.execute("SET ROLE app_owner")
        context.run_migrations()
else:
    engine = create_engine(os.environ["MIGRATION_DATABASE_URL"], hide_parameters=True)
    with engine.begin() as connection:
        connection.execute(text("SET ROLE app_owner"))
        context.configure(connection=connection, version_table_schema="app")
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
