"""Response models for the spine's HTTP surface.

WHY THESE EXIST AT ALL. Every handler originally returned `dict[str, Any]`, so
FastAPI emitted `{"type": "object", "additionalProperties": true}` for each 200 and
the schema carried **zero component schemas**. A TypeScript client generated from
that would be `Record<string, unknown>` everywhere — worse than no client, because
it would *look* typed while carrying nothing.

SPEC §16 requires generated API schemas, and ADR-0013 §5 makes a generated client
the only way a consumer may depend on the spine. Both are empty promises unless the
handlers declare real models. So: a concrete model per endpoint, and a test that
fails if one goes missing.

The design point worth preserving: `ProjectionStatus` keeps `authoritative_revision`
and `projection_revision` as two separate, separately-nullable fields. SPEC §13.1
forbids mixing a graph revision and a canonical revision into one
apparently-single-revision result, and ADR-0007 makes a whole screen depend on the
distinction. A typed model is where that separation becomes hard to lose — a `dict`
invites passing one blob around until nobody can tell which store answered.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from catalyst_spine.domain.enums import (
    Capacity,
    CardinalityOpenness,
    EndOpenness,
    ExclusivityState,
    Freshness,
    LifecycleStatus,
    OccupancyStatus,
    PublicationMode,
    SelectionMethod,
    StartOpenness,
)
from catalyst_spine.domain.temporal import Containment


class ProjectionState(StrEnum):
    """How the Neo4j projection stands relative to PostgreSQL.

    An enum rather than a free string so a consumer can exhaustively switch, and so a
    typo becomes a validation error instead of a silently-unhandled branch.
    """

    #: No migrations applied and no seed imported. The scaffold's resting state.
    NOT_INITIALISED = "not_initialised"
    #: projection_revision == authoritative_revision for the same epoch.
    CURRENT = "current"
    #: The graph is behind. NOT an error — ADR-0001 makes this an expected condition,
    #: and SPEC §9.3 forbids a projection delay turning a committed command into a
    #: failed one.
    LAGGING = "lagging"
    #: Neo4j is unreachable. Canonical reads and commands keep working.
    UNAVAILABLE = "unavailable"
    #: The graph's epoch does not match PostgreSQL's. Requires an explicit reset or
    #: rebuild; the projector must never silently regress (POSTGRES_PROJECTION §5).
    EPOCH_MISMATCH = "epoch_mismatch"


class PostgresProbe(BaseModel):
    """PostgreSQL reachability. `ok` gates readiness."""

    ok: bool = Field(description="True when a trivial query succeeded.")
    host: str
    port: int | None = None
    error: str | None = Field(
        default=None,
        description="Failure reason, credentials redacted. Null when ok.",
    )


class GraphProbe(BaseModel):
    """Neo4j reachability.

    Deliberately `available` rather than `ok`: this probe never gates readiness, and
    naming it `ok` would invite someone to AND it into a health check. An unavailable
    graph degrades the product; it does not break it (ADR-0001).
    """

    available: bool
    uri: str
    projection_state: ProjectionState | None = None
    error: str | None = Field(default=None, description="Failure reason, credentials redacted.")


class LiveResponse(BaseModel):
    """`/health/live` — process liveness. Makes no dependency calls, by contract."""

    status: str = Field(description="Always 'live' if the process is answering.")
    version: str


class ReadyResponse(BaseModel):
    """`/health/ready` — readiness for canonical reads and commands.

    Depends on PostgreSQL ONLY. Neo4j is reported separately at `/health/graph` and
    must never influence this answer.
    """

    status: str = Field(description="'ready' | 'not_ready'")
    postgres: PostgresProbe
    note: str


class GraphResponse(BaseModel):
    """`/health/graph` — always 200, even when the graph is down.

    An unavailable graph is a *reported condition*, not a failed request: the caller
    needs to read "unavailable" without handling an error.
    """

    graph: GraphProbe


class ProjectionStatus(BaseModel):
    """`/v1/projection-status` — the two-revision contract, typed.

    This is the model that makes ADR-0001 observable. Every consumer can tell "saved"
    from "visible in the graph" without guessing, which is what lets the UI say
    "saved; graph updating" instead of either lying or blocking.
    """

    dataset_id: str
    dataset_epoch: str | None = Field(
        default=None,
        description="UUID identifying this dataset incarnation. A changed epoch invalidates cursors.",
    )
    authoritative_revision: int | None = Field(
        default=None,
        description="PostgreSQL's committed revision. THE canonical one.",
    )
    projection_revision: int | None = Field(
        default=None,
        description="The revision Neo4j has actually applied. May trail the authoritative one.",
    )
    projection_state: ProjectionState
    lag: int | None = Field(
        default=None,
        description="authoritative_revision - projection_revision, or null when either is unknown.",
    )
    detail: str | None = Field(
        default=None,
        description="Human-readable explanation. Never load-bearing — parse the fields, not this.",
    )


# ──────────────────────────────────────────────────────────────────────────────
# The canonical read surface — SPEC §13.1, ADR-0007, ADR-0015 §7
# ──────────────────────────────────────────────────────────────────────────────
#
# THE ONE RULE THESE MODELS EXIST TO MAKE STRUCTURAL: **absence may only ever
# withhold, never grant.** Four places in this file are where that rule would
# otherwise be lost, and each is a DISCRIMINATED UNION rather than a nullable
# field, so collapsing it is a type error instead of a rendering accident:
#
#   1. `SeatOccupancy`. A seat with no published occupant is NOT vacant. It is
#      either `explicitly_vacant` — which REQUIRES a sourced vacancy statement,
#      because `OccupancyExplicitlyVacant.sourced_by` is a required non-empty
#      list — or `unknown`, which carries a reason and has **no occupant field at
#      all**. `occupant: null` for both would collapse the distinction the whole
#      schema exists to preserve (SPEC §6.2: "No occupant record means `unknown`,
#      not `explicitly_vacant`").
#
#   2. `TenureStart` / `TenureEnd` / `SeatCardinality`. ADR-0009's discriminator
#      pattern: when a value can be absent, the absence carries its own reason. An
#      open end is `valid_to IS NULL` PLUS a stated `end_openness` — never a
#      far-future sentinel, and never flattened into an `is_current` boolean.
#      `SeatCardinalityUnknown` has no `count` field, because serving the stored
#      default `1` for an unsourced cardinality is precisely what ADR-0016 §3
#      refuses.
#
#   3. `Exclusivity`. `not_evaluated` means NOBODY LOOKED, and
#      `ExclusivityNotEvaluated.note` is required, so the API cannot report an
#      unchecked publication without saying why it is unchecked. "Published and
#      silently unchecked" must not be byte-indistinguishable from "published and
#      verified" (`domain/enums.py::ExclusivityState`).
#
#   4. `Evidence`. ADDED LAST, AFTER THE COLLAPSE IT PREVENTS HAD ALREADY SHIPPED,
#      which is why it is worth naming here rather than only at the type. `evidence`
#      was a `list[EvidenceSummary]`, so a fact with no linked evidence and a fact
#      whose support chain could not be resolved AT ALL both served `[]` and both
#      rendered as "0 evidence record(s)". Nothing wrote the `derivations` ledger, so
#      the second case was every published fact in the dataset — 346 of them asserting
#      "unsupported" over 1,340 live evidence links. There is now no way to spell
#      "linked, with nothing in it": `EvidenceLinked.records` is non-empty by
#      constraint, and the two absences each carry a required reason.
#
# Currency is reported as `Containment` — three-valued `yes`/`no`/`unknown`, the
# domain's own vocabulary — and never as a boolean. A boolean has to pick a side
# for an undetermined interval, and both picks are wrong (see
# `domain/temporal.py::Containment`).


class CanonicalModel(BaseModel):
    """The base for every canonical read model. ONE config line, and it is load-bearing.

    `json_schema_serialization_defaults_required` marks a field that has a default as REQUIRED
    in the serialization-mode schema, which is the mode FastAPI uses for a response. Without
    it every `list` field with a `default_factory` emits as optional, and the generated
    TypeScript becomes `items?: Seat[] | undefined` — so a consumer has to write `?? []` at
    every call site, and `?? []` is precisely the construct that turns a missing field into an
    empty list. "We did not serve it" and "there are none" would then be the same value in the
    renderer, which is the collapse this whole surface exists to prevent.

    The server always emits these fields, so declaring them required is accurate rather than
    optimistic. Scoped to the canonical models rather than applied to `BaseModel` globally: the
    platform health models are already consumed by the shell and their nullability is part of a
    contract this change has no business altering.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class StoreName(StrEnum):
    """WHICH STORE answered. ADR-0015 §7's `store` discriminant, server side.

    PostgreSQL is authoritative and Neo4j is a disposable projection (ADR-0001), so a
    consumer must never have to guess which one a value came from. The TypeScript side
    makes the two nominally non-interchangeable via `Sourced<T, P>`; this is the field
    that discriminant is read from.

    `PROJECTION` is declared but nothing here produces it: every endpoint in this module
    reads PostgreSQL. It is listed so the vocabulary is closed from the start rather than
    widened when the graph slice lands.
    """

    CANONICAL = "canonical"
    PROJECTION = "projection"


