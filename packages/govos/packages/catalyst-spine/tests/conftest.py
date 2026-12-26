"""Shared integration fixtures: ONE PostgreSQL container for the whole session.

Both `test_schema_integration.py` and `test_command_boundary_integration.py` need a
migrated database. Defining the fixture in each would start TWO containers and run the
baseline migration twice — about five seconds of pure waste per run, and two chances for
a container to leak if a run is interrupted.

The container is a THROWAWAY and its URL is passed to Alembic explicitly, so a
misconfigured environment cannot cause these tests to migrate or truncate a developer's
real database. That is deliberate: `settings.postgres_dsn` reads `SPINE_POSTGRES_*` from
the environment, and a developer who exported those to point at the k3d stack would
otherwise have the integration suite quietly rewrite it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError, InternalError, ProgrammingError

from catalyst_spine.infrastructure.db import migrate

#: Matches the k8s StatefulSet image, so a behaviour that depends on a server version
#: cannot pass here and fail in the cluster. `NULLS NOT DISTINCT` needs 15+; the gist
#: exclusion needs btree_gist, which the alpine image ships.
POSTGRES_IMAGE = "postgres:17.6-alpine"

DATASET = "test"
EPOCH = "00000000-0000-4000-8000-000000000001"


@pytest.fixture(scope="session")
def migrated_url() -> Iterator[str]:
    """A throwaway PostgreSQL with the baseline applied, once per session."""
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        url = container.get_connection_url()
        migrate.upgrade(url=url)
        yield url


def seed_dataset(connection: Connection, *, dataset_id: str = DATASET, epoch: str = EPOCH) -> None:
    """Insert the one `dataset_state` row every write path locks.

    Exposed as a function as well as used by the fixture, because the command boundary's
    "uninitialised dataset" test needs a connection WITHOUT one.
    """
    connection.execute(
        text(
            "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
            " VALUES (:d, :e, 'test')"
        ),
        {"d": dataset_id, "e": epoch},
    )


def seed_rules(connection: Connection, *, dataset_id: str = DATASET) -> None:
    """Register the packaged rule artifacts, through the PRODUCTION bootstrap function.

    NOT in the `db` fixture, deliberately. `rule_registry` is the subject of several
    schema tests that count its rows and insert their own versions, and seeding every
    transaction would change what those tests are looking at — one of them asserts "at most
    one active version per rule" over the whole table. So the modules that PUBLISH ask for
    this explicitly, and the modules that test the registry itself get an empty one.

    `migrate.register_packaged_rules` is what `spine migrate postgres` calls, so a test that
    publishes anything exercises the real registration rather than a hand-written
    `rule_registry` INSERT that could drift from it. That matters specifically because
    `derivations` carries a composite foreign key onto `rule_registry` and the publication
    path refuses to write the SPEC §5.5 support ledger under an unregistered, edited or
    inactive rule: a fixture with its own INSERT would keep passing while the real bootstrap
    was broken.
    """
    migrate.register_packaged_rules(connection, dataset_id)


@pytest.fixture
def db(migrated_url: str) -> Iterator[Connection]:
    """A connection in a transaction that is ALWAYS rolled back, with a dataset seeded.

    Rollback rather than truncation, so each test sees the migrated schema with no rows
    from any other. Constraints, triggers and exclusion checks all fire inside a
    transaction, so nothing under test is weakened by the isolation.
    """
    engine = create_engine(migrated_url)
    with engine.connect() as connection:
        transaction = connection.begin()
        seed_dataset(connection)
        try:
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


@pytest.fixture
def bare_db(migrated_url: str) -> Iterator[Connection]:
    """The same, with NO `dataset_state` row — for the uninitialised-dataset path."""
    engine = create_engine(migrated_url)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


#: The database errors a refused write can surface as. A CHECK or a unique/exclusion
#: violation is an IntegrityError; a trigger's RAISE arrives as InternalError or
#: ProgrammingError depending on the driver path, so all three are accepted.
REFUSALS = (IntegrityError, InternalError, ProgrammingError)


@pytest.fixture
def refuses(db: Connection) -> Callable[[str], Any]:
    """`with refuses("constraint_name"):` — assert the write is refused, in a SAVEPOINT.

    The savepoint is not tidiness, it is REQUIRED. PostgreSQL aborts the whole
    transaction on a constraint violation, so without it any test that asserts a refusal
    AND THEN asserts the legitimate form succeeds fails on the second insert with
    `InFailedSqlTransaction` — blaming the schema for the test's own bookkeeping. Several
    tests need exactly that pair: refusing the dishonest shape is only half the claim,
    the other half being that the honest shape stores.

    A fixture rather than a free function so it closes over `db`, which removes the
    redundant first argument from every call site and makes it impossible to pass the
    wrong connection.
    """

    @contextmanager
    def _refuses(match: str) -> Iterator[None]:
        assert match, (
            "An empty match always passes — pytest warns about it, and a vacuous "
            "assertion in a refusal test is exactly the defect this suite keeps finding. "
            "Name the constraint, or a regex alternation if more than one may fire."
        )
        savepoint = db.begin_nested()
        try:
            with pytest.raises(REFUSALS, match=match):
                yield
        finally:
            savepoint.rollback()

    return _refuses
