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
ORG = "urn:catalyst:gov-os:organization:us-federal:department-of-justice"
CLOSED = DatedInterval(dt.date(2021, 1, 20), dt.date(2025, 1, 20))
SOURCED = {SEAT: pub.SeatPolicy(SEAT, 1, CardinalityOpenness.FIXED)}

#: SPEC §9.4's full example list, COPIED FROM THE SPEC AND LEFT ALONE. The constraint it
#: expresses is external — the feed's vocabulary is the spec's, not the module's — so this
#: set must keep saying what §9.4 says and nothing else.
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

#: Types beyond §9.4's examples, ENUMERATED ONE BY ONE. A set rather than a relaxed bound:
#: the test below still fails for anything not literally listed here, so a second addition
#: has to argue for itself in this file rather than arriving as a side effect.
#:
#: SPEC §9.4 introduces its list as "**Example** event types" and names nothing for a
#: proceeding, so a chamber's disposition of a question had no type to map to and
#: `PROCEEDING_OUTCOME` mapped to `None` — the single most consequential institutional change
#: Congress produces, classified as something the public feed does not announce. ADR-0018 §0
#: brings current congressional voting in scope, and ADR-0014 Decision 5's "no new `spine.*`
#: event type" refused a DIFFERENT thing on a reason that does not reach this one: a generic
#: `spine.institutional_action.recorded.v1` whose events would describe "actions whose
#: permitted effect is explicitly nil". A chamber passing a bill is the opposite of nil.
#:
#: The per-member half is NOT here, and that is Decision 5 applied rather than evaded —
#: `RECORDED_POSITION` maps to `None`; see `test_a_per_member_position_is_never_an_event`.
EVENT_TYPES_ADDED_BEYOND_THE_SPEC = frozenset({"spine.proceeding.resolved.v1"})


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
    """The feed's vocabulary is the spec's, plus the additions this file enumerates.

    Checked against SPEC §9.4's list rather than against the module's own constants, because
    comparing a constant to itself checks that an f-string is an f-string. The constraint is
    external, and the bound is still a LITERAL ENUMERATION — `EVENT_TYPES_ADDED_BEYOND_THE_
    SPEC` is a one-member set with its justification attached, so a type that nobody argued
    for here fails exactly as it did before.
    """
    permitted = SPEC_EVENT_TYPES | EVENT_TYPES_ADDED_BEYOND_THE_SPEC
    used = {t for t in app.EVENT_TYPE_BY_PREDICATE.values() if t is not None}
    assert used <= permitted, f"invented event types: {sorted(used - permitted)}"


def test_nothing_was_quietly_added_to_the_spec_list() -> None:
    """THE GUARD ON THE GUARD. The bound above is only external if its two halves stay apart.

    An addition smuggled into `SPEC_EVENT_TYPES` would read as the spec's own vocabulary and
    pass every test here while making the external constraint self-referential — which is the
    failure the docstring above says this file exists to avoid. So the extension set must be
    DISJOINT from the spec's, and non-empty only for types that are genuinely new.
    """
    assert not (SPEC_EVENT_TYPES & EVENT_TYPES_ADDED_BEYOND_THE_SPEC), (
        "an extension type also appears in SPEC_EVENT_TYPES. If SPEC §9.4 really names it, "
        "drop it from the extension set; if it does not, the spec copy has drifted."
    )
    assert frozenset({app.PROCEEDING_EVENT}) == EVENT_TYPES_ADDED_BEYOND_THE_SPEC, (
        "the extension set has changed. Every member needs its own recorded reason — "
        "ADR-0014 Decision 5 is still the default answer, and 'one more seemed fine' is not "
        "an argument."
    )


