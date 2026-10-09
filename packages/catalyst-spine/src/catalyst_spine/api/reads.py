"""Canonical reads: the SQL against PostgreSQL, and the pure mapping into the schemas.

**POSTGRESQL ONLY, NEVER NEO4J.** ADR-0001 makes PostgreSQL authoritative and the graph a
disposable projection, so everything the institutional map asserts is read here. The graph
slice is a separate endpoint that does not exist yet, and reading it for these answers would
make a seat's occupancy depend on projector lag.

# THE FILE IS SPLIT IN TWO, AND THE SPLIT IS THE POINT

    ROWS + PORT (below)      what the database holds, as frozen value types
    MAPPING   (further down) the pure functions that turn rows into responses

The mapping functions take no connection, no clock and no settings. That is what makes the
load-bearing distinction — *sourced-vacant versus unknown* — testable with no database at
all, which is where a test for it will actually be written and kept. `PostgresReads` is the
only thing that needs a container, and it is deliberately thin: every `SELECT` here is a
projection of columns with a `WHERE`, so a bug in it shows up as a missing row rather than as
a wrong institutional claim.

# WHAT "PUBLISHED" MEANS IN EVERY QUERY BELOW

A fact is published iff a `published_facts` pointer row names a `fact_versions` row. That is
not a convenience: withdrawal DELETES the pointer rather than repointing it, precisely so a
reader that forgets a filter WITHHOLDS instead of asserting a withdrawn institutional fact
(`models/meaning.py::FactVersion.withdrawn`). `NOT withdrawn` is nonetheless written out in
each query as defence in depth, because the cost of the redundant predicate is nothing and
the cost of relying on the pointer alone is a drawn edge that was retracted.

Only `publication_mode = 'institutional'` is served. P0 ships the institutional view only
(SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it institutional
fact"), and an exploratory or review-only fact rendered on the institutional map would be the
exact confusion `PublicationMode` exists to prevent. The other modes are REFUSED with an
explicit unsupported-mode error rather than silently answered with institutional results,
which is what SPEC §13.3 requires.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Final, Protocol

from sqlalchemy import Connection, Select, func, select
from sqlalchemy.sql.elements import ColumnElement

from catalyst_spine.api import schemas
from catalyst_spine.domain import fact_identity
from catalyst_spine.domain.enums import (
    Capacity,
    CardinalityOpenness,
    EndOpenness,
    EntityType,
    ExclusivityState,
    Freshness,
    LifecycleStatus,
    OccupancyStatus,
    Predicate,
    PublicationMode,
    SelectionMethod,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.domain.identifiers import PREFIX as URN_PREFIX
from catalyst_spine.domain.temporal import (
    Containment,
    DatedInterval,
    Observation,
    TemporalError,
    UnknownTime,
)
from catalyst_spine.infrastructure.db.models import (
    Assertion,
    AssertionEvidence,
    DatasetState,
    Derivation,
    DerivationPremise,
    DomainEvent,
    Entity,
    EntityAlias,
    EvidenceRecord,
    FactVersion,
    ProjectionCheckpoint,
    PublicationFinding,
    PublishedFact,
    RuleRegistry,
    Seat,
)

#: The default and the ceiling for `limit`. A ceiling exists because an unbounded page is how
#: a read becomes an outage on a dataset nobody has sized yet (SPEC §17.3 caps the graph
#: slice for the same reason).
DEFAULT_LIMIT = 50
MAX_LIMIT = 200

#: No staleness policy is configured in P0, so the only honest `Freshness` is `not_checked`.
#: SPEC §6.2 returns freshness SEPARATELY from occupancy — "stale data does not prove
#: removal" — and reporting `fresh` because nothing has been checked would be the inversion
#: of that sentence. Stated once, here, so no handler invents a different answer.
FRESHNESS = Freshness.NOT_CHECKED
FRESHNESS_NOTE = (
    "not_checked: no staleness policy is configured in P0, so no evidence record has been "
    "assessed for age. This is the absence of a check, not a finding of freshness "
    "(SPEC §6.2)."
)


# ──────────────────────────────────────────────────────────────────────────────
# Rows — what the database holds
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class DatasetHeader:
    """The `dataset_state` row. Absent when the database has never been seeded."""

    dataset_id: str
    dataset_epoch: str
    authoritative_revision: int

    #: `configuration_digest` is a STATE FINGERPRINT, not a revision, and
    #: `configuration_revision` "changes only when control configuration changes, so an
    #: ontology activation does not look like a domain mutation to the change feed".
    #: Both carry the column's own server default — `""` and `0` — which the mapping reads
    #: as "nothing has been digested yet" rather than serving an empty string as a digest.
    #: Defaulted here so every existing construction of this row keeps compiling; a header
    #: built without them reports the fingerprint as unavailable, which is accurate.
    configuration_digest: str = ""
    configuration_revision: int = 0


@dataclass(frozen=True, slots=True)
class SeatRow:
    """`entities` joined to its constrained `seats` extension."""

    seat_id: str
    canonical_name: str
    lifecycle_status: str
    cardinality: int
    cardinality_basis: str | None
    cardinality_openness: str
    selection_method: str


@dataclass(frozen=True, slots=True)
class TenureFactRow:
    """One published `OCCUPIES` fact: person → seat, over an interval."""

    fact_id: str
    publication_id: str
    publication_mode: str
    revision: int
    seat_id: str
    seat_name: str
    person_id: str
    person_name: str
    capacity: str | None
    temporal_kind: str
    valid_from: date | None
    valid_to: date | None
    end_openness: str | None
    start_openness: str | None
    exclusivity_state: str
    exclusivity_note: str | None


@dataclass(frozen=True, slots=True)
class ObservationFactRow:
    """One published `REPORTED_OCCUPANT` fact: a dated snapshot, never a tenure."""

    fact_id: str
    publication_id: str
    publication_mode: str
    seat_id: str
    person_id: str
    person_name: str
    observed_on: date | None


@dataclass(frozen=True, slots=True)
class VacancyFactRow:
    """One published `VACANCY_STATUS` fact: a literal occupancy status for a seat."""

    fact_id: str
    publication_id: str
    publication_mode: str
    seat_id: str
    literal_value: str
    temporal_kind: str
    valid_from: date | None
    valid_to: date | None
    end_openness: str | None
    start_openness: str | None
    observed_on: date | None


@dataclass(frozen=True, slots=True)
class EvidenceRow:
    """One `evidence_records` row, already associated with the fact it supports."""

    fact_id: str
    evidence_id: str
    source_system_id: str
    source_kind: str
    source_url: str | None
    retrieved_at: datetime
    excerpt: str | None
    content_sha256: str | None
    artifact_ref: str | None


@dataclass(frozen=True, slots=True)
class FactEvidence:
    """The evidence query's WHOLE answer: the records, and whether the chain resolved.

    Two facts are needed to answer honestly and neither implies the other, which is why this
    is one value type rather than a list:

    - `rows` — the evidence that resolved, per fact.
    - `supported` — the facts that have at least one ELIGIBLE `derivations` row. A fact
      absent from this set has no walkable chain, so nothing is known about its evidence;
      a fact present in it with no rows has a walkable chain that reached no evidence.

    `requested` is carried so the mapping built from this is TOTAL over the facts asked
    about. Without it a caller falls back to `.get(fact_id, [])`, which is the exact
    construct that made "we did not look" and "there is none" the same value.
    """

    requested: tuple[str, ...]
    rows: tuple[EvidenceRow, ...]
    supported: frozenset[str]


@dataclass(frozen=True, slots=True)
class OrganizationRow:
    """One `entities` row of type `organization`.

    `lifecycle_status` is carried rather than filtered on, because an organization the
    spine has NOT established is still one it has heard of, and SPEC §11.2 requires such
    an entity to be inspectable. Hiding it would make the absence of an establishing
    instrument look like the absence of the committee.
    """

    organization_id: str
    canonical_name: str
    lifecycle_status: str


@dataclass(frozen=True, slots=True)
class MembershipFactRow:
    """One published `REPORTED_MEMBER_OF` fact: a dated snapshot, never a tenure."""

    fact_id: str
    publication_id: str
    publication_mode: str
    organization_id: str
    person_id: str
    person_name: str
    observed_on: date | None


@dataclass(frozen=True, slots=True)
class PersonRow:
    person_id: str
    person_name: str


@dataclass(frozen=True, slots=True)
class FindingRow:
    finding_id: str
    kind: str
    assertion_id: str
    detail: str
    first_seen_revision: int
    last_seen_revision: int


@dataclass(frozen=True, slots=True)
class ChangeEventRow:
    """One `domain_events` row. READ ONLY — the table is append-only by trigger.

    `envelope` arrives as whatever JSONB holds. It is not typed here because the column is
    not typed there, and the mapping refuses to guess: an envelope whose `data` is not the
    R4 diff's shape becomes `UnrecognisedChange` rather than a half-read payload.
    """

    event_id: str
    revision: int
    event_index: int
    event_type: str
    envelope: Mapping[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class RuleArtifactRow:
    """One `rule_registry` row. `artifact_digest` is frozen by trigger."""

    rule_id: str
    rule_version: str
    artifact_digest: str
    active: bool
    registered_at: datetime


@dataclass(frozen=True, slots=True)
class EvidenceDigestCounts:
    """How much of the evidence ledger carries a `content_sha256`.

    TWO NUMBERS, not a ratio. `content_sha256` is nullable, and "every record is digested"
    is a different state of the ledger from "most are" — a percentage loses which.
    """

    evidence_records: int
    with_content_sha256: int


@dataclass(frozen=True, slots=True)
class GraphCheckpointRow:
    """The `projection_checkpoints` row. `graph_digest` is nullable and that is meaningful.

    A checkpoint with no digest means the projector has run and recorded no fingerprint,
    which is not the same as never having run — and neither is "the graph is unchanged".
    """

    applied_revision: int
    graph_digest: str | None


# ──────────────────────────────────────────────────────────────────────────────
# The port
# ──────────────────────────────────────────────────────────────────────────────


class SpineReads(Protocol):
    """What a canonical read needs from storage.

    A Protocol rather than a concrete class so the handlers can be exercised offline
    against a stub. That is not test convenience for its own sake: the distinctions these
    endpoints exist to preserve — sourced-vacant versus unknown, evaluated versus
    unevaluated exclusivity — are properties of the MAPPING, and a test that needs a
    container to assert one of them is a test that gets skipped.
    """

    def dataset(self) -> DatasetHeader | None: ...

    def seats(self, *, after: str | None, limit: int) -> list[SeatRow]: ...

    def seat(self, seat_id: str) -> SeatRow | None: ...

    def aliases(self, entity_id: str) -> list[str]: ...

    def tenure_facts_for_seats(self, seat_ids: Sequence[str]) -> list[TenureFactRow]: ...

    def tenure_facts_for_people(self, person_ids: Sequence[str]) -> list[TenureFactRow]: ...

    def observation_facts_for_seats(self, seat_ids: Sequence[str]) -> list[ObservationFactRow]: ...

    def vacancy_facts_for_seats(self, seat_ids: Sequence[str]) -> list[VacancyFactRow]: ...

    def evidence_for_facts(self, fact_ids: Sequence[str]) -> FactEvidence: ...

    def published_officeholders(self, *, after: str | None, limit: int) -> list[PersonRow]: ...

    def organizations(self, *, after: str | None, limit: int) -> list[OrganizationRow]: ...

    def organization(self, organization_id: str) -> OrganizationRow | None: ...

    def membership_facts_for_organizations(
        self, organization_ids: Sequence[str]
    ) -> list[MembershipFactRow]: ...

    def findings(self, *, after: tuple[int, str] | None, limit: int) -> list[FindingRow]: ...

    def change_events(
        self, *, epoch: str, after: tuple[int, int] | None, limit: int
    ) -> list[ChangeEventRow]: ...

    def change_start_position(self, *, epoch: str, back: int) -> tuple[int, int] | None: ...

    def evidence_digest_counts(self) -> EvidenceDigestCounts: ...

    def rule_artifacts(self) -> list[RuleArtifactRow]: ...

    def graph_checkpoint(self, *, epoch: str) -> GraphCheckpointRow | None: ...


# ──────────────────────────────────────────────────────────────────────────────
# The PostgreSQL implementation
# ──────────────────────────────────────────────────────────────────────────────


def _capacity_column() -> ColumnElement[str | None]:
    """`fact_versions.qualifiers->>'capacity'`.

    A real column read rather than a Python-side dict lookup, so the value arrives already
    typed as text-or-null and a missing qualifier is `None` instead of a `KeyError` on the
    first fact somebody stored without it.
    """
    return func.jsonb_extract_path_text(FactVersion.qualifiers, "capacity")


#: A `select()` whose column list is not worth spelling in a type. `Select` is variadic, so
#: `Select[Any]` means "exactly one column of Any" and rejects a seven-column select; this
#: says "any number of columns", which is what these private helpers actually return.
type AnySelect = Select[*tuple[Any, ...]]


#: The `fact_versions` columns every published-fact query selects, EXPLICITLY.
#:
#: `select(FactVersion)` would be shorter and it is WRONG HERE. This class holds a Core
#: `Connection`, not an ORM `Session`, and Core execution expands a mapped class into its
#: columns — so `row[0]` is the first COLUMN rather than the entity, and every attribute read
#: off it fails or, worse, silently reads a neighbouring column. Measured: `row[0]` came back
#: as the `publication_id` string. Naming the columns makes the row shape the query's own
#: statement instead of a property of how it happens to be executed.
_FACT_COLUMNS = (
    FactVersion.fact_id,
    FactVersion.publication_id,
    FactVersion.publication_mode,
    FactVersion.revision,
    FactVersion.subject_id,
    FactVersion.object_id,
    FactVersion.literal_value,
    FactVersion.temporal_kind,
    FactVersion.valid_from,
    FactVersion.valid_to,
    FactVersion.end_openness,
    FactVersion.start_openness,
    FactVersion.observed_on,
    FactVersion.exclusivity_state,
    FactVersion.exclusivity_note,
)


class PostgresReads:
    """`SpineReads` over one PostgreSQL connection. Reads only; opens no transaction of its own.

    Every query is scoped by `dataset_id`. SPEC §17.3's isolation row requires that
    "Demo/federal PG and graph data cannot mix", and a query that forgot the scope would
    read a demo seat into a federal answer without failing anything.
    """

    def __init__(self, connection: Connection, dataset_id: str) -> None:
        self._connection = connection
        self._dataset_id = dataset_id

    # ── published-fact plumbing ───────────────────────────────────────────────

    def _published(self, predicate: Predicate) -> AnySelect:
        """The published, live, institutional versions of one predicate's facts.

        The three conditions are not interchangeable and all three are deliberate:
        the pointer join (published at all), `NOT withdrawn` (defence in depth — see the
        module docstring), and the institutional mode (P0 serves one view).
        """
        return (
            select(*_FACT_COLUMNS)
            .join(
                PublishedFact,
                (PublishedFact.publication_id == FactVersion.publication_id)
                & (PublishedFact.dataset_id == FactVersion.dataset_id)
                & (PublishedFact.fact_id == FactVersion.fact_id),
            )
            .where(
                FactVersion.dataset_id == self._dataset_id,
                FactVersion.predicate == predicate.value,
                FactVersion.withdrawn.is_(False),
                FactVersion.publication_mode == PublicationMode.INSTITUTIONAL.value,
            )
        )

    # ── dataset ───────────────────────────────────────────────────────────────

    def dataset(self) -> DatasetHeader | None:
        row = self._connection.execute(
            select(
                DatasetState.dataset_id,
                DatasetState.dataset_epoch,
                DatasetState.revision,
                DatasetState.configuration_digest,
                DatasetState.configuration_revision,
            ).where(DatasetState.dataset_id == self._dataset_id)
        ).first()
        if row is None:
            return None
        return DatasetHeader(
            dataset_id=row.dataset_id,
            dataset_epoch=row.dataset_epoch,
            authoritative_revision=row.revision,
            configuration_digest=row.configuration_digest,
            configuration_revision=row.configuration_revision,
        )

    # ── seats ─────────────────────────────────────────────────────────────────

    def _seat_select(self) -> AnySelect:
        return (
            select(
                Entity.id.label("seat_id"),
                Entity.canonical_name,
                Entity.lifecycle_status,
                Seat.cardinality,
                Seat.cardinality_basis,
                Seat.cardinality_openness,
                Seat.selection_method,
            )
            .join(Seat, (Seat.id == Entity.id) & (Seat.dataset_id == Entity.dataset_id))
            .where(Entity.dataset_id == self._dataset_id)
        )

    def seats(self, *, after: str | None, limit: int) -> list[SeatRow]:
        statement = self._seat_select()
        if after is not None:
            statement = statement.where(Entity.id > after)
        rows = self._connection.execute(statement.order_by(Entity.id).limit(limit)).all()
        return [
            SeatRow(
                seat_id=r.seat_id,
                canonical_name=r.canonical_name,
                lifecycle_status=r.lifecycle_status,
                cardinality=r.cardinality,
                cardinality_basis=r.cardinality_basis,
                cardinality_openness=r.cardinality_openness,
                selection_method=r.selection_method,
            )
            for r in rows
        ]

    def seat(self, seat_id: str) -> SeatRow | None:
        row = self._connection.execute(self._seat_select().where(Entity.id == seat_id)).first()
        if row is None:
            return None
        return SeatRow(
            seat_id=row.seat_id,
            canonical_name=row.canonical_name,
            lifecycle_status=row.lifecycle_status,
            cardinality=row.cardinality,
            cardinality_basis=row.cardinality_basis,
            cardinality_openness=row.cardinality_openness,
            selection_method=row.selection_method,
        )

    def _organization_select(self) -> AnySelect:
        return select(
            Entity.id.label("organization_id"),
            Entity.canonical_name,
            Entity.lifecycle_status,
        ).where(
            (Entity.dataset_id == self._dataset_id)
            & (Entity.entity_type == EntityType.ORGANIZATION.value)
        )

    def organizations(self, *, after: str | None, limit: int) -> list[OrganizationRow]:
        statement = self._organization_select()
        if after is not None:
            statement = statement.where(Entity.id > after)
        rows = self._connection.execute(statement.order_by(Entity.id).limit(limit)).all()
        return [
            OrganizationRow(
                organization_id=r.organization_id,
                canonical_name=r.canonical_name,
                lifecycle_status=r.lifecycle_status,
            )
            for r in rows
        ]

    def organization(self, organization_id: str) -> OrganizationRow | None:
        row = self._connection.execute(
            self._organization_select().where(Entity.id == organization_id)
        ).first()
        if row is None:
            return None
        return OrganizationRow(
            organization_id=row.organization_id,
            canonical_name=row.canonical_name,
            lifecycle_status=row.lifecycle_status,
        )

    def membership_facts_for_organizations(
        self, organization_ids: Sequence[str]
    ) -> list[MembershipFactRow]:
        if not organization_ids:
            return []
        person = Entity.__table__.alias("person")
        statement = (
            self._published(Predicate.REPORTED_MEMBER_OF)
            .add_columns(person.c.canonical_name.label("person_name"))
            .join(
                person,
                (person.c.id == FactVersion.subject_id)
                & (person.c.dataset_id == FactVersion.dataset_id),
            )
            .where(FactVersion.object_id.in_(organization_ids))
            .order_by(FactVersion.observed_on.desc().nullslast(), FactVersion.fact_id)
        )
        rows = self._connection.execute(statement).all()
        out: list[MembershipFactRow] = []
        for row in rows:
            if row.object_id is None:
                continue
            out.append(
                MembershipFactRow(
                    fact_id=row.fact_id,
                    publication_id=row.publication_id,
                    publication_mode=row.publication_mode or "",
                    organization_id=row.object_id,
                    person_id=row.subject_id,
                    person_name=row.person_name,
                    observed_on=row.observed_on,
                )
            )
        return out

    def aliases(self, entity_id: str) -> list[str]:
        rows = self._connection.execute(
            select(EntityAlias.alias)
            .where(
                EntityAlias.dataset_id == self._dataset_id,
                EntityAlias.entity_id == entity_id,
            )
            .order_by(EntityAlias.alias)
        ).all()
        return [r.alias for r in rows]

    # ── occupancy facts ───────────────────────────────────────────────────────

    def _tenure_select(self) -> AnySelect:
        person = Entity.__table__.alias("person")
        seat = Entity.__table__.alias("seat_entity")
        return (
            self._published(Predicate.OCCUPIES)
            .add_columns(
                person.c.canonical_name.label("person_name"),
                seat.c.canonical_name.label("seat_name"),
                _capacity_column().label("capacity"),
            )
            .join(
                person,
                (person.c.id == FactVersion.subject_id)
                & (person.c.dataset_id == FactVersion.dataset_id),
            )
            .join(
                seat,
                (seat.c.id == FactVersion.object_id)
                & (seat.c.dataset_id == FactVersion.dataset_id),
            )
        )

    def _tenure_rows(self, statement: AnySelect) -> list[TenureFactRow]:
        rows = self._connection.execute(
            statement.order_by(FactVersion.valid_from.desc().nullslast(), FactVersion.fact_id)
        ).all()
        out: list[TenureFactRow] = []
        for row in rows:
            # `object_id` is the seat: OCCUPIES is entity-valued per the predicate registry,
            # and `exactly_one_of_object_or_literal` makes it non-null for this predicate. A
            # row that somehow had neither is DROPPED rather than served with an empty seat
            # id, because a tenure of no office is not a fact to publish.
            if row.object_id is None:
                continue
            out.append(
                TenureFactRow(
                    fact_id=row.fact_id,
                    publication_id=row.publication_id,
                    publication_mode=row.publication_mode or "",
                    revision=row.revision,
                    seat_id=row.object_id,
                    seat_name=row.seat_name,
                    person_id=row.subject_id,
                    person_name=row.person_name,
                    capacity=row.capacity,
                    temporal_kind=row.temporal_kind,
                    valid_from=row.valid_from,
                    valid_to=row.valid_to,
                    end_openness=row.end_openness,
                    start_openness=row.start_openness,
                    exclusivity_state=row.exclusivity_state,
                    exclusivity_note=row.exclusivity_note,
                )
            )
        return out

    def tenure_facts_for_seats(self, seat_ids: Sequence[str]) -> list[TenureFactRow]:
        if not seat_ids:
            return []
        return self._tenure_rows(self._tenure_select().where(FactVersion.object_id.in_(seat_ids)))

    def tenure_facts_for_people(self, person_ids: Sequence[str]) -> list[TenureFactRow]:
        if not person_ids:
            return []
        return self._tenure_rows(
            self._tenure_select().where(FactVersion.subject_id.in_(person_ids))
        )

    def observation_facts_for_seats(self, seat_ids: Sequence[str]) -> list[ObservationFactRow]:
        if not seat_ids:
            return []
        person = Entity.__table__.alias("person")
        statement = (
            self._published(Predicate.REPORTED_OCCUPANT)
            .add_columns(person.c.canonical_name.label("person_name"))
            .join(
                person,
                (person.c.id == FactVersion.subject_id)
                & (person.c.dataset_id == FactVersion.dataset_id),
            )
            .where(FactVersion.object_id.in_(seat_ids))
            .order_by(FactVersion.observed_on.desc().nullslast(), FactVersion.fact_id)
        )
        rows = self._connection.execute(statement).all()
        out: list[ObservationFactRow] = []
        for row in rows:
            if row.object_id is None:
                continue
            out.append(
                ObservationFactRow(
                    fact_id=row.fact_id,
                    publication_id=row.publication_id,
                    publication_mode=row.publication_mode or "",
                    seat_id=row.object_id,
                    person_id=row.subject_id,
                    person_name=row.person_name,
                    observed_on=row.observed_on,
                )
            )
        return out

    def vacancy_facts_for_seats(self, seat_ids: Sequence[str]) -> list[VacancyFactRow]:
        if not seat_ids:
            return []
        statement = (
            self._published(Predicate.VACANCY_STATUS)
            .where(FactVersion.subject_id.in_(seat_ids))
            .order_by(FactVersion.fact_id)
        )
        rows = self._connection.execute(statement).all()
        return [
            VacancyFactRow(
                fact_id=row.fact_id,
                publication_id=row.publication_id,
                publication_mode=row.publication_mode or "",
                seat_id=row.subject_id,
                literal_value=row.literal_value or "",
                temporal_kind=row.temporal_kind,
                valid_from=row.valid_from,
                valid_to=row.valid_to,
                end_openness=row.end_openness,
                start_openness=row.start_openness,
                observed_on=row.observed_on,
            )
            for row in rows
        ]

    # ── evidence ──────────────────────────────────────────────────────────────

    def evidence_for_facts(self, fact_ids: Sequence[str]) -> FactEvidence:
        """The evidence behind each published fact, AND whether the chain resolved at all.

        The chain is `published fact → derivation → premise assertions → evidence`, and it
        has to be the whole chain: `assertion_evidence` links evidence to ASSERTIONS, so a
        shortcut from the fact to evidence does not exist in this schema. SPEC §5.5 is why
        it is foreign keys rather than a JSONB list — "source lineage and assumptions
        survive every propagation step", which a premise array could not guarantee.

        `eligible` is filtered because a retracted support path is not support (SPEC §7.4).
        `DISTINCT` because two eligible derivations may share a premise, and a reader
        counting evidence must not see one record twice.

        TWO QUERIES, AND THE SECOND ONE IS THE HONEST HALF. The join above can only ever
        return rows; it cannot say why it returned none. A fact whose premises carry no
        evidence record and a fact with NO ELIGIBLE DERIVATION ROW AT ALL both produce an
        empty result, and they are completely different claims — the first is "its support
        cites no source", the second is "its support cannot be found, so nothing is known".
        The second query asks exactly that question and nothing else: which of these facts
        has at least one eligible `derivations` row.

        This mattered in production, not in theory. Nothing wrote `derivations` for the whole
        life of the publication path, so EVERY published fact fell into the second case and
        every one of them was served as the first — 346 facts rendering "0 evidence
        record(s)" over 1,340 live `assertion_evidence` links. One query cannot tell those
        apart, which is why there are two rather than a `LEFT JOIN` and a nullable column.
        """
        if not fact_ids:
            return FactEvidence(requested=(), rows=(), supported=frozenset())
        statement = (
            select(
                Derivation.fact_id.label("fact_id"),
                EvidenceRecord.id.label("evidence_id"),
                EvidenceRecord.source_system_id,
                EvidenceRecord.source_kind,
                EvidenceRecord.source_url,
                EvidenceRecord.retrieved_at,
                EvidenceRecord.excerpt,
                EvidenceRecord.content_sha256,
                EvidenceRecord.artifact_ref,
            )
            .join(DerivationPremise, DerivationPremise.derivation_id == Derivation.id)
            .join(Assertion, Assertion.id == DerivationPremise.assertion_id)
            .join(AssertionEvidence, AssertionEvidence.assertion_id == Assertion.id)
            .join(EvidenceRecord, EvidenceRecord.id == AssertionEvidence.evidence_id)
            .where(
                Derivation.dataset_id == self._dataset_id,
                Derivation.fact_id.in_(fact_ids),
                Derivation.eligible.is_(True),
            )
            .distinct()
            .order_by(Derivation.fact_id, EvidenceRecord.id)
        )
        rows = self._connection.execute(statement).all()
        # The resolvability question, asked of `derivations` alone: no premise join, no
        # evidence join. Joining further would conflate "the chain exists" with "the chain
        # reaches something", which is the conflation this method exists to undo.
        supported = self._connection.execute(
            select(Derivation.fact_id)
            .where(
                Derivation.dataset_id == self._dataset_id,
                Derivation.fact_id.in_(fact_ids),
                Derivation.eligible.is_(True),
            )
            .distinct()
        ).scalars()
        return FactEvidence(
            requested=tuple(fact_ids),
            rows=tuple(
                EvidenceRow(
                    fact_id=r.fact_id,
                    evidence_id=r.evidence_id,
                    source_system_id=r.source_system_id,
                    source_kind=r.source_kind,
                    source_url=r.source_url,
                    retrieved_at=r.retrieved_at,
                    excerpt=r.excerpt,
                    content_sha256=r.content_sha256,
                    artifact_ref=r.artifact_ref,
                )
                for r in rows
            ),
            supported=frozenset(supported),
        )

    # ── officials ─────────────────────────────────────────────────────────────

    def published_officeholders(self, *, after: str | None, limit: int) -> list[PersonRow]:
        """People with at least one published `OCCUPIES` fact.

        Membership is the published fact, not the entity type: a person row exists for
        anyone named in any claim, and listing all of them as "officials" would present
        unpublished and merely-observed people as officeholders.
        """
        occupied = self._published(Predicate.OCCUPIES).with_only_columns(FactVersion.subject_id)
        statement = (
            select(Entity.id.label("person_id"), Entity.canonical_name.label("person_name"))
            .where(
                Entity.dataset_id == self._dataset_id,
                Entity.id.in_(occupied),
            )
            .order_by(Entity.id)
            .limit(limit)
        )
        if after is not None:
            statement = statement.where(Entity.id > after)
        rows = self._connection.execute(statement).all()
        return [PersonRow(person_id=r.person_id, person_name=r.person_name) for r in rows]

    # ── findings ──────────────────────────────────────────────────────────────

    def findings(self, *, after: tuple[int, str] | None, limit: int) -> list[FindingRow]:
        """The review queue, OLDEST OUTSTANDING FIRST.

        `first_seen_revision` ascending is the ordering the column exists for: "a finding
        that has been outstanding for two hundred revisions is a different problem from one
        raised by the command you just ran, and without the distinction a queue of a hundred
        items offers no way in" (`models/meaning.py::PublicationFinding`).
        """
        statement = (
            select(
                PublicationFinding.finding_id,
                PublicationFinding.kind,
                PublicationFinding.assertion_id,
                PublicationFinding.detail,
                PublicationFinding.first_seen_revision,
                PublicationFinding.last_seen_revision,
            )
            .where(PublicationFinding.dataset_id == self._dataset_id)
            .order_by(PublicationFinding.first_seen_revision, PublicationFinding.finding_id)
            .limit(limit)
        )
        if after is not None:
            revision, finding_id = after
            # Keyset on the composite sort key. A plain `>` on the revision alone would skip
            # every remaining finding that shares the cursor's revision.
            statement = statement.where(
                (PublicationFinding.first_seen_revision > revision)
                | (
                    (PublicationFinding.first_seen_revision == revision)
                    & (PublicationFinding.finding_id > finding_id)
                )
            )
        rows = self._connection.execute(statement).all()
        return [
            FindingRow(
                finding_id=r.finding_id,
                kind=r.kind,
                assertion_id=r.assertion_id,
                detail=r.detail,
                first_seen_revision=r.first_seen_revision,
                last_seen_revision=r.last_seen_revision,
            )
            for r in rows
        ]

    # ── the change stream ─────────────────────────────────────────────────────

    def change_events(
        self, *, epoch: str, after: tuple[int, int] | None, limit: int
    ) -> list[ChangeEventRow]:
        """`domain_events` in FEED ORDER, within ONE epoch. A READ — never a write.

        The table is append-only by trigger and this is the only thing in the codebase
        that selects from it. Nothing here inserts, and nothing may: SPEC §9.2 forbids
        notification delivery inside the command transaction, so the stream must pull from
        the committed table rather than be pushed to from the boundary.

        `epoch` is a REQUIRED keyword and not an optional filter. SPEC §9.4 orders the
        feed by `(dataset_epoch, revision, event_index)` and POSTGRES_PROJECTION.md §2
        forbids comparing revisions from unrelated epochs as though they were one
        timeline; a restored backup's revision 40 and the live revision 40 are different
        events, and an unscoped read would interleave them into a sequence whose gaps mean
        nothing. Making it keyword-only and non-defaulted is what stops a caller omitting
        it.

        CONTIGUITY IS THE WHOLE CONTRACT. The keyset predicate is on the composite sort
        key, so no row inside the window can be skipped — which is what lets the mapping
        state, rather than guess, that a revision jump is accounted silence.
        """
        statement = (
            select(
                DomainEvent.event_id,
                DomainEvent.revision,
                DomainEvent.event_index,
                DomainEvent.event_type,
                DomainEvent.envelope,
                DomainEvent.created_at,
            )
            .where(
                DomainEvent.dataset_id == self._dataset_id,
                DomainEvent.dataset_epoch == epoch,
            )
            .order_by(DomainEvent.revision, DomainEvent.event_index)
            .limit(limit)
        )
        if after is not None:
            revision, event_index = after
            # Keyset on the composite key. A plain `>` on the revision alone would skip
            # every remaining event that shares the cursor's revision — and a command that
            # publishes twelve facts puts twelve of them there.
            statement = statement.where(
                (DomainEvent.revision > revision)
                | ((DomainEvent.revision == revision) & (DomainEvent.event_index > event_index))
            )
        rows = self._connection.execute(statement).all()
        return [
            ChangeEventRow(
                event_id=r.event_id,
                revision=r.revision,
                event_index=r.event_index,
                event_type=r.event_type,
                envelope=r.envelope if isinstance(r.envelope, Mapping) else {},
                created_at=r.created_at,
            )
            for r in rows
        ]

    def change_start_position(self, *, epoch: str, back: int) -> tuple[int, int] | None:
        """The position a socket should start AFTER, `back` events behind the head.

        `back=0` returns the head itself, so a socket delivers only what arrives next.
        `back=25` returns the PREDECESSOR of the last twenty-five events, so those
        twenty-five are delivered as ordinary events whose continuity is exactly known —
        which is why there is no newest-first page anywhere in this surface. A descending
        page's oldest item has a predecessor outside the page, so its continuity would
        have to be a fourth, un-assertable state; an OFFSET one row further back turns the
        same question into one the keyset read can answer.

        `None` means the window reaches the beginning of the feed for this epoch. That is
        the one case in which a socket really does deliver every event there is, and the
        origin model says so by carrying a null `starts_after`.
        """
        row = self._connection.execute(
            select(DomainEvent.revision, DomainEvent.event_index)
            .where(
                DomainEvent.dataset_id == self._dataset_id,
                DomainEvent.dataset_epoch == epoch,
            )
            .order_by(DomainEvent.revision.desc(), DomainEvent.event_index.desc())
            .offset(back)
            .limit(1)
        ).first()
        if row is None:
            return None
        return (row.revision, row.event_index)

    # ── digests ───────────────────────────────────────────────────────────────

    def evidence_digest_counts(self) -> EvidenceDigestCounts:
        """How many evidence records exist, and how many carry a `content_sha256`."""
        row = self._connection.execute(
            select(
                func.count().label("total"),
                func.count(EvidenceRecord.content_sha256).label("digested"),
            ).where(EvidenceRecord.dataset_id == self._dataset_id)
        ).one()
        return EvidenceDigestCounts(
            evidence_records=row.total,
            with_content_sha256=row.digested,
        )

    def rule_artifacts(self) -> list[RuleArtifactRow]:
        """Every registered rule artifact, with the digest frozen for it."""
        rows = self._connection.execute(
            select(
                RuleRegistry.rule_id,
                RuleRegistry.rule_version,
                RuleRegistry.artifact_digest,
                RuleRegistry.active,
                RuleRegistry.registered_at,
            )
            .where(RuleRegistry.dataset_id == self._dataset_id)
            .order_by(RuleRegistry.rule_id, RuleRegistry.rule_version)
        ).all()
        return [
            RuleArtifactRow(
                rule_id=r.rule_id,
                rule_version=r.rule_version,
                artifact_digest=r.artifact_digest,
                active=r.active,
                registered_at=r.registered_at,
            )
            for r in rows
        ]

    def graph_checkpoint(self, *, epoch: str) -> GraphCheckpointRow | None:
        """The projector's checkpoint for THIS epoch, or `None` if it has never run.

        Scoped by epoch because `projection_checkpoints` is keyed by it: a checkpoint from
        a previous incarnation of the database says nothing about this one, and
        POSTGRES_PROJECTION.md §5 requires an epoch mismatch to force an explicit rebuild
        rather than let the projector silently regress.
        """
        row = self._connection.execute(
            select(
                ProjectionCheckpoint.applied_revision,
                ProjectionCheckpoint.graph_digest,
            ).where(
                ProjectionCheckpoint.dataset_id == self._dataset_id,
                ProjectionCheckpoint.dataset_epoch == epoch,
            )
        ).first()
        if row is None:
            return None
        return GraphCheckpointRow(
            applied_revision=row.applied_revision,
            graph_digest=row.graph_digest,
        )


# ──────────────────────────────────────────────────────────────────────────────
# Cursors
# ──────────────────────────────────────────────────────────────────────────────


class CursorError(ValueError):
    """A cursor that cannot be honoured. The caller turns this into a 409."""


def encode_cursor(epoch: str | None, key: Sequence[object]) -> str:
    """An opaque cursor that BINDS THE DATASET EPOCH.

    SPEC §13.1: "Cursors bind dataset/epoch ... Reject/restart paging when the snapshot
    changes." The epoch is inside the token rather than compared out of band, so a cursor
    minted against a restored backup cannot be replayed against the live dataset and quietly
    page across two incomparable histories.
    """
    payload = json.dumps({"e": epoch, "k": list(key)}, separators=(",", ":"), sort_keys=True)
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def decode_cursor(cursor: str, epoch: str | None) -> list[object]:
    """The key inside a cursor, or `CursorError` if it does not belong to this snapshot."""
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise CursorError(f"malformed cursor: {type(exc).__name__}") from exc
    if not isinstance(payload, dict) or "k" not in payload or "e" not in payload:
        raise CursorError("malformed cursor: not a cursor payload")
    if payload["e"] != epoch:
        raise CursorError(
            "the dataset epoch changed since this cursor was issued; restart paging "
            "(SPEC §13.1). Merging pages across epochs would compare revisions from "
            "unrelated timelines."
        )
    key = payload["k"]
    if not isinstance(key, list):
        raise CursorError("malformed cursor: key is not a list")
    return key


def clamp_limit(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


# ──────────────────────────────────────────────────────────────────────────────
# Mapping — PURE. No connection, no clock, no settings.
# ──────────────────────────────────────────────────────────────────────────────


def provenance(
    dataset_id: str, header: DatasetHeader | None, effective_on: date
) -> schemas.CanonicalProvenance:
    """ADR-0015 §7's canonical provenance.

    `authoritative_revision` and `dataset_epoch` stay NULL when there is no `dataset_state`
    row. "No revision was read" is not "revision 0", and collapsing them would make an
    uninitialised database indistinguishable from a freshly migrated one.
    """
    return schemas.CanonicalProvenance(
        store=schemas.StoreName.CANONICAL,
        dataset_id=dataset_id,
        dataset_epoch=header.dataset_epoch if header else None,
        authoritative_revision=header.authoritative_revision if header else None,
        effective_on=effective_on,
    )


def _enum_or_none[T: str](enum: type[T], value: str | None) -> T | None:
    """Parse a stored value into its enum, or `None` if it is not a member.

    `None` rather than a raise: these columns carry generated CHECK constraints, so a
    non-member is unreachable through the schema — but a read endpoint that 500s on one bad
    row hides every good row with it. Withholding one field is the recoverable failure.
    """
    if value is None:
        return None
    try:
        return enum(value)
    except ValueError:
        return None


def cardinality_of(row: SeatRow) -> schemas.SeatCardinality:
    """ADR-0016 §3's three-valued cardinality, as a discriminated union.

    THE `unknown` BRANCH SERVES NO COUNT. `seats.cardinality` is NOT NULL with a server
    default of 1, so an unsourced seat carries a 1 that means nothing; emitting it is
    ADR-0016 §3's named failure. The absence is structural, not a null.
    """
    openness = _enum_or_none(CardinalityOpenness, row.cardinality_openness)
    if openness is CardinalityOpenness.FIXED and row.cardinality_basis is not None:
        return schemas.SeatCardinalityFixed(
            openness=CardinalityOpenness.FIXED,
            count=row.cardinality,
            basis=row.cardinality_basis,
        )
    if openness is CardinalityOpenness.FIXED_BASIS_UNRETRIEVED:
        return schemas.SeatCardinalityBasisUnretrieved(
            openness=CardinalityOpenness.FIXED_BASIS_UNRETRIEVED, count=row.cardinality
        )
    # `unknown`, and also the unreachable cases: a `fixed` row with no basis (refused by
    # `fixed_cardinality_requires_a_retrieved_basis`) and an openness outside the enum
    # (refused by its CHECK). Both degrade to "we cannot say how many", which withholds.
    return schemas.SeatCardinalityUnknown(openness=CardinalityOpenness.UNKNOWN)


def _known_count(cardinality: schemas.SeatCardinality) -> int | None:
    """The count, when one was established. `None` for `unknown` — never 1 by default."""
    if isinstance(cardinality, schemas.SeatCardinalityUnknown):
        return None
    return cardinality.count


def _start_of(valid_from: date | None, start_openness: str | None) -> schemas.TenureStart:
    """ADR-0009's start discriminator. An absent start always carries its reason."""
    if valid_from is not None:
        return schemas.TenureStartDated(kind="dated", on=valid_from)
    openness = _enum_or_none(StartOpenness, start_openness) or StartOpenness.START_UNKNOWN
    return schemas.TenureStartOpen(kind="open", openness=openness)


