"""Alembic environment."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config


def get_url() -> str:
    dsn = os.getenv("TWILIGHT_PG_DSN", "").strip()
    if not dsn:
        raise RuntimeError("未配置 TWILIGHT_PG_DSN，无法运行 Alembic")
    if dsn.startswith("postgresql://"):
        dsn = "postgresql+psycopg://" + dsn.removeprefix("postgresql://")
    elif dsn.startswith("postgres://"):
        dsn = "postgresql+psycopg://" + dsn.removeprefix("postgres://")
    elif not dsn.startswith("postgresql+psycopg://"):
        raise RuntimeError("TWILIGHT_PG_DSN 必须是 PostgreSQL URL")
    return dsn


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        literal_binds=True,
        transactional_ddl=False,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    config.set_main_option("sqlalchemy.url", get_url().replace("%", "%%"))
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