def test_every_announced_family_is_reachable() -> None:
    """THE CONTROL. A map of all-`None` satisfies both tests above and announces nothing.

    So at least one predicate must reach each type a published-fact diff can emit, and
    `OCCUPIES`/`HEADS` are named specifically — those are the two the spine exists to publish,
    and a map that announced only `VACANCY_STATUS` would be useless.

    `PROCEEDING_OUTCOME` is named for the opposite reason: it is the ONLY predicate reaching
    `PROCEEDING_EVENT`, so if its mapping slipped back to `None` the type would still exist as
    a constant, still pass the two tests above, and announce nothing — a declared event family
    that no change can ever reach.
    """
    assert app.EVENT_TYPE_BY_PREDICATE[Predicate.OCCUPIES] == app.OCCUPANCY_EVENT
    assert app.EVENT_TYPE_BY_PREDICATE[Predicate.HEADS] == app.LEADERSHIP_EVENT
    assert app.EVENT_TYPE_BY_PREDICATE[Predicate.PROCEEDING_OUTCOME] == app.PROCEEDING_EVENT
    announced = {t for t in app.EVENT_TYPE_BY_PREDICATE.values() if t is not None}
    assert announced == {app.OCCUPANCY_EVENT, app.LEADERSHIP_EVENT, app.PROCEEDING_EVENT}


def test_a_per_member_position_is_never_an_event() -> None:
    """`RECORDED_POSITION` maps to `None`, and the `None` is the decision.

    One member's Yea changes no published institutional state — what changes state is the
    chamber's disposition, which is `PROCEEDING_OUTCOME` — and the volume is roughly
    220k–300k House rows a year plus ~66k Senate. ADR-0014 Decision 5 refused exactly this
    shape of type, because it "would emit events for actions whose permitted effect is
    explicitly nil, putting non-changes into the domain-change feed".

    Asserted rather than left to `test_every_predicate_has_an_event_decision`, which is
    satisfied by ANY entry including a wrong one. The failure this catches is someone noticing
    that positions are unannounced and "fixing" it — which would put a quarter of a million
    rows a year into an ordered feed that every consumer must read without skipping.
    """
    assert app.EVENT_TYPE_BY_PREDICATE[Predicate.RECORDED_POSITION] is None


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


# ──────────────────────────────────────────────────────────────────────────────
# The `via_seat` qualifier, lifted onto the `via_seat_id` column
# ──────────────────────────────────────────────────────────────────────────────


class _Row:
    """The two `assertions` columns `_via_seat` reads. Not the ORM row, for the same reason
    `AssertionRow` is not: a value type makes the malformed cases constructible."""

    def __init__(self, predicate: str, qualifiers: object) -> None:
        self.predicate = predicate
        self.qualifiers = qualifiers


@pytest.mark.parametrize(
    ("label", "predicate", "qualifiers", "expected"),
    [
        ("the ordinary case", Predicate.HEADS, {"via_seat": SEAT}, SEAT),
        ("alongside other qualifiers", Predicate.HEADS, {"capacity": "x", "via_seat": SEAT}, SEAT),
        ("absent — the finding path", Predicate.HEADS, {}, None),
        # Malformed JSONB. `_required` would raise the GENERIC FactIdentityError on each of
        # these, which the planner does NOT catch — so passing one through would restore the
        # whole-dataset outage by a second route. Same choice `AssertionRow.capacity` makes.
        ("blank string", Predicate.HEADS, {"via_seat": "   "}, None),
        ("not a string", Predicate.HEADS, {"via_seat": 7}, None),
        ("an explicit null", Predicate.HEADS, {"via_seat": None}, None),
        ("a nested object", Predicate.HEADS, {"via_seat": {"id": SEAT}}, None),
        ("qualifiers not a mapping", Predicate.HEADS, [("via_seat", SEAT)], None),
        # The BICONDITIONAL half. `only_heads_names_a_via_seat` refuses a via_seat_id on any
        # other predicate, so a stray qualifier must not mint a column value the database
        # would reject — which would be the outage again, pointing the other way.
        ("a stray seat on an occupancy", Predicate.OCCUPIES, {"via_seat": SEAT}, None),
    ],
    ids=lambda v: v if isinstance(v, str) and " " in v else "",
)
def test_the_seat_qualifier_becomes_the_column_for_heads_alone(
    label: str, predicate: Predicate, qualifiers: object, expected: str | None
) -> None:
    """`assertions` HAS NO `via_seat_id` COLUMN — the qualifier is the only evidence there is.

    Before this mapping existed, the read loop built every `AssertionRow` with `via_seat_id`
    defaulted to `None` and threw the stored seat away. `fact_id`'s mirror of
    `only_heads_names_a_via_seat` then refused the proposition, and because R1's read set is
    the whole dataset (SPEC §7.4), **one stored accepted HEADS assertion made every command in
    that dataset fail**.

    The first two cases are the fix; the rest are the ways reading it carelessly would put the
    outage back.
    """
    assert app._via_seat(_Row(predicate.value, qualifiers)) == expected, label


