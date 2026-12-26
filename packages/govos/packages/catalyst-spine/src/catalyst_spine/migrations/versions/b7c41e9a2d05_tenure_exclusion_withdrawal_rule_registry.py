"""narrow the tenure exclusion, add fact withdrawal, add rule_registry

Three changes, each with its own bead:

- gov_os-m2y.6.1 — `no_two_substantive_occupants_of_a_singular_seat` treated an
  `ended_date_unrecorded` departure as an ongoing tenure and blocked the successor.
- the `fact_versions` withdrawal record — SPEC 7.4 requires withdrawing a published
  fact, and an append-only table with a NOT NULL `publication_mode` had no honest shape
  for it.
- gov_os-m2y.6.6 — ADR-0009's `rule_registry`, which `derivations.rule_id` /
  `rule_version` have pointed at since B4 without it existing.

Revision ID: b7c41e9a2d05
Revises: 7589d912a344
Create Date: 2026-10-07 00:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c41e9a2d05"
down_revision: str | None = "7589d912a344"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# ── FROZEN AT THIS REVISION, and they must stay frozen ───────────────────────────
#
# NOTHING IN THIS FILE IMPORTS FROM `catalyst_spine.infrastructure.db.models`, and that
# is not an oversight. The baseline (`7589d912a344`) records what happens when a
# migration reads a live Python list: it originally imported `PARTIALLY_IMMUTABLE_TABLES`,
# so adding `rule_registry` to that list would have made the BASELINE try to create a
# trigger on a table the baseline does not create — `spine migrate postgres` on a fresh
# database failing at the last step, after twenty-one tables were already in place.
#
# Same rule as `MAX_QUERYABLE_DATE_SQL` in `models/claims.py`: a migration's DDL is frozen
# at the moment it is generated and must not read a value a later edit can change without
# producing a migration. A migration describes the schema AT ITS OWN REVISION and may
# legitimately diverge from today's models — that is what later revisions are for.
#
# The enum values below are therefore COPIES, correct as of this revision. The live
# `EndOpenness` / `PublicationMode` enums keep their job in `models/`, and
# `tests/test_models.py` asserts the generated CHECKs still match them; a future enum
# change produces a new revision rather than silently rewriting this one.
_END_OPENNESS_CONTINUES_AT_THIS_REVISION = "continues"
_CAPACITY_SUBSTANTIVE_AT_THIS_REVISION = "substantive"
_PUBLICATION_MODES_AT_THIS_REVISION = "'institutional', 'exploratory', 'forecast', 'review_only'"

#: `rule_registry`'s frozen columns, passed to the trigger as literal arguments. Mirrors
#: `models/__init__.py::PARTIALLY_IMMUTABLE_FROZEN_COLUMNS["rule_registry"]`, copied for
#: the reason above. Behaviour, not the spelling, is what keeps them in step:
#: `test_schema_integration.py` asserts the digest cannot be updated and that `active`
#: can, so a drift between this list and the model's shows up as a failing test rather
#: than as a trigger quietly protecting the wrong columns.
_RULE_REGISTRY_FROZEN_AT_THIS_REVISION: tuple[str, ...] = (
    "dataset_id",
    "rule_id",
    "rule_version",
    "artifact_digest",
    "registered_at",
)


def upgrade() -> None:
    # ── 1. gov_os-m2y.6.1 — narrow the exclusion's WHERE ─────────────────────────
    #
    # DROP then ADD, because PostgreSQL cannot alter a constraint's predicate in place.
    # PG 17 `ALTER TABLE`: "ALTER CONSTRAINT — This form alters the attributes of a
    # constraint that was previously created. Currently only foreign key constraints may
    # be altered", and the only attributes it accepts are deferrability. So there is no
    # in-place form of this change to prefer; the recreate is the supported path, not a
    # shortcut.
    #
    # The underlying GiST index is dropped with the constraint ("This form drops the
    # specified constraint on a table, along with any index underlying the constraint")
    # and rebuilt by the ADD. On the P0 dataset that is milliseconds; at scale it is an
    # ACCESS EXCLUSIVE lock and a full index build, which is worth knowing before this
    # pattern is reused on a large table.
    #
    # WHAT WAS WRONG: the WHERE filtered only on capacity and `exclusivity_enforced`.
    # `an_open_tenure_states_why` forces `upper_inf(tenure)` whenever `end_openness` is
    # set, so a predecessor whose departure date was never recorded was stored UNBOUNDED
    # and overlapped its successor:
    #
    #     A on seat S  [1990-01-01,)  end_openness = 'ended_date_unrecorded'
    #     B on seat S  [2020-01-01,)  end_openness = 'continues'   -> ExclusionViolation
    #
    # No conflict exists there. A ended; the date was not recorded. The database was
    # turning "we did not record A's departure date" into "A still serves and B conflicts
    # with him". ADR-0014 Decision 3 mandates `ended_date_unrecorded` for every departure
    # inferred from slate absence, so this fired on ordinary succession rather than on an
    # edge case.
    #
    # Overlaps involving `end_unknown` / `ended_date_unrecorded` are now
    # application-surfaced conflicts (SPEC 10.1: "Use application validation under the
    # dataset lock; add temporal database constraints only where their scope actually
    # matches the domain"). The narrowed set — NULL or 'continues' — is exactly what
    # `domain/temporal.py::supports_current_tenure` admits.
    #
    # Plain SQL rather than `op.drop_constraint(..., type_="unique")`: an EXCLUDE
    # constraint is not a unique constraint, and labelling it as one in the migration
    # would mislead the next reader about what is being recreated below.
    op.execute(
        "ALTER TABLE published_tenures"
        " DROP CONSTRAINT no_two_substantive_occupants_of_a_singular_seat"
    )
    op.execute(
        "ALTER TABLE published_tenures"
        " ADD CONSTRAINT no_two_substantive_occupants_of_a_singular_seat"
        " EXCLUDE USING gist (dataset_id WITH =, seat_id WITH =, tenure WITH &&)"
        f" WHERE (capacity = '{_CAPACITY_SUBSTANTIVE_AT_THIS_REVISION}'"
        " AND exclusivity_enforced"
        " AND (end_openness IS NULL"
        f" OR end_openness = '{_END_OPENNESS_CONTINUES_AT_THIS_REVISION}'))"
    )

    # ── 1b. AN EMPTY RANGE BYPASSED EVERY CONSTRAINT ON THIS TABLE ───────────────
    #
    # Verified against PostgreSQL 17.6 while narrowing the exclusion above: THREE
    # substantive, `exclusivity_enforced` occupants of one seat inserted cleanly, refused
    # by nothing. `lower_inf`/`upper_inf` are documented to return false for an empty
    # range, so `a_published_tenure_has_a_known_start` passes and `an_open_tenure_states_why`
    # degenerates to `false = false`; `upper()` is NULL for an empty range, so
    # `no_sentinel_upper_bound` evaluates to NULL and a CHECK is satisfied by NULL; and
    # `&&` is false for an empty range against every range including itself, so the
    # exclusion index never fires.
    #
    # Reachable from ordinary data: a tenure starting and ending on the SAME DAY is `[d, d)`,
    # which is empty in half-open form. A one-day appointment therefore escaped occupancy
    # exclusivity entirely. PG18's `WITHOUT OVERLAPS` forbids empty ranges for the same
    # reason.
    op.create_check_constraint(
        "a_published_tenure_covers_at_least_one_day",
        "published_tenures",
        "NOT isempty(tenure)",
    )

    # ── 2. `fact_versions` gains a withdrawal record ─────────────────────────────
    #
    # SPEC 7.4: "Withdraw a published fact only when no eligible support remains." The
    # table is append-only, so withdrawal appends a TERMINAL version restating the
    # proposition and then DELETEs the `published_facts` pointer row — deleting rather
    # than repointing, so a projector that forgot a `WHERE NOT withdrawn` filter
    # WITHHOLDS the edge instead of drawing a withdrawn one.
    #
    # `server_default='false'` so the ADD COLUMN NOT NULL does not need to be a two-step
    # dance, and so existing published versions are correctly classified as not withdrawn.
    op.add_column(
        "fact_versions",
        sa.Column("withdrawn", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column("fact_versions", sa.Column("withdrawal_reason", sa.Text(), nullable=True))

    # `publication_mode` becomes NULLABLE, absent exactly when withdrawn. A terminal
    # version is not publishable in any mode; `PublicationMode` has no non-publishing
    # member, and `models/claims.py` already reached this conclusion for the same enum on
    # `review_decisions.publication_mode`: "PublicationMode has no non-publishing member,
    # and adding one would mean inventing a vocabulary entry to paper over a nullability
    # bug."
    #
    # Order matters: the column must be nullable and the enum CHECK must admit NULL
    # BEFORE the biconditional is added, or the first withdrawal would be refused by a
    # constraint nobody was looking at.
    #
    # EVERY CONSTRAINT NAME BELOW IS WRAPPED IN `op.f()`, and that is not decoration.
    # `env.py` sets `target_metadata`, so Alembic applies `base.py`'s naming convention
    # — `ck_%(table_name)s_%(constraint_name)s` — to the names passed to these operations.
    # The first version of this migration passed the full database name to
    # `drop_constraint` and Alembic emitted
    #
    #     ALTER TABLE fact_versions DROP CONSTRAINT
    #       ck_fact_versions_ck_fact_versions_publication_mode_enum
    #
    # which failed with "constraint ... does not exist". It is the same double-prefix trap
    # `infrastructure/db/constraints.py` records for `enum_check`, arriving through
    # Alembic instead of through the model. `op.f()` marks a name as already conventional
    # (SQLAlchemy's `conv()`), so every name here is the LITERAL database name and can be
    # checked by eye against `pg_constraint`.
    op.alter_column("fact_versions", "publication_mode", existing_type=sa.Text(), nullable=True)
    op.drop_constraint(
        op.f("ck_fact_versions_publication_mode_enum"), "fact_versions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_fact_versions_publication_mode_enum"),
        "fact_versions",
        f"publication_mode IS NULL OR publication_mode IN ({_PUBLICATION_MODES_AT_THIS_REVISION})",
    )
    op.create_check_constraint(
        op.f("ck_fact_versions_a_withdrawal_states_its_reason"),
        "fact_versions",
        "withdrawn = (withdrawal_reason IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_fact_versions_a_withdrawal_reason_is_not_empty"),
        "fact_versions",
        "withdrawal_reason IS NULL OR length(withdrawal_reason) > 0",
    )
    op.create_check_constraint(
        op.f("ck_fact_versions_only_a_live_version_has_a_publication_mode"),
        "fact_versions",
        "(publication_mode IS NULL) = withdrawn",
    )

    # ── 3. gov_os-m2y.6.6 — `rule_registry`, and a GENERIC freeze trigger ────────
    #
    # A SECOND trigger function rather than reusing `spine_derivation_identity_is_immutable`,
    # which hardcodes derivation column names and would silently protect nothing on a
    # table without them. Generic — protected columns come from TG_ARGV — because the
    # alternative is a near-copy of the same twenty lines per partially-immutable table,
    # and copies drift. The derivations trigger is deliberately left alone: it is already
    # in force and rewriting it buys nothing.
    #
    # TWO SELF-CHECKS, because this function's whole failure mode is passing silently:
    #
    #   * TG_NARGS = 0 is REFUSED rather than looping zero times. A trigger declared with
    #     no arguments would otherwise be a trigger that protects nothing while existing,
    #     reading in `\d table` exactly like one that works.
    #   * a named column that does not exist on the row is REFUSED. `to_jsonb(NEW) -> 'typo'`
    #     is SQL NULL, and so is `to_jsonb(OLD) -> 'typo'`, so a typo would compare NULL
    #     with NULL, find them equal, and permit every UPDATE. That is the exact shape of
    #     defect this repo keeps finding: a guard that passes while checking nothing.
    #
    # `->` rather than `->>`: jsonb comparison keeps the value's type and distinguishes a
    # column whose value is SQL NULL (jsonb 'null') from a column that is absent (SQL
    # NULL), which is what makes the existence check above meaningful.
    #
    # ERRCODE 42501 (insufficient_privilege) for the refusals, matching
    # `spine_refuse_mutation`, so the application can tell "structurally forbidden" from
    # a transient failure and must not retry it — SPEC 9.2: "ordinary validation/conflict
    # errors are not transient retries." 42703 (undefined_column) for the misdeclared
    # trigger, because that is a deployment defect rather than a caller's mistake.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION spine_frozen_columns_are_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $fn$
        DECLARE
            frozen  text;
            old_row jsonb;
            new_row jsonb;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION
                    'append-only: a row of %.% is never deleted',
                    TG_TABLE_SCHEMA, TG_TABLE_NAME
                USING ERRCODE = '42501',
                      HINT = 'Supersede it with a new row. Deleting it would orphan the '
                             'records that cite it, and the citation would resolve to '
                             'nothing rather than reporting the loss.';
            END IF;
            IF TG_NARGS = 0 THEN
                RAISE EXCEPTION
                    'trigger % on %.% names no frozen columns, so it protects nothing',
                    TG_NAME, TG_TABLE_SCHEMA, TG_TABLE_NAME
                USING ERRCODE = '42501',
                      HINT = 'Pass the frozen column names as CREATE TRIGGER arguments. '
                             'Refused rather than ignored: a trigger that loops over zero '
                             'columns permits every UPDATE while looking installed.';
            END IF;
            old_row := to_jsonb(OLD);
            new_row := to_jsonb(NEW);
            FOREACH frozen IN ARRAY TG_ARGV LOOP
                IF NOT (new_row ? frozen) THEN
                    RAISE EXCEPTION
                        'trigger % names frozen column %.%, which does not exist',
                        TG_NAME, TG_TABLE_NAME, frozen
                    USING ERRCODE = '42703',
                          HINT = 'A misspelled column compares NULL with NULL and permits '
                                 'every UPDATE, so it is refused rather than skipped.';
                END IF;
                IF old_row -> frozen IS DISTINCT FROM new_row -> frozen THEN
                    RAISE EXCEPTION
                        '%.%.% is frozen and is immutable',
                        TG_TABLE_SCHEMA, TG_TABLE_NAME, frozen
                    USING ERRCODE = '42501',
                          HINT = 'Register a new row instead. Rewriting a frozen column '
                                 'makes every record that already cited the old value '
                                 'cite something that never produced it.';
                END IF;
            END LOOP;
            RETURN NEW;
        END;
        $fn$
        """
    )

    # ADR-0009's Verification outcome, as a table: rules "registered in a rule_registry
    # table, with rule_name/rule_version as foreign keys on derivations".
    #
    # NO PATH COLUMN, DELIBERATELY. The loader resolves `{rule_id}.{rule_version}.sql`
    # inside its own artifacts directory; a column holding a path would let a database row
    # direct a filesystem read, and SPEC 17.3's security regression requires that no
    # arbitrary-SQL path exist. A row's only power here is to refuse. The two pattern
    # CHECKs are what make that safe: `rule_id` and `rule_version` are concatenated into a
    # FILENAME, so `..` or a separator would resolve outside the directory — anchored at
    # both ends because PostgreSQL's `~` is a search, not a match, and an unanchored
    # pattern would accept `../r2` on the strength of the `r2` inside it.
    op.create_table(
        "rule_registry",
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("rule_version", sa.Text(), nullable=False),
        sa.Column("artifact_digest", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "artifact_digest ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_rule_registry_artifact_digest_is_lowercase_sha256"),
        ),
        sa.CheckConstraint(
            "rule_id ~ '^[a-z][a-z0-9_]*$'",
            name=op.f("ck_rule_registry_rule_id_is_a_bare_identifier"),
        ),
        sa.CheckConstraint(
            "rule_version ~ '^v[0-9]+$'",
            name=op.f("ck_rule_registry_rule_version_is_a_bare_version"),
        ),
        sa.CheckConstraint(
            "length(note) > 0", name=op.f("ck_rule_registry_a_registration_states_its_note")
        ),
        sa.CheckConstraint(
            "active = false OR activated_at IS NOT NULL",
            name=op.f("ck_rule_registry_active_implies_a_date"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_rule_registry_dataset"
        ),
        sa.PrimaryKeyConstraint(
            "dataset_id", "rule_id", "rule_version", name=op.f("pk_rule_registry")
        ),
    )
    # At most one active version per rule, mirroring
    # `uq_configuration_versions_one_active_per_kind` and for the same reason: two
    # simultaneously active versions of one rule make "which rule produced this
    # derivation" answerable two ways, and the divergence surfaces as nondeterministic
    # derivation output rather than as an error.
    op.create_index(
        "uq_rule_registry_one_active_per_rule",
        "rule_registry",
        ["dataset_id", "rule_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )

    # The FK ADR-0009 specified and B4 omitted. VALIDATED, not NOT VALID: `NOT VALID`
    # would grandfather exactly the rows this constraint exists to find — derivations
    # citing a rule that was never registered — and grandfathering them is a silent pass,
    # which is the worst available outcome here. There is no `rules/` directory and no
    # registered rule yet (docs/STATUS.md), so any existing row is itself the defect.
    op.create_foreign_key(
        op.f("fk_derivations_cites_a_registered_rule"),
        "derivations",
        "rule_registry",
        ["dataset_id", "rule_id", "rule_version"],
        ["dataset_id", "rule_id", "rule_version"],
    )

    # Attached last, so the table exists. Arguments are the FROZEN columns; `active` and
    # `activated_at` are absent from the list and therefore remain writable, which is what
    # lets a registered version be activated and deactivated.
    frozen_args = ", ".join(f"'{column}'" for column in _RULE_REGISTRY_FROZEN_AT_THIS_REVISION)
    op.execute(
        f"""
        CREATE TRIGGER trg_rule_registry_identity_immutable
        BEFORE UPDATE OR DELETE ON rule_registry
        FOR EACH ROW EXECUTE FUNCTION spine_frozen_columns_are_immutable({frozen_args})
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_rule_registry_identity_immutable ON rule_registry")
    op.drop_constraint(
        op.f("fk_derivations_cites_a_registered_rule"), "derivations", type_="foreignkey"
    )
    op.drop_index(
        "uq_rule_registry_one_active_per_rule",
        table_name="rule_registry",
        postgresql_where=sa.text("active"),
    )
    op.drop_table("rule_registry")
    op.execute("DROP FUNCTION IF EXISTS spine_frozen_columns_are_immutable()")

    op.drop_constraint(
        op.f("ck_fact_versions_only_a_live_version_has_a_publication_mode"),
        "fact_versions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_fact_versions_a_withdrawal_reason_is_not_empty"), "fact_versions", type_="check"
    )
    op.drop_constraint(
        op.f("ck_fact_versions_a_withdrawal_states_its_reason"), "fact_versions", type_="check"
    )
    op.drop_constraint(
        op.f("ck_fact_versions_publication_mode_enum"), "fact_versions", type_="check"
    )
    # The downgrade DELIBERATELY FAILS if any withdrawn version exists, rather than
    # choosing a `publication_mode` for it. Restoring NOT NULL on a column that is NULL
    # exactly where a withdrawal happened has no honest value to supply — picking
    # 'institutional' would republish facts somebody withdrew, and 'review_only' would
    # demote live ones. PostgreSQL raises on the SET NOT NULL, which is the correct
    # outcome: a downgrade past a withdrawal is not representable and must be refused
    # rather than guessed.
    op.create_check_constraint(
        op.f("ck_fact_versions_publication_mode_enum"),
        "fact_versions",
        f"publication_mode IN ({_PUBLICATION_MODES_AT_THIS_REVISION})",
    )
    op.alter_column("fact_versions", "publication_mode", existing_type=sa.Text(), nullable=False)
    op.drop_column("fact_versions", "withdrawal_reason")
    op.drop_column("fact_versions", "withdrawn")

    op.drop_constraint(
        "ck_published_tenures_a_published_tenure_covers_at_least_one_day",
        "published_tenures",
        type_="check",
    )

    op.execute(
        "ALTER TABLE published_tenures"
        " DROP CONSTRAINT no_two_substantive_occupants_of_a_singular_seat"
    )
    op.execute(
        "ALTER TABLE published_tenures"
        " ADD CONSTRAINT no_two_substantive_occupants_of_a_singular_seat"
        " EXCLUDE USING gist (dataset_id WITH =, seat_id WITH =, tenure WITH &&)"
        f" WHERE (capacity = '{_CAPACITY_SUBSTANTIVE_AT_THIS_REVISION}'"
        " AND exclusivity_enforced)"
    )
