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
    Predicate,
    PublicationMode,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.infrastructure.db.base import Base, JsonObject
from catalyst_spine.infrastructure.db.constraints import enum_check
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

    publication_mode: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)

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
        enum_check("fact_versions", "publication_mode", PublicationMode),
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
        Index("ix_derivations_fact", "dataset_id", "fact_id", "eligible"),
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
        ExcludeConstraint(
            ("dataset_id", "="),
            ("seat_id", "="),
            ("tenure", "&&"),
            name="no_two_substantive_occupants_of_a_singular_seat",
            where=text(f"capacity = '{Capacity.SUBSTANTIVE.value}' AND exclusivity_enforced"),
            using="gist",
        ),
        Index("ix_published_tenures_seat", "dataset_id", "seat_id"),
        Index("ix_published_tenures_person", "dataset_id", "person_id"),
    )
