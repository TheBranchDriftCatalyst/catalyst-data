"""The assessment reducer. SPEC §5.4, §5.5.

The two tests that matter most are properties, not examples:

- `test_accepted_always_has_a_witness` — every input reducing to `accepted` contains a
  standing accept. This is "absence is never a decision", falsifiable.
- `test_adding_a_conflict_never_promotes` — the monotonicity half: a conflict row can only
  ever take publication away.

Together they say the reducer has no path from an empty read set to a published fact.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from catalyst_spine.domain.assessment import (
    CONFLICT_CHECK,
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
    """
    clean = _accept("d-clean")
    defective = _accept("d-defective", checks=(CheckRecord(CONFLICT_CHECK, passed=False),))

    for ordering in ((defective, clean), (clean, defective)):
        result = reduce(ReadSet(decisions=ordering), INSTITUTIONAL)
        assert result.assessment is Assessment.ACCEPTED, (
            f"with decisions in order {[d.decision_id for d in ordering]}, the clean "
            f"accept was masked by the defective duplicate"
        )
        assert result.witness_decision_id == "d-clean"
        assert result.withheld_for_failed_checks == ()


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