class CanonicalProvenance(CanonicalModel):
    """Where an authoritative read came from, and as of when.

    DELIBERATELY CARRIES NO PROJECTION FIELDS. A canonical read's freshness is not a
    function of graph lag, and a `projection_revision` here would invite exactly the
    merge SPEC §13.1 prohibits: "Never silently mix old graph edges with current
    PostgreSQL leadership fields into a supposedly single-revision result." Graph lag is
    answered at `/v1/projection-status`, separately, by the shell.

    `authoritative_revision` and `dataset_epoch` are NULLABLE because an uninitialised
    database has neither. A null revision means "no `dataset_state` row was read", which
    is a different statement from "revision 0" and must not render as one.
    """

    store: Literal[StoreName.CANONICAL] = Field(
        description="Always 'canonical'. PostgreSQL answered this read (ADR-0001)."
    )
    dataset_id: str
    dataset_epoch: str | None = Field(
        default=None,
        description="UUID identifying this dataset incarnation. Null when uninitialised.",
    )
    authoritative_revision: int | None = Field(
        default=None,
        description="PostgreSQL's committed revision. Null when no dataset_state row exists.",
    )
    effective_on: date = Field(
        description=(
            "The SERVER-CAPTURED date every temporal filter in this response was evaluated "
            "against. SPEC §6.3 requires this rather than a stored `is_current` bit, "
            "'which becomes wrong when a date boundary passes'."
        )
    )


