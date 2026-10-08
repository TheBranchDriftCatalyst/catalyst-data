"""The parts of the R1 write path that need no database. SPEC §7.1 R1, §9.4.

`test_publication_integration.py` owns everything that depends on a constraint, a trigger
or MVCC. What is left is pure and belongs in the offline suite, because SPEC §17.1 requires
a clean checkout with no Docker to pass `pytest` — and these three claims are exactly the
ones worth checking on every run:

1. **The event map is TOTAL over `Predicate`.** A predicate added to the enum and forgotten
   would otherwise fall through to "no event", which is a committed institutional change
   that never reaches the public feed. Forgetting must fail.
2. **The support merge is an IDENTITY on the single-support path.** The application re-mints
   `publication_id` over the union of a proposition's supports; if that re-mint disagreed
   with the planner's own id for one support, the plan's ids would be advisory and the whole
   idempotence argument would rest on nothing.
3. **`findings_refreshed` is not a state change.** If it were, every pass after the first
   finding would allocate a revision forever.
"""

from __future__ import annotations

import datetime as dt

import pytest

from catalyst_spine.application import publication as app
from catalyst_spine.domain import fact_identity
from catalyst_spine.domain import publication as pub
from catalyst_spine.domain.assessment import (
    CONFLICT_CHECK,
    CheckRecord,
    DecisionRecord,
    ReadSet,
)
from catalyst_spine.domain.enums import (
    ActorKind,
    CardinalityOpenness,
    ClaimKind,
    DecisionKind,
    Predicate,
    PublicationMode,
)
from catalyst_spine.domain.identifiers import IdentifierError, parse
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import DatedInterval

DATASET = "federal"
PERSON = "urn:catalyst:gov-os:person:us-federal:00000000-0000-4000-8000-000000000001"
SEAT = "urn:catalyst:gov-os:seat:us-federal:attorney-general"
CLOSED = DatedInterval(dt.date(2021, 1, 20), dt.date(2025, 1, 20))
SOURCED = {SEAT: pub.SeatPolicy(SEAT, 1, CardinalityOpenness.FIXED)}

#: SPEC §9.4's full example list. The map under test may only use names from it — ADR-0014
#: Decision 5: "**No new `spine.*` event type is added**."
SPEC_EVENT_TYPES = frozenset(
    {
        "spine.seed.applied.v1",
        "spine.occupancy.changed.v1",
        "spine.leadership.changed.v1",
        "spine.assertion.conflicted.v1",
        "spine.assertion.assessed.v1",
        "spine.configuration.changed.v1",
        "spine.source_binding.changed.v1",
        "spine.ingestion_batch.recorded.v1",
    }
)


def _accept(
    decision_id: str = "d1", mode: PublicationMode = PublicationMode.INSTITUTIONAL
) -> ReadSet:
    """A standing human accept with its conflict scan attested.

    The attestation is required: the reducer refuses to infer "no conflict" from an empty
    table, so a read set without it withholds and every test here would see zero facts.
    """
    return ReadSet(
        decisions=(
            DecisionRecord(
                decision_id,
                DecisionKind.ACCEPT,
                ActorKind.HUMAN,
                publication_mode=mode,
                checks=(CheckRecord(CONFLICT_CHECK, True),),
            ),
        )
    )


def _row(assertion_id: str) -> pub.AssertionRow:
    """One substantive institutional occupancy. Two of these are the SAME proposition."""
    return pub.AssertionRow(
        assertion_id=assertion_id,
        subject_id=PERSON,
        predicate=Predicate.OCCUPIES,
        value_kind=ValueKind.ENTITY,
        value=SEAT,
        qualifiers={"capacity": "substantive"},
        temporal=CLOSED,
        claim_kind=ClaimKind.INSTITUTIONAL_EVENT,
    )


def _plan(rows: list[pub.AssertionRow], read_sets: dict[str, ReadSet]) -> pub.PublicationPlan:
    return pub.plan(
        dataset_id=DATASET,
        assertions=rows,
        read_sets=read_sets,
        seat_policies=SOURCED,
        rule_id=app.R1_RULE_ID,
        rule_version=app.R1_RULE_VERSION,
    )


# ──────────────────────────────────────────────────────────────────────────────
# The R4 event map
# ──────────────────────────────────────────────────────────────────────────────


