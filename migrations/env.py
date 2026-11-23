"""Alembic environment using the configured writer connection.

No ORM metadata is attached until the real PostgreSQL schema is inspected.
This prevents autogenerate from treating the proposed conceptual mapping as a
request to drop or recreate existing tables.
"""

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings

config = context.config
# A non-empty Alembic URL is useful for isolated migration checks and explicit
# operator overrides; normal CLI use falls back to the configured writer.
url = config.get_main_option("sqlalchemy.url") or get_settings().database_url_writer
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
target_metadata = None


def run_migrations_offline() -> None:
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(url, poolclass=pool.NullPool, pool_pre_ping=True)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