# ── Discriminated absence 1: a seat's cardinality (ADR-0016 §3) ───────────────


class SeatCardinalityFixed(CanonicalModel):
    """N is fixed AND the instrument fixing it has been retrieved."""

    openness: Literal[CardinalityOpenness.FIXED]
    count: int
    basis: str = Field(description="The retrieved instrument. Required in this state.")


class SeatCardinalityBasisUnretrieved(CanonicalModel):
    """N is fixed, but the authority fixing it has not been retrieved.

    "Eight, per a statute we have not retrieved" is a real state and not the same as
    "we have no idea how many" — the first supports eight published occupants with a
    recorded gap in the citation (ADR-0016 §3).
    """

    openness: Literal[CardinalityOpenness.FIXED_BASIS_UNRETRIEVED]
    count: int
    # NO `basis` FIELD. `fixed` is unavailable without a retrieved instrument, so the
    # discriminator already says there is none — a `basis: null` here would re-encode the
    # same absence as a nullable field, which is the shape this whole union replaces. It
    # was also measured to be fragile: `openapi-fetch`'s `FetchResponse` drops a property
    # typed exactly `null`, so the generated client and the component type disagreed and
    # `yarn lint` failed on a field that carried no information either way.


class SeatCardinalityUnknown(CanonicalModel):
    """Nobody has sourced how many people this seat holds.

    **NO `count` FIELD.** `seats.cardinality` is NOT NULL with a server default of 1, so
    a row in this state carries a 1 that means nothing. Serving it would be ADR-0016 §3's
    named failure: "defaulting to 1 and silently throwing conflicts on its second
    occupant". The field is absent so a consumer cannot read a number that was never
    established.
    """

    openness: Literal[CardinalityOpenness.UNKNOWN]


SeatCardinality = Annotated[
    SeatCardinalityFixed | SeatCardinalityBasisUnretrieved | SeatCardinalityUnknown,
    Field(discriminator="openness"),
]


# ── Discriminated absence 2: the bounds of a tenure (ADR-0009) ────────────────


class TenureStartDated(CanonicalModel):
    """An established beginning."""

    kind: Literal["dated"]
    on: date


class TenureStartOpen(CanonicalModel):
    """No established beginning, and the reason it is absent.

    The two reasons are not the same claim: a statute with a contingent effective date
    has a start that is *defined and not yet determined*; a roster observation has a
    start that was simply *never observed* (`domain/enums.py::StartOpenness`).
    """

    kind: Literal["open"]
    openness: StartOpenness


TenureStart = Annotated[TenureStartDated | TenureStartOpen, Field(discriminator="kind")]


class TenureEndDated(CanonicalModel):
    """A known end. Half-open: `on` is the first day NOT covered."""

    kind: Literal["dated"]
    on: date


class TenureEndOpen(CanonicalModel):
    """No recorded end, and WHY. Never a far-future sentinel date.

    Only `continues` may support a current tenure. `end_unknown` supporting one would be
    "unknown is not vacancy" inverted — publishing a current officeholder on the strength
    of not having looked. A sentinel date would make every containment query silently
    answer "current" (ADR-0009).
    """

    kind: Literal["open"]
    openness: EndOpenness