def _end_of(valid_to: date | None, end_openness: str | None) -> schemas.TenureEnd:
    """ADR-0009's end discriminator.

    NEVER A SENTINEL. An open end is the absence of `valid_to` plus a stated reason; a
    far-future date here would make every containment query downstream silently answer
    "current", which is the trap the openness enum exists to close.

    An unparseable openness degrades to `end_unknown`, the value that CANNOT support a
    current tenure — so a corrupt discriminator withholds rather than granting currency.
    """
    if valid_to is not None:
        return schemas.TenureEndDated(kind="dated", on=valid_to)
    openness = _enum_or_none(EndOpenness, end_openness) or EndOpenness.END_UNKNOWN
    return schemas.TenureEndOpen(kind="open", openness=openness)


def exclusivity_of(state: str, note: str | None) -> schemas.Exclusivity:
    """`ExclusivityState` as a discriminated union, with the note REQUIRED when unevaluated.

    A missing note on a `not_evaluated` row is refused by the database
    (`an_unevaluated_exclusivity_states_why`), so the fallback text here is unreachable
    through the schema — but it exists rather than letting the model fail validation,
    because the one thing that must not happen is this state being dropped or silently
    rendered as an assurance.

    An unparseable state degrades to `not_evaluated`: claiming an enforcement that was not
    recorded is the one direction that cannot be allowed.
    """
    parsed = _enum_or_none(ExclusivityState, state)
    if parsed is ExclusivityState.ENFORCED_BY_DATABASE:
        return schemas.ExclusivityEnforcedByDatabase(state=ExclusivityState.ENFORCED_BY_DATABASE)
    if parsed is ExclusivityState.ENFORCED_BY_APPLICATION:
        return schemas.ExclusivityEnforcedByApplication(
            state=ExclusivityState.ENFORCED_BY_APPLICATION
        )
    return schemas.ExclusivityNotEvaluated(
        state=ExclusivityState.NOT_EVALUATED,
        note=note
        or (
            "no reason was recorded alongside this unevaluated exclusivity check; treat it "
            "as carrying no assurance"
        ),
    )


