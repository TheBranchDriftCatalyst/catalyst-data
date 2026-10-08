"""R1 publication, as a PURE PLAN — SPEC §7.1 R1, §7.2, §7.4.

    "An eligible, accepted assertion produces a fact in its permitted publication mode.
    `pending`, `rejected`, `retracted`, and `superseded` assertions cannot supply active
    institutional support." — SPEC §7.1 R1

This module decides WHAT should be published. It writes nothing, reads nothing, and takes no
clock — the `application` layer hands it a read set and persists the result. That split is not
tidiness: `POST /v1/commands/preview` must run "the same validation/derivation logic on a read
snapshot without storing accepted state or outbox events" (POSTGRES_PROJECTION.md §3), and a
publication fused into its own writes cannot be reused by preview. A plan/apply split is reusable
by construction.

# THE PIPELINE, AND WHERE THIS SITS IN IT

    decisions + conflicts  ──[assessment.reduce]──▶  accepted-at-mode
    claim_kind + modes     ──[publishability]─────▶  the mode to publish at
    assertion + mode       ──[THIS MODULE]────────▶  DesiredFact (+ tenure, + exclusivity)
    desired vs published   ──[application]───────▶  publish / re-version / withdraw

`reduce` answers one mode at a time, so this module calls it per publishing mode and hands the
accepted set to `publishability.strongest_publishable_mode`.

# THREE FAILURES THAT MUST NOT PROPAGATE, AND THE REASON IS THE SAME

**A whole-dataset pass cannot be allowed to abort on one bad row.** The read set is every
assertion in the dataset (SPEC §7.4: "recompute the domain fact set within the PostgreSQL command
transaction"). All three of the calls below raise on inputs the database happily stores:

- `assessment.reduce` raises `AmbiguousDecisionSet` when standing decisions contradict and neither
  supersedes the other — deliberately, because SPEC §5.5 forbids an arbitrary tiebreak. But
  `review_decisions` has no constraint against storing such a set. **Verified: one contradictory
  decision set anywhere in the dataset would make every command in the system fail**, including
  commands touching nothing related to it. A single bad row would be a total write outage.
- `publishability.require_admissible` raises when a stored accept names a mode its `claim_kind`
  may not reach — which is a real upstream defect worth reporting, not worth refusing every
  unrelated write for.
- `fact_identity.fact_id` raises `HeadsSeatMissing` when a HEADS proposition names no seat, so that
  two derivations through different seats cannot collapse into one `fact_id`. The guard is right
  and stays. But `assertions` has NO `via_seat_id` column, its `predicate` CHECK admits `HEADS`,
  and `PREDICATES[HEADS].required_qualifiers` is enforced in `domain/intake.py` and
  `domain/validation.py` — never on the assertion write path. **Verified: one stored, accepted
  HEADS assertion with no `via_seat` qualifier made every command in that dataset fail.** Same
  outage, a different cause.

So each is caught PER ASSERTION, recorded as a `Finding`, and the assertion does not publish.
Withholding is the correct outcome in all three cases and it is the default direction of the whole
system — a contradictory decision set should not produce a published fact, and neither should a
leadership claim that cannot say which seat it runs through.

Each catch names ONE exception type, and the narrowness is load-bearing. `HeadsSeatMissing` is a
subclass of `FactIdentityError` precisely so that catching it does not also absorb a blank subject,
a float qualifier or an unknown predicate — a broad catch here would turn the next unrelated defect
into a silent finding, which is the worst failure mode arriving by a slower route.

**A finding is a result, not an absence.** `PublicationPlan.has_content` is true when there are
findings even with no desired facts, so a pass whose only output is discovered problems still
allocates a revision and still persists them. Without that, the one pass that found something
would be the one pass that wrote nothing — a finding silently not reported, which is this
project's named worst failure mode.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from catalyst_spine.domain import fact_identity, publishability
from catalyst_spine.domain.assessment import AmbiguousDecisionSet, ReadSet, reduce
from catalyst_spine.domain.enums import (
    Capacity,
    CardinalityOpenness,
    ClaimKind,
    EndOpenness,
    ExclusivityState,
    Predicate,
    PublicationMode,
    StartOpenness,
)
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import DatedInterval

#: The temporal forms a published fact may carry. Mirrors `fact_identity.TemporalExtent`.
TemporalExtent = Any


class FindingKind(StrEnum):
    """Why an assertion that looked publishable did not publish.

    A closed vocabulary because a finding is a durable record a human acts on, and a free-text
    kind would make the review queue unsortable — the same argument the four assertion dimensions
    rest on. Each member names a DIFFERENT remedy, which is the test for whether two findings
    should share a kind.
    """

    #: Standing decisions contradict and neither supersedes the other. Remedy: append a decision
    #: carrying `supersedes_decision_id`. The reducer will not choose, and must not.
    AMBIGUOUS_DECISIONS = "ambiguous_decisions"

    #: A stored accept names a mode this `claim_kind` may not reach. Remedy: fix the decision, or
    #: the intake gate that let it through. This is an upstream defect, not a data gap.
    INADMISSIBLE_MODE = "inadmissible_mode"

    #: Accepted, publishable, and the fact is published — but occupancy exclusivity could not be
    #: evaluated for it. Carried as a finding AS WELL AS on the row, because the row says "not
    #: evaluated" and the queue is what gets someone to source the missing cardinality.
    EXCLUSIVITY_NOT_EVALUATED = "exclusivity_not_evaluated"

    #: A HEADS assertion carries no usable `via_seat` qualifier, so no `fact_id` can be minted for
    #: it. Remedy: supply the seat on the assertion, or fix the derivation that produced it without
    #: one. A DIFFERENT remedy from `INADMISSIBLE_MODE` — that one is a decision to fix, this one
    #: is a missing field on the claim — which is the test for whether two findings share a kind.
    HEADS_SEAT_MISSING = "heads_seat_missing"


@dataclass(frozen=True, slots=True)
class Finding:
    """One durable observation from a publication pass. Ordered by `(kind, assertion_id)`."""

    kind: FindingKind
    assertion_id: str
    detail: str


@dataclass(frozen=True, slots=True)
class AssertionRow:
    """One assertion, as the planner sees it. Deliberately not the ORM row.

    A value type keeps this module free of I/O and makes every property test construct inputs
    directly. `value_kind` + `value` rather than `object_id`/`literal_value` because that is the
    shape `fact_identity` hashes — the schema's XOR is resolved at the boundary, once, instead of
    being re-resolved at every call site.
    """

    assertion_id: str
    subject_id: str
    predicate: Predicate
    value_kind: ValueKind
    value: str
    qualifiers: Mapping[str, Any]
    temporal: TemporalExtent
    claim_kind: ClaimKind
    via_seat_id: str | None = None

    @property
    def capacity(self) -> Capacity | None:
        """The occupancy capacity, from the qualifiers. `None` when absent or unrecognised.

        SPEC §3.3 keeps acting, substantive and delegated service distinct, and only SUBSTANTIVE
        occupancy is exclusive — an acting official overlapping the officeholder is ordinary
        government. An unrecognised value returns `None` rather than defaulting to substantive,
        because defaulting would invent an exclusivity claim out of a typo.
        """
        raw = self.qualifiers.get("capacity")
        if not isinstance(raw, str):
            # A non-string qualifier is malformed data, not a capacity. Returning None sends it
            # down the `_NO_CAPACITY` path rather than raising, because one bad qualifier must not
            # abort a whole-dataset pass — the same rule as the two caught exceptions above.
            return None
        try:
            return Capacity(raw)
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class SeatPolicy:
    """A seat's cardinality policy, as published tenures need it (ADR-0016 §3)."""

    seat_id: str
    cardinality: int
    cardinality_openness: CardinalityOpenness

    @property
    def is_sourced(self) -> bool:
        """Whether N rests on a retrieved instrument.

        Only `FIXED` does. `FIXED_BASIS_UNRETRIEVED` means "we believe N is fixed but have not
        read the instrument" — the Associate Justice case — and `UNKNOWN` means we do not know
        whether it is fixed at all. Neither supports an exclusivity claim, and ADR-0016 §3 is
        explicit that such a seat "must be able to say so rather than defaulting to 1".
        """
        return self.cardinality_openness is CardinalityOpenness.FIXED