TenureEnd = Annotated[TenureEndDated | TenureEndOpen, Field(discriminator="kind")]


# ── Discriminated absence 3: whether exclusivity was checked at all ───────────


class ExclusivityEnforcedByDatabase(CanonicalModel):
    """A `published_tenures` row exists and the partial exclusion constraint covers it.

    The strongest state, and the only one PostgreSQL itself guarantees.
    """

    state: Literal[ExclusivityState.ENFORCED_BY_DATABASE]


class ExclusivityEnforcedByApplication(CanonicalModel):
    """Checked by the application under the dataset lock, because the database cannot."""

    state: Literal[ExclusivityState.ENFORCED_BY_APPLICATION]


class ExclusivityNotEvaluated(CanonicalModel):
    """NOBODY LOOKED. Not an error and not a conflict — an absent assurance.

    `note` is REQUIRED, mirroring the database's own
    `an_unevaluated_exclusivity_states_why` biconditional: `not_evaluated` with no reason
    is the state a reader cannot act on. A consumer that renders this the same as
    `enforced_by_database` has made the exact mistake the three-valued enum exists to
    prevent.
    """

    state: Literal[ExclusivityState.NOT_EVALUATED]
    note: str = Field(description="Why nobody could check. Required in this state.")


Exclusivity = Annotated[
    ExclusivityEnforcedByDatabase | ExclusivityEnforcedByApplication | ExclusivityNotEvaluated,
    Field(discriminator="state"),
]


# ── Evidence ──────────────────────────────────────────────────────────────────


class EvidenceSummary(CanonicalModel):
    """Compact provenance for one evidence record. SPEC §5.1.

    `source_url` is an UPSTREAM locator and is allowed here; ADR-0005's prohibition is on
    persisting a URL derived from our own URN. No credential, connection string or
    settings value is ever included — `artifact_ref` is a content address
    (`eco://sha256/<hex>`) and is NOT resolved, which is what keeps the spine runnable
    with no object store (ADR-0013 §5b).
    """

    evidence_id: str
    source_system_id: str
    source_kind: str
    source_url: str | None = None
    retrieved_at: datetime
    excerpt: str | None = None
    content_sha256: str | None = None
    artifact_ref: str | None = None
    artifact_resolved: Literal[False] = Field(
        default=False,
        description=(
            "Always false. The spine stores an artifact ref and does not resolve it; a "
            "true value here would claim a verification that did not happen."
        ),
    )


# ── Discriminated absence 4: WHY a fact shows no evidence ─────────────────────


class EvidenceResolution(StrEnum):
    """Whether the support chain was walked, and what it found. Closed, three-valued.

    An API-local vocabulary, following `ProjectionState` and `UnknownOccupancyReason`: no
    CHECK constraint carries these values, and `domain/enums.py` is reserved for the
    vocabularies the database enforces.

    THIS EXISTS BECAUSE `evidence: []` MEANT TWO DIFFERENT THINGS AND SAID SO ONCE. A fact
    with no evidence record linked to its premises, and a fact whose support ledger could not
    be resolved at all, both served the empty list — and the frontend rendered both as
    "0 evidence record(s)", which a reader takes as "this claim is unsupported". For the
    whole life of the publication path the second case was EVERY published fact, because
    nothing wrote `derivations`; 346 facts reported zero evidence over 1,340 live
    `assertion_evidence` links. An absence rendering as a finding.
    """

    #: At least one evidence record resolved through the chain.
    LINKED = "linked"
    #: The chain resolved and reached no evidence record. A real, reportable answer.
    NONE_LINKED = "none_linked"
    #: The chain could not be walked. NOT an answer about evidence.
    UNRESOLVABLE = "unresolvable"


class EvidenceLinked(CanonicalModel):
    """Evidence resolved through `fact → derivation → premise assertions → evidence`.

    `records` is NON-EMPTY by constraint (`min_length=1`), which is what makes the collapse
    this union exists to prevent unrepresentable rather than merely discouraged: there is no
    way to spell "linked, with nothing in it".
    """

    resolution: Literal[EvidenceResolution.LINKED]
    records: list[EvidenceSummary] = Field(
        min_length=1,
        description=(
            "Distinct evidence records. Two eligible derivations sharing a premise "
            "contribute one record, not two — repetition of one source is not independent "
            "corroboration (SPEC §5.5)."
        ),
    )