def test_every_predicate_has_an_event_decision() -> None:
    """FORGETTING MUST FAIL. The map is total over `Predicate`, decided member by member.

    A predicate added to the enum and left out of the map would be served by
    `EVENT_TYPE_BY_PREDICATE[...]` raising — which is better than falling through to "no
    event" — but a KeyError at publication time is a write outage discovered in production,
    whereas this is a failing test discovered at the edit. Same shape as the table
    classification lists in `models/__init__.py`: a thing nobody classified must not default
    to the permissive answer.
    """
    missing = sorted(p.value for p in Predicate if p not in app.EVENT_TYPE_BY_PREDICATE)
    assert not missing, (
        f"{len(missing)} predicates have no entry in EVENT_TYPE_BY_PREDICATE: {missing}. "
        f"Map each to a SPEC §9.4 event type, or to None if none names it — None is a "
        f"declared gap counted on PublicationOutcome.unannounced (gov_os-9jj), and that is "
        f"the point: the omission has to be a decision, not a fall-through."
    )
    stale = sorted(
        key.value if isinstance(key, Predicate) else repr(key)
        for key in app.EVENT_TYPE_BY_PREDICATE
        if key not in set(Predicate)
    )
    assert not stale, f"the map names predicates that no longer exist: {stale}"


def test_the_map_invents_no_event_type() -> None:
    """ADR-0014 Decision 5: "No new `spine.*` event type is added."

    Checked against SPEC §9.4's list rather than against the module's own constants, because
    comparing a constant to itself checks that an f-string is an f-string. The constraint is
    external: the feed's vocabulary is the spec's.
    """
    used = {t for t in app.EVENT_TYPE_BY_PREDICATE.values() if t is not None}
    assert used <= SPEC_EVENT_TYPES, f"invented event types: {sorted(used - SPEC_EVENT_TYPES)}"


def test_both_announced_families_are_reachable() -> None:
    """THE CONTROL. A map of all-`None` satisfies both tests above and announces nothing.

    So at least one predicate must reach each of the two types a published-fact diff can
    emit, and `OCCUPIES`/`HEADS` are named specifically — those are the two the spine exists
    to publish, and a map that announced only `VACANCY_STATUS` would be useless.
    """
    assert app.EVENT_TYPE_BY_PREDICATE[Predicate.OCCUPIES] == app.OCCUPANCY_EVENT
    assert app.EVENT_TYPE_BY_PREDICATE[Predicate.HEADS] == app.LEADERSHIP_EVENT
    announced = {t for t in app.EVENT_TYPE_BY_PREDICATE.values() if t is not None}
    assert announced == {app.OCCUPANCY_EVENT, app.LEADERSHIP_EVENT}


def test_an_unannounced_change_reports_its_predicate_rather_than_vanishing() -> None:
    """A change no SPEC §9.4 type names is still a change, and it says so.

    The alternative is a published institutional fact that no surface mentions — "a finding
    silently not reported, by the slowest possible route". `event_type is None` is what
    suppresses the outbox row; `unannounced` is what makes the suppression visible.
    """
    change = app.PublishedFactChange(
        change=app.PUBLISHED,
        fact_id="urn:catalyst:gov-os:fact:sha256:" + "0" * 64,
        publication_id="urn:catalyst:gov-os:publication:sha256:" + "0" * 64,
        predicate=Predicate.COMPONENT_OF,
        subject_id=PERSON,
        publication_mode=PublicationMode.INSTITUTIONAL,
    )
    assert change.event_type is None
    outcome = app.PublicationOutcome(
        published=("p",), changes=(change,), unannounced=("COMPONENT_OF",)
    )
    assert outcome.state_changed is True, "the change still owes a revision"
    assert outcome.unannounced == ("COMPONENT_OF",)


def test_an_event_payload_carries_identifiers_only() -> None:
    """SPEC §10.2 and POSTGRES_PROJECTION.md §2 keep display text out of the projection.

    An event is read by machines and resolved against PostgreSQL, so a name or a timestamp
    in the payload is a copy that goes stale with nothing to notice. The verb IS carried —
    gov_os-9jj: "the 'changed' verb collapses publish / withdraw / demote, so the payload
    must carry which."
    """
    change = app.PublishedFactChange(
        change=app.WITHDRAWN,
        fact_id="urn:catalyst:gov-os:fact:sha256:" + "0" * 64,
        publication_id="urn:catalyst:gov-os:publication:sha256:" + "1" * 64,
        predicate=Predicate.OCCUPIES,
        subject_id=PERSON,
        publication_mode=None,
    )
    assert change.data == {
        "change": app.WITHDRAWN,
        "fact_id": change.fact_id,
        "publication_id": change.publication_id,
        "predicate": Predicate.OCCUPIES.value,
        "subject_id": PERSON,
        # A withdrawn version is not publishable in ANY mode, so the payload says so rather
        # than repeating the mode the withdrawal just revoked.
        "publication_mode": None,
    }


