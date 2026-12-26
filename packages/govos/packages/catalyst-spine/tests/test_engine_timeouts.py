"""The PostgreSQL timeouts, and the two silent failures they are arranged to avoid.

WHY THESE EXIST. Every authoritative write holds `SELECT ... FOR UPDATE` on a single
`dataset_state` row (SPEC §9.2). One leaked connection in an open transaction therefore halts every
write in the system and stops the outbox advancing — with no error, on a single-node deployment with
no pager. They were unset until now.

The two integration tests below are the ones that matter, because each pins a behaviour that fails
QUIETLY:

1. **The setting survives a second pool checkout.** The naive mechanism — a `SET` in a SQLAlchemy
   `connect` event — was measured at 3s on the first checkout and **0 on the second**, because
   psycopg opens an implicit transaction on the first `execute` and the pool's return-to-pool
   `ROLLBACK` reverts the `SET`. A smoke test that checks one connection passes. So the test takes
   TWO.
2. **The ordering does not silently disable a timeout.** PostgreSQL ignores `transaction_timeout`
   when it is shorter than the statement or idle timeout, and never fires `lock_timeout` when it is
   at or above `statement_timeout`. Neither is an error; both just make the system quieter.
"""

from __future__ import annotations

import pytest
from sqlalchemy import Connection, create_engine, text

from catalyst_spine.infrastructure.db.engine import (
    EnginePurpose,
    TimeoutOrderingError,
    check_timeout_ordering,
    create_spine_engine,
    libpq_options,
    timeout_options,
)

# ──────────────────────────────────────────────────────────────────────────────
# Offline — the ordering guard
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("purpose", list(EnginePurpose))
def test_every_purpose_produces_a_well_ordered_set(purpose: EnginePurpose) -> None:
    """Each shipped configuration must satisfy its own guard.

    Exhaustive over the enum rather than over a hand-written list, so a fourth purpose added later
    cannot ship with an ordering PostgreSQL would silently ignore.
    """
    check_timeout_ordering(timeout_options(purpose))


@pytest.mark.parametrize("purpose", list(EnginePurpose))
def test_lock_timeout_is_never_disabled(purpose: EnginePurpose) -> None:
    """`lock_timeout = 0` means wait forever, which is the condition these exist to prevent.

    `statement_timeout` is legitimately `0` for the migration engine — a GiST index build must be
    allowed to finish — so that one is NOT asserted here. The lock timeout has no such excuse: a
    migration holding `ACCESS EXCLUSIVE` while queueing behind a reader is how a routine deploy
    becomes an outage.
    """
    assert timeout_options(purpose)["lock_timeout"] > 0


def test_a_lock_timeout_at_or_above_the_statement_timeout_is_refused() -> None:
    """Measured: with `lock_timeout=5s statement_timeout=2s` the error was *canceling statement due
    to statement timeout* at 2.0s — the lock timeout never fired.

    PostgreSQL's own documentation: *"if `statement_timeout` is nonzero, it is rather pointless to
    set `lock_timeout` to the same or larger value, since the statement timeout would always trigger
    first."* The cost is diagnostic: "blocked on a lock" stops being distinguishable from "slow
    query".
    """
    with pytest.raises(TimeoutOrderingError, match="strictly less than statement_timeout"):
        check_timeout_ordering(
            {
                "lock_timeout": 60_000,
                "statement_timeout": 60_000,
                "idle_in_transaction_session_timeout": 15_000,
                "transaction_timeout": 120_000,
            }
        )


def test_a_transaction_timeout_at_or_below_the_others_is_refused() -> None:
    """PostgreSQL: *"If `transaction_timeout` is shorter or equal to
    `idle_in_transaction_session_timeout` or `statement_timeout` then the longer timeout is
    ignored."*

    Measured: `transaction_timeout=2s` with `idle_in_transaction_session_timeout=30s` terminated the
    connection at 2s and the 30s was ignored. Setting it too low therefore **disables** the
    diagnostic it looks like it is adding.
    """
    with pytest.raises(TimeoutOrderingError, match="must exceed both"):
        check_timeout_ordering(
            {
                "lock_timeout": 5_000,
                "statement_timeout": 60_000,
                "idle_in_transaction_session_timeout": 120_000,
                "transaction_timeout": 120_000,
            }
        )


