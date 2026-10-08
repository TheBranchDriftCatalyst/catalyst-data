"""recorded position vocabulary

Revision ID: e4f7a1c92b30
Revises: d1a2b3c4e5f6
Create Date: 2026-10-08

A named member's recorded position on a question put — the per-member half of congressional
voting, which ADR-0018 §0 brings in scope for CURRENT proceedings.

TWO CHANGES, and the second is the one worth reviewing.

**1. `Predicate` gains `RECORDED_POSITION`, so both generated predicate CHECKs are
rewritten.** `assertions.predicate` and `fact_versions.predicate` each carry a CHECK listing
the vocabulary in declaration order; a 25th member means both lists change. The new member is
APPENDED, so each diff reads as one added value rather than a reshuffle.

**2. `literal_value` is closed FOR THIS ONE PREDICATE.** The column is bare `Text` with no
CHECK tying it to the asserting predicate's vocabulary — an open finding this revision does
NOT fix in general. It is closed here because the vocabulary being added is two-level and the
second level is free text:

    affirmative | negative | present | not_voting | candidate_selection:<display>

On a Speaker election the House `<vote>` field does not hold a position at all — it holds a
CANDIDATE SURNAME (`Johnson (LA)`, `Jeffries`, `Emmer`), and roll 2 of the 119th Congress
carries `vote-type = YEA-AND-NAY` with candidate names in those elements. So the vocabulary
cannot be a flat enum over the source field, and the open half has to be carried as data.
Without this CHECK the closed half would be closed by nothing but a Python enum, and this
repo has the receipts for what that is worth: `OccupancyStatus.UNKNOWN` and
`Capacity.ACTING` were both deletable with zero test failures.

The display string is refused when BLANK as well as when absent. A candidate selection with
no candidate asserts only that a member chose someone, and both tables are append-only — such
a row could never be corrected, only superseded.

NO BACKFILL AND NO EMPTINESS CHECK. Unlike `c3e81f40a9b7`, nothing here changes the meaning of
an existing row: widening a CHECK's value list cannot invalidate a stored value, and the
literal-value constraint is vacuously true for every predicate that is not `RECORDED_POSITION`
— which is every row that can exist before this revision, because the predicate did not.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "e4f7a1c92b30"
down_revision: str | None = "d1a2b3c4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# FROZEN at this revision, never imported — the rule the baseline learned when it imported a
# live mutability list and would have broken a fresh install at its last step, and the rule
# `c3e81f40a9b7` follows. A migration's DDL is fixed at the revision it describes: these
# tuples must keep saying what the schema said HERE even after `domain/enums.py` has moved on.
_PREDICATES_BEFORE_THIS_REVISION = (
    "COMPONENT_OF",
    "IN_SCOPE",
    "SEAT_OF",
    "LEADS",
    "MEMBER_OF",
    "OCCUPIES",
    "REPORTED_OCCUPANT",
    "SERVES_ON",
    "REPORTED_MEMBER_OF",
    "NOMINATES_FOR",
    "CONSENTS_FOR",
    "APPOINTS_TO",
    "REVIEWS_DECISIONS_OF",
    "ADVISES",
    "REGULATES",
    "FUNDS",
    "OWNS",
    "GOVERNS",
    "CLASSIFIED_AS",
    "BROADER_THAN",
    "HEADS",
    "VACANCY_STATUS",
    "LIFECYCLE_STATUS",
    "PROCEEDING_OUTCOME",
)

_RECORDED_POSITION_AT_THIS_REVISION = "RECORDED_POSITION"
_PREDICATES_AT_THIS_REVISION = (
    *_PREDICATES_BEFORE_THIS_REVISION,
    _RECORDED_POSITION_AT_THIS_REVISION,
)

#: `PositionKind`'s members whose stored value is exactly the member value, in declaration
#: order. `candidate_selection` is absent on purpose — it never appears bare; it appears as
#: the prefix below followed by the clerk's display string.
_CLOSED_POSITIONS_AT_THIS_REVISION = (
    "affirmative",
    "negative",
    "present",
    "not_voting",
)
_CANDIDATE_PREFIX_AT_THIS_REVISION = "candidate_selection:"

#: The two tables carrying `(predicate, literal_value)`. `assertions` holds what a submitter
#: claimed; `fact_versions` holds what was published. Both need both constraints — a
#: vocabulary closed on only one of them would let a value in at intake that publication
#: then refuses, or publish one that no submitter could have made.
_TABLES = ("assertions", "fact_versions")


def _in_list(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _position_value_predicate() -> str:
    """The literal-value arm, spelled once for both tables.

    No `LIKE` and no `%`: under a pyformat DBAPI a literal `%` in DDL is a format escape, so
    `substr` with offsets derived from the prefix length is used instead.

    `literal_value IS NULL` is admitted because the schema constrains only that exactly ONE
    of `object_id` / `literal_value` is set, never WHICH. A mis-shaped entity-valued row for
    this predicate is therefore storable, and refusing it here would strand it rather than
    close a vocabulary — there is no literal on it to close.
    """
    prefix = _CANDIDATE_PREFIX_AT_THIS_REVISION
    return (
        f"predicate <> '{_RECORDED_POSITION_AT_THIS_REVISION}'"
        f" OR literal_value IS NULL"
        f" OR literal_value IN ({_in_list(_CLOSED_POSITIONS_AT_THIS_REVISION)})"
        f" OR (substr(literal_value, 1, {len(prefix)}) = '{prefix}'"
        f" AND btrim(substr(literal_value, {len(prefix) + 1})) <> '')"
    )


def upgrade() -> None:
    # EVERY CONSTRAINT NAME IS WRAPPED IN `op.f()`, and that is not decoration. `env.py`
    # sets `target_metadata`, so Alembic applies `base.py`'s naming convention —
    # `ck_%(table_name)s_%(constraint_name)s` — to the names passed to these operations.
    # The first version of this migration passed the plain name and Alembic emitted
    #
    #     ALTER TABLE assertions DROP CONSTRAINT ck_assertions_ck_assertions_predicate_enum
    #
    # which failed with "constraint ... does not exist", taking the whole integration suite
    # down with it. `b7c41e9a2d05` records the same trap and `constraints.py` records it a
    # third time for `enum_check`. `op.f()` marks a name as already conventional, so every
    # name here is the LITERAL database name and can be checked by eye against
    # `pg_constraint`.
    for table in _TABLES:
        op.drop_constraint(op.f(f"ck_{table}_predicate_enum"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_predicate_enum"),
            table,
            f"predicate IN ({_in_list(_PREDICATES_AT_THIS_REVISION)})",
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_a_recorded_position_names_a_closed_position"),
            table,
            _position_value_predicate(),
        )


def downgrade() -> None:
    # The predicate CHECK NARROWS on the way down, so any stored `RECORDED_POSITION` row
    # makes the re-created constraint fail. That failure is CORRECT and is left to surface:
    # a downgrade that deleted those rows would destroy claims in an append-only table, and
    # one that kept the wider vocabulary would leave the schema claiming a revision it is
    # not at.
    for table in _TABLES:
        op.drop_constraint(
            op.f(f"ck_{table}_a_recorded_position_names_a_closed_position"),
            table,
            type_="check",
        )
        op.drop_constraint(op.f(f"ck_{table}_predicate_enum"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_predicate_enum"),
            table,
            f"predicate IN ({_in_list(_PREDICATES_BEFORE_THIS_REVISION)})",
        )