# ──────────────────────────────────────────────────────────────────────────────
# The support merge
# ──────────────────────────────────────────────────────────────────────────────


def test_a_single_support_merge_reproduces_the_planners_publication_id() -> None:
    """THE MERGE MUST BE AN IDENTITY ON THE COMMON PATH.

    `_merge_support` re-mints `publication_id` over the union of a proposition's supports,
    because `published_facts` holds one pointer per `fact_id` and the planner emits one
    `DesiredFact` per ASSERTION. If that re-mint disagreed with the planner's own id for a
    single support, then every ordinary publication would be stored under an id the plan did
    not predict — and the diff's "unchanged means equal publication_id" test, which is the
    whole of the idempotence argument, would be comparing two different functions.

    The private helper is addressed directly because this is a claim about the helper, not
    about the database: routing it through PostgreSQL would still only compare the stored id
    to the planner's, which is the same assertion with a container attached.
    """
    plan = _plan([_row("a1")], {"a1": _accept()})
    merged = app._merge_support(dataset_id=DATASET, plan=plan)

    assert len(merged) == 1
    desired = merged[plan.desired[0].fact_id]
    assert desired.publication_id == plan.desired[0].publication_id
    assert desired.publication_mode is PublicationMode.INSTITUTIONAL
    assert desired.exclusivity_state is plan.desired[0].exclusivity_state
    assert desired.tenure == plan.desired[0].tenure


def test_two_supports_for_one_proposition_merge_into_one_publication() -> None:
    """ORDINARY CORROBORATION. Two assertions, one `fact_id`, two `publication_id`s.

    SPEC §7.2 keeps "several eligible derivations … for the same proposition" and §7.4
    withdraws "only when NO eligible support remains", so dropping one support would
    withdraw a still-supported fact the moment the kept assertion was retracted. The merged
    publication therefore differs from BOTH of the planner's — it explains more — and its
    explanation names every premise, derivation and decision.
    """
    plan = _plan([_row("a1"), _row("a2")], {"a1": _accept("d1"), "a2": _accept("d2")})

    assert len({f.fact_id for f in plan.desired}) == 1, "the two must be ONE proposition"
    assert len({f.publication_id for f in plan.desired}) == 2, "with two explanations"

    merged = app._merge_support(dataset_id=DATASET, plan=plan)
    assert len(merged) == 1
    desired = next(iter(merged.values()))

    assert desired.publication_id not in {f.publication_id for f in plan.desired}
    assert desired.explanation["premises"] == ["a1", "a2"]
    assert desired.explanation["decisions"] == ["d1", "d2"]
    assert sorted(desired.explanation["derivations"]) == sorted(
        f.derivation_id for f in plan.desired
    )
    # Re-minted, not invented: the id is the digest of the union, which is what makes a
    # third support change it and a re-run leave it alone.
    assert desired.publication_id == fact_identity.publication_id(
        dataset_id=DATASET,
        fact_id=desired.fact_id,
        publication_mode=PublicationMode.INSTITUTIONAL,
        eligible_derivation_ids=sorted(f.derivation_id for f in plan.desired),
        rule_versions=((app.R1_RULE_ID, app.R1_RULE_VERSION),),
        decision_ids=["d1", "d2"],
    )


def test_the_merge_is_not_a_function_of_support_order() -> None:
    """A proposition's publication must not depend on which assertion the loop reached first.

    The planner already sorts its own output, so this is a statement about the MERGE: a
    `set` iterated into `eligible_derivation_ids` or a `max` over an unsorted group would
    pass every other test here and make the stored `publication_id` a function of heap
    order — which POSTGRES_PROJECTION.md §3's idempotence requirement forbids, because two
    readers of one unchanged dataset would then disagree about whether anything changed.
    """
    forward = app._merge_support(
        dataset_id=DATASET,
        plan=_plan([_row("a1"), _row("a2")], {"a1": _accept("d1"), "a2": _accept("d2")}),
    )
    backward = app._merge_support(
        dataset_id=DATASET,
        plan=_plan([_row("a2"), _row("a1")], {"a1": _accept("d1"), "a2": _accept("d2")}),
    )
    assert forward == backward


