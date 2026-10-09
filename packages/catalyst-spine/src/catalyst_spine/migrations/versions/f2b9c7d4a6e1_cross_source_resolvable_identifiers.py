"""cross-source resolvable external identifiers

Revision ID: f2b9c7d4a6e1
Revises: e4f7a1c92b30
Create Date: 2026-10-08

WHETHER an external key identifies the same entity no matter which source published it —
declared per namespace by the adapter, and never defaulted.

THE BUG THIS CLOSES
───────────────────

SPEC §3.1's identity triple is `(source_system, namespace, value)` and
`uq_external_identifiers_identifying` enforces exactly that triple, `source_system_id`
included. So two source systems may each own `('lis', 'S123')` pointing at DIFFERENT
entities, and that is the triple working as specified rather than a defect in it.

What the triple cannot express is that a bioguide id, or a Senate LIS id, names the same
PERSON whoever published it. Identity resolution is a source-scoped lookup on that index, so
a Senate adapter keyed on `lis` did not find the `congress-legislators` row for the same
senator. It minted a SECOND person URN, and **nothing objected**: no unique violation, no
conflict row, no finding. Both URNs are immutable, both are hashed into `fact_id`s — which
hash `subject_id` — so the split is unrecoverable without supersession. The crosswalk data
was present the whole time (`lis`, `bioguide`, `thomas`, `govtrack`, `icpsr` are declared
identifying for all 539 legislators); the gap was the query.

WHAT THIS REVISION ADDS, AND WHY THE SECOND HALF IS THE POINT
─────────────────────────────────────────────────────────────

**1. `cross_source_resolvable`** — the declared answer to the second question. Not "does
this key identify an entity?" (`identifies_entity`, already here) but "does it identify the
same entity ACROSS sources?"

**2. `uq_external_identifiers_cross_source`** — the triple NARROWED TO A PAIR for the
namespaces that earn it: one entity per `(dataset_id, namespace, value)` where the key both
identifies an entity and is declared resolvable across sources. Two sources agreeing about
one senator resolve to ONE entity. Two sources DISAGREEING — one LIS id on two different
people — now hit a unique violation naming this index.

That second half is the whole trade. Without it, the application's new cross-source fallback
lookup would merge on the first match it found and a genuine collision would be *silently
resolved in favour of whoever wrote first* — the same class of failure as the duplicate URN,
one layer down. A LOUD refusal is the only honest outcome for two different people claiming
one government-assigned id, because the database cannot know which of them is wrong.

**3. `ck_external_identifiers_a_cross_source_key_identifies`** — a key that identifies a
RECORD cannot identify the same ENTITY across sources. SPEC §3.1: "source locators and
process ordinals may identify records rather than people." Such a row is refused outright
rather than merely left out of the index, which would have made it a key no index protects
while claiming to be the strongest kind of key.

NULLABLE. NULL MEANS "NEVER DECLARED". NO BACKFILL, AND NO EMPTINESS CHECK EITHER
─────────────────────────────────────────────────────────────────────────────────

`c3e81f40a9b7` refused to guess a value for rows that predated its column and raised instead.
Its REASONING applies here; its remedy does not, and the difference is worth being exact
about.

That column was on `fact_versions`, which `spine_refuse_mutation` makes append-only: a
backfill is impossible by construction, so "decide what those rows claim" could only be an
operator's decision before applying the revision, and raising was the only way to ask.
`external_identifiers` is MUTABLE CURRENT STATE — the crosswalk as last written, not a
claim — and `R0` intake already writes it. Asserting emptiness here would refuse to upgrade
any database that has ever ingested a source, to ask a question the operator can answer
afterwards with an UPDATE.

So the column is nullable and **NULL means no adapter ever declared a value**, which is the
honest reading of a row written before the capability existed:

  - stamping `false` would read as a withholding DECISION that nobody made;
  - stamping `true` would fabricate a merge key, and a wrong `true` MERGES TWO PEOPLE;
  - `NULL` is not `TRUE`, so an undeclared row is outside the index and outside the
    cross-source lookup — behaving exactly as `false` would — while remaining
    distinguishable from it in a query, which is what lets the undeclared rows be found and
    declared later.

No emptiness check, because unlike `c3e81f40a9b7` nothing here changes the meaning of an
existing row: every pre-existing row gets `NULL`, the CHECK is satisfied by `NULL` through
`IS NOT TRUE`, and the new unique index covers no pre-existing row at all. Those are
properties of `NULL` and of the predicates below, not assumptions about the data — so an
assertion over the table would be vacuous, and this suite has receipts about vacuous guards.

AND THERE IS DELIBERATELY NO SERVER DEFAULT. `identifies_entity` carries `server_default
'true'`, which points the permissive way; a writer that forgets this column lands on `NULL`
instead — undeclared, uncovered by either index, and visible as such.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2b9c7d4a6e1"
down_revision: str | None = "e4f7a1c92b30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# FROZEN at this revision, never imported. A migration's DDL is fixed at the revision it
# describes and must not read a live Python value — the rule the baseline learned when it
# imported a mutability list and would have broken a fresh install at its last step, and the
# rule `c3e81f40a9b7` and `e4f7a1c92b30` both follow. These names and this predicate must
# keep saying what the schema said HERE even after `models/identity.py` has moved on.
_TABLE = "external_identifiers"
_COLUMN_AT_THIS_REVISION = "cross_source_resolvable"

#: The narrower partial unique index: the identity triple minus `source_system_id`.
_CROSS_SOURCE_INDEX_AT_THIS_REVISION = "uq_external_identifiers_cross_source"
_CROSS_SOURCE_COLUMNS_AT_THIS_REVISION = ("dataset_id", "namespace", "value")
_CROSS_SOURCE_WHERE_AT_THIS_REVISION = "identifies_entity AND cross_source_resolvable"

#: `cross_source_resolvable IS NOT TRUE` rather than `NOT cross_source_resolvable`, so an
#: undeclared (NULL) row passes instead of making the whole predicate NULL — which under a
#: CHECK would also pass, but by accident rather than by statement.
_IDENTIFIES_CHECK_AT_THIS_REVISION = "a_cross_source_key_identifies"
_IDENTIFIES_PREDICATE_AT_THIS_REVISION = "cross_source_resolvable IS NOT TRUE OR identifies_entity"


def upgrade() -> None:
    # EVERY NAME IS WRAPPED IN `op.f()`. `env.py` sets `target_metadata`, so Alembic applies
    # `base.py`'s naming convention — `ck_%(table_name)s_%(constraint_name)s` — to the name
    # passed to `create_check_constraint`, and a plain name comes back out as
    # `ck_external_identifiers_ck_external_identifiers_...`. `e4f7a1c92b30` records that
    # exact double-prefix taking the whole integration suite down, `b7c41e9a2d05` records it
    # before that, and `constraints.py` records it a third time. `op.f()` marks a name as
    # already conventional, so every name here is the LITERAL database name and can be
    # checked by eye against `pg_constraint` and `pg_indexes`.
    op.add_column(
        _TABLE,
        sa.Column(_COLUMN_AT_THIS_REVISION, sa.Boolean(), nullable=True),
    )
    op.create_check_constraint(
        op.f(f"ck_{_TABLE}_{_IDENTIFIES_CHECK_AT_THIS_REVISION}"),
        _TABLE,
        _IDENTIFIES_PREDICATE_AT_THIS_REVISION,
    )
    # Created AFTER the column, and it covers no pre-existing row: every one of them has
    # `cross_source_resolvable IS NULL`, so the partial predicate is false for all of them
    # and index creation cannot fail on stored data. The first row it can refuse is one this
    # revision's application code writes.
    op.create_index(
        op.f(_CROSS_SOURCE_INDEX_AT_THIS_REVISION),
        _TABLE,
        list(_CROSS_SOURCE_COLUMNS_AT_THIS_REVISION),
        unique=True,
        postgresql_where=sa.text(_CROSS_SOURCE_WHERE_AT_THIS_REVISION),
    )


def downgrade() -> None:
    # Dropping the column DISCARDS every declaration. That is a real loss of recorded
    # judgement rather than a reversible mechanical step — re-upgrading leaves every row
    # `NULL`, indistinguishable from never having been declared — and it is left to the
    # operator rather than softened, because the alternative (keeping the column while the
    # schema claims an earlier revision) is worse.
    op.drop_index(
        op.f(_CROSS_SOURCE_INDEX_AT_THIS_REVISION),
        table_name=_TABLE,
        postgresql_where=sa.text(_CROSS_SOURCE_WHERE_AT_THIS_REVISION),
    )
    op.drop_constraint(
        op.f(f"ck_{_TABLE}_{_IDENTIFIES_CHECK_AT_THIS_REVISION}"),
        _TABLE,
        type_="check",
    )
    op.drop_column(_TABLE, _COLUMN_AT_THIS_REVISION)
