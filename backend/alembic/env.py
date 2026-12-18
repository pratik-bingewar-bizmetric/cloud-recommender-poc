"""Alembic async environment configuration."""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import Base

# Alembic Config object
try:
    config = context.config
except (AttributeError, NameError):
    from alembic.config import Config

    config = Config()

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the sqlalchemy.url dynamically from application settings if not explicitly configured
settings = get_settings()
existing_url = config.get_main_option("sqlalchemy.url")
if not existing_url or "driver://user:pass@localhost/dbname" in existing_url:
    # Migrations run as the administrator identity (MIGRATION_DATABASE_URL); the API/worker
    # DATABASE_URL is a restricted runtime login that cannot (and must not) alter the schema.
    _admin_url = (
        settings.migration_database_url.get_secret_value()
        if settings.migration_database_url
        else settings.database_url
    )
    config.set_main_option("sqlalchemy.url", _admin_url.replace("%", "%%"))


# Target metadata for autogenerate support
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url") or settings.database_url
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations asynchronously using asyncpg engine."""
    configuration = config.get_section(config.config_ini_section, {})
    target_url = config.get_main_option("sqlalchemy.url") or settings.database_url
    configuration["sqlalchemy.url"] = target_url

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


try:
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
except (AttributeError, NameError):
    pass