def test_the_options_string_is_libpq_shaped() -> None:
    """`-c name=value` per setting, space separated, no unit suffix.

    Plain integers because PostgreSQL reads all four of these as milliseconds by default, and a
    suffix is one more thing to get wrong. A control on the formatting, since a malformed `options`
    string makes every connection fail at connect time rather than silently — which is at least
    loud, but worth catching here.
    """
    rendered = libpq_options(EnginePurpose.APPLICATION)
    assert "-c lock_timeout=5000" in rendered
    assert "-c statement_timeout=60000" in rendered
    for fragment in rendered.split(" -c "):
        assert "=" in fragment


# ──────────────────────────────────────────────────────────────────────────────
# Integration — the settings are actually in force, and stay in force
# ──────────────────────────────────────────────────────────────────────────────

pytestmark_integration = pytest.mark.integration


def _current(connection: Connection) -> dict[str, str]:
    rows = connection.execute(
        text(
            "SELECT name, setting FROM pg_settings WHERE name IN"
            " ('lock_timeout','statement_timeout','idle_in_transaction_session_timeout')"
        )
    ).all()
    return {name: setting for name, setting in rows}


@pytest.mark.integration
def test_the_timeouts_are_in_force_on_a_real_connection(migrated_url: str) -> None:
    """The settings reach the server at all. `pg_settings` reports them in milliseconds."""
    engine = create_spine_engine(EnginePurpose.APPLICATION, migrated_url)
    try:
        with engine.connect() as connection:
            live = _current(connection)
        assert live["lock_timeout"] == "5000", live
        assert live["statement_timeout"] == "60000", live
        assert live["idle_in_transaction_session_timeout"] == "15000", live
    finally:
        engine.dispose()


@pytest.mark.integration
def test_the_timeouts_survive_a_second_pool_checkout(migrated_url: str) -> None:
    """THE TEST THAT CATCHES THE REAL TRAP.

    A `SET` in a connect event reads 3s on the first checkout and **0 on the second**: psycopg opens
    an implicit transaction on the first `execute`, and the pool's documented
    `reset_on_return="rollback"` reverts the `SET` when the connection goes back to the pool. A
    one-connection test passes while the system is unprotected from the second request onward.

    A libpq startup option is a session DEFAULT rather than a `SET`, so it cannot be rolled back.
    `pool_size=1` forces the same physical connection to be reused, which is precisely the case that
    broke.
    """
    engine = create_spine_engine(
        EnginePurpose.APPLICATION, migrated_url, pool_size=1, max_overflow=0
    )
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))  # open the implicit transaction
            first = _current(connection)
        with engine.connect() as connection:
            second = _current(connection)
        assert first == second, (
            f"the timeouts changed between pool checkouts: {first} -> {second}. That is the "
            f"connect-event `SET` failure mode, and it leaves every request after the first "
            f"unprotected while a single-connection test passes."
        )
        assert second["lock_timeout"] == "5000"
    finally:
        engine.dispose()


@pytest.mark.integration
def test_the_timeouts_survive_reset_all_and_discard_all(migrated_url: str) -> None:
    """A session default survives what a `SET` does not.

    `RESET ALL` restores each parameter to its default, and PostgreSQL's `RESET` reference lists
    *"command-line options"* among the sources of that default — which is exactly what a libpq
    startup option is. `DISCARD ALL` is the stronger form, and is what a connection pooler may issue
    between transactions. This is the property that makes the mechanism the right one rather than
    merely a working one.
    """
    engine = create_spine_engine(EnginePurpose.APPLICATION, migrated_url)
    try:
        with engine.connect() as connection:
            connection.execute(text("RESET ALL"))
            after_reset = _current(connection)
        # `DISCARD ALL` cannot run inside a transaction block, and SQLAlchemy opens an implicit
        # one on the first execute — so this needs AUTOCOMMIT. The first version of this test
        # did not, and failed with `ActiveSqlTransaction`: the test's bug, not the mechanism's.
        autocommit = engine.execution_options(isolation_level="AUTOCOMMIT")
        with autocommit.connect() as connection:
            connection.execute(text("DISCARD ALL"))
            after_discard = _current(connection)
        assert after_reset["lock_timeout"] == "5000", after_reset
        assert after_discard["lock_timeout"] == "5000", after_discard
    finally:
        engine.dispose()


@pytest.mark.integration
def test_a_plain_engine_has_no_lock_timeout(migrated_url: str) -> None:
    """THE CONTROL. Without it the tests above pass against a server that happens to be configured
    this way, proving nothing about the engine factory.

    PostgreSQL ships `lock_timeout = 0`, so a plain `create_engine` must report `0` — and if it ever
    reports `5000`, the timeouts are coming from somewhere other than the code under test and every
    assertion above is measuring the wrong thing.
    """
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as connection:
            assert _current(connection)["lock_timeout"] == "0"
    finally:
        engine.dispose()
