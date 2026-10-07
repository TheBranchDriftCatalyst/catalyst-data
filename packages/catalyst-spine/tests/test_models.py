"""The schema's structure, asserted OFFLINE against the SQLAlchemy metadata.

No database here. These are the properties that must hold before a migration is ever
run, and the ones most likely to rot: a new table nobody classified as append-only or
mutable, a discriminator column declared as bare text, an exclusion constraint that
drifted onto the wrong table.

The behavioural half — that a conflicting assertion STORES while a conflicting
published tenure is REFUSED — needs a real PostgreSQL and lives in
`test_schema_integration.py`. Both halves are necessary: metadata can say a constraint
exists without saying it works, and a live test can pass against a schema that drifted
from the models.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path

import pytest
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Table
from sqlalchemy.dialects.postgresql import ExcludeConstraint

from catalyst_spine.domain import enums
from catalyst_spine.domain.temporal import MAX_QUERYABLE_DATE
from catalyst_spine.infrastructure.db import migrate
from catalyst_spine.infrastructure.db.constraints import (
    ENUM_BACKED_COLUMNS,
    enum_check,
    enum_sql_values,
)
from catalyst_spine.infrastructure.db.models import (
    APPEND_ONLY_TABLES,
    MUTABLE_TABLES,
    PARTIALLY_IMMUTABLE_TABLES,
    Base,
)
from catalyst_spine.infrastructure.db.models.claims import MAX_QUERYABLE_DATE_SQL

METADATA = Base.metadata
SRC = Path(__file__).resolve().parents[1] / "src"


def test_the_metadata_is_populated() -> None:
    """Guard the guard. Every test below iterates the metadata; if model registration
    broke, they would all pass while examining nothing — which is how three other
    guards in this repo ended up vacuous (SESSION_STATUS.md gotcha 1).
    """
    assert len(METADATA.tables) >= 20, (
        f"Only {len(METADATA.tables)} tables registered. A model module missing from "
        f"`models/__init__.py` is a table that silently does not exist, and every "
        f"assertion in this file would then be iterating a near-empty collection."
    )


# ──────────────────────────────────────────────────────────────────────────────
# Append-only classification — SPEC §10.1
# ──────────────────────────────────────────────────────────────────────────────


def test_every_table_is_explicitly_classified() -> None:
    """A new table must be declared append-only, partially immutable, or mutable.

    The point is that FORGETTING fails. Without this, a new table holding evidence or
    decisions would default to mutable — the permissive direction — and SPEC §10.1's
    "retraction does not erase source history" would quietly stop being true for it.
    """
    declared = set(APPEND_ONLY_TABLES) | set(MUTABLE_TABLES) | set(PARTIALLY_IMMUTABLE_TABLES)
    tables = set(METADATA.tables)
    assert not (tables - declared), (
        f"Unclassified tables: {sorted(tables - declared)}. Add each to "
        f"APPEND_ONLY_TABLES, PARTIALLY_IMMUTABLE_TABLES, or MUTABLE_TABLES in "
        f"models/__init__.py — the migration generates its triggers from those lists, "
        f"so an unclassified table gets NO append-only protection."
    )
    assert not (declared - tables), f"Classified but non-existent: {sorted(declared - tables)}"


def test_the_three_classifications_are_disjoint() -> None:
    """A table in two lists would get two triggers, and the stricter one would win
    unpredictably depending on creation order.
    """
    append, partial, mutable = (
        set(APPEND_ONLY_TABLES),
        set(PARTIALLY_IMMUTABLE_TABLES),
        set(MUTABLE_TABLES),
    )
    assert not (append & mutable), sorted(append & mutable)
    assert not (append & partial), sorted(append & partial)
    assert not (partial & mutable), sorted(partial & mutable)


@pytest.mark.parametrize(
    "table",
    ["evidence_records", "assertions", "review_decisions", "interpretation_runs", "fact_versions"],
)
def test_spec_10_1s_named_tables_are_append_only(table: str) -> None:
    """SPEC §10.1 names these five families by name: "Keep
    evidence/assertion/decision/interpretation/publication content append-only."

    Parametrised from a hand-written list on purpose — this is the one place the spec's
    own enumeration is transcribed, so a reclassification has to argue with the spec
    rather than with a derived set.
    """
    assert table in APPEND_ONLY_TABLES


def test_current_pointers_and_checkpoints_are_mutable() -> None:
    """The other side of SPEC §10.1's sentence: "Current pointers/state and operational
    checkpoints are mutable projections."

    `published_facts` must be updatable — it is the pointer into the append-only
    `fact_versions` — and `projection_checkpoints` must be, or the projector could
    never record progress.
    """
    assert "published_facts" in MUTABLE_TABLES
    assert "projection_checkpoints" in MUTABLE_TABLES
    assert "fact_versions" in APPEND_ONLY_TABLES, "the versions themselves are immutable"


def test_derivations_are_partially_immutable_for_a_stated_reason() -> None:
    """SPEC §7.4 requires derivations to be INVALIDATED, so they cannot be fully
    append-only; SPEC §7.2 requires an old graph edge to stay explainable by its
    ORIGINAL records, so their rule binding cannot be rewritable.

    Both at once is why this third category exists. A fully mutable `derivations` would
    let a `rule_version` be rewritten under a published `fact_versions.explanation` that
    cites it — a corrupted audit trail nothing would report.
    """
    assert PARTIALLY_IMMUTABLE_TABLES == ("derivations",)
    assert "derivation_premises" in APPEND_ONLY_TABLES, (
        "Recomputation appends a NEW derivation rather than rewriting an old one's "
        "premises, which is what lets the premise links stay strictly append-only."
    )


# ──────────────────────────────────────────────────────────────────────────────
# Discriminator columns — SPEC §10.1's "finite discriminator checks"
# ──────────────────────────────────────────────────────────────────────────────

#: Column names that MUST be enum-constrained wherever they appear. Derived from the
#: domain vocabularies rather than hand-listed, so a new enum automatically extends the
#: requirement.
_DISCRIMINATOR_COLUMNS: dict[str, type[StrEnum]] = {
    "entity_type": enums.EntityType,
    "lifecycle_status": enums.LifecycleStatus,
    "selection_method": enums.SelectionMethod,
    "cardinality_openness": enums.CardinalityOpenness,
    "predicate": enums.Predicate,
    "temporal_kind": enums.TemporalKind,
    "end_openness": enums.EndOpenness,
    "start_openness": enums.StartOpenness,
    "production_method": enums.ProductionMethod,
    "claim_kind": enums.ClaimKind,
    "publication_mode": enums.PublicationMode,
    "decision": enums.DecisionKind,
    "actor_kind": enums.ActorKind,
    "source_kind": enums.SourceKind,
    "capacity": enums.Capacity,
    "commit_state": enums.CommitState,
    "graph_visibility": enums.GraphVisibility,
}


def _checks_mentioning(table_name: str, column: str) -> list[str]:
    """Every CHECK on `table_name` whose SQL mentions `column`."""
    return [
        str(constraint.sqltext)
        for constraint in METADATA.tables[table_name].constraints
        if isinstance(constraint, CheckConstraint) and column in str(constraint.sqltext)
    ]


def test_every_discriminator_column_has_its_values_closed() -> None:
    """No discriminator may be bare text. Two sanctioned ways to close it, and only two.

    THE FAILURE THIS CATCHES: adding `capacity` to a new table and forgetting the CHECK.
    The column accepts `'actingish'`, every derivation reading `capacity = 'acting'`
    silently excludes the row, and nothing reports it — the row is simply absent from
    results. SPEC §10.1 requires "finite discriminator checks" for exactly this reason.

    Written as a property ("the values are closed") rather than as a mechanism check
    ("enum_check was called"), because the first version asserted the mechanism and
    flagged `seats.entity_type` — which is pinned to the single literal `'seat'`, i.e.
    constrained MORE tightly than an enum check would. A test that rejects a stricter
    constraint is testing the implementation, not the requirement.

    The two sanctioned forms:
      1. `enum_check(...)` — the generated full-vocabulary CHECK. Preferred.
      2. a pin to ONE enum member — `seats.entity_type = 'seat'`, which is how the
         constrained extension refuses to attach to a non-Seat row.

    A hand-written partial `IN (...)` list satisfies neither and is caught by
    `test_the_generated_sql_matches_the_python_enum_member_for_member`.
    """
    registered = {(table, column) for table, column, _ in ENUM_BACKED_COLUMNS}
    unclosed: list[str] = []
    for table in METADATA.tables.values():
        for column in table.columns:
            if column.name not in _DISCRIMINATOR_COLUMNS:
                continue
            if (table.name, column.name) in registered:
                continue
            enum = _DISCRIMINATOR_COLUMNS[column.name]
            members = set(enums.values(enum))
            pinned = any(
                (quoted := set(re.findall(r"'([^']+)'", sql)))
                and len(quoted) == 1
                and quoted <= members
                for sql in _checks_mentioning(table.name, column.name)
            )
            if not pinned:
                unclosed.append(f"{table.name}.{column.name}")
    assert not unclosed, (
        f"Discriminator columns whose values are not closed: {sorted(unclosed)}. Add "
        f"`enum_check(table, column, TheEnum)` to that table's __table_args__, or pin it "
        f"to a single enum member. Never a hand-written partial IN list — that drifts "
        f"from the enum silently."
    )


def test_the_single_member_pin_is_only_used_where_intended() -> None:
    """The pin escape hatch must stay rare, or it becomes the way discriminators get
    written and the generated-CHECK guarantee erodes one column at a time.

    One legitimate use today: `seats.entity_type`, the redundant column that makes the
    extension CONSTRAINED (POSTGRES_PROJECTION.md §2) by putting the parent's type in the
    foreign key. A second use should have to argue for itself here.
    """
    registered = {(table, column) for table, column, _ in ENUM_BACKED_COLUMNS}
    pinned = {
        (table.name, column.name)
        for table in METADATA.tables.values()
        for column in table.columns
        if column.name in _DISCRIMINATOR_COLUMNS and (table.name, column.name) not in registered
    }
    assert pinned == {("seats", "entity_type")}, (
        f"Unexpected single-member pins: {sorted(pinned - {('seats', 'entity_type')})}. "
        f"Prefer the generated enum CHECK unless the column genuinely admits one value."
    )


def test_each_check_restricts_to_the_right_enum() -> None:
    """A registered column must be checked against the enum its NAME implies.

    Catches the copy-paste error specifically: `enum_check("seats", "selection_method",
    CardinalityOpenness)` constructs fine, generates a valid CHECK, and rejects every
    legitimate value at runtime.
    """
    for table, column, enum in ENUM_BACKED_COLUMNS:
        expected = _DISCRIMINATOR_COLUMNS.get(column)
        if expected is not None:
            assert enum is expected, (
                f"{table}.{column} is checked against {enum.__name__}, but its name "
                f"implies {expected.__name__}."
            )


def test_the_generated_sql_matches_the_python_enum_member_for_member() -> None:
    """The CHECK's SQL text must list exactly the enum's values, in declaration order.

    This is the assertion that makes "generated, never retyped" verifiable. A CHECK
    missing a value fails every INSERT of it with a message that names no enum; a CHECK
    carrying an extra value admits a row that `TheEnum(value)` raises on, so the
    corruption is written now and discovered somewhere else later.
    """
    by_name = {
        constraint.name: constraint
        for table in METADATA.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    for table, column, enum in ENUM_BACKED_COLUMNS:
        name = f"ck_{table}_{column}_enum"
        constraint = by_name.get(name)
        assert constraint is not None, f"{name} is registered but not in the metadata"
        sql = str(constraint.sqltext)
        found = re.findall(r"'([^']+)'", sql)
        assert tuple(found) == enums.values(enum), (
            f"{name} lists {found} but {enum.__name__} declares "
            f"{list(enums.values(enum))}. The CHECK has drifted from the enum."
        )


def test_unsafe_enum_values_are_refused_at_generation() -> None:
    """Enum values are inlined as SQL string literals, so a quote would be an injection
    into our own DDL. Proven, not assumed.
    """

    class Hostile(StrEnum):
        BAD = "x'); DROP TABLE entities; --"

    with pytest.raises(ValueError, match="not safe to inline"):
        enum_sql_values(Hostile)


def test_an_empty_enum_is_refused() -> None:
    """A CHECK over no values admits nothing, so every INSERT would fail — and the
    error would point at the constraint rather than at the empty vocabulary.
    """

    class Empty(StrEnum):
        pass

    with pytest.raises(ValueError, match="admits nothing"):
        enum_sql_values(Empty)


def test_a_nullable_enum_check_permits_null() -> None:
    """`end_openness` is NULL exactly when `valid_to` is known, so its CHECK must admit
    NULL — otherwise every fully dated interval would be rejected.
    """
    sql = str(enum_check("t", "c", enums.EndOpenness, nullable=True).sqltext)
    assert "c IS NULL OR" in sql
    assert "c IS NULL OR" not in str(enum_check("t", "c", enums.EndOpenness).sqltext)


# ──────────────────────────────────────────────────────────────────────────────
# THE scoping decision — exclusion on published tenures ONLY
# ──────────────────────────────────────────────────────────────────────────────


def test_exactly_one_exclusion_constraint_and_it_is_on_published_tenures() -> None:
    """SPEC §10.1: "Apply occupancy exclusivity to eligible **published institutional
    tenures** under seat/capacity policy; **do not reject storage of conflicting
    candidate assertions**."

    The scoping is the whole decision. An exclusion anywhere else — most temptingly on
    `assertions` — would reject the write, when the spine must store the conflicting
    candidate and surface a conflict (§5.5).
    """
    found = {
        (table.name, constraint.name)
        for table in METADATA.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, ExcludeConstraint)
    }
    assert found == {("published_tenures", "no_two_substantive_occupants_of_a_singular_seat")}, (
        f"Unexpected exclusion constraints: {sorted(found)}"
    )


def test_assertions_can_store_contradictions() -> None:
    """Named separately from the test above, because this is the reason for it.

    POSTGRES_PROJECTION.md §2: "Do not attach exclusion constraints to **all candidate
    claims**: contradictory assertions must remain storable." A unique constraint over
    (subject, predicate, object, interval) would have the same forbidden effect as an
    exclusion, so both are checked.
    """
    assertions = METADATA.tables["assertions"]
    assert not [c for c in assertions.constraints if isinstance(c, ExcludeConstraint)]
    for constraint in assertions.constraints:
        columns = {c.name for c in getattr(constraint, "columns", [])}
        assert not (
            constraint.__class__.__name__ == "UniqueConstraint"
            and {"subject_id", "predicate"} <= columns
        ), (
            "A uniqueness constraint over subject+predicate would reject a conflicting "
            "candidate claim just as surely as an exclusion would."
        )
    # Unique INDEXES too — `Index(unique=True)` lives in `table.indexes`, not in
    # `table.constraints`, so the loop above cannot see one. A unique index over
    # subject+predicate has exactly the forbidden effect by a door the constraint scan
    # does not watch, and `CREATE UNIQUE INDEX` is the spelling a well-meaning
    # performance change would most likely use.
    for index in assertions.indexes:
        columns = {c.name for c in index.columns}
        assert not (index.unique and {"subject_id", "predicate"} <= columns), (
            f"Unique index {index.name} over {sorted(columns)} rejects conflicting "
            f"candidate claims — SPEC §10.1 requires them storable."
        )


def test_the_exclusion_is_partial_in_both_required_ways() -> None:
    """Two conditions, each load-bearing:

    `capacity = 'substantive'` — SPEC §3.3 keeps acting, substantive and delegated
    service distinct, and an acting official overlapping the officeholder is ordinary
    government rather than a conflict.

    `exclusivity_enforced` — ADR-0016 §3 scales exclusivity per seat. Without this
    clause the constraint would reject the SECOND Associate Justice, and the obvious
    fix of adding a slot number to the key reintroduces exactly the per-position
    identity ADR-0016 §3 refused.
    """
    constraint = next(
        c
        for c in METADATA.tables["published_tenures"].constraints
        if isinstance(c, ExcludeConstraint)
    )
    where = str(constraint.where)
    assert "substantive" in where
    assert "exclusivity_enforced" in where


# ──────────────────────────────────────────────────────────────────────────────
# Columns that must NOT exist
# ──────────────────────────────────────────────────────────────────────────────


def test_assertions_has_no_assessment_column() -> None:
    """SPEC §5.4: "Assessment is derived from append-only decisions plus explicit
    conflict handling."

    A writable `assessment` column is the natural optimisation and it breaks the
    central guarantee: "A submitter cannot assign itself privileged acceptance by
    adding a field to its payload." If the column existed, the payload field would be
    all it took.
    """
    columns = set(METADATA.tables["assertions"].columns.keys())
    assert "assessment" not in columns, (
        "Assessment must be COMPUTED from review_decisions and conflicts. A column "
        "here lets a submitter accept its own claim."
    )
    assert "verified" not in columns, (
        "SPEC §5.2: 'Use separate dimensions, not verified: true/false.'"
    )
    assert "publication_mode" not in columns, (
        "SPEC §5.2: publication_mode is 'determined by policy, not by the submitting "
        "agent', so it belongs on review_decisions."
    )


def test_interpretation_runs_has_no_scalar_confidence_column() -> None:
    """SPEC §5.3: "Confidence may be absent or explicitly uncalibrated; **never
    manufacture a numerical probability**."

    A `confidence float` column with a default invites exactly that. The nullable JSONB
    `confidence_assessments` can represent "uncalibrated" without inventing a number.
    """
    columns = set(METADATA.tables["interpretation_runs"].columns.keys())
    assert "confidence" not in columns
    assert "confidence_score" not in columns
    assert "confidence_assessments" in columns
    assert METADATA.tables["interpretation_runs"].columns["confidence_assessments"].nullable


def test_no_table_stores_a_derived_url() -> None:
    """ADR-0005's hard rule: "never persist a derived URL."

    `evidence_records.source_url` is the one URL column and it is an UPSTREAM locator —
    where a source document lives, which SPEC §5.1 lists explicitly. The prohibition is
    on a URL derived from OUR OWN URN, which becomes an identifier again the moment
    anything reads it back.
    """
    allowed = {("evidence_records", "source_url")}
    found = {
        (table.name, column.name)
        for table in METADATA.tables.values()
        for column in table.columns
        if re.search(r"(^|_)(url|uri|href|link)$", column.name)
    }
    assert found <= allowed, (
        f"Unexpected URL-shaped columns: {sorted(found - allowed)}. A derived URL stored "
        f"anywhere is an identifier again, and the domain commitment returns with it."
    )


# ──────────────────────────────────────────────────────────────────────────────
# Structural integrity
# ──────────────────────────────────────────────────────────────────────────────


def test_every_table_has_a_primary_key() -> None:
    missing = [t.name for t in METADATA.tables.values() if not t.primary_key.columns]
    assert not missing, f"No primary key on: {missing}"


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        ("assertions", ("dataset_id", "subject_id")),
        ("assertions", ("dataset_id", "object_id")),
        ("fact_versions", ("dataset_id", "subject_id")),
        ("published_tenures", ("dataset_id", "seat_id")),
        ("published_tenures", ("dataset_id", "person_id")),
        ("entity_aliases", ("dataset_id", "entity_id")),
    ],
)
def test_entity_references_are_composite_foreign_keys(table: str, columns: tuple[str, ...]) -> None:
    """POSTGRES_PROJECTION.md §2 specifies `FOREIGN KEY (dataset_id, subject_id) ->
    entities(dataset_id, id)` — composite, including the dataset.

    A single-column FK on `subject_id` alone would let an assertion in dataset `demo`
    reference an entity in dataset `federal`. The datasets have "distinct PG/Neo4j
    volumes for federal and demo" (POSTGRES_PROJECTION.md §2), so a cross-dataset
    reference is not a quirk — it is a row that cannot be resolved at all.
    """
    target: Table = METADATA.tables[table]
    composite = [
        fk
        for fk in target.constraints
        if isinstance(fk, ForeignKeyConstraint) and tuple(c.name for c in fk.columns) == columns
    ]
    assert composite, (
        f"{table} has no composite FK on {columns}. A single-column reference permits a "
        f"cross-dataset row."
    )


def test_no_check_constraint_swallowed_a_bind_parameter() -> None:
    """**THE GENERIC GUARD** for a bug that shipped undetected through all of Milestone B.

    `CheckConstraint("fact_id !~ ':rev[0-9]+'")` compiled to
    `CHECK (fact_id !~ 'NULL[0-9]+')`, because SQLAlchemy treats `:name` inside the
    expression as a BIND PARAMETER and renders an unbound one as `NULL`. The deployed
    constraint rejected the literal string "NULL42" and accepted `urn:fact:x:rev42` —
    precisely what it existed to forbid.

    `alembic check` is structurally blind to this: autogenerate renders the MODEL, which
    renders `:rev` the same wrong way, so the model and the database agreed perfectly on
    the wrong text. A model-vs-migration drift test would also have passed.

    So this compiles every constraint in the metadata and looks for the fingerprint —
    a bare `NULL` appearing in compiled SQL whose source expression has none. It
    generalises beyond the one site, which matters: there are 63 CHECK constraints and
    any future one containing a colon-prefixed token has the same accident waiting.

    The same hazard bit twice more in this repo through a different door: `:t::daterange`
    and `:c::jsonb` in `text()` test fixtures both raised a syntax error. Those failed
    loudly. This one failed silently, which is why it needs a test and they did not.
    """
    # Inspecting the TextClause's BIND PARAMETERS directly, not its compiled output.
    # The first version of this guard compiled each expression and looked for a literal
    # `NULL` — and MISSED the reintroduced bug, because `NULL` only appears under DDL
    # compilation with literal_binds; a plain compile renders a paramstyle marker
    # instead. Verified by reintroducing `:rev` and watching the test pass.
    #
    # A CHECK constraint is a static predicate. It should have NO bind parameters, ever,
    # so their presence is the defect itself regardless of how any particular dialect
    # chooses to render them.
    offenders: list[str] = []
    for table in METADATA.tables.values():
        for constraint in table.constraints:
            if not isinstance(constraint, CheckConstraint):
                continue
            bound = getattr(constraint.sqltext, "_bindparams", None) or {}
            if bound:
                offenders.append(
                    f"{table.name}.{constraint.name} has bind parameters "
                    f"{sorted(bound)} in: {constraint.sqltext!s}"
                )
    assert not offenders, (
        "A CHECK constraint's expression contains a `:token` that SQLAlchemy consumed as "
        "a BIND PARAMETER. Under DDL compilation an unbound parameter renders as NULL, so "
        "the deployed constraint tests something entirely different from what is "
        "written:\n  " + "\n  ".join(offenders) + "\n"
        "Escape it as `\\:token`, or rewrite the pattern without a literal colon."
    )


def test_the_sql_date_ceiling_matches_the_domain_constant() -> None:
    """The CHECK text is frozen into a migration; the Python constant is not.

    They are kept in step by this test rather than by importing one into the other,
    because a CHECK's SQL is captured at the moment the migration is generated — an
    import would make the DDL silently depend on a value a later edit could change
    without producing a migration, and ADR-0009's open-interval trap would reopen.
    """
    assert f"DATE '{MAX_QUERYABLE_DATE.isoformat()}'" == MAX_QUERYABLE_DATE_SQL


# ──────────────────────────────────────────────────────────────────────────────
# Alembic owns the schema — SPEC §2.2
# ──────────────────────────────────────────────────────────────────────────────


def test_nothing_calls_create_all() -> None:
    """SPEC §2.2 makes Alembic the owner of the schema.

    `Base.metadata.create_all()` is the shortcut that breaks it: a schema created two
    ways diverges the first time one path is forgotten, and the divergence shows up as
    a constraint that exists in tests and not in production — or the reverse.
    """
    offenders = [
        str(path.relative_to(SRC)) for path in SRC.rglob("*.py") if "create_all" in path.read_text()
    ]
    assert not offenders, (
        f"create_all found in {offenders}. Alembic owns the schema (SPEC §2.2); tests "
        f"must migrate a real database rather than conjuring tables from metadata."
    )


def test_there_is_exactly_one_migration_head() -> None:
    """Two heads make `alembic upgrade head` fail outright, so a branch created by two
    concurrent migrations breaks `make migrate` for everyone — and the error names
    revision hashes rather than the branch.
    """
    found = migrate.heads()
    assert len(found) == 1, (
        f"The revision graph has branched: {found}. Merge them with "
        f"`alembic merge -m 'merge' {' '.join(found)}`."
    )


def test_the_migrations_ship_inside_the_package() -> None:
    """The Dockerfile's `uv sync` installs the WHEEL, and hatchling's wheel target is
    `src/catalyst_spine`.

    A top-level `migrations/` directory would simply not exist in the container, so
    `spine migrate postgres` would work on every dev machine and fail in the one place
    it matters. This asserts the arrangement rather than the intention.
    """
    # Resolved from the IMPORTED package rather than from the repo path, so this test
    # means the same thing in a source checkout and in the installed wheel — and the
    # wheel is where it matters. The repo-relative version passed locally and failed
    # under `make test-spine-isolated`, which is the only place that actually installs
    # the distribution.
    import catalyst_spine

    package_root = Path(catalyst_spine.__file__).resolve().parent
    assert migrate.MIGRATIONS_DIR.is_dir()
    assert migrate.MIGRATIONS_DIR.is_relative_to(package_root), (
        f"{migrate.MIGRATIONS_DIR} is not inside {package_root}. The Dockerfile installs "
        f"the wheel, so migrations outside the package simply do not exist in the "
        f"container and `spine migrate postgres` fails there while working everywhere else."
    )
    assert (migrate.MIGRATIONS_DIR / "env.py").is_file()
    assert list((migrate.MIGRATIONS_DIR / "versions").glob("*.py"))


def test_alembic_ini_pins_no_database_url() -> None:
    """One configuration source. A `sqlalchemy.url` in the ini would be a second, and
    the two would disagree exactly once — in whichever environment nobody checked.
    """
    ini = (Path(__file__).resolve().parents[1] / "alembic.ini").read_text()
    active = [line for line in ini.splitlines() if line.strip().startswith("sqlalchemy.url")]
    assert not active, f"alembic.ini sets a URL: {active}"