class EvidenceNoneLinked(CanonicalModel):
    """The chain resolved, and no evidence record is linked to any premise.

    An answer, and a weak claim: this fact has eligible support, and that support cites no
    retrieved source. `reason` is REQUIRED for the same purpose as
    `ExclusivityNotEvaluated.note` — a state a reader cannot act on is not served without the
    sentence that makes it actionable.
    """

    resolution: Literal[EvidenceResolution.NONE_LINKED]
    reason: str = Field(description="Why the chain resolved to nothing. Required in this state.")


class EvidenceUnresolvable(CanonicalModel):
    """NOBODY COULD LOOK. The support ledger does not resolve, so evidence is UNKNOWN.

    Not an error and not an absence of evidence — an absent answer. A consumer that renders
    this as "0 evidence records" has made the exact mistake this union exists to prevent, and
    the field is named `resolution` rather than `count` so that the mistake requires ignoring
    a value rather than merely failing to read one.
    """

    resolution: Literal[EvidenceResolution.UNRESOLVABLE]
    reason: str = Field(description="Why the chain could not be walked. Required in this state.")


Evidence = Annotated[
    EvidenceLinked | EvidenceNoneLinked | EvidenceUnresolvable,
    Field(discriminator="resolution"),
]


# ── The published facts behind a seat ─────────────────────────────────────────


class TenureFact(CanonicalModel):
    """One published OCCUPIES fact: a supported service interval.

    `covers_effective_on` is THREE-VALUED on purpose and there is deliberately no
    `is_current` boolean. For an interval whose end is `end_unknown`, a day after the
    start is neither covered nor uncovered — it is undetermined, and a boolean has to
    pick one. Picking true publishes a tenure nobody established; picking false erases
    one that may be real (`domain/temporal.py::Containment`).

    `supports_current_tenure` is the stricter question — only `continues` with an
    established start can answer yes — and it is reported separately rather than merged,
    because the two answers differ for exactly the intervals that matter.
    """

    fact_id: str
    publication_id: str
    publication_mode: PublicationMode
    revision: int
    seat_id: str
    seat_name: str
    person_id: str
    person_name: str
    capacity: Capacity | None = Field(
        default=None,
        description=(
            "Acting, substantive and delegated performance are never collapsed (SPEC "
            "§3.3). Null only if a stored fact is missing the qualifier the predicate "
            "registry requires — reported rather than defaulted to 'substantive'."
        ),
    )
    start: TenureStart
    end: TenureEnd
    covers_effective_on: Containment
    supports_current_tenure: bool = Field(
        description=(
            "Whether this interval can support a CURRENT published tenure at "
            "`effective_on`. False for `end_unknown` and `ended_date_unrecorded` whatever "
            "the dates say, and for an unestablished start (ADR-0009)."
        )
    )
    exclusivity: Exclusivity
    evidence: Evidence = Field(
        description=(
            "Its evidence, or a stated reason why none resolved. A discriminated union, "
            "never a list: 'no evidence is linked' and 'the support chain could not be "
            "walked' are different claims and must not share a representation."
        )
    )


class ReportedOccupantFact(CanonicalModel):
    """One published REPORTED_OCCUPANT fact: a DATED OBSERVATION, not a tenure.

    SPEC §6.1: a roster "cannot establish the legal appointment date or the beginning of
    the person's tenure". So this model has an `observed_on` and no interval at all, and
    `supports_current_tenure` is absent rather than false-by-convention — there is no
    interval here for the question to be asked of.
    """

    fact_id: str
    publication_id: str
    publication_mode: PublicationMode
    seat_id: str
    person_id: str
    person_name: str
    observed_on: date
    evidence: Evidence = Field(
        description=(
            "Its evidence, or a stated reason why none resolved. A discriminated union, "
            "never a list: 'no evidence is linked' and 'the support chain could not be "
            "walked' are different claims and must not share a representation."
        )
    )


class SourcedVacancy(CanonicalModel):
    """A published VACANCY_STATUS fact asserting this office is vacant.

    SPEC §6.2: "Vacancy requires a supported vacancy statement or interval. Known
    departure of the last recorded occupant alone does not establish an indefinitely
    vacant current office." This model is the only thing that can put a seat into
    `explicitly_vacant`, and it carries its own evidence.
    """

    fact_id: str
    publication_id: str
    publication_mode: PublicationMode
    status_asserted: OccupancyStatus
    start: TenureStart | None = None
    end: TenureEnd | None = None
    observed_on: date | None = None
    covers_effective_on: Containment
    evidence: Evidence = Field(
        description=(
            "Its evidence, or a stated reason why none resolved. A discriminated union, "
            "never a list: 'no evidence is linked' and 'the support chain could not be "
            "walked' are different claims and must not share a representation."
        )
    )


# ── The occupancy union. THE load-bearing distinction. ────────────────────────