class _FakeConnection:
    """Just enough `Connection` for `_assertions`: one `execute` that yields the rows given.

    A fake rather than a database, because the claim under test is about the READ LOOP — that
    it passes the lifted seat on to `AssertionRow` — and SPEC §17.1 requires a clean checkout
    with no Docker to pass `pytest`. The live-database half of the same claim is
    `test_publication_integration.py::test_a_heads_assertion_publishes_through_its_seat_qualifier`.
    """

    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def execute(self, statement: object, parameters: object = None) -> list[object]:
        return self._rows


class _AssertionRecord:
    """One `assertions` row, as `SELECT` hands it over: every column `_assertions` reads."""

    def __init__(self, *, predicate: Predicate, qualifiers: dict[str, object]) -> None:
        self.id = "a-1"
        self.subject_id = PERSON
        self.predicate = predicate.value
        self.object_id = ORG if predicate is Predicate.HEADS else SEAT
        self.literal_value = None
        self.qualifiers = qualifiers
        self.temporal_kind = "dated_interval"
        self.valid_from = CLOSED.valid_from
        self.valid_to = CLOSED.valid_to
        self.end_openness = None
        self.start_openness = None
        self.observed_on = None
        self.claim_kind = ClaimKind.INSTITUTIONAL_EVENT.value


def test_the_read_loop_carries_the_lifted_seat_onto_the_row() -> None:
    """THE WIRING, pinned separately from the lifting.

    `_via_seat` returning the right answer is worth nothing if `_assertions` never calls it —
    and that is EXACTLY the defect that was there: the helper's absence was invisible because
    the field simply took its default. A test of the helper alone would pass against a read
    loop that still dropped the seat on the floor, so the loop itself is exercised here.
    """
    heads = _AssertionRecord(predicate=Predicate.HEADS, qualifiers={"via_seat": SEAT})
    seatless = _AssertionRecord(predicate=Predicate.HEADS, qualifiers={})
    occupancy = _AssertionRecord(predicate=Predicate.OCCUPIES, qualifiers={"capacity": "x"})

    rows = app._assertions(_FakeConnection([heads, seatless, occupancy]), DATASET)  # type: ignore[arg-type]

    assert [r.via_seat_id for r in rows] == [SEAT, None, None], (
        "the read loop must pass the lifted seat on; before the fix every one of these was None"
    )
    assert rows[0].qualifiers["via_seat"] == SEAT, "and must not strip it from the qualifiers"


