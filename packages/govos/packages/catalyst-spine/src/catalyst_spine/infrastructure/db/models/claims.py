"""Claims — SPEC §10.1's second record group.

`evidence_records`, `assertions`, their link table, `interpretation_runs`,
`review_decisions`, and the conflict records SPEC §5.5 requires.

THE MOST IMPORTANT THING IN THIS FILE IS AN ABSENCE. There is no exclusion constraint
on `assertions`, and there is no `assessment` column on it. Both are deliberate and
both are load-bearing:

- SPEC §10.1: "Apply occupancy exclusivity to eligible **published institutional
  tenures** under seat/capacity policy; **do not reject storage of conflicting
  candidate assertions**." A constraint here would reject the write; the spine must
  store the conflicting candidate and surface a conflict (§5.5). The exclusion lives
  on `published_tenures` in `meaning.py`, and only there.
- SPEC §5.4: "Assessment is derived from append-only decisions plus explicit conflict
  handling." A writable `assessment` column would let a submitter accept its own claim
  by adding a field to its payload, which §5.4 forbids in those words. Assessment is
  computed from `review_decisions` and `conflicts`; a test asserts the column does not
  exist, because adding one would be the natural "optimisation".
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from catalyst_spine.domain.enums import (
    ActorKind,
    ClaimKind,
    ConflictKind,
    DecisionKind,
    EndOpenness,
    Predicate,
    ProductionMethod,
    PublicationMode,
    SourceKind,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.infrastructure.db.base import Base, JsonArray, JsonObject
from catalyst_spine.infrastructure.db.constraints import (
    enum_check,
    recorded_position_check,
)

#: `domain.temporal.MAX_QUERYABLE_DATE`, as a SQL literal. Kept in step by a test
#: rather than imported, because a CHECK constraint's text is frozen into a migration
#: at the moment it is generated — importing the constant would make the DDL silently
#: depend on a Python value that a later edit could change without a migration.
MAX_QUERYABLE_DATE_SQL = "DATE '2200-01-01'"


def _temporal_columns_check(table: str) -> tuple[CheckConstraint, ...]:
    """The temporal CHECKs, shared by `assertions` and `fact_versions`.

    SPEC §6.1 admits three forms and these constraints admit exactly three shapes.
    Without them a row could claim `temporal_kind = 'observed_on'` while carrying an
    interval, and every reader would have to decide which field to believe.

    The `dated_interval` openness biconditionals are ADR-0009's CHECK, verbatim in
    intent: `end_openness` is set exactly when `valid_to` is absent. An absent end
    without a reason is the collapsed nullable field the discriminator exists to
    prevent; a reason alongside a known date is a contradiction.
    """
    return (
        CheckConstraint(
            f"""
            CASE temporal_kind
              WHEN '{TemporalKind.DATED_INTERVAL.value}' THEN
                   observed_on IS NULL
               AND (valid_to IS NULL) = (end_openness IS NOT NULL)
               AND (valid_from IS NULL) = (start_openness IS NOT NULL)
              WHEN '{TemporalKind.OBSERVED_ON.value}' THEN
                   observed_on IS NOT NULL
               AND valid_from IS NULL AND valid_to IS NULL
               AND end_openness IS NULL AND start_openness IS NULL
              WHEN '{TemporalKind.UNKNOWN.value}' THEN
                   observed_on IS NULL
               AND valid_from IS NULL AND valid_to IS NULL
               AND end_openness IS NULL AND start_openness IS NULL
              ELSE false
            END
            """,
            name=f"{table}_temporal_shape_matches_its_kind",
        ),
        # STRICTLY greater, matching SQL:2011. Its editors: "the period end time must be
        # greater than its period start time; in fact, declaring a period definition in a
        # table implies a table constraint that enforces this property" (Kulkarni & Michels,
        # SIGMOD Record 41(3)). This was `>=`, which admitted the EMPTY interval `[d, d)` —
        # a fact that held at no moment, which is not a representable institutional state.
        # `domain/temporal.py` refuses it too, so both halves now agree.
        CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from",
            name=f"{table}_end_after_start",
        ),
        # ADR-0009's open-interval trap, closed at the storage layer. An open end is
        # `valid_to IS NULL` plus an `end_openness`, NEVER a far-future date — a
        # sentinel makes `daterange(x, sentinel) @> DATE '9999-12-31'` and every
        # containment query derived from it silently answer "current".
        CheckConstraint(
            f"""
            (valid_from IS NULL OR valid_from < {MAX_QUERYABLE_DATE_SQL})
            AND (valid_to IS NULL OR valid_to < {MAX_QUERYABLE_DATE_SQL})
            AND (observed_on IS NULL OR observed_on < {MAX_QUERYABLE_DATE_SQL})
            """,
            name=f"{table}_no_sentinel_dates",
        ),
    )


class EvidenceRecord(Base):
    """What a source says, and where it was retrieved from. SPEC §5.1.

    Compact provenance only: "Full source artifacts remain in the ingestion/research
    store or local fixtures." `artifact_ref` points into the stone layer
    (`eco://sha256/<hex>`, ADR-0013) and the spine stores it WITHOUT resolving it —
    resolution is an optional verification capability that degrades to "source
    artifact not available", which is what keeps the spine runnable with no object
    store (SPEC §1).

    `source_url` is an UPSTREAM locator and is allowed here. ADR-0005's prohibition is
    on persisting a URL DERIVED FROM OUR OWN URN — that is the one which, once stored,
    becomes an identifier again and brings the domain commitment back. Where a source
    document lives is evidence provenance and SPEC §5.1 lists it explicitly.

    The four date fields are separate because SPEC §5.1 requires it: "Retain
    observation/publication/update/effective dates separately. A URL is not an
    immutable snapshot." Collapsing them is how a page's edit date becomes an
    institutional effective date.
    """

    __tablename__ = "evidence_records"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_system_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_kind: Mapped[str] = mapped_column(Text, nullable=False)

    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    content_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    locator: Mapped[JsonObject | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "source_system_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_evidence_records_source_system",
        ),
        enum_check("evidence_records", "source_kind", SourceKind),
        # SPEC §10.1: "unique source-record versions". NULLS NOT DISTINCT (PG 15+) is
        # required: `source_version` is nullable for sources that have no version
        # concept, and under the default NULLS DISTINCT the same unversioned record
        # could be inserted unboundedly many times without conflict — which is exactly
        # the duplicate-observation case SPEC §9.1 says not to create from retries.
        UniqueConstraint(
            "dataset_id",
            "source_system_id",
            "source_record_id",
            "source_version",
            name="uq_evidence_records_source_record_version",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'",
            name="content_sha256_is_lowercase_hex",
        ),
        # ADR-0013's stone addressing. A bare path or an https URL here would make the
        # artifact's identity depend on where it currently happens to live.
        CheckConstraint(
            "artifact_ref IS NULL OR starts_with(artifact_ref, 'eco://sha256/')",
            name="artifact_ref_is_content_addressed",
        ),
        Index("ix_evidence_records_retrieved_at", "dataset_id", "retrieved_at"),
    )


class InterpretationRun(Base):
    """An immutable record of a completed external interpretation. SPEC §5.3.

    Stored so that replay does not depend on a changing model or prompt: "A graph
    rebuild **does not call an LLM**. New interpretation runs create new
    claims/versions."

    `confidence_assessments` is nullable and stays that way. SPEC §5.3: "Confidence
    may be absent or explicitly uncalibrated; never manufacture a numerical
    probability." There is deliberately no `confidence float` column, because a column
    with a NOT NULL default invites a fabricated number.
    """

    __tablename__ = "interpretation_runs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    producer_id: Mapped[str] = mapped_column(Text, nullable=False)
    producer_kind: Mapped[str] = mapped_column(Text, nullable=False)

    input_evidence_versions: Mapped[JsonArray] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    input_spine_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    configuration_version: Mapped[str] = mapped_column(Text, nullable=False)
    ontology_version: Mapped[str] = mapped_column(Text, nullable=False)

    model_or_extractor_id: Mapped[str] = mapped_column(Text, nullable=False)
    model_revision: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_or_extractor_version: Mapped[str] = mapped_column(Text, nullable=False)
    parameters_digest: Mapped[str | None] = mapped_column(Text, nullable=True)

    declared_assumptions: Mapped[JsonArray] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    confidence_assessments: Mapped[JsonObject | None] = mapped_column(JSONB, nullable=True)
    calibration_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_artifact_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_ref: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_interpretation_runs_dataset"
        ),
    )


class Assertion(Base):
    """An immutable claim. SPEC §5.2.

    FOUR INDEPENDENT DIMENSIONS, not a trust score. SPEC §5.2: "Use separate
    dimensions, not `verified: true/false`." Three of them are columns here;
    `assessment` is NOT, because it is derived (see the module docstring), and
    `publication_mode` lives on `review_decisions` because policy determines it rather
    than the submitter.

    The independence matters because the interesting cases are off-diagonal: "An
    LLM-extracted explicit statement can be institutionally publishable. A
    human-entered unsupported claim may remain review-only." A single score cannot
    express either.
    """

    __tablename__ = "assertions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)

    subject_id: Mapped[str] = mapped_column(Text, nullable=False)
    predicate: Mapped[str] = mapped_column(Text, nullable=False)

    #: Exactly one of these two is set — SPEC §5.2's "discriminated typed union for
    #: entity-valued versus literal-valued claims", enforced by CHECK below.
    object_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    literal_value: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: SPEC §4: "Qualifiers include `scope`, `capacity`, `condition`, and relevant
    #: authority references." JSONB because the keys vary per predicate; the ALLOWED
    #: keys and their closed value vocabularies live in the predicate registry, and
    #: SPEC §10.1 is explicit that JSONB is "not a substitute for referential
    #: integrity" — which is why subject, object and evidence are real foreign keys.
    qualifiers: Mapped[JsonObject] = mapped_column(JSONB, nullable=False, server_default="{}")

    temporal_kind: Mapped[str] = mapped_column(Text, nullable=False)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_openness: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_openness: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    asserted_by: Mapped[str] = mapped_column(Text, nullable=False)
    production_method: Mapped[str] = mapped_column(Text, nullable=False)
    claim_kind: Mapped[str] = mapped_column(Text, nullable=False)
    interpretation_run_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("interpretation_runs.id"), nullable=True
    )
    supersedes_assertion_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("assertions.id"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "subject_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_assertions_subject",
        ),
        ForeignKeyConstraint(
            ["dataset_id", "object_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_assertions_object",
        ),
        enum_check("assertions", "predicate", Predicate),
        enum_check("assertions", "temporal_kind", TemporalKind),
        enum_check("assertions", "production_method", ProductionMethod),
        enum_check("assertions", "claim_kind", ClaimKind),
        enum_check("assertions", "end_openness", EndOpenness, nullable=True),
        enum_check("assertions", "start_openness", StartOpenness, nullable=True),
        # POSTGRES_PROJECTION.md §2: "exactly one of object_id / typed_literal_value".
        # `!=` on two boolean expressions is XOR. Note this also rejects BOTH being
        # set, which is the case a naive "at least one" check would allow and which
        # would leave readers choosing which to believe.
        CheckConstraint(
            "(object_id IS NULL) != (literal_value IS NULL)",
            name="exactly_one_of_object_or_literal",
        ),
        # The one literal vocabulary this schema closes. See
        # `constraints.recorded_position_check` for why it is scoped to one predicate.
        recorded_position_check("assertions"),
        *_temporal_columns_check("assertions"),
        CheckConstraint(
            "supersedes_assertion_id IS NULL OR supersedes_assertion_id <> id",
            name="an_assertion_does_not_supersede_itself",
        ),
        # The target of `publication_findings`' composite FK. `(dataset_id, id)` is trivially
        # unique because `id` is the primary key, so this costs an index and buys the guarantee
        # that a finding cannot name an assertion from another dataset — the same trick
        # `uq_review_decisions_id_assertion` already uses one table over.
        UniqueConstraint("dataset_id", "id", name="uq_assertions_dataset_id"),
        Index("ix_assertions_subject", "dataset_id", "subject_id", "predicate"),
        Index("ix_assertions_object", "dataset_id", "object_id", "predicate"),
    )


class AssertionEvidence(Base):
    """Assertion ↔ evidence. A real link table, not a JSONB array of ids.

    SPEC §10.1: "JSONB is not a substitute for referential integrity." An evidence id
    in an array can dangle; this one cannot, and SPEC §5.5's requirement that "source
    lineage and assumptions survive every propagation step" depends on that.
    """

    __tablename__ = "assertion_evidence"

    assertion_id: Mapped[str] = mapped_column(
        Text, ForeignKey("assertions.id", ondelete="CASCADE"), primary_key=True
    )
    evidence_id: Mapped[str] = mapped_column(
        Text, ForeignKey("evidence_records.id"), primary_key=True
    )
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("ix_assertion_evidence_evidence", "evidence_id"),)


class ReviewDecision(Base):
    """What policy or a human decided. SPEC §5.4. Append-only.

    The CHECK on machine acceptance is SPEC §5.4 made structural: "Machine acceptance
    requires a registered policy-service identity, policy/version, and recorded
    checks." A `policy_service` decision without all three is refused by the database,
    so the privilege cannot be claimed by an actor that merely says it is a policy
    service — which is the §5.4 attack: "A submitter cannot assign itself privileged
    acceptance by adding a field to its payload."
    """

    __tablename__ = "review_decisions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    assertion_id: Mapped[str] = mapped_column(Text, ForeignKey("assertions.id"), nullable=False)

    decision: Mapped[str] = mapped_column(Text, nullable=False)
    decision_actor_id: Mapped[str] = mapped_column(Text, nullable=False)
    actor_kind: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)

    supersedes_decision_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("review_decisions.id"), nullable=True
    )
    policy_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    checks: Mapped[JsonArray] = mapped_column(JSONB, nullable=False, server_default="[]")

    #: NULLABLE, and set exactly when the decision is an `accept`. It was NOT NULL, which
    #: forced a `supersede` closing a tenure to stamp an affirmative publication grant it
    #: does not make — so a reducer reading "the mode on the latest decision" would either
    #: publish a fact the decision had just ended, or drop a thirty-year sourced tenure from
    #: the institutional view. `PublicationMode` has no non-publishing member, and adding one
    #: would mean inventing a vocabulary entry to paper over a nullability bug.
    publication_mode: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        enum_check("review_decisions", "decision", DecisionKind),
        enum_check("review_decisions", "actor_kind", ActorKind),
        enum_check("review_decisions", "publication_mode", PublicationMode, nullable=True),
        CheckConstraint(
            f"(decision = '{DecisionKind.ACCEPT.value}') = (publication_mode IS NOT NULL)",
            name="only_an_accept_grants_a_publication_mode",
        ),
        CheckConstraint(
            f"""
            actor_kind <> '{ActorKind.POLICY_SERVICE.value}'
            OR (policy_id IS NOT NULL
                AND policy_version IS NOT NULL
                AND jsonb_array_length(checks) > 0)
            """,
            name="machine_acceptance_needs_policy_and_checks",
        ),
        CheckConstraint("length(reason) > 0", name="a_decision_states_its_reason"),
        CheckConstraint(
            "supersedes_decision_id IS NULL OR supersedes_decision_id <> id",
            name="a_decision_does_not_supersede_itself",
        ),
        # A decision may only supersede one on the SAME assertion, enforced by widening the
        # foreign key rather than by a trigger. Previously the FK targeted `id` alone, so a
        # decision on assertion A could supersede a decision on assertion B — and B's
        # reduction, which queries by `assertion_id`, would never see the override. The
        # standing set would silently include a decision someone had already reversed.
        #
        # `(id, assertion_id)` is trivially unique because `id` is the primary key, so the
        # extra UNIQUE costs an index and buys a referential guarantee.
        UniqueConstraint("id", "assertion_id", name="uq_review_decisions_id_assertion"),
        ForeignKeyConstraint(
            ["supersedes_decision_id", "assertion_id"],
            ["review_decisions.id", "review_decisions.assertion_id"],
            name="fk_review_decisions_supersedes_same_assertion",
        ),
        Index("ix_review_decisions_assertion", "dataset_id", "assertion_id", "recorded_at"),
    )


class Conflict(Base):
    """Incompatible claims, kept with their evidence. SPEC §5.5.

    "Keep incompatible claims with their evidence. Do not select the last-fetched
    webpage, a model's preferred answer, or an arbitrary score as an undocumented
    conflict resolution rule."

    This table is why `assertions` carries no exclusion constraint. A second
    substantive occupant of a cardinality-1 seat produces a row here plus two stored
    assertions — not a rejected write. Resolution requires an explicit policy or an
    authorised decision, and `resolution_decision_id` records which.
    """

    __tablename__ = "conflicts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    conflict_kind: Mapped[str] = mapped_column(Text, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    detected_at_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    detail: Mapped[JsonObject] = mapped_column(JSONB, nullable=False, server_default="{}")

    #: Null while unresolved. Resolution is a DECISION with an actor and a rationale,
    #: never a rule that silently picks a winner.
    resolution_decision_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("review_decisions.id"), nullable=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_conflicts_dataset"
        ),
        enum_check("conflicts", "conflict_kind", ConflictKind),
        Index(
            "ix_conflicts_unresolved",
            "dataset_id",
            postgresql_where=text("resolution_decision_id IS NULL"),
        ),
    )


class ConflictMember(Base):
    """Which assertions are in conflict. Two or more rows per conflict."""

    __tablename__ = "conflict_members"

    conflict_id: Mapped[str] = mapped_column(
        Text, ForeignKey("conflicts.id", ondelete="CASCADE"), primary_key=True
    )
    assertion_id: Mapped[str] = mapped_column(Text, ForeignKey("assertions.id"), primary_key=True)

    __table_args__ = (Index("ix_conflict_members_assertion", "assertion_id"),)
