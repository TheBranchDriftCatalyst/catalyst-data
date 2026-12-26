"""Alembic environment.

The DSN comes from `catalyst_spine.settings`, not from `alembic.ini`, so a migration
cannot target a different database than the application reads. Two configuration
sources would disagree exactly once — in whichever environment nobody checked.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from catalyst_spine.infrastructure.db.models import Base
from catalyst_spine.settings import settings

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    """The configured URL if one was set programmatically, else `settings`.

    `alembic.ini` deliberately carries no `sqlalchemy.url`, so the CLI path falls
    through to settings — one configuration source. `migrate.alembic_config(url=...)`
    sets it explicitly, which is how an integration test targets a throwaway database
    without being able to touch the developer's.
    """
    configured = config.get_main_option("sqlalchemy.url", None)
    return configured or settings.postgres_dsn


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting. `alembic upgrade head --sql`."""
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = _url()
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # compare_type and compare_server_default so autogenerate NOTICES a changed
            # CHECK or default rather than silently leaving the database behind the
            # models. Without them a discriminator column that gained an enum member
            # produces an empty migration and the drift is invisible.
            compare_type=True,
            compare_server_default=True,
            # Every table lives in `public`; naming them explicitly keeps autogenerate
            # from proposing to drop Dagster's tables if they ever share a database.
            include_schemas=False,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