def _extent(
    temporal_kind: str,
    valid_from: date | None,
    valid_to: date | None,
    end_openness: str | None,
    start_openness: str | None,
    observed_on: date | None,
) -> DatedInterval | Observation | UnknownTime:
    """Rebuild the domain temporal extent so the DOMAIN answers currency, not this module.

    A `TemporalError` is caught and degraded to `UnknownTime`, whose `contains` is always
    `UNKNOWN` and whose `supports_current_tenure` is always False. The database's temporal
    CHECKs admit exactly the shapes these constructors accept, so this branch is unreachable
    through the schema — and if it is ever reached, withholding is the only safe answer.
    """
    kind = _enum_or_none(TemporalKind, temporal_kind)
    try:
        if kind is TemporalKind.DATED_INTERVAL:
            return DatedInterval(
                valid_from=valid_from,
                valid_to=valid_to,
                end_openness=_enum_or_none(EndOpenness, end_openness),
                start_openness=_enum_or_none(StartOpenness, start_openness),
            )
        if kind is TemporalKind.OBSERVED_ON and observed_on is not None:
            return Observation(observed_on=observed_on)
    except TemporalError:
        return UnknownTime()
    return UnknownTime()


def tenure_fact(
    row: TenureFactRow,
    *,
    effective_on: date,
    evidence: schemas.Evidence,
) -> schemas.TenureFact:
    """One published tenure, with its coverage reported three-valued.

    `covers_effective_on` and `supports_current_tenure` are BOTH served because they differ
    exactly where it matters: an interval with `end_unknown` whose start has passed is
    `UNKNOWN` for the first and False for the second. Serving only the boolean would lose
    "we cannot say"; serving only the containment would lose "this cannot support a
    published current tenure".
    """
    extent = _extent(
        row.temporal_kind,
        row.valid_from,
        row.valid_to,
        row.end_openness,
        row.start_openness,
        None,
    )
    return schemas.TenureFact(
        fact_id=row.fact_id,
        publication_id=row.publication_id,
        publication_mode=_enum_or_none(PublicationMode, row.publication_mode)
        or PublicationMode.INSTITUTIONAL,
        revision=row.revision,
        seat_id=row.seat_id,
        seat_name=row.seat_name,
        person_id=row.person_id,
        person_name=row.person_name,
        capacity=_enum_or_none(Capacity, row.capacity),
        start=_start_of(row.valid_from, row.start_openness),
        end=_end_of(row.valid_to, row.end_openness),
        covers_effective_on=extent.contains(effective_on),
        supports_current_tenure=extent.supports_current_tenure(effective_on),
        exclusivity=exclusivity_of(row.exclusivity_state, row.exclusivity_note),
        evidence=evidence,
    )


