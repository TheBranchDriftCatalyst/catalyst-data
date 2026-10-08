"""Programmatic Alembic access, so `spine migrate postgres` works in a container.

The `alembic` CLI reads `alembic.ini`, which sits beside the package and is therefore
absent from the installed wheel. Building the `Config` in code — with
`script_location` resolved from `__file__` — is what makes the same command work from
a source checkout and from the image the Dockerfile builds.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from catalyst_spine.infrastructure.db.engine import EnginePurpose, create_spine_engine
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
    engine = create_spine_engine(EnginePurpose.MIGRATION, url)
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


def initialise_dataset(dataset_id: str, url: str | None = None) -> tuple[str, bool]:
    """Ensure the dataset's `dataset_state` row exists. Returns `(epoch, minted)`.

    **Nothing created this row before, and that made every command fail on a freshly
    migrated database** (gov_os-6uc). `execute()` opens with `SELECT ... FOR UPDATE` on
    `dataset_state` and raises when the row is absent, so a clean install could not accept a
    single command — and the error told the operator the row "is created by `spine migrate
    postgres`", which was not true of any code. Two defects: a missing bootstrap step, and
    guidance that sent people to a command that would not fix it. This makes the message true
    rather than rewriting it.

    # WHY HERE AND NOT IN A MIGRATION

    A migration's DDL is frozen at the revision it describes and must not depend on a value a
    later edit can change — the rule this package learned the hard way when the baseline
    imported a live Python list and would have broken a fresh install at its last step. The
    dataset id is **runtime configuration**, so a migration inserting it would produce
    different data per environment while claiming to be the same revision. It belongs in the
    command that wraps the migration.

    # CREATE IF ABSENT, NEVER MODIFY

    Minting the epoch is the act that declares a NEW LINEAGE: POSTGRES_PROJECTION.md §2 says a
    fresh database gets a new epoch and that revisions from unrelated epochs must not be
    compared as one timeline. So this is `ON CONFLICT DO NOTHING` — on a restored backup the
    row already exists and keeps **its own** epoch. Modifying it would silently fuse two
    lineages, which is worse than any error: every receipt and projection marker written under
    the old epoch would start being compared against revisions from the new one.

    The insert and the read are one statement, so two concurrent callers cannot both mint.
    `RETURNING` fires only for the inserting transaction, which is exactly how `minted` is
    known rather than guessed.
    """
    engine = create_spine_engine(EnginePurpose.MIGRATION, url)
    try:
        with engine.begin() as connection:
            inserted = connection.execute(
                text(
                    "INSERT INTO dataset_state (dataset_id, dataset_epoch)"
                    " VALUES (:dataset_id, :epoch)"
                    " ON CONFLICT (dataset_id) DO NOTHING"
                    " RETURNING dataset_epoch"
                ),
                {"dataset_id": dataset_id, "epoch": str(uuid4())},
            ).scalar_one_or_none()
            if inserted is not None:
                return str(inserted), True
            existing = connection.execute(
                text("SELECT dataset_epoch FROM dataset_state WHERE dataset_id = :dataset_id"),
                {"dataset_id": dataset_id},
            ).scalar_one()
            return str(existing), False
    finally:
        engine.dispose()
