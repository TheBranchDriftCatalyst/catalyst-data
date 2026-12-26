"""Identity — SPEC §10.1's first record group.

`dataset_state`, `entities`, the constrained `seats` extension, aliases, external
identifiers.

POSTGRES_PROJECTION.md §2: "Type-specific seat metadata can be a constrained
extension of the entity table." Constrained is the operative word — `seats` carries a
redundant `entity_type` column pinned to `'seat'` and a three-column foreign key, so
the database itself refuses to attach seat metadata to an organisation row. Without
that, "the extension row's parent is a Seat" would be a convention, and the
cardinality fields would silently apply to something that has no occupants.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from catalyst_spine.domain.enums import (
    CardinalityOpenness,
    EntityType,
    LifecycleStatus,
    SelectionMethod,
)
from catalyst_spine.domain.identifiers import PREFIX
from catalyst_spine.infrastructure.db.base import Base, JsonObject
from catalyst_spine.infrastructure.db.constraints import enum_check

#: Number of `:`-separated segments in a gov-os URN.
#: urn : catalyst : gov-os : <type> : <scope> : <slug>
_URN_SEGMENTS = 6


class DatasetState(Base):
    """The serialization point for every authoritative write.

    SPEC §9.2: "P0 serializes authoritative writes per dataset using
    `SELECT ... FOR UPDATE` on `dataset_state`." One row per deployment, and the
    revision counter lives IN that locked row rather than in a sequence — SPEC §9.2
    again: "Use a revision counter in the locked dataset row, not an independently
    allocated sequence as a promise of commit order." A sequence hands out numbers
    before commit, so gaps and reordering are both possible and neither is detectable
    afterwards.

    `dataset_epoch` identifies the database's history lineage. POSTGRES_PROJECTION.md
    §2: "A fresh database gets a new epoch... do not compare revisions from unrelated
    epochs as though they were a single timeline." This is what stops a restored
    backup's revision 40 being read as newer than a live revision 50.
    """

    __tablename__ = "dataset_state"

    dataset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_epoch: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)

    #: Committed authoritative revision. Allocated under the row lock, and only when
    #: state actually changed (SPEC §9.2 step 5).
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    #: Changes only when control configuration changes, so an ontology activation does
    #: not look like a domain mutation to the change feed.
    configuration_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    #: SPEC §3.4: "the active version is part of each run/projection contract."
    active_definition_versions: Mapped[JsonObject] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    configuration_digest: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    #: SPEC §9.4: "The projection target is also durable in
    #: `dataset_state.desired_projection_revision`; polling is sufficient for P0."
    desired_projection_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("revision >= 0", name="revision_non_negative"),
        CheckConstraint(
            "desired_projection_revision <= revision",
            name="projection_target_not_ahead_of_committed",
        ),
    )


class Entity(Base):
    """Every persistent domain entity. SPEC §3.1's common field set.

    The `id` is an application-owned URN (ADR-0005) and is immutable. Two CHECKs make
    the identifier's structure a database fact rather than an application habit:

    - the id's type segment must EQUAL `entity_type`, so a Seat URN cannot be stored
      in a row typed `organization`. Without it, the type and the identifier could
      disagree and every query that trusts one of them would be wrong about the other.
    - the id must have exactly six segments, which also makes it impossible to store
      a URL here: `parse()` refuses locators on read, and this refuses them on write.

    `starts_with()` rather than `LIKE`: three `EntityType` values contain an
    underscore (`institutional_scope`, `proceeding_item`, `source_system`), and `_` is
    a LIKE wildcard matching any single character. A `LIKE` formulation would quietly
    accept `institutionalXscope`.
    """

    __tablename__ = "entities"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(
        Text, ForeignKey("dataset_state.dataset_id"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_name: Mapped[str] = mapped_column(Text, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        enum_check("entities", "entity_type", EntityType),
        enum_check("entities", "lifecycle_status", LifecycleStatus),
        # The composite-FK target every claim and fact row points at.
        UniqueConstraint("dataset_id", "id", name="uq_entities_dataset_id_id"),
        # The three-column target the `seats` extension points at, which is what makes
        # "this extension row's parent is a Seat" enforceable rather than assumed.
        UniqueConstraint(
            "dataset_id", "id", "entity_type", name="uq_entities_dataset_id_id_entity_type"
        ),
        CheckConstraint(
            f"starts_with(id, '{PREFIX}' || entity_type || ':')",
            name="id_is_a_urn_whose_type_segment_matches",
        ),
        CheckConstraint(
            f"array_length(string_to_array(id, ':'), 1) = {_URN_SEGMENTS}",
            name="id_has_exactly_six_segments",
        ),
        CheckConstraint("length(canonical_name) > 0", name="canonical_name_not_blank"),
        Index("ix_entities_dataset_id_entity_type", "dataset_id", "entity_type"),
    )


class Seat(Base):
    """Seat-specific metadata. A constrained extension of `entities`, not a subtype.

    ADR-0016 §3's reviewed, explicit seat/capacity policy, which SPEC §3.3 reserved
    space for: "Support seat-level cardinality policies rather than a graph-wide
    one-person-per-organization rule."

    `cardinality_openness` is THREE-valued and the middle value is the whole point.
    "Eight Associate Justices, per a statute we have not retrieved" and "we have no
    idea how many" are different states: the first supports eight published occupants
    with a recorded gap in the citation, the second supports none and must say so
    rather than defaulting to 1 and throwing a conflict on a commission's second
    member. The CHECK tying `cardinality_basis` to `fixed` is what keeps the
    distinction honest — `fixed` is unavailable without a retrieved instrument.
    """

    __tablename__ = "seats"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)

    #: Redundant by design, pinned to 'seat', and part of the foreign key. This is the
    #: column that makes the extension CONSTRAINED: the database refuses to attach seat
    #: metadata to an organisation row, rather than trusting the writer.
    entity_type: Mapped[str] = mapped_column(Text, nullable=False, server_default="seat")

    cardinality: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    cardinality_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    cardinality_openness: Mapped[str] = mapped_column(Text, nullable=False)
    selection_method: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "id", "entity_type"],
            ["entities.dataset_id", "entities.id", "entities.entity_type"],
            name="fk_seats_parent_is_an_entity_typed_seat",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"entity_type = '{EntityType.SEAT.value}'", name="parent_is_a_seat"),
        enum_check("seats", "cardinality_openness", CardinalityOpenness),
        enum_check("seats", "selection_method", SelectionMethod),
        # "Do not manufacture numbered positions for a collective body" (SPEC §3.3) is
        # about IDENTITY, not about count; a seat still holds at least one person.
        CheckConstraint("cardinality >= 1", name="cardinality_at_least_one"),
        # ADR-0016 §3: `fixed` means "N is fixed AND the authority fixing it has been
        # retrieved". The biconditional is what stops `fixed` being claimed without the
        # instrument, which is exactly the state `fixed_basis_unretrieved` exists for.
        CheckConstraint(
            f"(cardinality_openness = '{CardinalityOpenness.FIXED.value}')"
            " = (cardinality_basis IS NOT NULL)",
            name="fixed_cardinality_requires_a_retrieved_basis",
        ),
    )


class EntityAlias(Base):
    """Alternative names. SPEC §3.1's `aliases[]`, normalised into rows.

    A row rather than an array column so an alias can be indexed and, later, carry its
    own provenance. SPEC §3.1: "Renaming an organization does not automatically create
    a new organization" — an alias records the other name without implying either a
    rename or a successor, both of which need an explicit sourced decision.
    """

    __tablename__ = "entity_aliases"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    alias: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "entity_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_entity_aliases_entity",
            ondelete="CASCADE",
        ),
        UniqueConstraint("dataset_id", "entity_id", "alias", name="uq_entity_aliases_alias"),
        CheckConstraint("length(alias) > 0", name="alias_not_blank"),
    )


class ExternalIdentifier(Base):
    """Namespaced external keys. SPEC §3.1: `(source_system, namespace, value)`.

    The uniqueness here is PARTIAL, and that is the spec's nuance rather than a
    shortcut:

        "Only enforce one-to-one mappings when the identifier actually identifies a
        single entity; source locators and process ordinals may identify records
        rather than people." — SPEC §3.1

    A bioguide ID identifies a person. A Congress.gov action ordinal identifies a row
    in a response. Making both unique-per-entity would reject legitimate data; making
    neither unique would let two people share a bioguide ID. So `identifies_entity`
    records which kind it is, and the unique index applies only to the first.

    ADR-0014's finding is the concrete case: `rank` in the Clerk's committee feed is a
    SOURCE LOCATOR, not a fact about the member — "Ranking Member" appears zero times
    in the source and is synthesised upstream from `rank == 1`.

    SPEC §3.1'S TRIPLE IS NOT ENOUGH ON ITS OWN, AND THAT COST A PERSON URN
    ──────────────────────────────────────────────────────────────────────

    `uq_external_identifiers_identifying` keys on the full triple, `source_system_id`
    included. So two source systems may each own `('lis', 'S123')` pointing at DIFFERENT
    entities and the database is content: that is the triple working exactly as specified.
    What the triple cannot express is that a bioguide id or a Senate LIS id means the SAME
    PERSON whoever published it. A Senate adapter keyed on `lis` therefore missed the
    `congress-legislators` row for the same senator, minted a second person URN, and
    nothing objected — no constraint violation, no conflict row, and both URNs already
    hashed into `fact_id`s.

    `cross_source_resolvable` is the declared answer to that second question, and
    `uq_external_identifiers_cross_source` is the triple NARROWED TO A PAIR for the
    namespaces that earn it: one entity per `(dataset_id, namespace, value)` where the key
    both identifies an entity and is declared resolvable across sources. Two sources
    agreeing about one senator now resolve to one entity; two sources DISAGREEING — the same
    LIS id on two different people — now raise a unique violation naming this index, which
    is the loud failure the silent duplicate was hiding.

    NULLABLE, AND NULL MEANS "NEVER DECLARED" — not `False`. Rows written before this
    column existed carry no declaration, and there is no way to recover what their adapter
    would have said; stamping `False` on them would read as a withholding DECISION that
    nobody made, and stamping `True` would fabricate a merge key. `NULL` is not `TRUE`, so
    a legacy row is excluded from both the index and the cross-source lookup — the same
    conservative behaviour `False` would give — while staying DISTINGUISHABLE from it in a
    query. Unlike `fact_versions`, this table is mutable current state, so an operator who
    establishes what a legacy row claims can declare it later; `c3e81f40a9b7`'s refusal to
    guess applies, its emptiness assertion does not.

    There is deliberately NO server default. `identifies_entity` has one, `true`, which
    points the permissive way; a writer that forgets this column lands on `NULL` instead —
    undeclared, uncovered, and visible as such.
    """

    __tablename__ = "external_identifiers"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_system_id: Mapped[str] = mapped_column(Text, nullable=False)
    namespace: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)

    #: True when this key identifies the ENTITY (a bioguide ID). False when it
    #: identifies a RECORD in a source (an action ordinal, a response row).
    identifies_entity: Mapped[bool] = mapped_column(nullable=False, server_default="true")

    #: True when value-equality implies entity-identity ACROSS source systems (a bioguide
    #: id, a Senate LIS id). False when it only does so within the publishing source. NULL
    #: when no adapter ever declared — see the class docstring; NULL is not TRUE, so an
    #: undeclared row is covered by neither the narrower index nor the cross-source lookup.
    cross_source_resolvable: Mapped[bool | None] = mapped_column(nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "entity_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_external_identifiers_entity",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dataset_id", "source_system_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_external_identifiers_source_system",
        ),
        # The partial unique index: one entity per (source, namespace, value), but ONLY
        # where the key is claimed to identify an entity.
        Index(
            "uq_external_identifiers_identifying",
            "dataset_id",
            "source_system_id",
            "namespace",
            "value",
            unique=True,
            postgresql_where=text("identifies_entity"),
        ),
        # The NARROWER one: the triple above minus `source_system_id`, for the namespaces an
        # adapter declares resolvable across sources. This is what makes a genuine collision
        # — two different entities claiming one bioguide or one LIS id — a refused write
        # rather than a second immutable person URN nobody notices.
        #
        # `cross_source_resolvable` is nullable and the predicate reads it as a boolean, so
        # an undeclared (NULL) row is OUTSIDE the index. That is the intended reading of
        # "never declared": an undeclared key claims no cross-source authority and so cannot
        # collide with one.
        Index(
            "uq_external_identifiers_cross_source",
            "dataset_id",
            "namespace",
            "value",
            unique=True,
            postgresql_where=text("identifies_entity AND cross_source_resolvable"),
        ),
        Index("ix_external_identifiers_entity", "dataset_id", "entity_id"),
        # A key that identifies a RECORD cannot identify the same ENTITY across sources, so
        # the combination is refused rather than merely unindexed. Written as
        # `IS NOT TRUE` so a NULL (undeclared) row passes without the predicate going NULL.
        CheckConstraint(
            "cross_source_resolvable IS NOT TRUE OR identifies_entity",
            name="a_cross_source_key_identifies",
        ),
    )