class UnknownOccupancyReason(StrEnum):
    """WHY occupancy is unknown. Closed, because each member names a different remedy.

    An API-local vocabulary, following the precedent `ProjectionState` sets in this file:
    `domain/enums.py` is the source of truth for every discriminator that reaches a CHECK
    constraint, and nothing here is stored.

    The members exist so that `unknown` is never bare. A reader who cannot tell "nobody
    has researched this office" from "the last recorded term expired" will reach for the
    convenient reading, and the convenient reading of an expired term is "vacant" — which
    SPEC §6.2 forbids in those words.
    """

    #: No published occupancy fact, no observation, no vacancy statement. Unresearched.
    NO_PUBLISHED_OCCUPANCY_FACT = "no_published_occupancy_fact"

    #: Published tenures exist and every one of them definitively ended before
    #: `effective_on`. SPEC §6.2: "Expiration of the last known term does not prove
    #: nobody subsequently filled the seat." NOT vacancy.
    LAST_KNOWN_TENURE_ENDED = "last_known_tenure_ended"

    #: A published tenure neither covers nor excludes `effective_on` — an open end with
    #: `end_unknown`/`ended_date_unrecorded`, or an unestablished start. Undetermined.
    COVERAGE_UNDETERMINED = "coverage_undetermined"

    #: Published facts about this seat exist, and none of them speaks to `effective_on` —
    #: a vacancy sourced for an interval that has closed, for instance. Distinct from
    #: `no_published_occupancy_fact` because the remedy differs: something IS sourced here
    #: and the gap is in coverage, not in research. Reporting "nothing is published" for
    #: this state would be false about the record.
    NO_FACT_COVERS_THE_EFFECTIVE_DATE = "no_fact_covers_the_effective_date"

    #: The seat entity's own lifecycle is `unresolved` or `proposed`, so the OFFICE is not
    #: established. Occupancy of an unestablished office is not a question with an answer.
    SEAT_NOT_ESTABLISHED = "seat_not_established"


class OccupancyOccupied(CanonicalModel):
    """A published tenure supports a current occupant at `effective_on`."""

    status: Literal[OccupancyStatus.OCCUPIED]
    occupants: list[TenureFact] = Field(min_length=1)


class OccupancyReportedOccupied(CanonicalModel):
    """A dated observation names an occupant; no tenure is established.

    Rendered as an observation with its date, never as a tenure interval (ADR-0007's
    honesty constraints).
    """

    status: Literal[OccupancyStatus.REPORTED_OCCUPIED]
    observations: list[ReportedOccupantFact] = Field(min_length=1)


class OccupancyExplicitlyVacant(CanonicalModel):
    """Vacant, AND SOURCED AS SUCH.

    `sourced_by` is required and non-empty. There is no route to this state that does not
    name the published vacancy statement establishing it, which is what makes "absence of
    an occupant" structurally unable to produce it.
    """

    status: Literal[OccupancyStatus.EXPLICITLY_VACANT]
    sourced_by: list[SourcedVacancy] = Field(min_length=1)


class OccupancyUnknown(CanonicalModel):
    """Nothing is known about who holds this office at `effective_on`.

    **THERE IS NO OCCUPANT FIELD ON THIS MODEL, AND THAT IS THE POINT.** A nullable
    `occupant` shared with `explicitly_vacant` would make silence and a sourced vacancy
    the same wire value, and a reader would take the silence for a finding.
    """

    status: Literal[OccupancyStatus.UNKNOWN]
    reason: UnknownOccupancyReason
    detail: str = Field(description="Human-readable. Parse `reason`, not this.")
    #: Published tenures that exist but do not establish a current occupant. Present so
    #: the UI can show the history WITHOUT the status claiming anything about today.
    prior_tenures: list[TenureFact] = Field(default_factory=list)


class OccupancyDisputed(CanonicalModel):
    """Published facts contradict each other at `effective_on`.

    Kept as its own status rather than resolved, because SPEC §5.5 forbids an undocumented
    conflict-resolution rule: "Do not select the last-fetched webpage, a model's preferred
    answer, or an arbitrary score."
    """

    status: Literal[OccupancyStatus.DISPUTED]
    detail: str
    occupants: list[TenureFact] = Field(default_factory=list)
    sourced_vacancies: list[SourcedVacancy] = Field(default_factory=list)


class OccupancyInactive(CanonicalModel):
    """The office itself does not currently exist, per a sourced lifecycle status."""

    status: Literal[OccupancyStatus.INACTIVE]
    lifecycle_status: LifecycleStatus
    detail: str


