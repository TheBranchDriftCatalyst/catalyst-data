"""The R1 publication planner — SPEC §7.1 R1.

The two tests that matter most are `test_one_contradictory_decision_set_does_not_stop_the_others`
and `test_a_findings_only_pass_still_has_content`. Each pins a defect found by an adversarial
refuter during design, before any of this was written:

1. `assessment.reduce` raises on a decision set the database happily stores, and the read set is
   the whole dataset — so an uncaught raise would make **one bad row a total write outage**.
2. A pass whose only output is findings would, under the obvious `bool(desired)` reading, report no
   change, never be applied, and drop them. The one pass that found something would be the one that
   wrote nothing.

Everything else here is the exclusivity gate, which has seven paths and needs each one pinned
separately — a single "not evaluated" assertion would pass for all seven and distinguish none.
"""

from __future__ import annotations

import datetime as dt
import itertools
from collections.abc import Mapping

import pytest

from catalyst_spine.domain import fact_identity
from catalyst_spine.domain import publication as pub
from catalyst_spine.domain.assessment import (
    CONFLICT_CHECK,
    CheckRecord,
    ConflictRecord,
    DecisionRecord,
    ReadSet,
)
from catalyst_spine.domain.commands import PayloadError
from catalyst_spine.domain.enums import (
    ActorKind,
    CardinalityOpenness,
    ClaimKind,
    DecisionKind,
    EndOpenness,
    ExclusivityState,
    Predicate,
    PublicationMode,
    StartOpenness,
)
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import DatedInterval, Observation, UnknownTime

DATASET = "federal"
PERSON = "urn:catalyst:gov-os:person:us-federal:00000000-0000-4000-8000-000000000001"
OTHER_PERSON = "urn:catalyst:gov-os:person:us-federal:00000000-0000-4000-8000-000000000002"
SEAT = "urn:catalyst:gov-os:seat:us-federal:attorney-general"
ORG = "urn:catalyst:gov-os:organization:us-federal:department-of-justice"
RULE = ("r1_publication", "v1")

CLOSED = DatedInterval(dt.date(2021, 1, 20), dt.date(2025, 1, 20))
CONTINUES = DatedInterval(dt.date(2021, 1, 20), None, EndOpenness.CONTINUES)
UNRECORDED_END = DatedInterval(dt.date(2021, 1, 20), None, EndOpenness.ENDED_DATE_UNRECORDED)
UNKNOWN_START = DatedInterval(
    None, dt.date(2025, 1, 20), start_openness=StartOpenness.START_UNKNOWN
)

SOURCED = {SEAT: pub.SeatPolicy(SEAT, 1, CardinalityOpenness.FIXED)}
UNSOURCED = {SEAT: pub.SeatPolicy(SEAT, 1, CardinalityOpenness.FIXED_BASIS_UNRETRIEVED)}
COLLECTIVE = {SEAT: pub.SeatPolicy(SEAT, 8, CardinalityOpenness.FIXED)}