def observation_fact(
    row: ObservationFactRow, *, evidence: schemas.Evidence
) -> schemas.ReportedOccupantFact | None:
    """One published roster observation. `None` when the row carries no observation date.

    A `REPORTED_OCCUPANT` fact without `observed_on` is refused by the predicate registry
    (`OBSERVED_ON` only) and by the temporal CHECK, so this cannot happen — and if it did,
    an observation with no date is not an observation and must not be served as one.
    """
    if row.observed_on is None:
        return None
    return schemas.ReportedOccupantFact(
        fact_id=row.fact_id,
        publication_id=row.publication_id,
        publication_mode=_enum_or_none(PublicationMode, row.publication_mode)
        or PublicationMode.INSTITUTIONAL,
        seat_id=row.seat_id,
        person_id=row.person_id,
        person_name=row.person_name,
        observed_on=row.observed_on,
        evidence=evidence,
    )


def sourced_vacancy(
    row: VacancyFactRow,
    *,
    effective_on: date,
    evidence: schemas.Evidence,
) -> schemas.SourcedVacancy:
    extent = _extent(
        row.temporal_kind,
        row.valid_from,
        row.valid_to,
        row.end_openness,
        row.start_openness,
        row.observed_on,
    )
    dated = isinstance(extent, DatedInterval)
    return schemas.SourcedVacancy(
        fact_id=row.fact_id,
        publication_id=row.publication_id,
        publication_mode=_enum_or_none(PublicationMode, row.publication_mode)
        or PublicationMode.INSTITUTIONAL,
        status_asserted=_enum_or_none(OccupancyStatus, row.literal_value)
        or OccupancyStatus.UNKNOWN,
        start=_start_of(row.valid_from, row.start_openness) if dated else None,
        end=_end_of(row.valid_to, row.end_openness) if dated else None,
        observed_on=row.observed_on,
        covers_effective_on=extent.contains(effective_on),
        evidence=evidence,
    )