def test_a_seat_in_both_spellings_mints_one_stable_id() -> None:
    """The qualifier STAYS IN `qualifiers`, and that choice is visible in the digest.

    `canonical_fact_payload` hashes qualifiers "AS STORED, including a duplicated `via_seat`,
    so an id recomputed from a row reproduces the stored one" — and `_append_version` writes
    `DesiredFact.qualifiers` verbatim into `fact_versions.qualifiers`. So moving the seat out
    of the qualifiers dict instead of copying it would store a HEADS fact whose own qualifiers
    no longer satisfy `PREDICATES[HEADS].required_qualifiers`, and would mint a DIFFERENT id
    for the same proposition. The second assertion is what makes that visible rather than a
    matter of opinion: stripping is not a no-op on the digest.

    `fact_identity` already expects both spellings and refuses only when they DISAGREE
    (`test_a_seat_recorded_twice_may_not_disagree_with_itself`). Disagreement is unreachable
    from this path because both copies are the same value — which is the point of lifting
    rather than re-deriving.
    """
    qualifiers = {"leadership_kind": "executive_head", "via_seat": SEAT}
    row = pub.AssertionRow(
        assertion_id="h1",
        subject_id=PERSON,
        predicate=Predicate.HEADS,
        value_kind=ValueKind.ENTITY,
        value=ORG,
        qualifiers=qualifiers,
        temporal=CLOSED,
        claim_kind=ClaimKind.INSTITUTIONAL_EVENT,
        via_seat_id=app._via_seat(_Row(Predicate.HEADS.value, qualifiers)),
    )
    assert row.via_seat_id == SEAT

    kept = _plan([row], {"h1": _accept()})
    assert kept.findings == ()
    fact = kept.desired[0]

    # The seat survives in BOTH places, because both places store it.
    assert fact.via_seat_id == SEAT
    assert fact.qualifiers["via_seat"] == SEAT

    with_qualifier = fact_identity.fact_id(
        dataset_id=DATASET,
        subject_id=PERSON,
        predicate=Predicate.HEADS,
        value_kind=ValueKind.ENTITY,
        value=ORG,
        qualifiers=qualifiers,
        temporal=CLOSED,
        via_seat_id=SEAT,
    )
    stripped = fact_identity.fact_id(
        dataset_id=DATASET,
        subject_id=PERSON,
        predicate=Predicate.HEADS,
        value_kind=ValueKind.ENTITY,
        value=ORG,
        qualifiers={"leadership_kind": "executive_head"},
        temporal=CLOSED,
        via_seat_id=SEAT,
    )
    assert fact.fact_id == with_qualifier, "the planner must hash the qualifiers as stored"
    assert with_qualifier != stripped, (
        "dropping the via_seat qualifier changes the fact_id, so which spelling the boundary "
        "keeps is a decision about published identity and not a tidying choice"
    )

    # IDEMPOTENT. `fact_versions` is append-only, so a HEADS id that moved between passes
    # could never be corrected — only superseded by a row with a different identity.
    assert _plan([row], {"h1": _accept()}).desired[0].fact_id == fact.fact_id


def test_a_seatless_heads_assertion_is_a_finding_and_nothing_else_is_lost() -> None:
    """The boundary and the planner, joined: the mapping finds no seat, the pass survives.

    This is the application-layer half of
    `test_publication.py::test_one_seatless_heads_assertion_does_not_stop_the_others`. It runs
    the real `_via_seat` over the real stored shape — a HEADS row whose `qualifiers` JSONB
    simply has no `via_seat` key, which `assertions` has no constraint against — rather than
    hand-setting `via_seat_id=None`.
    """
    qualifiers: dict[str, object] = {"leadership_kind": "executive_head"}
    seatless = pub.AssertionRow(
        assertion_id="seatless",
        subject_id=PERSON,
        predicate=Predicate.HEADS,
        value_kind=ValueKind.ENTITY,
        value=ORG,
        qualifiers=qualifiers,
        temporal=CLOSED,
        claim_kind=ClaimKind.INSTITUTIONAL_EVENT,
        via_seat_id=app._via_seat(_Row(Predicate.HEADS.value, qualifiers)),
    )
    assert seatless.via_seat_id is None

    result = _plan(
        [seatless, _row("occupancy")],
        {"seatless": _accept(), "occupancy": _accept("d2")},
    )

    kinds = [f.kind for f in result.findings]
    assert kinds == [pub.FindingKind.HEADS_SEAT_MISSING]
    assert result.findings[0].assertion_id == "seatless"
    # The point of the whole exercise: the unrelated fact LANDS, with a real id.
    assert len(result.desired) == 1
    assert result.desired[0].premise_assertion_ids == ("occupancy",)
    assert result.desired[0].predicate is Predicate.OCCUPIES
    assert result.desired[0].fact_id