def _accept(
    mode: PublicationMode = PublicationMode.INSTITUTIONAL, decision_id: str = "d1"
) -> ReadSet:
    """A standing human accept with its conflict scan attested.

    The attestation is required: the reducer refuses to infer "no conflict" from an empty table,
    so a read set without it withholds and every test here would see zero facts.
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


def _row(
    assertion_id: str,
    temporal: object = CLOSED,
    *,
    subject: str = PERSON,
    value: str = SEAT,
    predicate: Predicate = Predicate.OCCUPIES,
    capacity: str | None = "substantive",
    claim_kind: ClaimKind = ClaimKind.INSTITUTIONAL_EVENT,
) -> pub.AssertionRow:
    qualifiers: dict[str, object] = {} if capacity is None else {"capacity": capacity}
    return pub.AssertionRow(
        assertion_id=assertion_id,
        subject_id=subject,
        predicate=predicate,
        value_kind=ValueKind.ENTITY,
        value=value,
        qualifiers=qualifiers,
        temporal=temporal,
        claim_kind=claim_kind,
    )


def _heads(
    assertion_id: str,
    *,
    via_seat_id: str | None = SEAT,
    seat_qualifier: str | None = SEAT,
    subject: str = PERSON,
) -> pub.AssertionRow:
    """A derived leadership claim. The only predicate that may name a `via_seat_id`.

    The seat is settable in BOTH spellings independently, because the two are separately
    reachable: `assertions` stores it as the `via_seat` qualifier (`PREDICATES[HEADS].
    required_qualifiers`) while `fact_versions` stores it as a column, and the application
    boundary lifts one onto the other. Holding them apart here is what lets a test say which
    one it is about.
    """
    qualifiers: dict[str, object] = {"leadership_kind": "executive_head"}
    if seat_qualifier is not None:
        qualifiers["via_seat"] = seat_qualifier
    return pub.AssertionRow(
        assertion_id=assertion_id,
        subject_id=subject,
        predicate=Predicate.HEADS,
        value_kind=ValueKind.ENTITY,
        value=ORG,
        qualifiers=qualifiers,
        temporal=CLOSED,
        claim_kind=ClaimKind.INSTITUTIONAL_EVENT,
        via_seat_id=via_seat_id,
    )


def _plan(
    rows: list[pub.AssertionRow],
    read_sets: Mapping[str, ReadSet],
    policies: Mapping[str, pub.SeatPolicy] | None = None,
) -> pub.PublicationPlan:
    return pub.plan(
        dataset_id=DATASET,
        assertions=rows,
        read_sets=read_sets,
        seat_policies=policies if policies is not None else SOURCED,
        rule_id=RULE[0],
        rule_version=RULE[1],
    )


# ──────────────────────────────────────────────────────────────────────────────
# The two defects an adversarial refuter found during design
# ──────────────────────────────────────────────────────────────────────────────


def test_one_contradictory_decision_set_does_not_stop_the_others() -> None:
    """A SINGLE BAD ROW MUST NOT BE A TOTAL WRITE OUTAGE.

    `reduce` raises `AmbiguousDecisionSet` when standing decisions contradict and neither
    supersedes the other — deliberately, since SPEC §5.5 forbids an arbitrary tiebreak. But
    `review_decisions` has no constraint against storing such a set, and R1's read set is the
    WHOLE DATASET (SPEC §7.4). An uncaught raise would therefore abort every command in the
    system, including commands touching nothing related to the bad row.

    So the contradictory assertion yields a finding and does not publish, and the unrelated one
    publishes normally. The second half is the point: without it this test would pass against an
    implementation that simply swallowed everything.
    """
    contradictory = ReadSet(
        decisions=(
            DecisionRecord(
                "x1",
                DecisionKind.ACCEPT,
                ActorKind.HUMAN,
                publication_mode=PublicationMode.INSTITUTIONAL,
                checks=(CheckRecord(CONFLICT_CHECK, True),),
            ),
            DecisionRecord("x2", DecisionKind.REJECT, ActorKind.HUMAN),
        )
    )
    result = _plan(
        [_row("bad"), _row("good", subject=OTHER_PERSON)],
        {"bad": contradictory, "good": _accept()},
    )

    assert len(result.desired) == 1, "exactly the unrelated assertion should publish"
    published_premises = {p for fact in result.desired for p in fact.premise_assertion_ids}
    assert published_premises == {"good"}, (
        f"the unrelated assertion must still publish; got {published_premises}"
    )
    ambiguous = [f for f in result.findings if f.kind is pub.FindingKind.AMBIGUOUS_DECISIONS]
    assert len(ambiguous) == 1
    assert ambiguous[0].assertion_id == "bad"
    assert "supersedes" in ambiguous[0].detail, "the finding must name the remedy"


def test_a_findings_only_pass_still_has_content() -> None:
    """A pass that found ONLY problems must still be persisted.

    Under the obvious `bool(self.desired)` reading, a pass whose single output is a discovered
    contradiction reports no change, is never applied, and the finding is dropped — so the one
    pass that found something would be the one pass that wrote nothing. That is a finding silently
    not reported, which is this project's named worst failure mode.
    """
    contradictory = ReadSet(
        decisions=(
            DecisionRecord(
                "y1",
                DecisionKind.ACCEPT,
                ActorKind.HUMAN,
                publication_mode=PublicationMode.INSTITUTIONAL,
                checks=(CheckRecord(CONFLICT_CHECK, True),),
            ),
            DecisionRecord("y2", DecisionKind.RETRACT, ActorKind.HUMAN),
        )
    )
    result = _plan([_row("only-bad")], {"only-bad": contradictory})

    assert result.desired == ()
    assert len(result.findings) == 1
    assert result.has_content is True, "findings alone must count as content"


def test_a_pass_with_nothing_to_say_has_no_content() -> None:
    """THE CONTROL for the test above.

    Without it, `has_content` returning True unconditionally would satisfy that assertion and make
    every no-op pass allocate a revision — turning an idempotent recompute into an endless source
    of empty revisions.
    """
    result = _plan([_row("pending")], {})
    assert result.desired == ()
    assert result.findings == ()
    assert result.has_content is False


# ──────────────────────────────────────────────────────────────────────────────
# The exclusivity gate — seven paths, each pinned separately
# ──────────────────────────────────────────────────────────────────────────────


def test_a_sourced_singular_seat_is_enforced_by_the_database() -> None:
    """THE CONTROL FOR EVERY `not_evaluated` TEST BELOW.

    If no input could ever reach `ENFORCED_BY_DATABASE`, all seven gate tests would pass against
    a gate that refuses everything — which is a worse defect than the one they check for, and
    would be invisible without this.
    """
    result = _plan([_row("a", CLOSED)], {"a": _accept()})
    fact = result.desired[0]

    assert fact.exclusivity_state is ExclusivityState.ENFORCED_BY_DATABASE
    assert fact.exclusivity_note is None, "an enforced state must carry no excuse"
    assert fact.tenure is not None
    assert fact.tenure.exclusivity_enforced is True
    assert fact.tenure.cardinality_at_publication == 1
    assert result.findings == ()


def test_a_continuing_tenure_is_also_enforced() -> None:
    """An open end spelled `continues` IS covered — the narrowed WHERE admits it explicitly.

    Worth its own test because the narrowing is easy to over-apply: excluding every open end would
    leave every CURRENT officeholder unprotected, which is the opposite of what was intended.
    """
    fact = _plan([_row("a", CONTINUES)], {"a": _accept()}).desired[0]
    assert fact.exclusivity_state is ExclusivityState.ENFORCED_BY_DATABASE
    assert fact.tenure is not None


@pytest.mark.parametrize(
    ("label", "rows", "read_sets", "policies", "expect_tenure", "expect_finding", "note_fragment"),
    [
        (
            "unknown start",
            [_row("a", UNKNOWN_START)],
            {"a": _accept()},
            SOURCED,
            False,
            True,
            "start is unestablished",
        ),
        (
            "ended_date_unrecorded",
            [_row("a", UNRECORDED_END)],
            {"a": _accept()},
            SOURCED,
            True,
            True,
            "ended_date_unrecorded",
        ),
        (
            "cardinality unsourced",
            [_row("a", CLOSED)],
            {"a": _accept()},
            UNSOURCED,
            False,
            True,
            "not sourced",
        ),
        (
            "collective body, N above one",
            [_row("a", CLOSED)],
            {"a": _accept()},
            COLLECTIVE,
            True,
            True,
            "cardinality is 8",
        ),
        (
            "no seat policy at all",
            [_row("a", CLOSED)],
            {"a": _accept()},
            {},
            False,
            True,
            "no cardinality policy",
        ),
        (
            "capacity absent",
            [_row("a", CLOSED, capacity=None)],
            {"a": _accept()},
            SOURCED,
            False,
            True,
            "absent or unrecognised",
        ),
    ],
    ids=lambda v: v if isinstance(v, str) and " " in v else "",
)
def test_each_unevaluated_path_is_distinguishable(
    label: str,
    rows: list[pub.AssertionRow],
    read_sets: Mapping[str, ReadSet],
    policies: Mapping[str, pub.SeatPolicy],
    expect_tenure: bool,
    expect_finding: bool,
    note_fragment: str,
) -> None:
    """Six real gaps, each with its OWN note, and each still publishing the fact.

    Two properties per case, and both matter:

    - **the fact publishes.** Refusing would make a filled office read as unknown, and
      unknown-is-not-vacant cuts both ways — suppressing a known occupant because one field is
      unknown manufactures a false vacancy.
    - **the note is specific.** A shared "not evaluated" string would make all six
      indistinguishable in a review queue, so a reviewer could not tell an unsourced cardinality
      from an unknown start from a missing seat policy — three different remedies.
    """
    result = pub.plan(
        dataset_id=DATASET,
        assertions=rows,
        read_sets=read_sets,
        seat_policies=policies,
        rule_id=RULE[0],
        rule_version=RULE[1],
    )
    assert len(result.desired) == 1, f"{label}: the fact must still publish"
    fact = result.desired[0]

    assert fact.exclusivity_state is ExclusivityState.NOT_EVALUATED, label
    assert fact.exclusivity_note is not None, label
    assert note_fragment in fact.exclusivity_note, (
        f"{label}: note {fact.exclusivity_note!r} does not mention {note_fragment!r}"
    )
    assert (fact.tenure is not None) is expect_tenure, label
    assert fact.exclusivity_actionable is expect_finding, label
    assert (
        len([f for f in result.findings if f.kind is pub.FindingKind.EXCLUSIVITY_NOT_EVALUATED])
        == 1
    ), label


@pytest.mark.parametrize(
    ("label", "rows", "read_sets"),
    [
        ("acting capacity", [_row("a", CLOSED, capacity="acting")], {"a": _accept()}),
        (
            "exploratory mode",
            [_row("a", CLOSED)],
            {"a": _accept(PublicationMode.EXPLORATORY)},
        ),
        (
            "not an occupancy fact",
            [_row("a", CLOSED, predicate=Predicate.LEADS, value=ORG)],
            {"a": _accept()},
        ),
        (
            "an observation, not an interval",
            [_row("a", Observation(dt.date(2024, 6, 1)))],
            {"a": _accept()},
        ),
        ("unknown time", [_row("a", UnknownTime())], {"a": _accept()}),
    ],
    ids=lambda v: v if isinstance(v, str) and " " in v else "",
)
def test_an_inapplicable_check_is_not_a_finding(
    label: str, rows: list[pub.AssertionRow], read_sets: Mapping[str, ReadSet]
) -> None:
    """ "Does not apply" and "could not be checked" are different, and only the second is a finding.

    These five publish with `not_evaluated` — honestly, since nothing was evaluated — but there is
    NOTHING TO FIX in any of them. An acting official overlapping the officeholder is ordinary
    government (SPEC §3.3); an exploratory fact is not an institutional tenure by definition; a
    `LEADS` fact is not occupancy at all.

    Emitting a finding for each would put every acting appointment and every exploratory fact in
    the review queue, which is how a queue becomes noise and then becomes ignored — and an ignored
    queue is a finding silently not reported by a slower route. **This was a real defect in the
    first version of this module**, caught by exercising the gate rather than by reading it.
    """
    result = _plan(rows, read_sets)
    fact = result.desired[0]

    assert fact.exclusivity_state is ExclusivityState.NOT_EVALUATED, label
    assert fact.exclusivity_note is not None, label
    assert fact.exclusivity_actionable is False, label
    assert result.findings == (), f"{label}: an inapplicable check must not reach the queue"


# ──────────────────────────────────────────────────────────────────────────────
# Determinism — because the application layer derives event order from the plan
# ──────────────────────────────────────────────────────────────────────────────


def test_the_plan_is_identical_across_input_orderings() -> None:
    """A plan must be a function of the SET of assertions, not of their arrival order.

    The application layer derives outbox order from this, and `domain_events` makes
    `(dataset_epoch, revision, event_index)` the feed's ordering contract — so an order-dependent
    plan would make the public change feed nondeterministic, and a heap scan returning rows in a
    different order after a vacuum would silently reorder published history.
    """
    rows = [
        _row("a1", CLOSED),
        _row("a2", CONTINUES, subject=OTHER_PERSON),
        _row("a3", CLOSED, predicate=Predicate.LEADS, value=ORG),
    ]
    read_sets = {"a1": _accept(), "a2": _accept(), "a3": _accept()}

    plans = [_plan(list(order), read_sets) for order in itertools.permutations(rows)]
    first = plans[0]
    for other in plans[1:]:
        assert other == first, "the plan depends on input ordering"


def test_recomputing_unchanged_inputs_mints_identical_ids() -> None:
    """IDEMPOTENCE, and it is what makes a no-op recompute allocate no revision.

    All four identifiers are content-derived, so an unchanged proposition must recompute to the
    same `fact_id` and unchanged support to the same `publication_id`. The application layer
    decides "no change" by comparing exactly those, so if they drifted every pass would re-version
    every fact and burn a revision for nothing.
    """
    rows = [_row("a1", CLOSED)]
    read_sets = {"a1": _accept()}
    first = _plan(rows, read_sets)
    second = _plan(rows, read_sets)

    assert first == second
    assert first.desired[0].fact_id == second.desired[0].fact_id
    assert first.desired[0].publication_id == second.desired[0].publication_id
    assert first.desired[0].derivation_id == second.desired[0].derivation_id


def test_a_disputing_conflict_changes_the_publication_but_not_the_fact() -> None:
    """An unresolved conflict demotes the assessment, so nothing publishes at all.

    Worth pinning because the reducer's demotion is what makes this safe: a contested claim must
    not publish as institutional fact (SPEC §5.5), and the planner gets that for free from
    `reduce` rather than re-implementing it. A planner that read conflicts itself would be a second
    place for the rule to drift.
    """
    disputed = ReadSet(
        decisions=_accept().decisions,
        conflicts=(ConflictRecord("c1", resolved=False),),
    )
    result = _plan([_row("a1", CLOSED)], {"a1": disputed})
    assert result.desired == (), "a disputed claim must not publish"


def test_premises_are_exposed_for_the_link_table() -> None:
    """`derivation_premises` is a real link table with foreign keys, so the planner must surface
    the premise ids rather than burying them in `explanation`.

    SPEC §10.1 forbids JSONB standing in for referential integrity, and SPEC §5.5 requires that
    "source lineage and assumptions survive every propagation step" — a premise list living only
    in JSONB would let a retracted assertion vanish from view while the fact it supported stayed
    published.
    """
    result = _plan([_row("a1", CLOSED)], {"a1": _accept()})
    premises = pub.premises_of(result)
    fact = result.desired[0]

    assert premises == {fact.derivation_id: ("a1",)}


def test_the_finding_summary_counts_by_kind() -> None:
    """A receipt needs counts, and sorted output so a log line is stable between runs."""
    contradictory = ReadSet(
        decisions=(
            DecisionRecord(
                "z1",
                DecisionKind.ACCEPT,
                ActorKind.HUMAN,
                publication_mode=PublicationMode.INSTITUTIONAL,
                checks=(CheckRecord(CONFLICT_CHECK, True),),
            ),
            DecisionRecord("z2", DecisionKind.REJECT, ActorKind.HUMAN),
        )
    )
    result = _plan(
        [_row("bad"), _row("gap", UNKNOWN_START, subject=OTHER_PERSON)],
        {"bad": contradictory, "gap": _accept()},
    )
    summary = pub.finding_summary(result.findings)
    assert summary == {"ambiguous_decisions": 1, "exclusivity_not_evaluated": 1}
    assert list(summary) == sorted(summary), "counts must be in stable order"


# ──────────────────────────────────────────────────────────────────────────────
# A HEADS assertion with no seat — the third whole-dataset outage
# ──────────────────────────────────────────────────────────────────────────────


def test_a_heads_assertion_that_names_its_seat_publishes() -> None:
    """THE CONTROL for the two tests below.

    Without it, both would pass against a planner that withheld EVERY `HEADS` fact — which is
    a worse defect than the outage they check for, and silent: leadership is exactly the thing
    the spine exists to answer, so a `HEADS` predicate that could never publish would make the
    whole system quietly empty on its headline question.

    The `fact_id` is asserted against `fact_identity.fact_id` over the SAME inputs rather than
    against a literal, so this pins the planner's wiring without copying a digest that
    `test_fact_identity.py`'s golden vectors already own.
    """
    row = _heads("h1")
    result = _plan([row], {"h1": _accept()})

    assert result.findings == (), "a seated HEADS claim is not a finding"
    assert len(result.desired) == 1
    fact = result.desired[0]
    assert fact.predicate is Predicate.HEADS
    assert fact.via_seat_id == SEAT, "the seat must reach the row that stores it"
    assert fact.fact_id == fact_identity.fact_id(
        dataset_id=DATASET,
        subject_id=PERSON,
        predicate=Predicate.HEADS,
        value_kind=ValueKind.ENTITY,
        value=ORG,
        qualifiers=row.qualifiers,
        temporal=CLOSED,
        via_seat_id=SEAT,
    )
    # Not occupancy, so exclusivity does not apply and must not reach the review queue.
    assert fact.exclusivity_state is ExclusivityState.NOT_EVALUATED
    assert fact.exclusivity_actionable is False


def test_one_seatless_heads_assertion_does_not_stop_the_others() -> None:
    """A SINGLE BAD ROW MUST NOT BE A TOTAL WRITE OUTAGE — the `HEADS` instance.

    `fact_id` refuses a `HEADS` proposition with no `via_seat_id`, correctly: two derivations
    through DIFFERENT seats would otherwise collapse into one id and `published_facts`'
    one-pointer-per-fact would let one seat's publication clobber the other's. The guard stays.

    But the condition is reachable from stored data. `assertions` has NO `via_seat_id` column,
    its `predicate` CHECK admits `HEADS`, and `PREDICATES[HEADS].required_qualifiers` is
    enforced in `domain/intake.py` and `domain/validation.py` — never on the assertion write
    path. **Verified before the fix: one such row made every command in the dataset fail.**

    The second half is the whole point. A planner that swallowed everything would satisfy the
    finding assertion alone, so the unrelated occupancy is asserted to actually LAND — with its
    own `fact_id` and its own premise — rather than merely not raising.
    """
    result = _plan(
        [_heads("seatless", via_seat_id=None, seat_qualifier=None), _row("unrelated")],
        {"seatless": _accept(), "unrelated": _accept(decision_id="d2")},
    )

    seatless = [f for f in result.findings if f.kind is pub.FindingKind.HEADS_SEAT_MISSING]
    assert len(seatless) == 1
    assert seatless[0].assertion_id == "seatless"
    assert "via_seat_id" in seatless[0].detail, "the finding must name the missing field"

    assert len(result.desired) == 1, "exactly the unrelated assertion should publish"
    published = result.desired[0]
    assert published.premise_assertion_ids == ("unrelated",)
    assert published.predicate is Predicate.OCCUPIES
    assert published.fact_id, "the surviving fact must carry a real minted id"
    assert published.exclusivity_state is ExclusivityState.ENFORCED_BY_DATABASE
    assert result.has_content is True


def test_an_unrelated_identity_refusal_is_not_swallowed() -> None:
    """THE NARROWNESS GUARD, and it is the reason the catch names a SUBCLASS.

    `HeadsSeatMissing` is caught; `FactIdentityError` is not. A broad `except FactIdentityError`
    would also absorb a blank subject, a float qualifier and an unknown predicate — converting
    the next unrelated defect in this module into a finding that says "missing seat", which is a
    finding that lies. A lying finding is worse than a crash: the crash gets fixed.

    A float qualifier is the case used here because it is a REAL refusal with a REAL reason —
    `jsonb` prints `1.230e-5` back as `0.00001230`, so a float cannot survive its own round trip
    and the recomputed id would differ from the stored one.
    """
    row = pub.AssertionRow(
        assertion_id="floaty",
        subject_id=PERSON,
        predicate=Predicate.OCCUPIES,
        value_kind=ValueKind.ENTITY,
        value=SEAT,
        qualifiers={"capacity": "substantive", "confidence": 0.95},
        temporal=CLOSED,
        claim_kind=ClaimKind.INSTITUTIONAL_EVENT,
    )
    with pytest.raises(PayloadError, match="float"):
        _plan([row], {"floaty": _accept()})