def evidence_summary(row: EvidenceRow) -> schemas.EvidenceSummary:
    return schemas.EvidenceSummary(
        evidence_id=row.evidence_id,
        source_system_id=row.source_system_id,
        source_kind=row.source_kind,
        source_url=row.source_url,
        retrieved_at=row.retrieved_at,
        excerpt=row.excerpt,
        content_sha256=row.content_sha256,
        artifact_ref=row.artifact_ref,
    )


#: Why a resolved chain reached nothing. SPEC §5.5's lineage is intact; it cites no source.
EVIDENCE_NONE_LINKED_REASON = (
    "This fact has eligible support, and no evidence_records row is linked to any of its "
    "premise assertions. The chain published fact -> derivation -> premise assertions -> "
    "evidence was walked and reached nothing. That is a claim about this fact's sourcing, "
    "not about the spine's ability to answer."
)

#: Why the chain could not be walked. NOT an answer about evidence — see `EvidenceUnresolvable`.
EVIDENCE_UNRESOLVABLE_REASON = (
    "No ELIGIBLE derivations row exists for this published fact, so the chain published "
    "fact -> derivation -> premise assertions -> evidence cannot be walked and this "
    "endpoint does not know whether evidence exists. THIS IS NOT 'NO EVIDENCE'. A published "
    "fact is supposed to have at least one eligible support path (SPEC §7.4: withdraw only "
    "when no eligible support remains), so either the derivation ledger was never written "
    "for this publication or every path was invalidated without the fact being withdrawn. "
    "Both are findings; neither licenses rendering this fact as unsupported."
)


def group_evidence(answer: FactEvidence) -> dict[str, schemas.Evidence]:
    """One `Evidence` per REQUESTED fact. Total by construction, never `.get(id, [])`.

    Totality is the property that matters here. A mapping that answered only the facts with
    rows would push every caller onto a default, and the only available default — the empty
    list — is precisely the value that cannot distinguish the three states. So every
    requested fact gets an explicit answer, and a fact that was never requested raises a
    `KeyError` at the call site rather than being silently reported as unsupported.
    """
    records: dict[str, list[schemas.EvidenceSummary]] = {}
    for row in answer.rows:
        records.setdefault(row.fact_id, []).append(evidence_summary(row))

    grouped: dict[str, schemas.Evidence] = {}
    for fact_id in answer.requested:
        linked = records.get(fact_id)
        if linked:
            grouped[fact_id] = schemas.EvidenceLinked(
                resolution=schemas.EvidenceResolution.LINKED, records=linked
            )
        elif fact_id in answer.supported:
            grouped[fact_id] = schemas.EvidenceNoneLinked(
                resolution=schemas.EvidenceResolution.NONE_LINKED,
                reason=EVIDENCE_NONE_LINKED_REASON,
            )
        else:
            grouped[fact_id] = schemas.EvidenceUnresolvable(
                resolution=schemas.EvidenceResolution.UNRESOLVABLE,
                reason=EVIDENCE_UNRESOLVABLE_REASON,
            )
    return grouped


@dataclass(frozen=True, slots=True)
class SeatFacts:
    """Everything published about one seat, already grouped. Input to the occupancy decision."""

    tenures: list[schemas.TenureFact] = field(default_factory=list)
    observations: list[schemas.ReportedOccupantFact] = field(default_factory=list)
    vacancies: list[schemas.SourcedVacancy] = field(default_factory=list)


#: Lifecycle statuses that say the OFFICE does not currently exist. A seat in one of these,
#: with no published occupancy, is `inactive` rather than `unknown`: the absence is explained
#: by a sourced lifecycle status, which is a different statement from "nobody has looked".
_OFFICE_GONE = frozenset(
    {LifecycleStatus.ABOLISHED, LifecycleStatus.INACTIVE, LifecycleStatus.SUPERSEDED}
)

#: Lifecycle statuses that say the office is not ESTABLISHED. ADR-0016 §2 leaves 24 referenced
#: Seats `unresolved` because the organic statute was never retrieved, and SPEC §11.2 requires
#: such an entity to be inspectable and NOT published. Occupancy of an unestablished office is
#: not a question with an answer, so it reports `unknown` with that reason.
_OFFICE_UNESTABLISHED = frozenset({LifecycleStatus.UNRESOLVED, LifecycleStatus.PROPOSED})


