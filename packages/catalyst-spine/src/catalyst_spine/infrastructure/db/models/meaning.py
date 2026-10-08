"""Meaning — SPEC §10.1's third record group.

Versioned definitions, `derivations` and their premises, immutable `fact_versions`,
the current `published_facts` pointer, and `published_tenures`.

**`published_tenures` is the ONLY table in this schema carrying an exclusion
constraint**, and that scoping is the single most load-bearing decision in the file.
SPEC §10.1:

    "Apply occupancy exclusivity to eligible **published institutional tenures** under
    seat/capacity policy; **do not reject storage of conflicting candidate
    assertions**."

A constraint on `assertions` would reject the write. The spine must store the
conflicting candidate and surface a conflict (§5.5) — so exclusivity bites only here,
at publication, where the application converts a violation into a `Conflict` row
rather than letting the database raise at the caller.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import DATERANGE, JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from catalyst_spine.domain.enums import (
    Capacity,
    EndOpenness,
    ExclusivityState,
    Predicate,
    PublicationMode,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.infrastructure.db.base import Base, JsonObject
from catalyst_spine.infrastructure.db.constraints import (
    enum_check,
    recorded_position_check,
)
from catalyst_spine.infrastructure.db.models.claims import (
    MAX_QUERYABLE_DATE_SQL,
    _temporal_columns_check,
)


class ConfigurationVersion(Base):
    """A versioned, immutable definition set, activated by a reviewed command.

    SPEC §3.4: "Load an immutable definition version and activate it through a reviewed
    configuration command in PostgreSQL; the active version is part of each
    run/projection contract." And the line that constrains what may live here:
    "Database configuration selects allowlisted implementations; it is **not executable
    Python/Cypher supplied by an agent**." Hence `digest` and `version` — pointers to
    code under review — and no column that could hold a body of code.
    """

    __tablename__ = "configuration_versions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    digest: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(nullable=False, server_default="false")
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset_state.dataset_id"],
            name="fk_configuration_versions_dataset",
        ),
        UniqueConstraint("dataset_id", "kind", "version", name="uq_configuration_versions_version"),
        # At most one active version per kind, enforced by a PARTIAL unique index rather
        # than by application discipline — two simultaneously-active ontology versions
        # would make "the active version is part of each run contract" unanswerable, and
        # the failure would surface as nondeterministic derivation output.
        Index(
            "uq_configuration_versions_one_active_per_kind",
            "dataset_id",
            "kind",
            unique=True,
            postgresql_where=text("active"),
        ),
        CheckConstraint("active = false OR activated_at IS NOT NULL", name="active_implies_a_date"),
    )


class FactVersion(Base):
    """An immutable explanation snapshot. POSTGRES_PROJECTION.md §2's `publication_id`.

    Two identifiers, deliberately distinct:

    - `fact_id` identifies a SEMANTIC PROPOSITION, "including its temporal extent and
      qualifiers. It does **not** contain an officeholder's display name, a model-run
      timestamp, or a graph's current revision."
    - `publication_id` identifies this immutable snapshot of how that proposition was
      explained: eligible derivations, rule versions, relevant decisions.

    The split is what makes §7.2 work — "An old edge can therefore be explained using
    its own publication version, even when PostgreSQL has a newer decision." A graph
    edge carries both IDs, so the inspector can say "canonical state has changed at
    revision N" without silently swapping the explanation under the reader.

    **WITHDRAWAL, and why it is a row here rather than a deletion.** SPEC §7.4:
    "Withdraw a published fact only when no eligible support remains." This table is
    append-only, so a withdrawal appends a TERMINAL version — one that restates the
    proposition, carries `withdrawn = true` and a reason, and has no `publication_mode` —
    and then DELETEs the `published_facts` pointer row. See `withdrawn` below for why the
    pointer is deleted rather than repointed.

    A terminal version RESTATES rather than blanks the proposition, and that is forced by
    this table's other constraints rather than chosen for tidiness. Each was checked
    against the terminal shape:

    - `only_heads_names_a_via_seat` — biconditional on `predicate`, so a withdrawn HEADS
      must carry its `via_seat_id` and a withdrawn non-HEADS must not. Copying satisfies it;
      nulling the predicate's companion would not.
    - `exactly_one_of_object_or_literal` — XOR, so a terminal row cannot null both out.
    - `fact_versions_temporal_shape_matches_its_kind` and the two sibling temporal CHECKs
      (`_temporal_columns_check`, shared with `assertions`) — `ELSE false` on an unknown
      `temporal_kind`, so a terminal row needs a real temporal shape, which copying gives it.
    - `fact_id_embeds_no_date_or_revision` — same `fact_id`, so a withdrawal cannot be
      spelled by minting a dated or revisioned id.
    - `uq_fact_versions_publication_fact` and the `publication_id` primary key — the
      terminal row takes a NEW `publication_id`, so it does not collide with the version
      it withdraws, and `published_facts`' composite FK stays satisfiable by it.

    None of them refuses a terminal row, which is the point: withdrawal needs no exemption
    from any guarantee the table already makes.
    """

    __tablename__ = "fact_versions"

    publication_id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    fact_id: Mapped[str] = mapped_column(Text, nullable=False)

    subject_id: Mapped[str] = mapped_column(Text, nullable=False)
    predicate: Mapped[str] = mapped_column(Text, nullable=False)
    object_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    literal_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    qualifiers: Mapped[JsonObject] = mapped_column(JSONB, nullable=False, server_default="{}")

    temporal_kind: Mapped[str] = mapped_column(Text, nullable=False)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_openness: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_openness: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    #: NULLABLE, and absent exactly when `withdrawn`. It was NOT NULL, which left
    #: withdrawal with no honest representation at all: SPEC §7.4 says "withdraw a
    #: published fact only when no eligible support remains", and a withdrawal has to be
    #: recorded as a new immutable version (this table is append-only) — but a terminal
    #: version is not publishable in ANY mode, so a NOT NULL column forced it to stamp an
    #: affirmative publication grant that the withdrawal had just revoked.
    #:
    #: `PublicationMode` has no non-publishing member, and `models/claims.py` already
    #: reached exactly this conclusion for the same enum on
    #: `review_decisions.publication_mode`: "PublicationMode has no non-publishing member,
    #: and adding one would mean inventing a vocabulary entry to paper over a nullability
    #: bug." The precedent is followed rather than re-litigated. A `withdrawn` member of
    #: `PublicationMode` would additionally be readable as "show it in the withdrawn view",
    #: i.e. a fourth display surface that does not exist.
    publication_mode: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)

    #: THE TERMINAL VERSION. SPEC §7.4: "Withdraw a published fact only when no eligible
    #: support remains." `fact_versions` is append-only, so withdrawal cannot edit the
    #: version it withdraws; it appends a version that RESTATES the proposition and marks
    #: it terminal, then DELETEs the `published_facts` pointer row.
    #:
    #: Deleting the pointer rather than REPOINTING it at the terminal version is the
    #: load-bearing half of the protocol, and it is chosen for a projector failure mode:
    #: POSTGRES_PROJECTION.md §2 has the projector read `published_facts` joined to
    #: `fact_versions`. A projector that forgot a `WHERE NOT withdrawn` filter would, under
    #: repointing, DRAW a withdrawn edge — SPEC §7.4's "no unsupported HEADS edge may
    #: remain". With the pointer deleted, the same forgotten filter makes the row simply
    #: absent from the join, so the projector WITHHOLDS. Withholding is recoverable;
    #: asserting a withdrawn institutional fact is not.
    #:
    #: The terminal version stays addressable by `publication_id`, which is what §7.2's
    #: "an old graph edge can still be explained by its original immutable records" needs:
    #: an edge still in a lagging Neo4j can be resolved to the record that ended it.
    withdrawn: Mapped[bool] = mapped_column(nullable=False, server_default="false")

    #: WHY it was withdrawn. The discriminator pattern again (ADR-0009): when a value can
    #: be absent, the absence carries its own reason. Here the boolean is the absence of a
    #: publication and the text is its reason, tied by a biconditional below so a withdrawal
    #: cannot be recorded without one and a reason cannot be recorded without a withdrawal.
    withdrawal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: WHICH SEAT a derived leadership fact runs through. SPEC §7.1 R2's own output signature
    #: names it — `via_seat=seat` — and it existed nowhere in this package.
    #:
    #: A real foreign key, not a qualifiers JSONB entry: SPEC §10.1 keeps entity references
    #: as foreign keys and says "JSONB is not a substitute for referential integrity". Without
    #: it, two derivations through DIFFERENT seats collapse into one fact_id and the question
    #: R2 exists to answer — through which office, under what authority — has nowhere to live.
    via_seat_id: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: The explanation: rule versions, decision ids, support paths. JSONB because its
    #: shape follows the rule that produced it; the PREMISES themselves are foreign
    #: keys in `derivation_premises`, because SPEC §10.1 forbids JSONB standing in for
    #: referential integrity.
    explanation: Mapped[JsonObject] = mapped_column(JSONB, nullable=False, server_default="{}")

    #: WHETHER occupancy exclusivity was actually checked for this publication, and by what.
    #:
    #: Three-valued because "published and silently unchecked" is indistinguishable from
    #: "published and verified". Two published-fact classes cannot be covered by the database at
    #: all — an unknown start (no representable `published_tenures` row) and an unsourced seat
    #: cardinality (no derivable conflict against an unknown N) — and both are published rather
    #: than withheld, because the occupancy IS known and suppressing it would manufacture a false
    #: vacancy. So the honest answer "nobody looked" needs somewhere to live. See
    #: `domain/enums.py::ExclusivityState`.
    exclusivity_state: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=ExclusivityState.NOT_EVALUATED.value
    )

    #: WHY, when the state is `not_evaluated`. Free text rather than an enum because the reasons
    #: are diagnostic rather than dispatched on, and a closed vocabulary here would have to grow
    #: every time a new unrepresentable shape appears.
    exclusivity_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "subject_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_fact_versions_subject",
        ),
        ForeignKeyConstraint(
            ["dataset_id", "object_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_fact_versions_object",
        ),
        enum_check("fact_versions", "predicate", Predicate),
        enum_check("fact_versions", "temporal_kind", TemporalKind),
        enum_check("fact_versions", "publication_mode", PublicationMode, nullable=True),
        enum_check("fact_versions", "exclusivity_state", ExclusivityState),
        # The house biconditional: a value that may be absent carries its stated reason, and a
        # reason without the value it explains is as much a contradiction as the reverse. Same
        # shape as `an_open_tenure_states_why` and `a_withdrawal_states_its_reason`.
        #
        # This one is load-bearing rather than tidy: `not_evaluated` with no note is the state a
        # reader cannot act on, and it is exactly what a careless writer would produce.
        CheckConstraint(
            f"(exclusivity_state = '{ExclusivityState.NOT_EVALUATED.value}')"
            " = (exclusivity_note IS NOT NULL)",
            name="an_unevaluated_exclusivity_states_why",
        ),
        CheckConstraint(
            "exclusivity_note IS NULL OR length(exclusivity_note) > 0",
            name="an_exclusivity_note_is_not_empty",
        ),
        enum_check("fact_versions", "end_openness", EndOpenness, nullable=True),
        enum_check("fact_versions", "start_openness", StartOpenness, nullable=True),
        ForeignKeyConstraint(
            ["dataset_id", "via_seat_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_fact_versions_via_seat",
        ),
        # A biconditional, so neither half can drift: HEADS always names its seat, and no
        # other predicate carries one. Enforced here rather than in the registry alone,
        # because `fact_versions` is APPEND-ONLY — a HEADS row published without it could
        # never be corrected, only superseded, and every later fact_id for the same
        # proposition would differ from it.
        CheckConstraint(
            f"(predicate = '{Predicate.HEADS.value}') = (via_seat_id IS NOT NULL)",
            name="only_heads_names_a_via_seat",
        ),
        CheckConstraint(
            "(object_id IS NULL) != (literal_value IS NULL)",
            name="exactly_one_of_object_or_literal",
        ),
        # The one literal vocabulary this schema closes. See
        # `constraints.recorded_position_check` for why it is scoped to one predicate.
        recorded_position_check("fact_versions"),
        *_temporal_columns_check("fact_versions"),
        # POSTGRES_PROJECTION.md §2: a fact_id must not embed a revision or a timestamp.
        # Checked structurally — a fact_id that changes when a revision changes would
        # make every republication look like a new proposition, and the "canonical state
        # has changed at revision N" inspector line would have nothing to compare.
        # NOTE THE ABSENCE OF A LITERAL `:rev` HERE, AND DO NOT PUT ONE BACK.
        #
        # This constraint was written as `fact_id !~ ':rev[0-9]+'` and SQLAlchemy
        # consumed `:rev` AS A BIND PARAMETER, compiling it to `fact_id !~ 'NULL[0-9]+'`.
        # The deployed database therefore rejected the literal string "NULL42" and
        # happily accepted `urn:fact:x:rev42` — the exact thing the constraint exists to
        # prevent. POSTGRES_PROJECTION.md §2's revision tripwire did not exist in any
        # database for the whole of Milestone B.
        #
        # `alembic check` could not see it: autogenerate renders the MODEL, which renders
        # `:rev` the same wrong way, so model and database agreed perfectly on the wrong
        # text. The guard that catches this class of bug is BEHAVIOURAL — see
        # `test_schema_integration.py::test_a_fact_id_cannot_embed_a_revision` — plus
        # `test_models.py::test_no_check_constraint_swallowed_a_bind_parameter`, which
        # scans every constraint in the metadata for the same accident.
        #
        # `(^|[^a-z0-9])rev[0-9]+` needs no escaping, and is broader than the original:
        # it catches `:rev42`, `-rev42` and `.rev42`. "internal-revenue-service" is not
        # matched, because "rev" there is followed by a letter.
        CheckConstraint(
            "fact_id !~ '(^|:)r?[0-9]{4}-[0-9]{2}-[0-9]{2}'"
            " AND fact_id !~ '(^|[^a-z0-9])rev[0-9]+'",
            name="fact_id_embeds_no_date_or_revision",
        ),
        # The withdrawal biconditional. Neither half can drift: a terminal version always
        # says why it is terminal, and a reason can only appear on one. A nullable
        # `withdrawal_reason` with no boolean would make "withdrawn with the reason not
        # recorded" indistinguishable from "not withdrawn", which is the collapsed
        # nullable field ADR-0009's discriminator pattern exists to forbid — and the
        # collapse falls the dangerous way, because the convenient reading of a NULL is
        # "still published".
        CheckConstraint(
            "withdrawn = (withdrawal_reason IS NOT NULL)",
            name="a_withdrawal_states_its_reason",
        ),
        # Separately named from the biconditional so a violation says WHICH half failed.
        # `''` satisfies IS NOT NULL, so without this an empty string would be a
        # structurally valid withdrawal with no recorded reason — the same hole
        # `review_decisions.a_decision_states_its_reason` closes on `reason`.
        CheckConstraint(
            "withdrawal_reason IS NULL OR length(withdrawal_reason) > 0",
            name="a_withdrawal_reason_is_not_empty",
        ),
        # A withdrawn version is not publishable in any mode, and a live version must name
        # the mode it is published at. Biconditional rather than two one-way implications,
        # so `withdrawn = true` with `publication_mode = 'institutional'` is refused as
        # firmly as `withdrawn = false` with no mode: the first is a row a reducer reading
        # "the mode of the latest version" would publish BECAUSE it was withdrawn.
        CheckConstraint(
            "(publication_mode IS NULL) = withdrawn",
            name="only_a_live_version_has_a_publication_mode",
        ),
        # The target of `published_facts`' composite FK. `publication_id` is already the
        # primary key, so this costs an index and buys the cross-proposition guarantee.
        UniqueConstraint(
            "publication_id", "dataset_id", "fact_id", name="uq_fact_versions_publication_fact"
        ),
        Index("ix_fact_versions_fact", "dataset_id", "fact_id", "revision"),
    )


class PublishedFact(Base):
    """The presently eligible version of each proposition. A MUTABLE pointer.

    SPEC §10.1 draws the line this table sits on: "Keep
    evidence/assertion/decision/interpretation/publication content append-only. Current
    pointers/state and operational checkpoints are mutable projections." So
    `fact_versions` is append-only and this row is updated in place — and the historical
    versions stay addressable, which is what §7.2's explanation guarantee rests on.
    """

    __tablename__ = "published_facts"

    dataset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    fact_id: Mapped[str] = mapped_column(Text, primary_key=True)
    publication_id: Mapped[str] = mapped_column(
        Text, ForeignKey("fact_versions.publication_id"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # This table had NO constraints at all. The pointer could resolve to a fact_versions
        # row for a DIFFERENT proposition, or for a different dataset — and SPEC §17.3's
        # Isolation row requires that "Demo/federal PG and graph data cannot mix".
        #
        # The composite FK ties all three columns together, so a pointer can only ever name a
        # version OF THE SAME FACT in the SAME dataset. That is the guarantee §7.2 rests on:
        # "an old graph edge can still be explained by its original immutable records" is
        # meaningless if the pointer can address an unrelated proposition.
        ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_published_facts_dataset"
        ),
        ForeignKeyConstraint(
            ["publication_id", "dataset_id", "fact_id"],
            [
                "fact_versions.publication_id",
                "fact_versions.dataset_id",
                "fact_versions.fact_id",
            ],
            name="fk_published_facts_version_of_the_same_fact",
        ),
        CheckConstraint("revision >= 1", name="a_pointer_belongs_to_a_real_revision"),
    )


class Derivation(Base):
    """One support path for one fact. SPEC §5.5, §7.2.

    "Several eligible derivations may support the same proposition. Retracting one
    invalidates that support path. Remove institutional publication only if no eligible
    support remains" — which is why `eligible` is a column here and not a property of
    the fact: a fact with two derivations survives losing one.

    "Repetition of one source by multiple agents is not independent corroboration." Two
    derivations over the same premise assertions are not two supports; that check reads
    `derivation_premises` and belongs in the application, where it can explain itself.
    """

    __tablename__ = "derivations"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    fact_id: Mapped[str] = mapped_column(Text, nullable=False)

    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    rule_version: Mapped[str] = mapped_column(Text, nullable=False)
    eligible: Mapped[bool] = mapped_column(nullable=False, server_default="true")
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_derivations_dataset"
        ),
        # ADR-0009's Verification outcome: rules are "registered in a `rule_registry`
        # table, with `rule_name`/`rule_version` as foreign keys on `derivations`".
        # B4 built these two as free Text and never built the thing they point at, so a
        # derivation could cite a rule that never existed — and `fact_versions.explanation`
        # snapshots that rule version, making §7.2's "an old graph edge can still be
        # explained by its ORIGINAL records" resolve to nothing at all. The explanation
        # looked complete and pointed nowhere, which is the silent failure, not a crash.
        #
        # The FK requires the rule to be REGISTERED, not ACTIVE, and that asymmetry is
        # deliberate: SPEC §7.2 requires an old edge to stay explainable, so deactivating
        # a rule version must not orphan the derivations it produced. "At most one active
        # version per rule" is a separate partial unique index on `rule_registry`.
        #
        # Composite on `dataset_id` for the same reason every other reference here is:
        # SPEC §17.3's Isolation row — "Demo/federal PG and graph data cannot mix" — so a
        # rule registered in `federal` is not citable from `demo`.
        #
        # This also transitively closes `rule_id`/`rule_version` to the shapes
        # `rule_registry` CHECKs, so no pattern constraint is restated here. The one place
        # the vocabulary is enforced is the table that owns it.
        ForeignKeyConstraint(
            ["dataset_id", "rule_id", "rule_version"],
            [
                "rule_registry.dataset_id",
                "rule_registry.rule_id",
                "rule_registry.rule_version",
            ],
            name="fk_derivations_cites_a_registered_rule",
        ),
        Index("ix_derivations_fact", "dataset_id", "fact_id", "eligible"),
    )


class RuleRegistry(Base):
    """The registered derivation-rule artifacts. ADR-0009's Verification outcome.

    "Rules live in version-controlled `.sql` artifacts (`rules/r1…r4`,
    `containment_closure.v1.sql`), loaded as text with **bound parameters only**,
    registered in a `rule_registry` table, with `rule_name`/`rule_version` as foreign keys
    on `derivations`."

    **THERE IS DELIBERATELY NO PATH COLUMN, AND THAT IS THE SECURITY DESIGN.** The loader
    resolves `{rule_id}.{rule_version}.sql` inside its own artifacts directory, from the
    key columns only. A `path` or `filename` column would make a database row able to
    DIRECT A FILESYSTEM READ — and SPEC §17.3's security regression requires that no
    arbitrary-SQL path exist. A row's only power here is to REFUSE: it can withhold a
    rule by not existing, or fail a digest comparison. It cannot name what gets read.

    That is also why `rule_id` and `rule_version` carry pattern CHECKs rather than being
    free text like the `derivations` columns that point at them. They are concatenated
    into a FILENAME, so `../../etc/passwd` or `a/b` would resolve outside the artifacts
    directory. `^[a-z][a-z0-9_]*$` and `^v[0-9]+$` admit no `.`, no `/`, no `\\` and no
    `..`, so traversal is not refused at read time — it is UNREPRESENTABLE. The honest
    description of the loader's AST scan for f-strings is that it is a tripwire; the
    digest check and this pattern are what actually carry the load.

    **PARTIALLY IMMUTABLE, with a trigger, or the digest check is theatre.** If this table
    sat in `MUTABLE_TABLES`, `UPDATE rule_registry SET artifact_digest = ...` would be
    legal and the loader would then verify an artifact file against a number somebody had
    just changed to match it — a check that always passes, which is worse than no check
    because it reports success. That is the same corruption
    `spine_derivation_identity_is_immutable` exists to prevent one table over, so this
    table gets the same treatment: `(dataset_id, rule_id, rule_version, artifact_digest,
    registered_at)` are frozen; `active` and `activated_at` are not, because activation is
    the one legitimate state change (ADR-0009's rule files are version-controlled, so a
    corrected rule is a NEW version, never an edit to a registered one).

    An honest limit, recorded because it is easy to over-read this table's guarantee:
    for R1 the artifact is a PREMISE FETCH, so `rule_version` certifies premise selection
    only. The Python that decides the outcome is versioned by nothing the registry sees
    (the SPEC §7.2 tension noted on gov_os-m2y.6.6). A reader must not take a matching
    digest as "this rule's behaviour is pinned".
    """

    __tablename__ = "rule_registry"

    #: Composite primary key. A rule VERSION is the unit of identity — ADR-0009's rules
    #: are version-controlled artifacts, so `(r2, v1)` and `(r2, v2)` are two rows that
    #: coexist, and the FK from `derivations` names the exact one that ran.
    dataset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    rule_id: Mapped[str] = mapped_column(Text, primary_key=True)
    rule_version: Mapped[str] = mapped_column(Text, primary_key=True)

    #: sha256 of the `.sql` artifact's bytes, lowercase hex — the same spelling as
    #: `evidence_records.content_sha256` and `command_receipts.payload_hash`, so a digest
    #: comparison anywhere in the system is a plain string equality and no caller has to
    #: decide about case.
    artifact_digest: Mapped[str] = mapped_column(Text, nullable=False)

    active: Mapped[bool] = mapped_column(nullable=False, server_default="false")
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    #: NOT NULL and non-empty, matching `review_decisions.reason`. A registration is a
    #: reviewed act under SPEC §3.4's "activate it through a reviewed configuration
    #: command"; a registry row with no stated reason is an unexplained change to what the
    #: derivation layer will execute.
    note: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_rule_registry_dataset"
        ),
        CheckConstraint(
            "artifact_digest ~ '^[0-9a-f]{64}$'",
            name="artifact_digest_is_lowercase_sha256",
        ),
        # The traversal guards. Anchored at both ends: PostgreSQL's `~` is a SEARCH, not a
        # match, so an unanchored `[a-z][a-z0-9_]*` would accept `../r2` on the strength of
        # the `r2` inside it. PostgreSQL's POSIX regexes are newline-insensitive by default,
        # so `$` means end-of-string and a trailing newline cannot sneak past.
        CheckConstraint("rule_id ~ '^[a-z][a-z0-9_]*$'", name="rule_id_is_a_bare_identifier"),
        CheckConstraint("rule_version ~ '^v[0-9]+$'", name="rule_version_is_a_bare_version"),
        # Non-empty, so an empty string is not a structurally valid note. `IS NOT NULL`
        # alone would admit `''` — the hole `review_decisions.a_decision_states_its_reason`
        # closes on the same shape of column.
        CheckConstraint("length(note) > 0", name="a_registration_states_its_note"),
        # Identical in form and in reason to `configuration_versions.active_implies_a_date`.
        CheckConstraint("active = false OR activated_at IS NOT NULL", name="active_implies_a_date"),
        # At most one active version per rule, mirroring
        # `uq_configuration_versions_one_active_per_kind` — a PARTIAL unique index rather
        # than application discipline, for the same reason given there: two simultaneously
        # active versions of one rule make "which rule produced this derivation" answerable
        # two ways, and the divergence would surface as nondeterministic derivation output
        # rather than as an error.
        Index(
            "uq_rule_registry_one_active_per_rule",
            "dataset_id",
            "rule_id",
            unique=True,
            postgresql_where=text("active"),
        ),
    )


class DerivationPremise(Base):
    """The assertions a derivation consumed. Foreign keys, so lineage cannot dangle.

    SPEC §5.5: "Source lineage and assumptions survive every propagation step." A
    premise list in JSONB would let a retracted assertion vanish from view while the
    derived fact it supported stayed published.
    """

    __tablename__ = "derivation_premises"

    derivation_id: Mapped[str] = mapped_column(
        Text, ForeignKey("derivations.id", ondelete="CASCADE"), primary_key=True
    )
    assertion_id: Mapped[str] = mapped_column(Text, ForeignKey("assertions.id"), primary_key=True)

    __table_args__ = (Index("ix_derivation_premises_assertion", "assertion_id"),)


class PublishedTenure(Base):
    """Eligible published institutional tenures — and the ONLY exclusion constraint.

    ADR-0016 §3 scales occupancy exclusivity per seat: "eight accepted substantive
    occupants of the Associate Justice seat is **correct**; a ninth is a surfaced
    conflict."

    **Why the exclusion is PARTIAL.** A plain `EXCLUDE (seat_id WITH =, tenure WITH &&)`
    would reject the SECOND occupant of every collective body, and the obvious fix —
    adding a slot number to the key — reintroduces exactly the per-position identity
    ADR-0016 §3 refused: "Minting eight numbered URNs would manufacture exactly the
    identity §3.3 warns against, and it would be irreversible." 28 U.S.C. §1 fixes the
    NUMBER of Associate Justices; it confers no identity on individual justiceships.

    SPEC §10.1 resolves it directly: "Use application validation under the dataset lock;
    add temporal database constraints only where **their scope actually matches the
    domain**." For a cardinality-1 seat the constraint's scope matches exactly, so the
    database enforces it. For N > 1 it does not, so the application enforces the count
    under the dataset lock and converts a violation into a `Conflict` row.

    `exclusivity_enforced` records which policy applied — auditable, and tied to
    `cardinality_at_publication` by a CHECK so the flag cannot disagree with the number
    it was derived from.

    Only SUBSTANTIVE occupancy is exclusive. SPEC §3.3: "Acting service, substantive
    service, and delegated performance are not silently collapsed" — an acting official
    overlapping the officeholder is ordinary government, not a conflict.

    ── WHAT THIS TABLE CANNOT HOLD, STATED SO IT IS NOT REDISCOVERED ─────────────

    **An unknown-start published fact gets NO row here, and therefore no database
    exclusivity.** `fact_versions` admits `valid_from IS NULL` with a `start_openness`
    (`_temporal_columns_check`'s `dated_interval` branch requires exactly that pairing),
    so a published OCCUPIES fact may legitimately have an unestablished beginning —
    `started_date_unrecorded`, `start_contingent` or `start_unknown`. But
    `a_published_tenure_has_a_known_start` below refuses `lower_inf(tenure)`, so such a
    fact has **no representable tenure row at all**.

    THAT IS THE DECISION, not an oversight, and the alternative is worse. Admitting
    `lower_inf(tenure)` would store an interval unbounded BELOW, and `&&` would then make
    it overlap every predecessor of the seat — the mirror image of the
    `ended_date_unrecorded` bug fixed in the exclusion's WHERE below, with "we did not
    record when B started" becoming "B conflicts with every officeholder who ever held
    the seat". There is no honest bound to supply: ADR-0009's whole point is that an
    unestablished start is not a date. `domain/temporal.py::supports_current_tenure`
    refuses an unknown start outright ("there is no established beginning to serve from"),
    and the CHECK's own comment says it: "An unestablished beginning cannot support a
    current tenure, so it has no business here."

    THE CONSEQUENCE, WHICH THE APPLICATION MUST COVER: two substantive published
    occupants of a cardinality-1 seat, BOTH with unknown starts, trip nothing in this
    database. The exclusion never sees them because they have no rows. They are a genuine
    candidate conflict and must be surfaced as a `Conflict` under the dataset lock (SPEC
    §5.5, §10.1's "use application validation under the dataset lock"). An
    exclusivity check written as "SELECT from published_tenures" is therefore INCOMPLETE
    by construction: it must also consider published facts with no tenure row. A caller
    that treats this table as the complete set of published occupancy is wrong in the
    silent direction — it reports no conflict because it looked at nothing.

    Do NOT "fix" this by writing a tenure row with an invented lower bound, nor by
    reusing `MAX_QUERYABLE_DATE`-style sentinels at the low end. Both convert an
    epistemic gap into a date, and ADR-0009 exists because that conversion is the failure.
    """

    __tablename__ = "published_tenures"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    seat_id: Mapped[str] = mapped_column(Text, nullable=False)
    person_id: Mapped[str] = mapped_column(Text, nullable=False)
    capacity: Mapped[str] = mapped_column(Text, nullable=False)

    #: Half-open `[from, to)`. A NULL upper bound is unbounded, and `end_openness` says
    #: why — the same discriminator pattern as `assertions`, expressed over a range so
    #: the exclusion operator has something to overlap.
    tenure: Mapped[object] = mapped_column(DATERANGE, nullable=False)
    end_openness: Mapped[str | None] = mapped_column(Text, nullable=True)

    cardinality_at_publication: Mapped[int] = mapped_column(Integer, nullable=False)
    exclusivity_enforced: Mapped[bool] = mapped_column(nullable=False)

    publication_id: Mapped[str] = mapped_column(
        Text, ForeignKey("fact_versions.publication_id"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "seat_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_published_tenures_seat",
        ),
        ForeignKeyConstraint(
            ["dataset_id", "person_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_published_tenures_person",
        ),
        enum_check("published_tenures", "capacity", Capacity),
        enum_check("published_tenures", "end_openness", EndOpenness, nullable=True),
        # A PUBLISHED tenure always has a known start. An unestablished beginning cannot
        # support a current tenure (domain.temporal), so it has no business here — and
        # `lower_inc` additionally pins the half-open `[)` form the exclusion depends on.
        CheckConstraint("NOT lower_inf(tenure)", name="a_published_tenure_has_a_known_start"),
        # ── AN EMPTY RANGE BYPASSED EVERY OTHER CONSTRAINT ON THIS TABLE ─────────────
        #
        # Verified against PostgreSQL 17.6: three substantive, `exclusivity_enforced`
        # occupants of ONE seat inserted cleanly, with no refusal from anything. The
        # mechanism is three independent facts from PostgreSQL's own documentation, and each
        # one alone is survivable — together they open the table completely:
        #
        #   1. `functions-range.html`: "The `lower_inc`, `upper_inc`, `lower_inf`, and
        #      `upper_inf` functions all return false for an empty range or multirange."
        #      So `NOT lower_inf(tenure)` PASSES, and `an_open_tenure_states_why` becomes
        #      `false = false` — also passing, while asserting nothing.
        #   2. Same page: `upper()` returns "NULL if the range is empty or has no upper
        #      bound". So `no_sentinel_upper_bound` evaluates to `false OR NULL` = NULL, and
        #      `ddl-constraints.html` says "a check constraint is satisfied if the check
        #      expression evaluates to true OR THE NULL VALUE". It passes vacuously.
        #   3. `&&` is false for an empty range against every range INCLUDING ITSELF, so the
        #      exclusion index never sees a conflict.
        #
        # This is reachable from ordinary data, not a crafted input: a tenure recorded as
        # starting and ending on the SAME DAY is `[d, d)`, which is empty in half-open form.
        # So a one-day appointment silently escaped occupancy exclusivity entirely.
        #
        # Same genus as the `lower_inc AND NOT upper_inc` vacuity recorded below — a
        # constraint that cannot fail — and PostgreSQL itself treats it as a real hazard:
        # PG18's `WITHOUT OVERLAPS` temporal keys state outright that "Empty
        # ranges/multiranges are not permitted".
        CheckConstraint("NOT isempty(tenure)", name="a_published_tenure_covers_at_least_one_day"),
        # NO `lower_inc(tenure) AND NOT upper_inc(tenure)` CHECK. There was one, and it
        # was VACUOUS: `daterange` is a DISCRETE range type, so PostgreSQL CANONICALISES
        # every literal to `[)` on input — `[2017-01-20,2021-01-20]` is stored as
        # `[2017-01-20,2021-01-21)`. The predicate is therefore true for every possible
        # row and the constraint could not fail. Caught by an integration test that
        # expected the inclusive form to be refused and watched it insert cleanly.
        #
        # The real hazard is not storage, it is the SILENT DAY SHIFT: an inclusive upper
        # bound gains a day during canonicalisation, so a tenure written `[a,b]` also
        # covers b, overlaps a successor starting on b, and trips the exclusion constraint
        # on an ordinary succession. No CHECK can see that — the row is already normalised
        # by the time a constraint runs. It belongs to the application boundary, and
        # `test_postgres_canonicalises_an_inclusive_upper_bound` pins the behaviour so the
        # hazard is documented rather than rediscovered.
        # ADR-0009's biconditional, over a range: the upper bound is absent exactly when
        # there is a stated reason for its absence.
        CheckConstraint(
            "upper_inf(tenure) = (end_openness IS NOT NULL)",
            name="an_open_tenure_states_why",
        ),
        CheckConstraint(
            f"upper_inf(tenure) OR upper(tenure) < {MAX_QUERYABLE_DATE_SQL}",
            name="no_sentinel_upper_bound",
        ),
        CheckConstraint("cardinality_at_publication >= 1", name="cardinality_at_least_one"),
        # The flag cannot lie about the number it came from.
        CheckConstraint(
            "exclusivity_enforced = (cardinality_at_publication = 1)",
            name="exclusivity_follows_cardinality",
        ),
        # ── THE EXCLUSION, AND THE THIRD CLAUSE IS A BUG FIX (gov_os-m2y.6.1) ────────
        #
        # It used to read, verbatim:
        #
        #     where=text("capacity = 'substantive' AND exclusivity_enforced")
        #
        # and in that form it converted a MISSING DATE into a PRESENT TENURE. The
        # mechanism, verified against PostgreSQL 17.6:
        #
        #   `an_open_tenure_states_why` above is a biconditional, so setting
        #   `end_openness` FORCES `upper_inf(tenure)`. A predecessor whose departure date
        #   was never recorded is therefore stored as an UNBOUNDED range — and an
        #   unbounded range overlaps every later one.
        #
        # The exact failure, on an ordinary succession:
        #
        #   A on seat S, `[1990-01-01,)` with end_openness = 'ended_date_unrecorded'
        #   B on seat S, `[2020-01-01,)` with end_openness = 'continues'
        #     -> ExclusionViolation on B.
        #
        # There is no conflict there. A ended; we do not know when. The database was
        # answering "A still serves and B conflicts with him" — absence of a date becoming
        # presence of a tenure, which is the single inversion this project exists to refuse.
        #
        # And it fired on the COMMON case, not an exotic one: ADR-0014 Decision 3 mandates
        # `ended_date_unrecorded` for every departure inferred from slate absence — "any
        # departure licensed by absence from a later slate yields `end_openness =
        # ended_date_unrecorded`, never a date" — after a proposed date-the-departure rule
        # was shown to date Lindsey Graham's committee departures ten days post-mortem.
        #
        # So the WHERE now also requires `end_openness IS NULL OR end_openness =
        # 'continues'`, which is exactly the set of intervals that can support a current
        # tenure: `domain/temporal.py::supports_current_tenure` disqualifies END_UNKNOWN
        # and ENDED_DATE_UNRECORDED by name. The constraint's scope and the domain
        # predicate now agree, which is the test SPEC §10.1 actually sets: "Unknown dates
        # and reported observations must remain representable. Use application validation
        # under the dataset lock; add temporal database constraints only where their scope
        # actually matches the domain."
        #
        # WHAT MOVED TO THE APPLICATION, and it is a real loss that must be covered there:
        # two overlapping substantive tenures are no longer refused by the database when
        # EITHER carries `end_unknown` or `ended_date_unrecorded`. Those are genuine
        # candidate conflicts and the honest handling is a surfaced `Conflict` row (SPEC
        # §5.5) rather than a refused write, because bounding an unrecorded end requires
        # inventing a date and refusing the write would hide the overlap instead of
        # reporting it. The database cannot distinguish "A left before B arrived" from "A
        # and B overlapped" on an unrecorded end — only a human or a sourced decision can,
        # and that is precisely the boundary §10.1 draws.
        #
        # DO NOT widen this back to buy "stronger" enforcement. The widened form does not
        # detect more conflicts; it rejects ordinary successions and reports them as
        # conflicts, which is a false positive dressed as rigour.
        ExcludeConstraint(
            ("dataset_id", "="),
            ("seat_id", "="),
            ("tenure", "&&"),
            name="no_two_substantive_occupants_of_a_singular_seat",
            # Generated from the enums, never a bare literal: a renamed member must break
            # the DDL here rather than leave a WHERE clause silently matching nothing —
            # which would disable the exclusion entirely while every test about its scope
            # still passed.
            where=text(
                f"capacity = '{Capacity.SUBSTANTIVE.value}'"
                f" AND exclusivity_enforced"
                f" AND (end_openness IS NULL OR end_openness = '{EndOpenness.CONTINUES.value}')"
            ),
            using="gist",
        ),
        Index("ix_published_tenures_seat", "dataset_id", "seat_id"),
        Index("ix_published_tenures_person", "dataset_id", "person_id"),
    )


class PublicationFinding(Base):
    """What a publication pass concluded ABOUT AN ASSERTION THAT DID NOT PUBLISH, or published
    without an exclusivity assurance. SPEC §11.2's inspectable-and-unpublished, as a table.

    **This table exists because findings had nowhere to go, and the alternative was dropping
    them** — which is the failure the planner was built to prevent. `conflicts` was considered and
    does not fit: SPEC §5.5 scopes it to "incompatible claims kept with their evidence" and
    `conflict_members` names ASSERTIONS, whereas an ambiguous decision set is an incompatibility
    between DECISIONS, and an unevaluated exclusivity check is a gap rather than a conflict at all.
    Widening `ConflictKind` to cover both would make "conflict" mean "anything a pass noticed".

    MUTABLE, and a CURRENT-STATE PROJECTION. A pass recomputes the whole dataset, so a finding
    that is no longer re-derived has been resolved and its row is removed. The append-only history
    lives where it belongs — in the decision or assertion that fixed the cause — and keeping
    resolved findings here would turn a work queue into an audit log that nobody can filter.

    `finding_id` is CONTENT-DERIVED from `(dataset_id, kind, assertion_id, detail)`, which is what
    makes re-detection idempotent. With a random id, every pass would insert a duplicate and the
    queue would grow by its own length each time anything was written — the same oscillation
    `conflict_id` exists to prevent, one table over.

    `first_seen_revision` is the half that makes this actionable rather than merely present: a
    finding that has been outstanding for two hundred revisions is a different problem from one
    raised by the command you just ran, and without the distinction a queue of a hundred items
    offers no way in.
    """

    __tablename__ = "publication_findings"

    dataset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    finding_id: Mapped[str] = mapped_column(Text, primary_key=True)

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    assertion_id: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)

    first_seen_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    last_seen_revision: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_publication_findings_dataset"
        ),
        # COMPOSITE, so a finding cannot name an assertion in another dataset. The single-column
        # form is a known leak class in this schema (`assertion_evidence`,
        # `published_tenures.publication_id`) and there is no reason to add a third instance —
        # SPEC §17.3 requires that demo and federal data cannot mix.
        ForeignKeyConstraint(
            ["dataset_id", "assertion_id"],
            ["assertions.dataset_id", "assertions.id"],
            name="fk_publication_findings_assertion",
        ),
        CheckConstraint("length(detail) > 0", name="a_finding_states_what_it_found"),
        CheckConstraint("first_seen_revision >= 1", name="first_seen_is_a_real_revision"),
        CheckConstraint(
            "last_seen_revision >= first_seen_revision", name="last_seen_is_not_before_first_seen"
        ),
        # The queue is read by age and by kind, which is how a reviewer actually approaches it.
        Index("ix_publication_findings_queue", "dataset_id", "kind", "first_seen_revision"),
        Index("ix_publication_findings_assertion", "dataset_id", "assertion_id"),
    )