def test_the_strongest_mode_wins_a_merge() -> None:
    """SPEC §5.2 permits one proposition to stand accepted at several modes; §7.1 R1
    publishes "a fact in its permitted publication mode".

    So an institutional support standing alongside an exploratory one publishes
    institutionally. `publishability.MODE_LADDER` owns that order and the enum's declaration
    order DISAGREES with it — `PublicationMode` declares `institutional` first, so a rank
    taken from the enum would make `exploratory` the stronger of the two and silently
    publish an exploratory accept over an institutional one.
    """
    plan = _plan(
        [_row("a1"), _row("a2")],
        {"a1": _accept("d1", PublicationMode.EXPLORATORY), "a2": _accept("d2")},
    )
    merged = app._merge_support(dataset_id=DATASET, plan=plan)
    assert next(iter(merged.values())).publication_mode is PublicationMode.INSTITUTIONAL


# ──────────────────────────────────────────────────────────────────────────────
# What counts as a state change
# ──────────────────────────────────────────────────────────────────────────────


def test_a_refreshed_finding_is_not_a_state_change() -> None:
    """A re-detected finding is the SAME finding.

    Its `last_seen_revision` moves only because the pass was already allocating a revision
    for something else. Counting it would make every pass after the first finding allocate a
    revision forever — an unchanged dataset producing an endless stream of empty revisions,
    each one re-projected.
    """
    assert app.PublicationOutcome(findings_refreshed=9).state_changed is False


@pytest.mark.parametrize(
    "field",
    [
        "published",
        "republished",
        "withdrawn",
        "reinstated",
        "tenures_removed",
        "tenures_written",
        "findings_opened",
        "findings_resolved",
    ],
)
def test_every_other_outcome_field_is_a_state_change(field: str) -> None:
    """THE CONTROL for the test above, one field at a time.

    `state_changed` returning False unconditionally would satisfy the refreshed-finding
    assertion, and a single aggregate test would pass while one field was dropped from the
    `or` chain. A dropped field is a committed change with no revision and no event — the
    failure the OR in `execute()` exists to prevent, one layer down.
    """
    value: object = 1 if field.startswith("tenures") or field.startswith("findings") else ("x",)
    assert app.PublicationOutcome(**{field: value}).state_changed is True  # type: ignore[arg-type]


def test_an_empty_outcome_is_not_a_state_change() -> None:
    """The no-op path's report, and the shape a second pass must return exactly."""
    assert app.PublicationOutcome().state_changed is False
    assert app.PublicationOutcome().publication_ids == ()


def test_the_receipts_publication_ids_cover_withdrawals_too() -> None:
    """SPEC §9.3's receipt carries `publication_ids`, and a withdrawal IS a publication.

    A caller that withdrew a fact needs to be able to cite the terminal version; omitting it
    would make the one receipt that recorded a removal the one receipt with nothing in it.
    """
    outcome = app.PublicationOutcome(
        published=("p1",), republished=("p2",), reinstated=("p3",), withdrawn=("p4",)
    )
    assert outcome.publication_ids == ("p1", "p2", "p3", "p4")


# ──────────────────────────────────────────────────────────────────────────────
# The derived tenure-row key
# ──────────────────────────────────────────────────────────────────────────────


def test_a_tenure_row_id_is_a_function_of_the_proposition_alone() -> None:
    """`published_tenures` has no `fact_id` column, so the id is the route back to the row.

    DETERMINISTIC, so a later pass can find and rebuild the row it wrote; and keyed on the
    PROPOSITION rather than on the publication, because a tenure must also be rebuilt when
    the explanation did NOT change — a corrected seat cardinality leaves `publication_id`
    untouched and invalidates `exclusivity_enforced` (gov_os-m2y.6.9).
    """
    fact = "urn:catalyst:gov-os:fact:sha256:" + "a" * 64
    other = "urn:catalyst:gov-os:fact:sha256:" + "b" * 64

    first = fact_identity.tenure_id(dataset_id=DATASET, fact_id=fact)
    assert first == fact_identity.tenure_id(dataset_id=DATASET, fact_id=fact)
    assert first != fact_identity.tenure_id(dataset_id=DATASET, fact_id=other)
    assert first != fact_identity.tenure_id(dataset_id="demo", fact_id=fact), (
        "SPEC §17.3's Isolation row: demo and federal data cannot mix"
    )
    assert first == f"urn:catalyst:gov-os:tenure:sha256:{first.rsplit(':', 1)[1]}"
    assert fact_identity.is_content_id(first, segment="tenure")


def test_a_tenure_row_id_does_not_parse_as_an_entity() -> None:
    """A tenure row is not an institutional entity and must not be resolvable as one.

    The same property every other minted id has, and for the same reason: an identifier the
    graph could resolve is an identifier something will try to draw.
    """
    minted = fact_identity.tenure_id(
        dataset_id=DATASET, fact_id="urn:catalyst:gov-os:fact:sha256:" + "a" * 64
    )
    with pytest.raises(IdentifierError, match="is not an entity type"):
        parse(minted)
