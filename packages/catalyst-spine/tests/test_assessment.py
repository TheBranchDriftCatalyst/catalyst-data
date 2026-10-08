"""The assessment reducer. SPEC §5.4, §5.5.

The two tests that matter most are properties, not examples:

- `test_accepted_always_has_a_witness` — every input reducing to `accepted` contains a
  standing accept. This is "absence is never a decision", falsifiable.
- `test_adding_a_conflict_never_promotes` — the monotonicity half: a conflict row can only
  ever take publication away.

Together they say the reducer has no path from an empty read set to a published fact.
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given
from hypothesis import strategies as st

from catalyst_spine.domain.assessment import (
    CONFLICT_CHECK,
    MACHINE_ACTORS,
    TERMINAL_KINDS,
    AmbiguousDecisionSet,
    AssessmentResult,
    CheckRecord,
    ConflictRecord,
    DecisionRecord,
    ReadSet,
    reduce,
    standing_decisions,
)
from catalyst_spine.domain.enums import (
    ActorKind,
    Assessment,
    DecisionKind,
    PublicationMode,
)

INSTITUTIONAL = PublicationMode.INSTITUTIONAL
EXPLORATORY = PublicationMode.EXPLORATORY
_SCAN_PASSED = (CheckRecord(CONFLICT_CHECK, passed=True),)


def _accept(
    decision_id: str = "d1",
    *,
    mode: PublicationMode = INSTITUTIONAL,
    actor: ActorKind = ActorKind.POLICY_SERVICE,
    checks: tuple[CheckRecord, ...] = _SCAN_PASSED,
    supersedes: str | None = None,
) -> DecisionRecord:
    return DecisionRecord(
        decision_id=decision_id,
        kind=DecisionKind.ACCEPT,
        actor_kind=actor,
        publication_mode=mode,
        checks=checks,
        supersedes_decision_id=supersedes,
    )


def _decision(
    kind: DecisionKind, decision_id: str = "d1", *, supersedes: str | None = None
) -> DecisionRecord:
    return DecisionRecord(
        decision_id=decision_id,
        kind=kind,
        actor_kind=ActorKind.HUMAN,
        supersedes_decision_id=supersedes,
    )


# ──────────────────────────────────────────────────────────────────────────────
# THE PROPERTIES
# ──────────────────────────────────────────────────────────────────────────────

_DECISIONS = st.lists(
    st.one_of(
        st.builds(
            _accept,
            st.sampled_from(["d1", "d2", "d3"]),
            mode=st.sampled_from([INSTITUTIONAL, EXPLORATORY]),
            actor=st.sampled_from(list(ActorKind)),
            checks=st.sampled_from(
                [_SCAN_PASSED, (), (CheckRecord(CONFLICT_CHECK, passed=False),)]
            ),
        ),
        st.builds(
            _decision,
            st.sampled_from([DecisionKind.DEFER]),
            st.sampled_from(["d1", "d2", "d3"]),
        ),
    ),
    max_size=4,
    # UNIQUE BY decision_id, because `review_decisions.id` is the PRIMARY KEY and two rows
    # cannot share one. Without this, hypothesis generated a state the schema forbids — two
    # accepts with the same id, one clean and one with a failed check — and the witness
    # lookup below matched the wrong object. The failure was real but the input was not: a
    # generator producing impossible rows tests the test harness, not the reducer.
    unique_by=lambda d: d.decision_id,
)
_CONFLICTS = st.lists(
    st.builds(ConflictRecord, st.sampled_from(["c1", "c2"]), st.booleans()),
    max_size=3,
    unique_by=lambda c: c.conflict_id,  # `conflicts.id` is likewise a primary key
)


@given(_DECISIONS, _CONFLICTS, st.booleans(), st.sampled_from([INSTITUTIONAL, EXPLORATORY]))
def test_accepted_always_has_a_witness(
    decisions: list[DecisionRecord],
    conflicts: list[ConflictRecord],
    superseded: bool,
    mode: PublicationMode,
) -> None:
    """**"Absence is never a decision", as a falsifiable property.**

    Every input that reduces to `accepted` must contain a STANDING ACCEPT at the requested
    mode. There is no path from an empty read set, or from a set of deferrals, or from a
    conflict table nobody has populated, to a published institutional fact.

    This is the formal statement of the module's governing asymmetry: the GRANT comes from a
    positive record. If this property ever fails, the reducer has started inferring
    acceptance from the absence of objection — which is how "no occupant record" becomes
    "vacant" one layer down.
    """
    read_set = ReadSet(
        decisions=tuple(decisions),
        conflicts=tuple(conflicts),
        superseded_by_accepted_assertion=superseded,
    )
    try:
        result = reduce(read_set, mode)
    except AmbiguousDecisionSet:
        return  # refused, which is a withholding outcome

    if result.assessment is Assessment.ACCEPTED:
        assert result.witness_decision_id is not None, "accepted with no witness"
        witness = next(d for d in decisions if d.decision_id == result.witness_decision_id)
        assert witness.kind is DecisionKind.ACCEPT
        assert witness.publication_mode is mode
        assert witness in standing_decisions(tuple(decisions))
        assert not witness.failed_checks


@given(_DECISIONS, _CONFLICTS, st.sampled_from([INSTITUTIONAL, EXPLORATORY]))
def test_adding_a_conflict_never_promotes(
    decisions: list[DecisionRecord],
    conflicts: list[ConflictRecord],
    mode: PublicationMode,
) -> None:
    """BOTH halves of monotonicity: a conflict row can only ever TAKE AWAY publication.

    Direction one — never promote: adding an unresolved conflict must never move an
    assertion toward `accepted`. If it could, then REMOVING a conflict row — which a
    bug, a cascade, or a careless cleanup might do — would publish something, and
    `conflicts` is currently in MUTABLE_TABLES (gov_os-lt4).

    Direction two — actually demote: an assertion that WAS `accepted` must come back
    `disputed` once an unresolved conflict names it. The first version asserted only
    direction one, whose guard fires only when `before` is NOT accepted — so deleting
    the reducer's entire demotion branch satisfied this property (the example test
    caught it; the property advertised monotonicity while checking half of it). A
    property named "a conflict can only take away" must also observe the taking.
    """
    base = ReadSet(decisions=tuple(decisions), conflicts=tuple(conflicts))
    worse = ReadSet(
        decisions=tuple(decisions),
        conflicts=(*conflicts, ConflictRecord("c-new", resolved=False)),
    )
    try:
        before = reduce(base, mode)
        after = reduce(worse, mode)
    except AmbiguousDecisionSet:
        return
    if before.assessment is not Assessment.ACCEPTED:
        assert after.assessment is not Assessment.ACCEPTED, (
            "adding an unresolved conflict promoted an assertion to accepted"
        )
    else:
        assert after.assessment is Assessment.DISPUTED, (
            "an accepted assertion gained an unresolved conflict and was not demoted"
        )
        assert after.publication_mode is None
        assert "c-new" in after.disputing_conflicts


@given(_CONFLICTS, st.sampled_from([INSTITUTIONAL, EXPLORATORY]))
def test_an_empty_decision_set_is_always_pending(
    conflicts: list[ConflictRecord], mode: PublicationMode
) -> None:
    """The withholding default, whatever else is in the read set."""
    result = reduce(ReadSet(conflicts=tuple(conflicts)), mode)
    assert result.assessment is Assessment.PENDING
    assert result.publication_mode is None
    assert result.witness_decision_id is None


def _outcome(
    decisions: tuple[DecisionRecord, ...],
    conflicts: tuple[ConflictRecord, ...],
    superseded: bool,
    mode: PublicationMode,
) -> object:
    """The reduction's full observable answer, refusals included.

    A refusal is an OUTCOME here, not a skip. Returning the exception's type AND message
    means a reducer that refused in one row order and answered in another fails this
    comparison instead of being silently excused by an `except: return` — which is how the
    permutation property would have been made vacuous.
    """
    read_set = ReadSet(
        decisions=decisions, conflicts=conflicts, superseded_by_accepted_assertion=superseded
    )
    try:
        return reduce(read_set, mode)
    except AmbiguousDecisionSet as refusal:
        return (AmbiguousDecisionSet, str(refusal))


@given(_DECISIONS, _CONFLICTS, st.booleans(), st.sampled_from([INSTITUTIONAL, EXPLORATORY]))
def test_the_reduction_is_a_function_of_the_set_not_of_the_row_order(
    decisions: list[DecisionRecord],
    conflicts: list[ConflictRecord],
    superseded: bool,
    mode: PublicationMode,
) -> None:
    """**Every permutation of one read set reduces to the identical `AssessmentResult`.**

    gov_os-m2y.6.3. `_candidate_accept` returned `clean[0]` / `no_failures[0]` /
    `at_mode[0]` from an input-ordered tuple with no sort, and `ReadSet.unresolved_conflicts`
    returned conflict ids in input order, so `witness_decision_id` and `disputing_conflicts`
    were both functions of the caller's query order. Both feed the publication explanation,
    which feeds a content-derived `publication_id` — so a heap reorder after a VACUUM minted
    a spurious `fact_version` on a republication that changed nothing, breaking the
    idempotence POSTGRES_PROJECTION.md §3 requires. The reducer is supposed to be runnable
    "inside the locked command transaction, against a preview snapshot, and from a GET
    handler, with the same answer in all three" (module docstring); three callers with three
    query plans did not get the same answer.

    EXHAUSTIVE over permutations rather than sampled, because the strategy caps decisions at
    three distinct primary keys and conflicts at two, so every ordering is cheap to check and
    a sampled pair could miss the one that differs.

    The decision strategy is `unique_by=decision_id` (see `_DECISIONS`): `review_decisions.id`
    is the PRIMARY KEY, and two rows sharing one is a bug in the GENERATOR, not in the
    reducer — a trap this suite has already sprung once.
    """
    baseline = _outcome(tuple(decisions), tuple(conflicts), superseded, mode)
    for decision_order in itertools.permutations(decisions):
        for conflict_order in itertools.permutations(conflicts):
            assert _outcome(decision_order, conflict_order, superseded, mode) == baseline, (
                f"reordering the read set changed the reduction: decisions "
                f"{[d.decision_id for d in decision_order]}, conflicts "
                f"{[c.conflict_id for c in conflict_order]} at {mode.value}"
            )


def test_the_witness_is_the_same_decision_whichever_order_the_rows_arrive_in() -> None:
    """The permutation property's falsifying example, written out so the defect is legible.

    Two standing accepts at one mode, both clean, both granting — legal, since nothing
    supersedes either and `_refuse_if_ambiguous` only polices cross-kind contradictions. The
    reduction is `accepted` either way; what moved was WHICH decision was cited as the
    witness, and the witness is content that derives `publication_id`.
    """
    first = _accept("d-a")
    second = _accept("d-b")

    forward = reduce(ReadSet(decisions=(first, second)), INSTITUTIONAL)
    backward = reduce(ReadSet(decisions=(second, first)), INSTITUTIONAL)

    assert forward == backward, "the witness moved with the row order"
    assert forward.assessment is Assessment.ACCEPTED, (
        "guard against the property passing because BOTH orders now withhold"
    )
    #: The canonical choice is the lowest `decision_id`, asserted so the tie-break is a
    #: documented rule rather than whatever `sorted` happened to do.
    assert forward.witness_decision_id == "d-a"


def test_two_standing_decisions_of_one_terminal_kind_name_a_stable_witness() -> None:
    """The terminal branch had the same order dependence and no test reached it.

    `_refuse_if_ambiguous` compares the SET of standing kinds, so two standing retracts are a
    single-kind set and are not refused — reachable, and the witness was
    `next(d for d in standing if d.kind is kind)` over an input-ordered tuple.
    """
    first = _decision(DecisionKind.RETRACT, "d-a")
    second = _decision(DecisionKind.RETRACT, "d-b")

    forward = reduce(ReadSet(decisions=(first, second)), INSTITUTIONAL)
    backward = reduce(ReadSet(decisions=(second, first)), INSTITUTIONAL)

    assert forward.assessment is Assessment.RETRACTED
    assert forward == backward
    assert forward.witness_decision_id == "d-a"


def test_disputing_conflicts_are_reported_in_a_canonical_order() -> None:
    """`disputing_conflicts` is part of the answer, so it carries the same obligation.

    `conflicts` is in MUTABLE_TABLES (gov_os-lt4) and has no ordering guarantee; returning
    the scan order would make two readers of one unchanged dataset derive different
    publication ids from the same facts.
    """
    unresolved = (ConflictRecord("c2", resolved=False), ConflictRecord("c1", resolved=False))
    forward = reduce(ReadSet(decisions=(_accept(),), conflicts=unresolved), INSTITUTIONAL)
    backward = reduce(
        ReadSet(decisions=(_accept(),), conflicts=tuple(reversed(unresolved))), INSTITUTIONAL
    )

    assert forward.assessment is Assessment.DISPUTED
    assert forward.disputing_conflicts == ("c1", "c2") == backward.disputing_conflicts


# ──────────────────────────────────────────────────────────────────────────────
# Supersession replaces ordering
# ──────────────────────────────────────────────────────────────────────────────


def test_an_explicit_supersession_chain_resolves_without_any_timestamp() -> None:
    """accept → reject → accept, resolved by the DAG rather than by a clock.

    This is why the module needs no ordering at all, which matters because there is none to
    be had: `recorded_at` is caller-supplied with no server default and no uniqueness,
    `revision` is shared across one command's decisions, and the only index is non-unique
    (gov_os-bwo). The standing set is the DAG's leaves.
    """
    read_set = ReadSet(
        decisions=(
            _accept("d1"),
            _decision(DecisionKind.REJECT, "d2", supersedes="d1"),
            _accept("d3", supersedes="d2"),
        )
    )
    assert standing_decisions(read_set.decisions) == (read_set.decisions[2],)
    result = reduce(read_set, INSTITUTIONAL)
    assert result.assessment is Assessment.ACCEPTED
    assert result.witness_decision_id == "d3"


def test_contradictory_standing_decisions_are_refused_not_resolved() -> None:
    """SPEC §5.5 forbids "an arbitrary score as an undocumented conflict resolution rule".

    An accept and a reject both standing, with no recorded relationship, is exactly that
    situation. Picking either would be a tiebreak the data does not support — and "latest
    wins" is unimplementable regardless, there being no total order.
    """
    read_set = ReadSet(decisions=(_accept("d1"), _decision(DecisionKind.REJECT, "d2")))
    with pytest.raises(AmbiguousDecisionSet, match="supersedes_decision_id"):
        reduce(read_set, INSTITUTIONAL)


def test_two_contradictory_terminals_are_refused() -> None:
    """A reject and a retract make different claims — one says never valid, one says ended."""
    read_set = ReadSet(
        decisions=(
            _decision(DecisionKind.REJECT, "d1"),
            _decision(DecisionKind.RETRACT, "d2"),
        )
    )
    with pytest.raises(AmbiguousDecisionSet, match="different claims"):
        reduce(read_set, INSTITUTIONAL)


def test_two_accepts_at_different_modes_coexist() -> None:
    """SPEC §5.2: "An LLM-extracted explicit statement can be institutionally publishable. A
    human-entered unsupported claim may remain review-only."

    So multiple standing accepts at different modes are legal, not ambiguous — and each mode
    answers for itself.
    """
    read_set = ReadSet(
        decisions=(_accept("d1", mode=INSTITUTIONAL), _accept("d2", mode=EXPLORATORY))
    )
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.ACCEPTED
    assert reduce(read_set, EXPLORATORY).assessment is Assessment.ACCEPTED


# ──────────────────────────────────────────────────────────────────────────────
# Per-mode reduction
# ──────────────────────────────────────────────────────────────────────────────


def test_an_exploratory_accept_does_not_grant_institutional_publication() -> None:
    """SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it
    institutional fact."

    THE COLLAPSE THIS PREVENTS: returning a bare `accepted` for an assertion whose only
    accept is at `exploratory`. A caller asking "is this institutional?" would get yes, and
    a forecast would render as a record of government.
    """
    read_set = ReadSet(decisions=(_accept("d1", mode=EXPLORATORY),))
    assert reduce(read_set, EXPLORATORY).assessment is Assessment.ACCEPTED
    institutional = reduce(read_set, INSTITUTIONAL)
    assert institutional.assessment is Assessment.PENDING
    assert institutional.publication_mode is None


def test_the_mode_is_returned_only_on_an_accept() -> None:
    """A granted mode is an affirmative publication permission, so nothing else carries one.

    `review_decisions.publication_mode` is currently NOT NULL (gov_os-9oz), which forces a
    `supersede` to stamp a permission it does not grant. The reducer reads mode ONLY from
    accepts, so that artefact cannot leak into an answer.
    """
    assert reduce(ReadSet(decisions=(_accept(),)), INSTITUTIONAL).publication_mode is INSTITUTIONAL
    for kind in TERMINAL_KINDS:
        result = reduce(ReadSet(decisions=(_decision(kind),)), INSTITUTIONAL)
        assert result.publication_mode is None, f"{kind} returned a publication mode"


# ──────────────────────────────────────────────────────────────────────────────
# Conflicts demote; they never grant
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unresolved_conflict_demotes_an_accept_to_disputed() -> None:
    """SPEC §5.5 keeps incompatible claims with their evidence rather than letting one win.

    The CFPB succession is the shape: two documented claims to the same office, one backed
    by the U.S. Code. `disputed` is the honest answer; publishing either would be the
    last-write-wins resolution §5.5 forbids.
    """
    read_set = ReadSet(decisions=(_accept(),), conflicts=(ConflictRecord("c1", resolved=False),))
    result = reduce(read_set, INSTITUTIONAL)
    assert result.assessment is Assessment.DISPUTED
    assert result.disputing_conflicts == ("c1",)
    assert result.witness_decision_id == "d1", "the grant is still recorded"
    assert result.publication_mode is None


def test_a_resolved_conflict_does_not_demote() -> None:
    """Resolution is a DECISION with an actor and a rationale, so a resolved conflict is
    history rather than a live dispute.
    """
    read_set = ReadSet(decisions=(_accept(),), conflicts=(ConflictRecord("c1", resolved=True),))
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.ACCEPTED


def test_a_conflict_alone_does_not_make_anything_disputed() -> None:
    """Without a grant there is nothing to demote. An assertion nobody accepted is `pending`
    whether or not it conflicts — reporting `disputed` would imply someone had vetted it.
    """
    read_set = ReadSet(conflicts=(ConflictRecord("c1", resolved=False),))
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.PENDING


# ──────────────────────────────────────────────────────────────────────────────
# The attestation, not the absence
# ──────────────────────────────────────────────────────────────────────────────


def test_a_machine_accept_without_a_recorded_conflict_scan_does_not_grant() -> None:
    """**The absence-to-grant hole, closed.**

    Reading "no conflict row" as "no conflict" would use an empty table to license
    publication — the same error as "no occupant record means vacant". An empty conflict
    table means NOBODY HAS LOOKED YET.

    The spec's own fixture solves it: `examples/policy-assessment.json` records
    `{"check": "no_disqualifying_conflict", "outcome": "pass"}` on the decision. So the
    grant rests on a POSITIVE ATTESTATION that the scan ran, and a `policy_service` accept
    without one has not done the work SPEC §5.4 requires of it.
    """
    unattested = reduce(ReadSet(decisions=(_accept(checks=()),)), INSTITUTIONAL)
    assert unattested.assessment is Assessment.PENDING
    assert unattested.withheld_for_missing_attestation is True
    assert unattested.withheld_for_failed_checks == (), (
        "a MISSING scan and a FAILED scan are different findings — the policy never looked, "
        "versus the policy looked, found something, and accepted anyway."
    )

    attested = reduce(ReadSet(decisions=(_accept(checks=_SCAN_PASSED),)), INSTITUTIONAL)
    assert attested.assessment is Assessment.ACCEPTED
    assert attested.withheld_for_missing_attestation is False


def test_a_passing_check_that_is_not_the_conflict_scan_does_not_attest() -> None:
    """The attestation is the CONFLICT SCAN specifically, not "some check passed".

    FOUND BY MUTATION: weakening `attests_conflict_scan` to `any(c.passed for c in
    self.checks)` passed the entire suite, because every existing test recorded either
    no checks at all or the conflict scan itself. Under that weakening, a policy that
    recorded only `schema_valid: pass` — a check that says nothing about conflicts —
    would grant institutional publication without ever having looked for a conflict,
    which is the absence-to-grant hole reopened behind a plausible-looking record.

    `examples/policy-assessment.json` names the check; a decision attests the scan by
    recording THAT check as passed, and nothing else counts.
    """
    other_check_only = reduce(
        ReadSet(decisions=(_accept(checks=(CheckRecord("schema_valid", passed=True),)),)),
        INSTITUTIONAL,
    )
    assert other_check_only.assessment is Assessment.PENDING
    assert other_check_only.withheld_for_missing_attestation is True, (
        "a passing check with the wrong name is still a missing conflict-scan attestation"
    )


def test_the_conflict_check_name_is_the_spec_fixtures_literal() -> None:
    """Pin the wire name. The spec's own fixture records
    `{"check": "no_disqualifying_conflict", "outcome": "pass"}`
    (catalyst-spine-handoff/examples/policy-assessment.json), and real policy services
    will write that exact string into `review_decisions.checks` rows.

    FOUND BY MUTATION: renaming the constant passed the entire suite, because every
    test reaches the name through the same `CONFLICT_CHECK` import the implementation
    uses — a closed loop that verifies only self-consistency. A renamed constant would
    make the reducer stop recognising every attestation already recorded under the
    spec's name, silently withholding every previously valid machine accept. The
    literal is retyped here ON PURPOSE; do not "fix" this by importing the constant.
    """
    assert CONFLICT_CHECK == "no_disqualifying_conflict"


def test_a_clean_accept_is_preferred_over_a_defective_duplicate_at_the_same_mode() -> None:
    """Two standing accepts at ONE mode: one with a failed check, one clean. The clean
    one must win, whichever order they arrive in.

    FOUND BY MUTATION: replacing `_candidate_accept`'s preference logic with a bare
    `return at_mode[0]` passed the entire suite. Multiple accepts at one mode are legal
    (nothing supersedes them, and `_refuse_if_ambiguous` only polices cross-kind
    contradictions), so a duplicate defective decision — a policy re-run that failed a
    check it previously passed, say — would MASK the standing clean accept and withhold
    a fact a valid decision already granted, depending on nothing but row order.

    FOUND BY MUTATION A SECOND TIME, which is why the ids below are what they are. The ids
    were `d-clean` and `d-defective`; once gov_os-m2y.6.3 made selection sort on
    `decision_id`, `d-c` < `d-d` meant the clean accept won the TIE-BREAK whether or not
    `_grant_rank` ranked it higher — so collapsing the failed-checks tier into the granting
    tier passed this test. The defective decision now sorts FIRST, which makes the ranking
    the only thing that can produce the expected answer.
    """
    clean = _accept("d2-clean")
    defective = _accept("d1-defective", checks=(CheckRecord(CONFLICT_CHECK, passed=False),))
    assert defective.decision_id < clean.decision_id, (
        "the defective accept must sort first, or this test passes on the id tie-break "
        "rather than on the preference it claims to check"
    )

    for ordering in ((defective, clean), (clean, defective)):
        result = reduce(ReadSet(decisions=ordering), INSTITUTIONAL)
        assert result.assessment is Assessment.ACCEPTED, (
            f"with decisions in order {[d.decision_id for d in ordering]}, the clean "
            f"accept was masked by the defective duplicate"
        )
        assert result.witness_decision_id == "d2-clean"
        assert result.withheld_for_failed_checks == ()


def test_the_nearest_miss_is_the_withholding_reason_reported() -> None:
    """When NO standing accept grants, the reason reported is the nearest candidate's.

    Two standing accepts at one mode, neither grantable: one recorded the conflict scan as
    FAILED, the other is a machine accept that recorded no scan at all. `_grant_rank` orders
    candidates by distance from a grant, so the missing attestation — one recorded check away
    from publishing — is reported ahead of the failed check, and the reviewer is told the
    single thing that would unblock the assertion.

    The two reasons are deliberately NOT interchangeable, which is the whole reason
    `withheld_for_failed_checks` and `withheld_for_missing_attestation` are separate fields:
    a failed scan means the policy found something and accepted anyway (a policy bug); a
    missing scan means it never looked (an incomplete decision). Collapsing the two tiers
    would route both to one queue under whichever label the id tie-break happened to pick.

    The ids put the FAILED accept first so the ranking, not the tie-break, decides.
    """
    failed = _accept("d1-failed", checks=(CheckRecord(CONFLICT_CHECK, passed=False),))
    unattested = _accept("d2-unattested", checks=())
    assert failed.decision_id < unattested.decision_id

    for ordering in ((failed, unattested), (unattested, failed)):
        result = reduce(ReadSet(decisions=ordering), INSTITUTIONAL)
        assert result.assessment is Assessment.PENDING
        assert result.withheld_for_missing_attestation is True, (
            f"with decisions in order {[d.decision_id for d in ordering]}, the further-away "
            f"failed check was reported instead of the nearest miss"
        )
        assert result.withheld_for_failed_checks == ()


def test_the_machine_actor_set_is_exactly_the_actors_held_to_the_machine_standard() -> None:
    """SPEC §5.4 recognises TWO standards of acceptance, and every `ActorKind` is held to one.

    "Machine acceptance requires a registered policy-service identity, policy/version, and
    recorded checks. Human acceptance identifies the human principal."

    The membership is written out as literals rather than derived, because this repo has a
    recorded lesson that NAMING AN ENUM DOES NOT PIN ITS MEMBERS — an enum-duplicate test
    passed because enum iteration skips aliases. `__members__` rather than iteration for the
    same reason: it includes names bound as aliases, so a new actor cannot be smuggled in
    under one.

    THE SECOND ASSERTION IS THE LOAD-BEARING ONE. It fails when an `ActorKind` member is
    added without deciding which standard it is held to, which is exactly how
    gov_os-m2y.6.2 happened: `seed_import` was added to the vocabulary, both guards kept
    testing `actor_kind == 'policy_service'` literally, and the new actor silently inherited
    the HUMAN standard — the permissive side of a fork nobody knew they were taking.
    """
    assert {ActorKind.POLICY_SERVICE, ActorKind.SEED_IMPORT} == MACHINE_ACTORS, (
        "the set written out here is the pin; deriving it from MACHINE_ACTORS would "
        "assert the constant against itself"
    )
    assert set(ActorKind.__members__.values()) - MACHINE_ACTORS == {ActorKind.HUMAN}, (
        "an ActorKind is held to neither standard. SPEC §5.4 defines two; a third actor "
        "must be assigned to one explicitly, not left to default to the human standard."
    )


def test_a_seed_import_accept_without_a_recorded_conflict_scan_does_not_grant() -> None:
    """**gov_os-m2y.6.2 — the actor that walked through both machine-acceptance guards.**

    VERIFIED BY EXECUTION before the fix: a `seed_import` accept with no policy, no policy
    version and no recorded checks reduced to `accepted` with `publication_mode` granted.
    Both guards fired on `policy_service` alone — the DB CHECK
    `machine_acceptance_needs_policy_and_checks` in `models/claims.py` and the attestation
    gate in `reduce()` — so the seeded accept published on "nobody has looked yet", because
    `unresolved_conflicts` only demotes when somebody has already FILED a conflict. That is
    the absence-grants error this module's docstring exists to refuse, reached by naming a
    third actor rather than by any flaw in the three rules.

    SPEC §5.4 recognises two actors, not three: "Machine acceptance requires a registered
    policy-service identity, policy/version, and recorded checks. Human acceptance
    identifies the human principal." A seed import identifies no human principal, so it
    cannot claim the human standard.
    """
    unattested = reduce(
        ReadSet(decisions=(_accept(actor=ActorKind.SEED_IMPORT, checks=()),)), INSTITUTIONAL
    )
    assert unattested.assessment is Assessment.PENDING, (
        "a seed_import accept with no recorded conflict scan published on the absence of a "
        "conflict row — the hole gov_os-m2y.6.2 names"
    )
    assert unattested.publication_mode is None
    assert unattested.withheld_for_missing_attestation is True
    assert unattested.witness_decision_id is None

    #: The other half of the claim: the gate WITHHOLDS, it does not reject the actor. A
    #: seed import that records the scan is a complete machine decision and grants.
    attested = reduce(
        ReadSet(decisions=(_accept(actor=ActorKind.SEED_IMPORT, checks=_SCAN_PASSED),)),
        INSTITUTIONAL,
    )
    assert attested.assessment is Assessment.ACCEPTED
    assert attested.publication_mode is INSTITUTIONAL
    assert attested.withheld_for_missing_attestation is False


def test_an_incomplete_machine_accept_cannot_mask_a_standing_human_accept() -> None:
    """A grantable accept must not be withheld because an ungrantable sibling sorts first.

    Each standing accept is an INDEPENDENT grant, so the reducer withholds only when no
    standing accept at the mode can grant. Here the human accept is a complete decision
    under SPEC §5.4's second sentence and the seed import is an incomplete one under the
    first; the human grant stands.

    THIS IS A REGRESSION GUARD ON THE INTERACTION OF THE TWO FIXES. `_candidate_accept`'s
    old preference filter required `attests_conflict_scan` of EVERY actor, so a human accept
    with no checks ranked no higher than a machine accept that had never scanned. That was
    merely order-dependent while selection was order-dependent; once gov_os-m2y.6.3 imposed
    a total order on `decision_id`, the lower id would have won every time and the human
    grant would have been withheld RELIABLY — a worse failure than the intermittent one,
    and the masking failure `test_a_clean_accept_is_preferred_over_a_defective_duplicate...`
    already records. `_grant_rank` therefore asks each actor's own standard.

    `d-a` sorts before `d-z` deliberately: with the ranking removed, the deterministic sort
    picks the seed import and the reduction withholds.
    """
    incomplete_machine = _accept("d-a", actor=ActorKind.SEED_IMPORT, checks=())
    complete_human = _accept("d-z", actor=ActorKind.HUMAN, checks=())

    for ordering in ((incomplete_machine, complete_human), (complete_human, incomplete_machine)):
        result = reduce(ReadSet(decisions=ordering), INSTITUTIONAL)
        assert result.assessment is Assessment.ACCEPTED, (
            f"with decisions in order {[d.decision_id for d in ordering]}, an incomplete "
            f"seed_import accept masked the standing human accept"
        )
        assert result.witness_decision_id == "d-z"
        assert result.withheld_for_missing_attestation is False


def test_a_human_accept_needs_no_machine_attestation() -> None:
    """SPEC §5.4 identifies the human principal INSTEAD of requiring a policy and checks.

    Demanding a machine-shaped check record of a person would either block human review
    entirely or teach reviewers to tick a box, which is worse than no check.
    """
    read_set = ReadSet(decisions=(_accept(actor=ActorKind.HUMAN, checks=()),))
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.ACCEPTED


def test_an_accept_with_a_failed_check_withholds_and_says_why() -> None:
    """A policy that accepted against its own recorded evidence is incoherent.

    Honouring it would publish on a decision whose own record says it should not have been
    made. Withholding and surfacing the failure is the only reading that neither discards
    the decision nor acts on it.
    """
    read_set = ReadSet(decisions=(_accept(checks=(CheckRecord(CONFLICT_CHECK, passed=False),)),))
    result = reduce(read_set, INSTITUTIONAL)
    assert result.assessment is Assessment.PENDING
    assert result.withheld_for_failed_checks == (CONFLICT_CHECK,)


# ──────────────────────────────────────────────────────────────────────────────
# defer, and the two producers of superseded
# ──────────────────────────────────────────────────────────────────────────────


def test_defer_maps_to_pending_but_stays_visible() -> None:
    """No seventh `Assessment` member on a guess. R1 refuses `pending` and a hypothetical
    `deferred` identically, so the publication outcome is the same — and adding a member
    would change a closed vocabulary and its generated CHECK constraint.

    `standing_kinds` is how the review view tells "never triaged" from "deliberately held".
    """
    deferred = reduce(ReadSet(decisions=(_decision(DecisionKind.DEFER),)), INSTITUTIONAL)
    untriaged = reduce(ReadSet(), INSTITUTIONAL)

    assert deferred.assessment is untriaged.assessment is Assessment.PENDING
    assert deferred.standing_kinds == (DecisionKind.DEFER,)
    assert untriaged.standing_kinds == ()


def test_an_accepted_superseding_assertion_supersedes_this_one() -> None:
    """The second producer of `superseded`, and the reason it is GUARDED.

    `assertions.supersedes_assertion_id` is a plain nullable self-FK that any payload can
    set, with no actor, no reason and no policy CHECK. Unguarded, an unreviewed submitter
    demotes a human-accepted institutional fact by adding a field — SPEC §5.4's named attack
    with the sign flipped. The caller must establish that the pointing assertion is itself
    accepted before setting this flag.
    """
    read_set = ReadSet(decisions=(_accept(),), superseded_by_accepted_assertion=True)
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.SUPERSEDED


def test_an_unaccepted_superseding_assertion_does_not_supersede() -> None:
    """The guard's contrapositive, asserted at the boundary: the flag is only ever set when
    the pointing assertion is accepted, so a bare pointer leaves this assertion alone.
    """
    read_set = ReadSet(decisions=(_accept(),), superseded_by_accepted_assertion=False)
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.ACCEPTED


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (DecisionKind.REJECT, Assessment.REJECTED),
        (DecisionKind.RETRACT, Assessment.RETRACTED),
        (DecisionKind.SUPERSEDE, Assessment.SUPERSEDED),
    ],
    ids=lambda v: v.value,
)
def test_every_terminal_kind_maps_to_its_own_assessment(
    kind: DecisionKind, expected: Assessment
) -> None:
    """Each terminal kind maps to ITS OWN assessment — the exact member, written out here
    rather than read from `_TERMINAL_ASSESSMENT`, because asserting the mapping against
    itself proves nothing.

    FOUND BY MUTATION: the first version asserted only `is not Assessment.PENDING`, and
    swapping `RETRACT → SUPERSEDED` in `_TERMINAL_ASSESSMENT` passed the entire suite.
    The three verdicts are not interchangeable: SPEC §5.4's kinds make different claims —
    a rejection says the assertion was never valid, a retraction says its submitter
    withdrew it, a supersession says a later record replaced it — and the review queue
    routes on exactly this distinction. A cross-wired mapping would tell a reviewer the
    wrong story about why an assertion left publication, with every test green.

    The pairs also stay exhaustive over TERMINAL_KINDS (asserted below), so adding a
    terminal kind without extending this table still fails loudly rather than falling
    through to `pending`.
    """
    result = reduce(ReadSet(decisions=(_decision(kind),)), INSTITUTIONAL)
    assert result.assessment is expected
    assert result.witness_decision_id == "d1"


def test_the_terminal_mapping_table_here_is_exhaustive() -> None:
    """The parametrize list above must cover TERMINAL_KINDS exactly, or a new terminal
    kind would be tested nowhere while the per-kind test kept passing on the old three.
    """
    assert {DecisionKind.REJECT, DecisionKind.RETRACT, DecisionKind.SUPERSEDE} == set(
        TERMINAL_KINDS
    )


def test_a_terminal_decision_outranks_a_conflict() -> None:
    """A rejected assertion is rejected, not disputed. Reporting `disputed` would imply it
    is live and contested when a decision has already ended it.
    """
    read_set = ReadSet(
        decisions=(_decision(DecisionKind.REJECT),),
        conflicts=(ConflictRecord("c1", resolved=False),),
    )
    assert reduce(read_set, INSTITUTIONAL).assessment is Assessment.REJECTED


def test_the_result_is_immutable() -> None:
    """A caller mutating a reduction would make two readers of one answer disagree."""
    result = reduce(ReadSet(decisions=(_accept(),)), INSTITUTIONAL)
    with pytest.raises((AttributeError, TypeError)):
        result.assessment = Assessment.REJECTED  # type: ignore[misc]
    assert isinstance(result, AssessmentResult)


# ──────────────────────────────────────────────────────────────────────────────
# gov_os-ads — THE PER-MODE REVOCATION GAP, PINNED AND NOT FIXED
# ──────────────────────────────────────────────────────────────────────────────
#
# SPEC §5.2 permits one assertion to be accepted institutionally AND exploratorily — the
# suite already asserts it in `test_two_accepts_at_different_modes_coexist`. Revoking ONE of
# those two grants makes the assertion unassessable at BOTH modes, because
# `_refuse_if_ambiguous` refuses any standing accept coexisting with any standing non-accept
# regardless of what the non-accept superseded. Publication takes the strongest mode, which
# is right in the forward direction; there is no reverse, so this is a one-way door into a
# reachable, spec-sanctioned state.
#
# NOT SOLVED HERE. The candidate design is mode-scoped supersession — a non-accept standing
# beside an accept is legal when it supersedes a decision at a DIFFERENT mode, and the
# ambiguity refusal becomes per-mode — and choosing it needs the demotion sequence tested end
# to end, which is gov_os-ads, not B6.
#
# The two tests below are a PAIR and must be changed together when gov_os-ads lands:
# delete the first, drop the `xfail` marker from the second. Both will fail on the day of the
# fix; that is the alarm, not a regression.


def _per_mode_revocation() -> ReadSet:
    """One assertion accepted at both modes, with the INSTITUTIONAL grant retracted.

    `d3` carries `supersedes_decision_id="d1"`, so the standing set is `{d2, d3}` — the
    exploratory accept and the retraction of the institutional one. Nothing here is
    irregular: every decision names what it reverses, which is the explicit reversal
    `AmbiguousDecisionSet` demands.
    """
    return ReadSet(
        decisions=(
            _accept("d1", mode=INSTITUTIONAL),
            _accept("d2", mode=EXPLORATORY),
            _decision(DecisionKind.RETRACT, "d3", supersedes="d1"),
        )
    )


def test_revoking_one_modes_grant_currently_refuses_both_modes() -> None:
    """The CURRENT behaviour, pinned so the companion xfail cannot fail for a wrong reason.

    VERIFIED BY EXECUTION: `reduce()` raises `AmbiguousDecisionSet` at both modes with the
    accept-coexists message. This test exists because `xfail` swallows ANY failure — a typo
    that made the test below raise `TypeError` would still report as expected-failure, which
    is the silently-unreported finding this project refuses. So the known failure mode is
    asserted HERE, where nothing excuses it, and the correct behaviour is asserted there.

    WHEN gov_os-ads IS FIXED, DELETE THIS TEST. It is a tripwire on a known defect, not a
    specification; it will fail, and the companion test below will XPASS-strict. Do not
    "repair" it by loosening the companion.
    """
    read_set = _per_mode_revocation()
    assert [d.decision_id for d in standing_decisions(read_set.decisions)] == ["d2", "d3"], (
        "the supersession DAG is not the shape this defect needs; the standing set must be "
        "the exploratory accept plus the retraction"
    )
    for mode in (INSTITUTIONAL, EXPLORATORY):
        with pytest.raises(AmbiguousDecisionSet, match=r"standing accept coexists with"):
            reduce(read_set, mode)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "gov_os-ads: _refuse_if_ambiguous refuses any standing accept beside any standing "
        "non-accept, ignoring which decision the non-accept superseded, so revoking one "
        "mode's grant makes a SPEC §5.2-sanctioned dual-mode acceptance unassessable at "
        "both modes. strict=True so this flips to a FAILURE the day the fix lands rather "
        "than passing in silence."
    ),
)
def test_revoking_the_institutional_grant_leaves_the_exploratory_fact_published() -> None:
    """The CORRECT behaviour, asserted now so it is the acceptance criterion later.

    SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it
    institutional fact." The modes are independent in the granting direction, and a
    retraction that names only the institutional accept must be independent in the revoking
    direction too — otherwise withdrawing an over-broad institutional publication also
    destroys the exploratory record, and a reviewer's only way to keep the exploratory view
    is to leave the institutional claim standing.

    The witness ids are forced rather than guessed: `d2` is the only standing exploratory
    accept and `d3` is the only standing retraction, so any implementation that reaches
    these assessments cites these decisions.
    """
    read_set = _per_mode_revocation()

    exploratory = reduce(read_set, EXPLORATORY)
    assert exploratory.assessment is Assessment.ACCEPTED, (
        "the exploratory grant was never revoked and must survive"
    )
    assert exploratory.publication_mode is EXPLORATORY
    assert exploratory.witness_decision_id == "d2"

    institutional = reduce(read_set, INSTITUTIONAL)
    assert institutional.assessment is Assessment.RETRACTED, (
        "the institutional grant was explicitly retracted and must be gone"
    )
    assert institutional.publication_mode is None
    assert institutional.witness_decision_id == "d3"