SeatOccupancy = Annotated[
    OccupancyOccupied
    | OccupancyReportedOccupied
    | OccupancyExplicitlyVacant
    | OccupancyUnknown
    | OccupancyDisputed
    | OccupancyInactive,
    Field(discriminator="status"),
]


# ── Seats ─────────────────────────────────────────────────────────────────────


class SeatSummary(CanonicalModel):
    """One office, as the list view sees it."""

    seat_id: str
    canonical_name: str
    lifecycle_status: LifecycleStatus
    selection_method: SelectionMethod
    cardinality: SeatCardinality
    occupancy: SeatOccupancy
    freshness: Freshness = Field(
        description=(
            "SPEC §6.2 returns freshness as a field SEPARATE from occupancy: 'stale data "
            "does not prove removal'. No staleness policy is configured in P0, so the "
            "honest answer is `not_checked` — see `freshness_note`."
        )
    )
    freshness_note: str


class SeatDetail(CanonicalModel):
    """One office in full: its occupancy, every published fact about it, and the evidence."""

    seat_id: str
    canonical_name: str
    aliases: list[str] = Field(default_factory=list)
    lifecycle_status: LifecycleStatus
    selection_method: SelectionMethod
    cardinality: SeatCardinality
    occupancy: SeatOccupancy
    freshness: Freshness
    freshness_note: str
    #: EVERY published OCCUPIES fact for this seat, current or not, with its evidence.
    published_tenures: list[TenureFact] = Field(default_factory=list)
    reported_observations: list[ReportedOccupantFact] = Field(default_factory=list)
    sourced_vacancies: list[SourcedVacancy] = Field(default_factory=list)


# ── Officials ─────────────────────────────────────────────────────────────────


class Official(CanonicalModel):
    """A person with at least one published OCCUPIES fact.

    "Published officeholder" is the whole membership rule. A person named only by a roster
    observation is NOT here, because an observation cannot establish a tenure (SPEC §6.1)
    — they appear under the seat they were reported for, labelled as an observation.
    """

    person_id: str
    person_name: str
    holdings: list[TenureFact] = Field(min_length=1)


# ── Organizations and reported membership ─────────────────────────────────────


class OrganizationEstablished(CanonicalModel):
    """The organization's existence is backed by a retrieved establishing instrument."""

    state: Literal["established"] = "established"
    lifecycle_status: LifecycleStatus


class OrganizationUnestablished(CanonicalModel):
    """NO establishing instrument was retrieved for this organization.

    The 49 committees ingested from `congress-legislators` are all in this state. A public
    dataset naming a committee is not the instrument that created it, and `SEAT_OF`-class
    predicates require constitution/statute/EO/regulation evidence a roster cannot supply —
    so the spine knows the committee is REPORTED and does not know it is ESTABLISHED.

    This is its own union member rather than a nullable field for the same reason
    `ExclusivityNotEvaluated` is: **"reported and never checked" must not be
    byte-indistinguishable from "checked and established"**. A reader who sees a populated
    roster will otherwise take the committee's existence as settled, which is the absence
    granting a fact that the whole schema exists to prevent.
    """

    state: Literal["unestablished"] = "unestablished"
    lifecycle_status: LifecycleStatus
    note: str = Field(
        min_length=1,
        description=(
            "Why the organization is not established — mirrors the database's own "
            "`an_unevaluated_exclusivity_states_why` discipline: an absence must say why."
        ),
    )


OrganizationEstablishment = Annotated[
    OrganizationEstablished | OrganizationUnestablished,
    Field(discriminator="state"),
]


class ReportedMembership(CanonicalModel):
    """One published REPORTED_MEMBER_OF fact: a DATED OBSERVATION, never a tenure.

    The same shape and the same reason as `ReportedOccupantFact`. A roster states who was
    listed on a date; it cannot establish when the person joined, and it carries no end at
    all — so there is `observed_on` and no interval, and no `supports_current_tenure`,
    because there is no interval for that question to be asked of.

    **A person's ABSENCE from a later roster is not a departure.** It is a roster that does
    not mention them, which has many causes — the member left, the committee was
    reconstituted, the file was trimmed, our fetch failed. Nothing here may be read as an
    ending, and the API serves no field that could be.
    """

    fact_id: str
    publication_id: str
    publication_mode: PublicationMode
    organization_id: str
    person_id: str
    person_name: str
    observed_on: date
    evidence: Evidence = Field(
        description=(
            "Its evidence, or a stated reason why none resolved. A discriminated union, "
            "never a list: 'no evidence is linked' and 'the support chain could not be "
            "walked' are different claims and must not share a representation."
        )
    )