@dataclass(frozen=True, slots=True)
class TenureRow:
    """A `published_tenures` row. Present only when the fact can be represented as one."""

    seat_id: str
    person_id: str
    capacity: Capacity
    valid_from: date
    valid_to: date | None
    end_openness: EndOpenness | None
    cardinality_at_publication: int

    @property
    def exclusivity_enforced(self) -> bool:
        """Mirrors the schema's `exclusivity_follows_cardinality` biconditional.

        Derived rather than passed, so the flag cannot disagree with the number it came from —
        which is the whole reason that CHECK exists.
        """
        return self.cardinality_at_publication == 1


@dataclass(frozen=True, slots=True)
class DesiredFact:
    """One fact R1 says should be published, with everything needed to write it."""

    fact_id: str
    publication_id: str
    derivation_id: str
    publication_mode: PublicationMode
    premise_assertion_ids: tuple[str, ...]

    subject_id: str
    predicate: Predicate
    value_kind: ValueKind
    value: str
    qualifiers: Mapping[str, Any]
    temporal: TemporalExtent
    via_seat_id: str | None

    exclusivity_state: ExclusivityState
    exclusivity_note: str | None
    tenure: TenureRow | None

    #: True when `not_evaluated` represents a GAP SOMEONE MUST CLOSE rather than a check that
    #: simply does not apply. Only an actionable one becomes a `Finding`; see `_Exclusivity`.
    exclusivity_actionable: bool = False
    explanation: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PublicationPlan:
    """What a pass concluded. Both halves are results; neither is an absence."""

    desired: tuple[DesiredFact, ...] = ()
    findings: tuple[Finding, ...] = ()

    @property
    def has_content(self) -> bool:
        """Whether this pass concluded ANYTHING that must be persisted.

        **Findings count.** A pass whose only output is discovered problems must still allocate a
        revision and write them, or the one pass that found something is the one pass that wrote
        nothing. Reading this as `bool(self.desired)` is the silent-finding bug, so it is a named
        property rather than a check each caller rewrites.
        """
        return bool(self.desired) or bool(self.findings)


