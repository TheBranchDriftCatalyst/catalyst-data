"""The engine factory, and the PostgreSQL timeouts every connection must carry.

Why this exists at all: **every authoritative write holds `SELECT ... FOR UPDATE` on a single
`dataset_state` row** (SPEC §9.2). So one leaked connection sitting in an open transaction halts
every write in the system and stops the outbox advancing — silently, with no error anywhere, on a
single-node deployment with no pager. The timeouts are the cheapest high-value operational control
in the repository and they were unset.

# THE MECHANISM, AND THE TRAP IT AVOIDS

Set through libpq's `options` startup parameter, **not** through a `SET` in a connect event. The
difference was measured against PostgreSQL 17.6 through SQLAlchemy 2.1.3 and psycopg 3:

| mechanism | fresh connection | 2nd pool checkout | after `RESET ALL` | after `DISCARD ALL` |
|---|---|---|---|---|
| `connect_args={"options": "-c lock_timeout=3s"}` | 3s | **3s** | **3s** | **3s** |
| a `connect` event doing a naive `SET` | 3s | **0 — silently lost** | — | — |
| the same event with SQLAlchemy's autocommit recipe | 3s | 3s | — | **0 — lost** |

**The naive event listener loses the setting on the second checkout and a smoke test passes.** The
cause is documented in both projects. PostgreSQL's `SET` reference: *"If `SET` ... is issued within a
transaction that is later aborted, the effects of the `SET` command disappear when the transaction is
rolled back."* And SQLAlchemy's pooling guide: *"The pool includes 'reset on return' behavior which
will call the `rollback()` method of the DBAPI connection when the connection is returned to the
pool."* psycopg 3 opens an implicit transaction on the first `execute`, so the `SET` lands inside it
and the pool's return-to-pool `ROLLBACK` reverts it.

A startup-packet option is a different thing: it becomes the **session default**. PostgreSQL's
`RESET` reference lists *"command-line options"* among the sources of a parameter's default value,
which is why it survived `RESET ALL` and `DISCARD ALL` above while the `SET` did not. It is also
non-transactional, so no rollback can revert it, and it needs no event hook — every new backend
applies it automatically, so it cannot drift as the pool recycles.

**Untested caveat, recorded rather than assumed away:** behind PgBouncer in transaction or statement
pooling mode, startup options and server-side session state interact badly. PgBouncer was not tested.
If one is introduced, re-verify.

# TWO ORDERING INVARIANTS, BOTH VERIFIED, BOTH SILENTLY DESTRUCTIVE IF VIOLATED

`lock_timeout` must be **strictly less than** `statement_timeout`. PostgreSQL's own docs: *"if
`statement_timeout` is nonzero, it is rather pointless to set `lock_timeout` to the same or larger
value, since the statement timeout would always trigger first."* Measured with `lock_timeout=5s` and
`statement_timeout=2s`, contending on a `FOR UPDATE`: the error at 2.0s was *canceling statement due
to statement timeout*. `lock_timeout` never fired — and the diagnostic value is gone, because
"blocked on a lock" and "slow query" become indistinguishable.

`transaction_timeout` must be **larger than both** of the others. Docs: *"If `transaction_timeout` is
shorter or equal to `idle_in_transaction_session_timeout` or `statement_timeout` then the longer
timeout is ignored."* Measured: `transaction_timeout=2s` with
`idle_in_transaction_session_timeout=30s` terminated the connection at 2s and the 30s was ignored.
**Setting it too low silently disables the diagnostics you wanted.**

Both orderings are asserted in `tests/test_engine_timeouts.py`, because each one fails by making the
system quieter rather than louder.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from sqlalchemy import Engine, create_engine

from catalyst_spine.settings import settings


class EnginePurpose(StrEnum):
    """What an engine is for. The timeouts differ, and the differences are not cosmetic.

    SPEC §15 wants three separate PostgreSQL roles (migration / application / projector). Those
    roles do not exist yet — the database claim exposes only `database` and `owner` — so this enum
    carries the distinction at the engine level in the meantime, which is where the timeouts live
    anyway. When the roles land, the same values move to `ALTER ROLE ... SET` as defence in depth
    for the callers that connect outside these engines: psql, Dagster, the projector.
    """

    APPLICATION = "application"
    MIGRATION = "migration"
    PROJECTION = "projection"


def timeout_options(purpose: EnginePurpose) -> dict[str, int]:
    """The four timeouts, in milliseconds, for one purpose. `0` means disabled.

    `MIGRATION` deliberately disables `statement_timeout`: a GiST index build on the exclusion
    constraint must be allowed to finish, and killing one halfway is worse than waiting. Its
    `lock_timeout` is nevertheless **nonzero and short**, so a migration fails fast rather than
    queueing behind a reader while holding `ACCESS EXCLUSIVE` — which is how a routine deploy
    becomes an outage.
    """
    if purpose is EnginePurpose.MIGRATION:
        return {
            "lock_timeout": settings.migration_lock_timeout_ms,
            "statement_timeout": 0,
            "idle_in_transaction_session_timeout": settings.migration_idle_timeout_ms,
            "transaction_timeout": 0,
        }
    if purpose is EnginePurpose.PROJECTION:
        return {
            "lock_timeout": settings.lock_timeout_ms,
            "statement_timeout": settings.projection_statement_timeout_ms,
            "idle_in_transaction_session_timeout": settings.idle_in_transaction_timeout_ms,
            "transaction_timeout": settings.transaction_timeout_ms,
        }
    return {
        "lock_timeout": settings.lock_timeout_ms,
        "statement_timeout": settings.statement_timeout_ms,
        "idle_in_transaction_session_timeout": settings.idle_in_transaction_timeout_ms,
        "transaction_timeout": settings.transaction_timeout_ms,
    }


class TimeoutOrderingError(ValueError):
    """A timeout set would silently disable the diagnostics it exists to provide."""


def check_timeout_ordering(options: dict[str, int]) -> None:
    """Refuse a set whose ordering makes PostgreSQL ignore one of the values.

    Raised at engine construction rather than discovered in production, because both failures are
    SILENT: the wrong ordering does not error, it just stops one timeout from ever firing. A
    configuration that quietly does less than it says is the shape this project refuses everywhere
    else.
    """
    lock = options["lock_timeout"]
    statement = options["statement_timeout"]
    idle = options["idle_in_transaction_session_timeout"]
    transaction = options["transaction_timeout"]

    if statement and lock and lock >= statement:
        raise TimeoutOrderingError(
            f"lock_timeout ({lock}ms) must be strictly less than statement_timeout "
            f"({statement}ms), or the statement timeout always fires first and 'blocked on a "
            f"lock' becomes indistinguishable from 'slow query'."
        )
    if transaction and transaction <= max(statement, idle):
        raise TimeoutOrderingError(
            f"transaction_timeout ({transaction}ms) must exceed both statement_timeout "
            f"({statement}ms) and idle_in_transaction_session_timeout ({idle}ms), or PostgreSQL "
            f"IGNORES the longer of those two — silently disabling the diagnostic you wanted."
        )


def libpq_options(purpose: EnginePurpose) -> str:
    """The timeouts as a libpq `options` string: `-c name=value` per setting.

    Space-separated, which libpq documents as the argument separator. Values are plain integers,
    which PostgreSQL reads as milliseconds for all four of these parameters — so no unit suffix is
    needed and none is used, because a suffix is one more thing to get wrong.
    """
    options = timeout_options(purpose)
    check_timeout_ordering(options)
    return " ".join(f"-c {name}={value}" for name, value in sorted(options.items()))


def create_spine_engine(
    purpose: EnginePurpose = EnginePurpose.APPLICATION,
    url: str | None = None,
    **kwargs: Any,
) -> Engine:
    """An engine whose every connection carries the timeouts for `purpose`.

    `pool_pre_ping` because a single-node deployment restarts its database during ordinary
    maintenance, and a stale pooled connection otherwise surfaces as a failed command rather than as
    a reconnect.
    """
    connect_args = dict(kwargs.pop("connect_args", {}))
    # A caller-supplied `options` is honoured by appending ours, so an explicit choice is not
    # silently dropped — but the timeouts cannot be omitted by forgetting them.
    existing = connect_args.get("options", "")
    connect_args["options"] = f"{existing} {libpq_options(purpose)}".strip()
    return create_engine(
        url or settings.postgres_dsn,
        pool_pre_ping=kwargs.pop("pool_pre_ping", True),
        connect_args=connect_args,
        **kwargs,
    )