class OrganizationSummary(CanonicalModel):
    """One organization, as the list view sees it."""

    organization_id: str
    canonical_name: str
    establishment: OrganizationEstablishment
    observed_member_count: int = Field(
        ge=0,
        description=(
            "How many membership observations THE SPINE HOLDS — not the organization's "
            "size. Nothing retrieved so far states a committee's full roster, so this is a "
            "count of what we have seen and never a claim of completeness. A reader must "
            "not infer that a committee with 12 observations has 12 members."
        ),
    )
    freshness: Freshness
    freshness_note: str


class OrganizationDetail(CanonicalModel):
    """One organization in full: its establishment state and every membership observed."""

    organization_id: str
    canonical_name: str
    aliases: list[str] = Field(default_factory=list)
    establishment: OrganizationEstablishment
    observed_member_count: int = Field(ge=0)
    freshness: Freshness
    freshness_note: str
    #: EVERY published REPORTED_MEMBER_OF fact naming this organization, with its evidence.
    reported_members: list[ReportedMembership] = Field(default_factory=list)


# ── Findings — the review queue ───────────────────────────────────────────────


class FindingItem(CanonicalModel):
    """One outstanding publication finding. SPEC §11.2's inspectable-and-unpublished.

    `age_in_revisions` is why `first_seen_revision` exists: "a finding that has been
    outstanding for two hundred revisions is a different problem from one raised by the
    command you just ran, and without the distinction a queue of a hundred items offers
    no way in" (`models/meaning.py::PublicationFinding`). It is NULL rather than 0 when
    the authoritative revision is unknown — an uncomputable age must not render as "new".
    """

    finding_id: str
    kind: str = Field(
        description=(
            "The finding vocabulary (`domain/publication.py::FindingKind`). Typed as a "
            "string, not an enum, because `publication_findings.kind` carries no CHECK "
            "constraint — so a value outside the vocabulary is storable and must be "
            "reportable rather than crash the queue."
        )
    )
    assertion_id: str
    detail: str
    first_seen_revision: int
    last_seen_revision: int
    age_in_revisions: int | None = None


# ── Pages and the Sourced envelopes ──────────────────────────────────────────


class Page(CanonicalModel):
    """Keyset pagination state. A cursor BINDS THE DATASET EPOCH.

    SPEC §13.1: "Cursors bind dataset/epoch, graph revision/publication serial,
    publication mode, filters, and effective date. Reject/restart paging when the
    snapshot changes." A cursor presented against a different epoch is refused with 409
    rather than silently paging across two incomparable datasets.
    """

    returned: int
    limit: int
    next_cursor: str | None = Field(
        default=None,
        description="Opaque. Null means this is the last page. Binds the dataset epoch.",
    )


class SeatPage(Page):
    items: list[SeatSummary] = Field(default_factory=list)


class OfficialPage(Page):
    items: list[Official] = Field(default_factory=list)


class OrganizationPage(Page):
    items: list[OrganizationSummary] = Field(default_factory=list)


class FindingPage(Page):
    items: list[FindingItem] = Field(default_factory=list)


class SourcedSeatPage(CanonicalModel):
    """`GET /v1/seats`. ADR-0015 §7's `Sourced<T, P>`, server side.

    Every served value arrives with the provenance of the store that produced it, so a
    renderer cannot display data without having been handed where it came from.
    """

    data: SeatPage
    provenance: CanonicalProvenance


class SourcedSeatDetail(CanonicalModel):
    """`GET /v1/seats/{seat_id}`."""

    data: SeatDetail
    provenance: CanonicalProvenance


class SourcedOrganizationPage(CanonicalModel):
    """`GET /v1/organizations`."""

    data: OrganizationPage
    provenance: CanonicalProvenance


class SourcedOrganizationDetail(CanonicalModel):
    """`GET /v1/organizations/{organization_id}`."""

    data: OrganizationDetail
    provenance: CanonicalProvenance


class SourcedOfficialPage(CanonicalModel):
    """`GET /v1/officials`."""

    data: OfficialPage
    provenance: CanonicalProvenance


class SourcedFindingPage(CanonicalModel):
    """`GET /v1/findings`."""

    data: FindingPage
    provenance: CanonicalProvenance


class ReadError(CanonicalModel):
    """A refused canonical read, in FastAPI's `{"detail": ...}` shape.

    Declared as a response model so the generated TypeScript client types the error
    branch instead of leaving it `unknown`. Credentials are redacted before the text ever
    reaches here (`api/main.py::_redact`).

    An unavailable PostgreSQL is a 503 and NEVER an empty page: an empty result claims
    "we looked and there is nothing", which is a finding the spine did not make.
    """

    detail: str