def plan(
    *,
    dataset_id: str,
    assertions: Iterable[AssertionRow],
    read_sets: Mapping[str, ReadSet],
    seat_policies: Mapping[str, SeatPolicy],
    rule_id: str,
    rule_version: str,
) -> PublicationPlan:
    """Decide what should be published. Pure: no I/O, no clock, no entropy source.

    `read_sets` is keyed by `assertion_id`. An assertion with no entry is treated as having no
    decisions, which reduces to `pending` and publishes nothing — the withholding default. That is
    deliberate rather than defensive: a missing read set must not be able to produce a fact.

    Returns desired facts ordered by `fact_id` and findings by `(kind, assertion_id)`, so a plan is
    a deterministic function of its inputs. Ordering matters beyond tidiness — the application layer
    derives event order from it, and a heap-order-dependent plan would make the outbox
    nondeterministic.
    """
    desired: list[DesiredFact] = []
    findings: list[Finding] = []

    for row in assertions:
        read_set = read_sets.get(row.assertion_id, ReadSet())

        accepted: list[PublicationMode] = []
        ambiguous = False
        for mode in sorted(publishability.PUBLISHING_MODES, key=lambda m: m.value):
            try:
                outcome = reduce(read_set, mode)
            except AmbiguousDecisionSet as exc:
                # CAUGHT PER ASSERTION. Propagating would abort every command in the dataset
                # over one contradictory decision set — see the module docstring.
                findings.append(
                    Finding(
                        kind=FindingKind.AMBIGUOUS_DECISIONS,
                        assertion_id=row.assertion_id,
                        detail=str(exc),
                    )
                )
                ambiguous = True
                break
            if outcome.assessment.value == "accepted" and outcome.publication_mode is not None:
                accepted.append(outcome.publication_mode)
        if ambiguous:
            continue
        if not accepted:
            continue

        chosen: PublicationMode | None
        try:
            chosen = publishability.strongest_publishable_mode(row.claim_kind, accepted)
        except publishability.PublishabilityRefused as exc:
            # A stored accept at a mode this claim kind may not reach. An upstream defect, and
            # reported as one — but it must not refuse every unrelated write.
            findings.append(
                Finding(
                    kind=FindingKind.INADMISSIBLE_MODE,
                    assertion_id=row.assertion_id,
                    detail=str(exc),
                )
            )
            continue
        if chosen is None:
            # Nothing publishable stands. `review_only` reaches here legitimately: it passes the
            # admissibility gate and then publishes nothing by name, which is not a defect and so
            # is not a finding.
            continue

        try:
            fact = _desired_fact(
                dataset_id=dataset_id,
                row=row,
                mode=chosen,
                read_set=read_set,
                seat_policies=seat_policies,
                rule_id=rule_id,
                rule_version=rule_version,
            )
        except fact_identity.HeadsSeatMissing as exc:
            # CAUGHT PER ASSERTION, and `HeadsSeatMissing` ONLY. `assertions` has no
            # `via_seat_id` column and `required_qualifiers` is enforced on the intake and
            # validation paths rather than on the assertion write path, so a stored HEADS
            # assertion with no seat is a row the database happily holds — and propagating
            # would abort every command in the dataset over it.
            #
            # The base `FactIdentityError` is deliberately NOT caught. A blank subject, a
            # float qualifier or an unknown predicate is a different defect, and catching the
            # parent class here would convert the next one of those into a silent finding.
            findings.append(
                Finding(
                    kind=FindingKind.HEADS_SEAT_MISSING,
                    assertion_id=row.assertion_id,
                    detail=str(exc),
                )
            )
            continue
        desired.append(fact)
        if fact.exclusivity_actionable:
            # Recorded on the row AND in the queue. The row makes a reader able to see that this
            # claim carries no exclusivity assurance; the finding is what gets someone to fix the
            # cause, which is usually an unsourced cardinality.
            findings.append(
                Finding(
                    kind=FindingKind.EXCLUSIVITY_NOT_EVALUATED,
                    assertion_id=row.assertion_id,
                    detail=fact.exclusivity_note or "",
                )
            )

    return PublicationPlan(
        desired=tuple(sorted(desired, key=lambda f: f.fact_id)),
        findings=tuple(sorted(findings, key=lambda f: (f.kind.value, f.assertion_id))),
    )


