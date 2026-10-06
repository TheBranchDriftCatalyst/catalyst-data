"""Programmatic Alembic access, so `spine migrate postgres` works in a container.

The `alembic` CLI reads `alembic.ini`, which sits beside the package and is therefore
absent from the installed wheel. Building the `Config` in code — with
`script_location` resolved from `__file__` — is what makes the same command work from
a source checkout and from the image the Dockerfile builds.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

from catalyst_spine.settings import settings

#: `.../catalyst_spine/migrations`, inside the package and therefore inside the wheel.
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def alembic_config(url: str | None = None) -> Config:
    """Build the config. `url` overrides `settings`, for tests against a throwaway database.

    The override exists because SPEC §17.3 requires integration tests against a REAL
    PostgreSQL, and those must not be able to migrate a developer's actual database by
    inheriting its DSN from the environment. Passing the URL explicitly makes the target
    visible at the call site instead of implicit in process state.
    """
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url or settings.postgres_dsn)
    return config


def upgrade(revision: str = "head", url: str | None = None) -> None:
    command.upgrade(alembic_config(url), revision)


def current_revision(url: str | None = None) -> str | None:
    """The revision the database is actually at, or None if unmigrated.

    Read with a real connection rather than from a file, because the question "is this
    database up to date" is about the database. A `/health/ready` probe that answered it
    from the filesystem would report ready against an empty database.
    """
    engine = create_engine(url or settings.postgres_dsn, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def head_revision() -> str | None:
    """The newest revision the code carries. No database connection."""
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def heads() -> tuple[str, ...]:
    """ALL heads. More than one means the revision graph has branched.

    Branching is why this exists as a separate call: `alembic upgrade head` fails
    outright on multiple heads, so a branch created by two concurrent migrations would
    break `make migrate` for everyone. A test asserts there is exactly one.
    """
    return tuple(ScriptDirectory.from_config(alembic_config()).get_heads())
