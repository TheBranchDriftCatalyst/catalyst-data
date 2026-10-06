"""CHECK constraints GENERATED from the domain enums, never retyped.

SPEC §10.1 requires "finite discriminator checks" in PostgreSQL and
POSTGRES_PROJECTION.md §2 lists them per table. The obvious way to satisfy that is
to write `CHECK (entity_type IN ('organization', ...))` in each table definition,
and it is the wrong way: the list drifts from `catalyst_spine.domain.enums` the first
time a member is added, and a drifted CHECK is **worse than no CHECK**.

Worse in both directions, and neither failure names the enum:

- A CHECK missing a value the application can produce → the INSERT fails at runtime
  with a constraint-violation message that says nothing about which enum gained a
  member.
- A CHECK carrying a value the application cannot read → the database accepts a row
  that every subsequent `EntityType(value)` call raises on, so the corruption is
  written now and discovered later, somewhere else.

So every discriminator column goes through `enum_check`, which reads the enum at
import time. Adding an enum member changes the generated SQL automatically; Alembic
then sees a constraint diff and the migration is the review point.

`ENUM_BACKED_COLUMNS` records every `(table, column, enum)` triple so a test can
assert the coverage is total — that no discriminator column was declared as bare
text and quietly left unconstrained. That test is the one that matters, because the
generator cannot protect a column that never calls it.
"""

from __future__ import annotations

import re
from enum import StrEnum

from sqlalchemy import CheckConstraint

from catalyst_spine.domain import enums

#: Every enum-backed column, recorded as it is declared. A test asserts this covers
#: every discriminator column in the metadata — see `tests/test_models.py`.
ENUM_BACKED_COLUMNS: list[tuple[str, str, type[StrEnum]]] = []

#: Enum values must be safe to inline as SQL string literals. They are all lowercase
#: identifiers today; this asserts it rather than trusting it, because a value
#: containing a quote would be an injection into our own DDL.
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.:-]+$")


def enum_sql_values(enum: type[StrEnum]) -> str:
    """The `IN (...)` list for an enum, in declaration order.

    Declaration order rather than sorted, so a migration diff reads as an append
    rather than a reshuffle — a value landing alphabetically early would otherwise
    turn a one-line addition into an unreviewable rewrite of the whole list.
    """
    values = enums.values(enum)
    if not values:
        raise ValueError(f"{enum.__name__} has no members; a CHECK over nothing admits nothing")
    for value in values:
        if not _SAFE_VALUE.match(value):
            raise ValueError(
                f"{enum.__name__} member {value!r} is not safe to inline in DDL. "
                f"Enum values are SQL string literals here, so a quote or backslash "
                f"would be an injection into our own schema."
            )
    return ", ".join(f"'{v}'" for v in values)


def enum_check(
    table: str,
    column: str,
    enum: type[StrEnum],
    *,
    nullable: bool = False,
) -> CheckConstraint:
    """A CHECK restricting `column` to `enum`'s members, and a registry entry.

    `nullable=True` adds `column IS NULL OR ...`. Used where absence is itself
    meaningful — `end_openness` is NULL exactly when `valid_to` is known, and the
    biconditional tying them together is a separate, hand-written CHECK because it
    relates two columns rather than closing one vocabulary.
    """
    ENUM_BACKED_COLUMNS.append((table, column, enum))
    predicate = f"{column} IN ({enum_sql_values(enum)})"
    if nullable:
        predicate = f"{column} IS NULL OR {predicate}"
    # `{column}_enum`, NOT `ck_{table}_{column}_enum`. The metadata naming convention
    # (base.py) already prepends `ck_%(table_name)s_`, so passing the full name produced
    # `ck_entities_ck_entities_entity_type_enum` — mangled in the DDL, in the migration,
    # and in every constraint-violation message a developer would have to read. Caught by
    # tests/test_models.py, which looks the constraint up by its expected name.
    return CheckConstraint(predicate, name=f"{column}_enum")