def _desired_fact(
    *,
    dataset_id: str,
    row: AssertionRow,
    mode: PublicationMode,
    read_set: ReadSet,
    seat_policies: Mapping[str, SeatPolicy],
    rule_id: str,
    rule_version: str,
) -> DesiredFact:
    """Mint the three ids and settle the tenure and exclusivity question for one fact."""
    identity = fact_identity.fact_id(
        dataset_id=dataset_id,
        subject_id=row.subject_id,
        predicate=row.predicate,
        value_kind=row.value_kind,
        value=row.value,
        qualifiers=row.qualifiers,
        temporal=row.temporal,
        via_seat_id=row.via_seat_id,
    )
    derivation = fact_identity.derivation_id(
        dataset_id=dataset_id,
        fact_id=identity,
        rule_id=rule_id,
        rule_version=rule_version,
        premise_assertion_ids=(row.assertion_id,),
    )

    decision_ids = tuple(sorted(d.decision_id for d in read_set.decisions))
    disputing = tuple(sorted(read_set.unresolved_conflicts))
    publication = fact_identity.publication_id(
        dataset_id=dataset_id,
        fact_id=identity,
        publication_mode=mode,
        eligible_derivation_ids=(derivation,),
        rule_versions=((rule_id, rule_version),),
        decision_ids=decision_ids,
        disputing_conflict_ids=disputing,
    )

    exclusivity = _tenure_and_exclusivity(row, mode, seat_policies)

    return DesiredFact(
        fact_id=identity,
        publication_id=publication,
        derivation_id=derivation,
        publication_mode=mode,
        premise_assertion_ids=(row.assertion_id,),
        subject_id=row.subject_id,
        predicate=row.predicate,
        value_kind=row.value_kind,
        value=row.value,
        qualifiers=dict(row.qualifiers),
        temporal=row.temporal,
        via_seat_id=row.via_seat_id,
        exclusivity_state=exclusivity.state,
        exclusivity_note=exclusivity.note,
        tenure=exclusivity.tenure,
        exclusivity_actionable=exclusivity.actionable,
        explanation={
            "rule": {"id": rule_id, "version": rule_version},
            "premises": [row.assertion_id],
            "decisions": list(decision_ids),
            "exclusivity": {
                "state": exclusivity.state.value,
                "note": exclusivity.note,
                "actionable": exclusivity.actionable,
            },
        },
    )


