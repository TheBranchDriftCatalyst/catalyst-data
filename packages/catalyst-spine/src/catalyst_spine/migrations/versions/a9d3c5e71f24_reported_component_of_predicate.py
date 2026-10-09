"""reported component of predicate

Revision ID: a9d3c5e71f24
Revises: f2b9c7d4a6e1
Create Date: 2026-10-08

The OBSERVATION half of structural containment, so that a source stating one body is nested
inside another can enter through intake at all.

WHY A PREDICATE HAD TO BE ADDED. All eight organisation→organisation predicates —
`COMPONENT_OF`, `MEMBER_OF`, `REVIEWS_DECISIONS_OF`, `ADVISES`, `REGULATES`, `FUNDS`, `OWNS`,
`GOVERNS` — carry interval temporal forms, and `domain/intake.admissible_predicates()` admits
exactly the predicates whose ONLY form is `observed_on`. So before this revision the complete
intake-admissible set was `RECORDED_POSITION`, `REPORTED_MEMBER_OF`, `REPORTED_OCCUPANT`,
every one of them person-subject: the spine could ingest facts about people and no fact
whatsoever about how organisations relate to each other (gov_os-5tl). `REPORTED_COMPONENT_OF`
is the pair shape the vocabulary already uses twice — `REPORTED_OCCUPANT`/`OCCUPIES` and
`REPORTED_MEMBER_OF`/`SERVES_ON` — rather than a widened intake gate, which would have
admitted the interval forms the gate exists to keep out.

ONE CHANGE, AND IT IS THE SAME SHAPE AS `e4f7a1c92b30`'s FIRST HALF. `Predicate` gains a 26th
member, so both generated predicate CHECKs are rewritten: `assertions.predicate` and
`fact_versions.predicate` each carry a CHECK listing the vocabulary in declaration order. The
new member is APPENDED, so each diff reads as one added value rather than a reshuffle.

NO SECOND CONSTRAINT. The predicate is ENTITY-valued, so there is no literal vocabulary to
close — the `a_recorded_position_names_a_closed_position` CHECK that `e4f7a1c92b30` added is
scoped to its own predicate by its first arm and is unaffected.

NO BACKFILL AND NO EMPTINESS CHECK, for `e4f7a1c92b30`'s reason: widening a CHECK's value list
cannot invalidate a stored value, and no row can carry this predicate before the revision that
admits it.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "a9d3c5e71f24"
down_revision: str | None = "f2b9c7d4a6e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# FROZEN at this revision, never imported — the rule the baseline learned when it imported a
# live mutability list and would have broken a fresh install at its last step, and the rule
# `c3e81f40a9b7` and `e4f7a1c92b30` both follow. A migration's DDL is fixed at the revision it
# describes: these tuples must keep saying what the schema said HERE even after
# `domain/enums.py` has moved on. `tests/test_models.py` holds the two in step instead, and
# also checks that this list CONTINUES `e4f7a1c92b30`'s — so a predicate added between the two
# revisions cannot hide in the gap.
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
    "RECORDED_POSITION",
)

_REPORTED_COMPONENT_OF_AT_THIS_REVISION = "REPORTED_COMPONENT_OF"
_PREDICATES_AT_THIS_REVISION = (
    *_PREDICATES_BEFORE_THIS_REVISION,
    _REPORTED_COMPONENT_OF_AT_THIS_REVISION,
)

#: The two tables carrying `predicate`. `assertions` holds what a submitter claimed;
#: `fact_versions` holds what was published. A vocabulary closed on only one of them would let
#: a value in at intake that publication then refuses, or publish one no submitter could have
#: made.
_TABLES = ("assertions", "fact_versions")


def _in_list(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    # EVERY CONSTRAINT NAME IS WRAPPED IN `op.f()`. `env.py` sets `target_metadata`, so
    # Alembic applies `base.py`'s naming convention — `ck_%(table_name)s_%(constraint_name)s`
    # — to the names passed to these operations, and a plain name produced
    #
    #     ALTER TABLE assertions DROP CONSTRAINT ck_assertions_ck_assertions_predicate_enum
    #
    # which failed with "constraint ... does not exist" and took the whole integration suite
    # down. `b7c41e9a2d05`, `e4f7a1c92b30` and `constraints.py` each record the same trap.
    # `op.f()` marks a name as already conventional, so every name here is the LITERAL
    # database name and can be checked by eye against `pg_constraint`.
    for table in _TABLES:
        op.drop_constraint(op.f(f"ck_{table}_predicate_enum"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_predicate_enum"),
            table,
            f"predicate IN ({_in_list(_PREDICATES_AT_THIS_REVISION)})",
        )


def downgrade() -> None:
    # The CHECK NARROWS on the way down, so any stored `REPORTED_COMPONENT_OF` row makes the
    # re-created constraint fail. That failure is CORRECT and is left to surface: a downgrade
    # that deleted those rows would destroy claims in an append-only table, and one that kept
    # the wider vocabulary would leave the schema claiming a revision it is not at.
    for table in _TABLES:
        op.drop_constraint(op.f(f"ck_{table}_predicate_enum"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_predicate_enum"),
            table,
            f"predicate IN ({_in_list(_PREDICATES_BEFORE_THIS_REVISION)})",
        )