def occupancy_of(row: SeatRow, facts: SeatFacts, *, effective_on: date) -> schemas.SeatOccupancy:
    """SPEC §6.2's occupancy status. **THE LOAD-BEARING FUNCTION IN THIS MODULE.**

    The rule it enforces, in SPEC §6.2's own words: *"No occupant record means `unknown`,
    not `explicitly_vacant`. Expiration of the last known term does not prove nobody
    subsequently filled the seat."* So there is exactly one route to `explicitly_vacant` —
    a published `VACANCY_STATUS` fact whose extent COVERS `effective_on` — and the returned
    model requires that fact to be attached. Every other way of having no occupant returns
    `unknown` with a reason.

    The order of the branches is the decision, so it is written out:

    1. a current tenure AND a covering sourced vacancy → `disputed`. Two published facts
       contradict; SPEC §5.5 forbids picking a winner by an undocumented rule.
    2. more current SUBSTANTIVE occupants than an ESTABLISHED cardinality allows →
       `disputed`. Against an `unknown` cardinality there is no derivable excess, so this
       branch does not fire — ADR-0016 §3's "must be able to say so rather than defaulting
       to 1 and silently throwing conflicts on its second occupant".
    3. a current tenure → `occupied`.
    4. a covering sourced vacancy → `explicitly_vacant`.
    5. a dated observation at or before `effective_on` → `reported_occupied`, carrying the
       observation and its date. Never promoted to a tenure (SPEC §6.1).
    6. the office is gone per a sourced lifecycle status → `inactive`.
    7. the office is not established → `unknown` / `seat_not_established`.
    8. a published tenure neither covers nor excludes today → `unknown` /
       `coverage_undetermined`.
    9. published tenures exist and all definitively ended → `unknown` /
       `last_known_tenure_ended`. **NOT vacant.**
    10. nothing published at all → `unknown` / `no_published_occupancy_fact`.
    """
    lifecycle = _enum_or_none(LifecycleStatus, row.lifecycle_status)
    cardinality = cardinality_of(row)

    current = [t for t in facts.tenures if t.supports_current_tenure]
    covering_vacancies = [
        v
        for v in facts.vacancies
        if v.status_asserted is OccupancyStatus.EXPLICITLY_VACANT
        and v.covers_effective_on is Containment.YES
    ]

    if current and covering_vacancies:
        return schemas.OccupancyDisputed(
            status=OccupancyStatus.DISPUTED,
            detail=(
                f"{len(current)} published tenure(s) support a current occupant while "
                f"{len(covering_vacancies)} published vacancy statement(s) cover the same "
                f"date. Both are kept with their evidence; resolution requires an explicit "
                f"decision (SPEC §5.5)."
            ),
            occupants=current,
            sourced_vacancies=covering_vacancies,
        )

    if current:
        substantive = [t for t in current if t.capacity is Capacity.SUBSTANTIVE]
        allowed = _known_count(cardinality)
        if allowed is not None and len(substantive) > allowed:
            return schemas.OccupancyDisputed(
                status=OccupancyStatus.DISPUTED,
                detail=(
                    f"{len(substantive)} substantive occupants are published for a seat whose "
                    f"established cardinality is {allowed}. Acting and delegated service are "
                    f"excluded from this count (SPEC §3.3)."
                ),
                occupants=current,
            )
        return schemas.OccupancyOccupied(status=OccupancyStatus.OCCUPIED, occupants=current)

    if covering_vacancies:
        return schemas.OccupancyExplicitlyVacant(
            status=OccupancyStatus.EXPLICITLY_VACANT, sourced_by=covering_vacancies
        )

    # Only observations made AT OR BEFORE the effective date. An observation dated later
    # describes a day this read is not asking about, and admitting it would let a future-dated
    # roster answer a question about today.
    observed = [o for o in facts.observations if o.observed_on <= effective_on]
    if observed:
        return schemas.OccupancyReportedOccupied(
            status=OccupancyStatus.REPORTED_OCCUPIED, observations=observed
        )

    if lifecycle in _OFFICE_GONE:
        assert lifecycle is not None
        return schemas.OccupancyInactive(
            status=OccupancyStatus.INACTIVE,
            lifecycle_status=lifecycle,
            detail=(
                f"The office itself is {lifecycle.value} per its recorded lifecycle status, "
                f"so it has no current occupant to report."
            ),
        )

    if lifecycle in _OFFICE_UNESTABLISHED:
        assert lifecycle is not None
        return schemas.OccupancyUnknown(
            status=OccupancyStatus.UNKNOWN,
            reason=schemas.UnknownOccupancyReason.SEAT_NOT_ESTABLISHED,
            detail=(
                f"The seat's lifecycle status is {lifecycle.value}: the office is referenced "
                f"but its establishing instrument has not been retrieved (ADR-0016 §2), so "
                f"occupancy is not yet a question with an answer. This is NOT a vacancy."
            ),
            prior_tenures=facts.tenures,
        )

    undetermined_tenures = [
        t for t in facts.tenures if t.covers_effective_on is Containment.UNKNOWN
    ]
    undetermined_vacancies = [
        v for v in facts.vacancies if v.covers_effective_on is Containment.UNKNOWN
    ]
    if undetermined_tenures or undetermined_vacancies:
        return schemas.OccupancyUnknown(
            status=OccupancyStatus.UNKNOWN,
            reason=schemas.UnknownOccupancyReason.COVERAGE_UNDETERMINED,
            detail=(
                f"{len(undetermined_tenures)} published tenure(s) and "
                f"{len(undetermined_vacancies)} vacancy statement(s) neither cover nor "
                f"exclude the effective date — an open end recorded as end_unknown or "
                f"ended_date_unrecorded, or a start that was never established. Undetermined "
                f"is not vacant and not occupied."
            ),
            prior_tenures=facts.tenures,
        )

    if facts.tenures:
        return schemas.OccupancyUnknown(
            status=OccupancyStatus.UNKNOWN,
            reason=schemas.UnknownOccupancyReason.LAST_KNOWN_TENURE_ENDED,
            detail=(
                f"{len(facts.tenures)} published tenure(s) all ended before the effective "
                f"date. SPEC §6.2: expiration of the last known term does not prove nobody "
                f"subsequently filled the seat, so this is unknown rather than vacant."
            ),
            prior_tenures=facts.tenures,
        )

    # Something IS published about this seat; none of it speaks to the effective date. Saying
    # "nothing is published" here would be false about the record, and a reader who checked
    # the record would stop trusting the status field.
    if facts.vacancies or facts.observations:
        return schemas.OccupancyUnknown(
            status=OccupancyStatus.UNKNOWN,
            reason=schemas.UnknownOccupancyReason.NO_FACT_COVERS_THE_EFFECTIVE_DATE,
            detail=(
                f"{len(facts.vacancies)} vacancy statement(s) and "
                f"{len(facts.observations)} observation(s) are published for this seat, and "
                f"none of them covers the effective date. The record is not silent; its "
                f"coverage is."
            ),
        )

    return schemas.OccupancyUnknown(
        status=OccupancyStatus.UNKNOWN,
        reason=schemas.UnknownOccupancyReason.NO_PUBLISHED_OCCUPANCY_FACT,
        detail=(
            "No published occupancy fact, roster observation or vacancy statement exists for "
            "this seat. Nobody has established who holds it — which is not a finding that it "
            "is empty."
        ),
    )


def establishment_of(row: OrganizationRow) -> schemas.OrganizationEstablishment:
    """Whether an establishing instrument was ever retrieved for this organization.

    REPORTED AND ESTABLISHED ARE DIFFERENT FACTS, and this is the function that keeps them
    apart. `congress-legislators` names 49 committees; a public dataset naming a committee
    is not the instrument that created it, so every one of them lands `unresolved` and
    this returns the unestablished member WITH A REASON.

    The hazard it exists to prevent is specific: a reader looking at a committee with
    twelve observed members will take its existence as settled unless the response says
    otherwise, and a populated roster is exactly the kind of evidence that feels like
    confirmation. The roster confirms that people were LISTED. It says nothing about
    whether the committee was ever constituted, and the API must not let one stand in for
    the other.
    """
    status = _enum_or_none(LifecycleStatus, row.lifecycle_status)
    if status is None:
        return schemas.OrganizationUnestablished(
            lifecycle_status=LifecycleStatus.UNRESOLVED,
            note=(
                f"the stored lifecycle status {row.lifecycle_status!r} is not one this "
                f"build recognises, so whether the organization is established is unknown"
            ),
        )
    if status in _OFFICE_UNESTABLISHED:
        return schemas.OrganizationUnestablished(
            lifecycle_status=status,
            note=(
                "no establishing instrument has been retrieved for this organization. It "
                "is REPORTED by a source, not established by one — a public dataset naming "
                "a body is not the statute, order or rule that created it."
            ),
        )
    return schemas.OrganizationEstablished(lifecycle_status=status)


def reported_membership(
    row: MembershipFactRow, evidence: schemas.Evidence
) -> schemas.ReportedMembership | None:
    """One membership observation, or None when it has no date to be an observation ON.

    Returns None rather than substituting a date. `REPORTED_MEMBER_OF` admits only
    `observed_on`, so a published fact reaching here without one is a defect upstream, and
    the one thing this must not do is invent the retrieval date to fill the hole — that
    would silently re-date the claim, which is the SPEC §5.1 error the four separate date
    fields exist to prevent.
    """
    if row.observed_on is None:
        return None
    mode = _enum_or_none(PublicationMode, row.publication_mode)
    if mode is None:
        return None
    return schemas.ReportedMembership(
        fact_id=row.fact_id,
        publication_id=row.publication_id,
        publication_mode=mode,
        organization_id=row.organization_id,
        person_id=row.person_id,
        person_name=row.person_name,
        observed_on=row.observed_on,
        evidence=evidence,
    )


def organization_summary(
    row: OrganizationRow, memberships: Sequence[schemas.ReportedMembership]
) -> schemas.OrganizationSummary:
    return schemas.OrganizationSummary(
        organization_id=row.organization_id,
        canonical_name=row.canonical_name,
        establishment=establishment_of(row),
        observed_member_count=len(memberships),
        freshness=FRESHNESS,
        freshness_note=FRESHNESS_NOTE,
    )


def organization_detail(
    row: OrganizationRow,
    memberships: Sequence[schemas.ReportedMembership],
    aliases: Sequence[str],
) -> schemas.OrganizationDetail:
    return schemas.OrganizationDetail(
        organization_id=row.organization_id,
        canonical_name=row.canonical_name,
        aliases=list(aliases),
        establishment=establishment_of(row),
        observed_member_count=len(memberships),
        freshness=FRESHNESS,
        freshness_note=FRESHNESS_NOTE,
        reported_members=list(memberships),
    )


def group_memberships(
    rows: Iterable[MembershipFactRow], evidence: Mapping[str, schemas.Evidence]
) -> dict[str, list[schemas.ReportedMembership]]:
    """Membership observations by organization id, dropping any that cannot be dated."""
    out: dict[str, list[schemas.ReportedMembership]] = {}
    for row in rows:
        mapped = reported_membership(row, evidence[row.fact_id])
        if mapped is None:
            continue
        out.setdefault(row.organization_id, []).append(mapped)
    return out


def seat_summary(row: SeatRow, facts: SeatFacts, *, effective_on: date) -> schemas.SeatSummary:
    return schemas.SeatSummary(
        seat_id=row.seat_id,
        canonical_name=row.canonical_name,
        lifecycle_status=_enum_or_none(LifecycleStatus, row.lifecycle_status)
        or LifecycleStatus.UNRESOLVED,
        selection_method=_enum_or_none(SelectionMethod, row.selection_method)
        or SelectionMethod.UNKNOWN,
        cardinality=cardinality_of(row),
        occupancy=occupancy_of(row, facts, effective_on=effective_on),
        freshness=FRESHNESS,
        freshness_note=FRESHNESS_NOTE,
    )