#: Why a published fact carries no exclusivity assurance. The text lands in
#: `fact_versions.exclusivity_note`, which a CHECK requires to be present and non-empty whenever
#: the state is `not_evaluated` — so each of these is a sentence a reviewer can act on.
_NOT_OCCUPANCY = "not an occupancy fact: exclusivity does not apply"
_NOT_INSTITUTIONAL = (
    "published at a non-institutional mode: exclusivity applies to institutional tenures only"
)
_NOT_AN_INTERVAL = "temporal form is not a dated interval, so no tenure range is representable"
_UNKNOWN_START = (
    "start is unestablished, so no published_tenures row is representable "
    "(a lower-unbounded range would overlap every predecessor of the seat)"
)
_NO_CAPACITY = (
    "occupancy capacity is absent or unrecognised, so substantive exclusivity cannot be claimed"
)
_NON_SUBSTANTIVE = "capacity is not substantive, and only substantive occupancy is exclusive"
_NO_SEAT_POLICY = "no cardinality policy is known for this seat"
_CARDINALITY_UNSOURCED = (
    "seat cardinality is not sourced, so a second occupant is neither permitted nor excessive"
)


@dataclass(frozen=True, slots=True)
class _Exclusivity:
    """The gate's verdict for one fact.

    `actionable` is the half that keeps the review queue usable, and it is a DISTINCTION the
    `ExclusivityState` enum deliberately does not carry:

    - **Does not apply** — not an occupancy fact, not institutional, not substantive capacity.
      Nothing was evaluated, so the state is honestly `not_evaluated`, but there is NOTHING TO
      FIX. An acting official overlapping the officeholder is ordinary government (SPEC §3.3).
    - **Applies and could not be checked** — unknown start, unsourced cardinality, a cardinality
      above one, an end openness the narrowed constraint excludes. Same state, but a real gap, and
      someone has to close it.

    Collapsing the two would emit a finding for every acting appointment and every exploratory
    fact, which is how a review queue becomes noise and then becomes ignored — and an ignored
    queue is a finding silently not reported by a slower route.

    A fourth enum member was rejected: the enum answers "was exclusivity enforced", and
    inapplicability is a kind of not-evaluated. The reason belongs in the note, which the schema
    already requires to be present and non-empty.
    """

    tenure: TenureRow | None
    state: ExclusivityState
    note: str | None
    actionable: bool = False


def _tenure_and_exclusivity(
    row: AssertionRow,
    mode: PublicationMode,
    seat_policies: Mapping[str, SeatPolicy],
) -> _Exclusivity:
    """THE GATE. Returns `(tenure_row_or_None, exclusivity_state, note)`.

    **Nothing here refuses publication.** Every path returns a fact; the question is only whether a
    `published_tenures` row is representable and therefore whether the database can enforce
    exclusivity. Refusing instead would make a filled office read as unknown — unknown-is-not-vacant
    cuts both ways, and suppressing a known occupant because one field is unknown manufactures a
    false vacancy.

    The gate, each test with its own reason, because a reader needs to know WHICH one applied:

    1. `OCCUPIES` only. `REPORTED_OCCUPANT` is a dated observation and ADR-0014's G9 forbids an
       inference hop promoting one to a tenure; SPEC §6.2's `reported_occupied` status exists to
       keep them apart. `HEADS` is derived leadership, not occupancy.
    2. `institutional` only. SPEC §10.1 scopes exclusivity to "eligible published INSTITUTIONAL
       tenures", so an exploratory occupancy writes no row and trips no constraint — which is
       correct, not a gap.
    3. A dated interval. An observation or unknown time has no range to store.
    4. A known start. `published_tenures` CHECKs `NOT lower_inf(tenure)`, and admitting an
       unbounded-below range would make `&&` overlap every predecessor of the seat.
    5. Substantive capacity, and a SOURCED cardinality. Against an unknown N a second occupant is
       neither permitted nor excessive.
    """
    if row.predicate is not Predicate.OCCUPIES:
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _NOT_OCCUPANCY)
    if mode is not PublicationMode.INSTITUTIONAL:
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _NOT_INSTITUTIONAL)
    if not isinstance(row.temporal, DatedInterval):
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _NOT_AN_INTERVAL)
    if row.temporal.valid_from is None:
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _UNKNOWN_START, actionable=True)

    capacity = row.capacity
    if capacity is None:
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _NO_CAPACITY, actionable=True)
    if capacity is not Capacity.SUBSTANTIVE:
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _NON_SUBSTANTIVE)

    policy = seat_policies.get(row.value)
    if policy is None:
        return _Exclusivity(None, ExclusivityState.NOT_EVALUATED, _NO_SEAT_POLICY, actionable=True)
    if not policy.is_sourced:
        return _Exclusivity(
            None, ExclusivityState.NOT_EVALUATED, _CARDINALITY_UNSOURCED, actionable=True
        )

    tenure = TenureRow(
        seat_id=row.value,
        person_id=row.subject_id,
        capacity=capacity,
        valid_from=row.temporal.valid_from,
        valid_to=row.temporal.valid_to,
        end_openness=row.temporal.end_openness,
        cardinality_at_publication=policy.cardinality,
    )
    # `enforced_by_database` is claimed ONLY when the partial exclusion constraint actually covers
    # the row. Its WHERE is `capacity = 'substantive' AND exclusivity_enforced AND (end_openness IS
    # NULL OR end_openness = 'continues')`, so a tenure whose end is `end_unknown` or
    # `ended_date_unrecorded` is stored and NOT covered — and claiming enforcement for it would be
    # exactly the fabricated assurance this state exists to prevent.
    if not tenure.exclusivity_enforced:
        return _Exclusivity(
            tenure,
            ExclusivityState.NOT_EVALUATED,
            _CARDINALITY_UNSOURCED_FOR_N(policy),
            actionable=True,
        )
    if tenure.end_openness not in (None, EndOpenness.CONTINUES):
        return _Exclusivity(
            tenure,
            ExclusivityState.NOT_EVALUATED,
            _OPENNESS_OUTSIDE_THE_CONSTRAINT(tenure),
            actionable=True,
        )
    return _Exclusivity(tenure, ExclusivityState.ENFORCED_BY_DATABASE, None)


def _CARDINALITY_UNSOURCED_FOR_N(policy: SeatPolicy) -> str:
    """A seat with N > 1 stores a tenure but is NOT covered by the exclusion constraint.

    `exclusivity_follows_cardinality` ties the flag to `cardinality_at_publication = 1`, and the
    constraint's WHERE requires the flag — so a collective body's tenures are stored and unchecked
    by the database. ADR-0016 §3 is explicit that counting them is the application's job, and that
    work does not exist yet (`gov_os-tgd`), so the honest state is `not_evaluated`.
    """
    return (
        f"seat cardinality is {policy.cardinality}, so the partial exclusion constraint does not "
        f"cover this tenure; counting overlapping occupants is application work that is not "
        f"implemented yet"
    )


def _OPENNESS_OUTSIDE_THE_CONSTRAINT(tenure: TenureRow) -> str:
    """An `end_unknown` or `ended_date_unrecorded` tenure is stored and uncovered.

    The exclusion's WHERE was narrowed to `(end_openness IS NULL OR end_openness = 'continues')`
    because an unrecorded end was stored unbounded and blocked every successor. The cost of that
    fix is exactly this: those overlaps are now refused by nothing, and `gov_os-tgd` owes the
    application-side detection.
    """
    openness = tenure.end_openness.value if tenure.end_openness else "unknown"
    return (
        f"tenure end is {openness!r}, which the narrowed exclusion constraint deliberately does "
        f"not cover; application-side overlap detection is not implemented yet"
    )


def premises_of(plan_result: PublicationPlan) -> Mapping[str, tuple[str, ...]]:
    """Every desired fact's premise assertions, keyed by `derivation_id`.

    Exposed because `derivation_premises` is a real link table with foreign keys — SPEC §10.1
    forbids JSONB standing in for referential integrity, and SPEC §5.5 requires that "source
    lineage and assumptions survive every propagation step". A premise list that lived only inside
    `explanation` would let a retracted assertion vanish from view while the fact it supported
    stayed published.
    """
    return {fact.derivation_id: fact.premise_assertion_ids for fact in plan_result.desired}


def finding_summary(findings: Sequence[Finding]) -> Mapping[str, int]:
    """Counts per kind, for a receipt or a log line. Sorted so the output is stable."""
    counts: dict[str, int] = {}
    for item in findings:
        counts[item.kind.value] = counts.get(item.kind.value, 0) + 1
    return dict(sorted(counts.items()))


__all__ = [
    "AssertionRow",
    "DesiredFact",
    "Finding",
    "FindingKind",
    "PublicationPlan",
    "SeatPolicy",
    "StartOpenness",
    "TenureRow",
    "finding_summary",
    "plan",
    "premises_of",
]