def seat_detail(
    row: SeatRow, facts: SeatFacts, aliases: Sequence[str], *, effective_on: date
) -> schemas.SeatDetail:
    return schemas.SeatDetail(
        seat_id=row.seat_id,
        canonical_name=row.canonical_name,
        aliases=list(aliases),
        lifecycle_status=_enum_or_none(LifecycleStatus, row.lifecycle_status)
        or LifecycleStatus.UNRESOLVED,
        selection_method=_enum_or_none(SelectionMethod, row.selection_method)
        or SelectionMethod.UNKNOWN,
        cardinality=cardinality_of(row),
        occupancy=occupancy_of(row, facts, effective_on=effective_on),
        freshness=FRESHNESS,
        freshness_note=FRESHNESS_NOTE,
        published_tenures=facts.tenures,
        reported_observations=facts.observations,
        sourced_vacancies=facts.vacancies,
    )


def group_seat_facts(
    seat_ids: Sequence[str],
    tenures: Iterable[TenureFactRow],
    observations: Iterable[ObservationFactRow],
    vacancies: Iterable[VacancyFactRow],
    evidence: Mapping[str, schemas.Evidence],
    *,
    effective_on: date,
) -> dict[str, SeatFacts]:
    """Fold the per-seat facts into one bundle each, converting rows to models on the way."""
    grouped: dict[str, SeatFacts] = {
        seat_id: SeatFacts(tenures=[], observations=[], vacancies=[]) for seat_id in seat_ids
    }
    for row in tenures:
        bundle = grouped.get(row.seat_id)
        if bundle is not None:
            bundle.tenures.append(
                tenure_fact(row, effective_on=effective_on, evidence=evidence[row.fact_id])
            )
    for observation_row in observations:
        bundle = grouped.get(observation_row.seat_id)
        if bundle is None:
            continue
        model = observation_fact(observation_row, evidence=evidence[observation_row.fact_id])
        if model is not None:
            bundle.observations.append(model)
    for vacancy_row in vacancies:
        bundle = grouped.get(vacancy_row.seat_id)
        if bundle is not None:
            bundle.vacancies.append(
                sourced_vacancy(
                    vacancy_row,
                    effective_on=effective_on,
                    evidence=evidence[vacancy_row.fact_id],
                )
            )
    return grouped


def finding_item(row: FindingRow, authoritative_revision: int | None) -> schemas.FindingItem:
    """One queue entry, with its age in revisions.

    `age_in_revisions` is NULL rather than 0 when the authoritative revision is unknown. An
    uncomputable age must not render as "raised by the command you just ran", which is the
    reading a 0 would get.
    """
    age = (
        authoritative_revision - row.first_seen_revision
        if authoritative_revision is not None
        else None
    )
    return schemas.FindingItem(
        finding_id=row.finding_id,
        kind=row.kind,
        assertion_id=row.assertion_id,
        detail=row.detail,
        first_seen_revision=row.first_seen_revision,
        last_seen_revision=row.last_seen_revision,
        age_in_revisions=age,
    )


# ──────────────────────────────────────────────────────────────────────────────
# The change stream — PURE. No connection, no clock, no settings.
# ──────────────────────────────────────────────────────────────────────────────

#: The keys the R4 publication diff puts in an event's `data`
#: (`application/publication.PublishedChange.data`). An envelope missing any of them is
#: reported as UNRECOGNISED rather than read half-way: a payload with no `change` verb
#: cannot distinguish a publication from a withdrawal, and guessing is how
#: `spine.occupancy.changed.v1` would announce a retraction as an appointment.
_PUBLISHED_FACT_KEYS: Final = (
    "change",
    "fact_id",
    "publication_id",
    "predicate",
    "subject_id",
)

#: Why an envelope could not be read, by case. Each is served as a required `reason` on
#: `UnrecognisedChange`, because "we did not recognise this" is only actionable with it.
_NO_DATA_OBJECT = (
    "the CloudEvents envelope carries no `data` object, so there is nothing to read. The "
    "event is reported with its type and position rather than dropped: `domain_events` is "
    "append-only and an unreadable row is still a committed change."
)
_UNKNOWN_PAYLOAD = (
    "the `data` object is not the R4 publication diff's shape (ADR-0014 makes that diff the "
    "only writer of this feed). Reported as unrecognised rather than read partially — a "
    "payload with no `change` verb cannot tell a publication from a withdrawal."
)
_UNKNOWN_VERB = (
    "the `change` verb is not one of published / republished / withdrawn. gov_os-9jj: the "
    "'changed' event type collapses all three, so the verb is the whole payload — an "
    "unrecognised one must not be rendered as any of them."
)


def feed_position(revision: int, event_index: int) -> schemas.FeedPosition:
    """A position in the feed. Public because the websocket loop reports positions too."""
    return schemas.FeedPosition(revision=revision, event_index=event_index)


def change_payload(envelope: Mapping[str, Any]) -> schemas.ChangePayload:
    """Read an event's CloudEvents `data`, or say it could not be read.

    Never raises and never partially reads. `domain_events.envelope` is JSONB on an
    append-only table, so this function's input is unconstrained by anything but a
    `event_type` pattern CHECK — an envelope from a retired or a future writer has to be
    REPORTABLE, because a validation error on one historical row would take down the whole
    page and a half-read payload would state something nobody wrote.
    """
    data = envelope.get("data")
    if not isinstance(data, Mapping):
        return schemas.UnrecognisedChange(
            shape=schemas.ChangePayloadShape.UNRECOGNISED,
            reason=_NO_DATA_OBJECT,
            payload_keys=sorted(str(key) for key in envelope),
        )
    keys = sorted(str(key) for key in data)
    if any(key not in data for key in _PUBLISHED_FACT_KEYS):
        return schemas.UnrecognisedChange(
            shape=schemas.ChangePayloadShape.UNRECOGNISED,
            reason=_UNKNOWN_PAYLOAD,
            payload_keys=keys,
        )
    verb = _enum_or_none(schemas.PublishedFactChangeVerb, _text_or_none(data["change"]))
    if verb is None:
        return schemas.UnrecognisedChange(
            shape=schemas.ChangePayloadShape.UNRECOGNISED,
            reason=_UNKNOWN_VERB,
            payload_keys=keys,
        )
    return schemas.PublishedFactChange(
        shape=schemas.ChangePayloadShape.PUBLISHED_FACT,
        change=verb,
        fact_id=str(data["fact_id"]),
        publication_id=str(data["publication_id"]),
        predicate=str(data["predicate"]),
        subject_id=str(data["subject_id"]),
        # Null on a withdrawal, which has no mode. `_enum_or_none` withholds rather than
        # raising on a mode outside the vocabulary — the same recoverable-failure choice
        # every other field in this module makes.
        publication_mode=_enum_or_none(
            PublicationMode, _text_or_none(data.get("publication_mode"))
        ),
    )


def _text_or_none(value: Any) -> str | None:
    """A JSONB value as a string, or `None` if it is not one. No coercion of numbers."""
    return value if isinstance(value, str) else None


def change_event(row: ChangeEventRow) -> schemas.ChangeEvent:
    """One `domain_events` row as the wire shape. `subject` is the CloudEvents subject."""
    return schemas.ChangeEvent(
        event_id=row.event_id,
        position=feed_position(row.revision, row.event_index),
        event_type=row.event_type,
        subject=_text_or_none(row.envelope.get("subject")),
        created_at=row.created_at,
        payload=change_payload(row.envelope),
    )


def continuity(
    previous: tuple[int, int] | None, current: tuple[int, int]
) -> schemas.FeedContinuity:
    """How `current` follows `previous`. THE FUNCTION THE GAP RULE LIVES IN.

    `previous=None` means "nothing has been delivered yet and the read started at the
    beginning of the feed", so the predecessor is revision 0 — before the first revision a
    dataset can have (`domain_events.revision >= 1` by CHECK). It does NOT mean "unknown":
    a caller resuming from a cursor or starting a socket behind the head passes the real
    predecessor, which is why `change_start_position` reads one row further back than the
    window it is opening.

    Three answers, and the first two must never be confused:

    * `contiguous` — the immediately preceding feed position was delivered.
    * `revisions_without_events` — the revision advanced by more than one and the skipped
      revisions hold no event. ACCOUNTED silence, and the normal case: eighteen of the
      twenty-two predicates map to no event type at all, so most committed revisions
      announce nothing. Rendering this as data loss would make the stream cry wolf.
    * `undelivered` — the interval cannot be accounted for. SOMETHING WAS MISSED.

    The third is reachable in two ways that look alike and are not: a feed that went
    backwards, and a revision whose slice does not start at `event_index = 0`. Both are
    unreachable through the schema — the boundary assigns indexes with `enumerate` inside
    one transaction, and revisions are allocated as `current + 1` under the dataset lock —
    which is exactly why neither is silently treated as contiguous. An impossible state
    that cannot be reported is an impossible state that gets believed.
    """
    previous_revision = previous[0] if previous is not None else 0
    revision, event_index = current

    if previous is not None and revision == previous[0]:
        if event_index == previous[1] + 1:
            return schemas.ContinuityContiguous(status=schemas.FeedContinuityStatus.CONTIGUOUS)
        return schemas.ContinuityUndelivered(
            status=schemas.FeedContinuityStatus.UNDELIVERED,
            after=feed_position(*previous),
            reason=(
                f"revision {revision}'s feed slice jumped from event_index {previous[1]} to "
                f"{event_index}. The command boundary assigns indexes with `enumerate` "
                f"inside ONE transaction, so a slice is contiguous from 0 or absent "
                f"entirely — this stream cannot account for the missing index."
            ),
        )

    if revision <= previous_revision:
        return schemas.ContinuityUndelivered(
            status=schemas.FeedContinuityStatus.UNDELIVERED,
            after=feed_position(*(previous if previous is not None else (revision, event_index))),
            reason=(
                f"the feed went backwards: revision {revision} arrived after "
                f"{previous_revision}. Revisions are allocated as `current + 1` under the "
                f"`dataset_state` lock (SPEC §9.2), so this ordering is unreachable through "
                f"the schema and the stream will not present it as a sequence."
            ),
        )

    if event_index != 0:
        return schemas.ContinuityUndelivered(
            status=schemas.FeedContinuityStatus.UNDELIVERED,
            after=feed_position(*(previous if previous is not None else (previous_revision, 0))),
            reason=(
                f"revision {revision}'s feed slice begins at event_index {event_index} "
                f"rather than 0, so its first event(s) are not accounted for. Indexes are "
                f"assigned from 0 in one transaction; a slice starting elsewhere is a hole, "
                f"not a silent revision."
            ),
        )

    if revision == previous_revision + 1:
        return schemas.ContinuityContiguous(status=schemas.FeedContinuityStatus.CONTIGUOUS)

    return schemas.ContinuityRevisionsWithoutEvents(
        status=schemas.FeedContinuityStatus.REVISIONS_WITHOUT_EVENTS,
        from_revision=previous_revision + 1,
        to_revision=revision - 1,
        count=revision - 1 - previous_revision,
    )


def change_entries(
    rows: Sequence[ChangeEventRow], *, after: tuple[int, int] | None
) -> list[schemas.ChangeEntry]:
    """Pair each event with how it follows the one before it, in feed order.

    `after` is the page's exclusive lower bound — the cursor's position, or `None` at the
    start of the feed. The predecessor of the first row is therefore known rather than
    assumed, which is what makes every entry's continuity an assertion the read can
    defend.
    """
    entries: list[schemas.ChangeEntry] = []
    previous = after
    for row in rows:
        current = (row.revision, row.event_index)
        entries.append(
            schemas.ChangeEntry(event=change_event(row), continuity=continuity(previous, current))
        )
        previous = current
    return entries


def revisions_without_events(entries: Sequence[schemas.ChangeEntry]) -> int:
    """Committed revisions in this window that announced nothing.

    Summed from the entries' own continuity rather than computed a second way, so the
    page-level number and the per-entry ones cannot disagree. An `undelivered` entry
    contributes NOTHING here: its interval is unaccounted, and counting it as silence is
    precisely the collapse the two statuses exist to prevent.
    """
    return sum(
        entry.continuity.count
        for entry in entries
        if isinstance(entry.continuity, schemas.ContinuityRevisionsWithoutEvents)
    )


def change_window(
    entries: Sequence[schemas.ChangeEntry], *, after: tuple[int, int] | None
) -> schemas.ChangeWindow:
    """The bounds of what this page proved, stated rather than left to be inferred."""
    return schemas.ChangeWindow(
        after=feed_position(*after) if after is not None else None,
        through=entries[-1].event.position if entries else None,
        revisions_without_events=revisions_without_events(entries),
    )


# ──────────────────────────────────────────────────────────────────────────────
# Digests — PURE. Four kinds, four shapes, four questions.
# ──────────────────────────────────────────────────────────────────────────────

#: Which content-derived identifiers are PERMANENT PROMISES and which are recomputable.
#:
#: Derived from `domain/fact_identity`'s own module docstring: `fact_id`,
#: `publication_id`, `derivation_id` and `conflict_id` are permanent because
#: `fact_versions` is append-only, `published_facts` holds one pointer per `fact_id`, and
#: a graph edge carries both ids so an old edge can still be explained by its original
#: records — "there is therefore no migration that fixes a wrong identity". The other five
#: identify rows in current-state projections or append-only intake tables and exist so a
#: re-run recognises what it already wrote.
#:
#: Written as a mapping over every segment rather than as a list of the permanent four, so
#: a tenth identifier kind added to `CONTENT_ID_SEGMENTS` fails a test instead of silently
#: defaulting to one answer or the other.
_CONTENT_ID_PERMANENCE: Final[Mapping[str, schemas.ContentIdPermanence]] = {
    fact_identity.FACT_SEGMENT: schemas.ContentIdPermanence.PERMANENT,
    fact_identity.PUBLICATION_SEGMENT: schemas.ContentIdPermanence.PERMANENT,
    fact_identity.DERIVATION_SEGMENT: schemas.ContentIdPermanence.PERMANENT,
    fact_identity.CONFLICT_SEGMENT: schemas.ContentIdPermanence.PERMANENT,
    fact_identity.FINDING_SEGMENT: schemas.ContentIdPermanence.RECOMPUTABLE,
    fact_identity.TENURE_SEGMENT: schemas.ContentIdPermanence.RECOMPUTABLE,
    fact_identity.EVIDENCE_SEGMENT: schemas.ContentIdPermanence.RECOMPUTABLE,
    fact_identity.ASSERTION_SEGMENT: schemas.ContentIdPermanence.RECOMPUTABLE,
    fact_identity.DECISION_SEGMENT: schemas.ContentIdPermanence.RECOMPUTABLE,
}

_NO_DATASET_ROW = (
    "no `dataset_state` row was read, so there is no configuration fingerprint to report. "
    "This is an uninitialised or unmigrated database, not a configuration of nothing."
)
_NO_CONFIGURATION_DIGEST = (
    "`dataset_state.configuration_digest` holds the column's own default (an empty string), "
    "so no control configuration has been digested yet. Served as unavailable rather than as "
    "an empty digest — a blank hash rendered in a digest column reads as a value."
)
_NO_CHECKPOINT = (
    "the projector has never written a `projection_checkpoints` row for this epoch, so the "
    "graph has no fingerprint. That is not 'the graph is unchanged' and not 'the graph is "
    "empty' — nothing has reported on it."
)
_CHECKPOINT_WITHOUT_DIGEST = (
    "a `projection_checkpoints` row exists for this epoch and its `graph_digest` is NULL: the "
    "projector has run and recorded no fingerprint. Distinct from never having run, and from "
    "a fingerprint that happens to match."
)


def content_id_kinds() -> list[schemas.ContentDerivedIdKind]:
    """Every content-derived identifier family, with its permanence.

    Built from `fact_identity.CONTENT_ID_SEGMENTS` rather than from a list written here, so
    the surface cannot fall behind the module that mints the ids. `FINDING_SEGMENT` was
    once missing from that tuple while `finding_id` minted it, and the omission was
    invisible because every test over the tuple passes on a subset.
    """
    return [
        schemas.ContentDerivedIdKind(
            segment=segment,
            urn_prefix=(f"{URN_PREFIX}{segment}:{fact_identity.DIGEST_ALGORITHM}:"),
            permanence=_CONTENT_ID_PERMANENCE[segment],
        )
        for segment in fact_identity.CONTENT_ID_SEGMENTS
    ]


def configuration_fingerprint(
    header: DatasetHeader | None,
) -> schemas.ConfigurationFingerprint:
    """`dataset_state.configuration_digest`, or a stated reason there is none."""
    if header is None:
        return schemas.ConfigurationFingerprintUnavailable(
            state=schemas.ConfigurationFingerprintState.UNAVAILABLE,
            reason=_NO_DATASET_ROW,
        )
    if not header.configuration_digest:
        return schemas.ConfigurationFingerprintUnavailable(
            state=schemas.ConfigurationFingerprintState.UNAVAILABLE,
            reason=_NO_CONFIGURATION_DIGEST,
        )
    return schemas.ConfigurationFingerprintRecorded(
        state=schemas.ConfigurationFingerprintState.RECORDED,
        configuration_digest=header.configuration_digest,
        configuration_revision=header.configuration_revision,
    )


def graph_fingerprint(row: GraphCheckpointRow | None) -> schemas.GraphFingerprint:
    """`projection_checkpoints.graph_digest`, or a stated reason there is none.

    The two absences get DIFFERENT reasons and that is the point: "the projector has never
    run for this epoch" and "the projector ran and recorded no fingerprint" are different
    operational facts, and a single null would make them one.
    """
    if row is None:
        return schemas.GraphFingerprintUnavailable(
            state=schemas.GraphFingerprintState.UNAVAILABLE, reason=_NO_CHECKPOINT
        )
    if row.graph_digest is None:
        return schemas.GraphFingerprintUnavailable(
            state=schemas.GraphFingerprintState.UNAVAILABLE, reason=_CHECKPOINT_WITHOUT_DIGEST
        )
    return schemas.GraphFingerprintRecorded(
        state=schemas.GraphFingerprintState.RECORDED,
        graph_digest=row.graph_digest,
        applied_revision=row.applied_revision,
    )


def digest_inventory(
    *,
    header: DatasetHeader | None,
    evidence: EvidenceDigestCounts,
    artifacts: Sequence[RuleArtifactRow],
    checkpoint: GraphCheckpointRow | None,
) -> schemas.DigestInventory:
    """The four digest families, each in its own shape.

    FOUR FIELDS AND NOT A LIST. The four answer different questions —
    `content_sha256` is integrity of retrieved bytes, `artifact_digest` is integrity of
    the rule that ran, a content-derived id is IDENTITY and not integrity at all, and
    `configuration_digest`/`graph_digest` are state fingerprints — and a uniform
    `{label, hash}` row would let a renderer put them in one column headed "hash", which
    is exactly the collapse that makes a matching `fact_id` look like a verified download.
    """
    return schemas.DigestInventory(
        content_bytes=schemas.ContentByteDigests(
            kind=schemas.DigestKind.CONTENT_BYTES,
            evidence_records=evidence.evidence_records,
            with_digest=evidence.with_content_sha256,
            without_digest=evidence.evidence_records - evidence.with_content_sha256,
        ),
        rule_artifacts=schemas.RuleArtifactDigests(
            kind=schemas.DigestKind.RULE_ARTIFACT,
            registrations=[
                schemas.RuleArtifactRegistration(
                    rule_id=row.rule_id,
                    rule_version=row.rule_version,
                    artifact_digest=row.artifact_digest,
                    active=row.active,
                    registered_at=row.registered_at,
                )
                for row in artifacts
            ],
        ),
        content_derived_ids=schemas.ContentDerivedIdentity(
            kind=schemas.DigestKind.CONTENT_DERIVED_ID,
            kinds=content_id_kinds(),
        ),
        state_fingerprints=schemas.StateFingerprints(
            kind=schemas.DigestKind.STATE_FINGERPRINT,
            configuration=configuration_fingerprint(header),
            graph=graph_fingerprint(checkpoint),
        ),
    )


__all__ = [
    "DEFAULT_LIMIT",
    "FRESHNESS",
    "FRESHNESS_NOTE",
    "MAX_LIMIT",
    "ChangeEventRow",
    "CursorError",
    "DatasetHeader",
    "EvidenceDigestCounts",
    "EvidenceRow",
    "FindingRow",
    "GraphCheckpointRow",
    "ObservationFactRow",
    "PersonRow",
    "PostgresReads",
    "RuleArtifactRow",
    "SeatFacts",
    "SeatRow",
    "SpineReads",
    "TenureFactRow",
    "VacancyFactRow",
    "cardinality_of",
    "change_entries",
    "change_event",
    "change_payload",
    "change_window",
    "clamp_limit",
    "configuration_fingerprint",
    "content_id_kinds",
    "continuity",
    "decode_cursor",
    "digest_inventory",
    "encode_cursor",
    "exclusivity_of",
    "feed_position",
    "evidence_summary",
    "finding_item",
    "graph_fingerprint",
    "group_evidence",
    "group_seat_facts",
    "observation_fact",
    "occupancy_of",
    "provenance",
    "revisions_without_events",
    "seat_detail",
    "seat_summary",
    "sourced_vacancy",
    "tenure_fact",
]
