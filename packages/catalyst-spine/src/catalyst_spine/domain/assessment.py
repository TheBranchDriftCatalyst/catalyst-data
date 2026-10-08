"""The assessment reducer — SPEC §5.4, §5.5, POSTGRES_PROJECTION.md §3.

    "Assessment is derived from append-only decisions plus explicit conflict handling."
    — SPEC §5.4

So `assertions` has no `assessment` column (a test pins the absence) and nothing here
writes. This is a pure function from a read set to `(assessment, publication_mode)`, runnable
inside the locked command transaction, against a preview snapshot, and from a GET handler,
with the same answer in all three.

ADR-0009 places it deliberately OUTSIDE the rule engine: "Eligibility stays outside the
engine. `Eligible` is supplied by the spine's policy and temporal filtering." The layering is

    decisions + conflicts  ──[this module]──▶  assessment
    assessment + policy + as_of  ──[spine]───▶  Eligible
    Eligible + premises  ──[rules]──────────▶  derived facts

so the reducer is the rule engine's INPUT, not a rival to it.

# ABSENCE MAY ONLY EVER WITHHOLD

The governing asymmetry, and the reason this module is shaped as it is. The reducer reads
absence in several places, and three of them are safe while one is not:

| reads absence as | direction |
|---|---|
| no decisions at all → `pending` | withholds ✓ |
| no standing accept → not accepted | withholds ✓ |
| no superseding decision → this one stands | withholds ✓ |
| no unresolved conflict → **not disputed** | **grants ✗** |

The fourth would use "nobody filed a conflict" to license publication, which is the same
error as "no occupant record means vacant" (SPEC §6.2) and "stale data proves removal". An
empty conflict table means *nobody has looked yet*.

**The spec already solved it.** `examples/policy-assessment.json` records
`{"check": "no_disqualifying_conflict", "outcome": "pass"}` on the decision — a POSITIVE
ATTESTATION that the scan ran. So the reducer never infers absence of conflict; it reads a
recorded check. Which yields three rules with no absence-to-grant anywhere:

- **grant** from a positive record — a standing accept plus its recorded checks
- **demotion** from a positive record — a present unresolved conflict
- **absence** yields the withholding default, `pending`

`test_assessment.py` holds this as a property: every input reducing to `accepted` contains a
standing accept decision. "Absence is never a decision", falsifiably.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from catalyst_spine.domain.enums import (
    ActorKind,
    Assessment,
    DecisionKind,
    PublicationMode,
)

#: Decision kinds that END an assertion's institutional life. At most one may stand, and
#: none may stand alongside an accept — see `AmbiguousDecisionSet`.
TERMINAL_KINDS: frozenset[DecisionKind] = frozenset(
    {DecisionKind.REJECT, DecisionKind.RETRACT, DecisionKind.SUPERSEDE}
)

#: What each terminal kind reduces to. Exhaustive over TERMINAL_KINDS; a test asserts that.
_TERMINAL_ASSESSMENT: dict[DecisionKind, Assessment] = {
    DecisionKind.REJECT: Assessment.REJECTED,
    DecisionKind.RETRACT: Assessment.RETRACTED,
    DecisionKind.SUPERSEDE: Assessment.SUPERSEDED,
}

#: The check a decision records to attest that the conflict scan RAN. From the spec's own
#: fixture, `examples/policy-assessment.json`. Without it the reducer would have to infer
#: "no conflict" from an empty table, which is absence used to grant.
CONFLICT_CHECK = "no_disqualifying_conflict"

#: The actors whose acceptance is held to the MACHINE standard — a recorded conflict scan.
#:
#: SPEC §5.4 recognises two actors, not three: "Machine acceptance requires a registered
#: policy-service identity, policy/version, and recorded checks. Human acceptance identifies
#: the human principal." `ActorKind.SEED_IMPORT` is an unsanctioned third category, and
#: WAS GETTING HUMAN-GRADE TRUST WITH MACHINE-GRADE ANONYMITY (gov_os-m2y.6.2): both guards
#: — the DB CHECK `machine_acceptance_needs_policy_and_checks` and the attestation gate in
#: `reduce` — tested `actor_kind == 'policy_service'` literally, so a `seed_import` accept
#: with no policy, no policy version and no recorded checks reduced to `accepted`. Since
#: `unresolved_conflicts` only demotes when somebody FILED a conflict, that seeded accept
#: published on "nobody has looked yet" — the exact absence-grants error this module's
#: docstring is built to refuse, reached by naming a third actor.
#:
#: A NAMED SET rather than an `or` chain, because this repo has a recorded lesson that
#: naming an enum does not pin its members (an enum-duplicate test passed because enum
#: iteration skips aliases). `test_assessment.py` asserts the membership of this set, so
#: adding an `ActorKind` member without deciding which standard it is held to fails a test
#: instead of silently defaulting to the human standard — which is the permissive side.
#:
#: Deliberately NOT a fix to `ActorKind` itself. The larger question — whether seed
#: decisions should instead be `actor_kind=human` naming the reviewing principal, deleting
#: `SEED_IMPORT` from the vocabulary — is deferred to when the seed command actually exists,
#: because it changes a closed vocabulary and its generated CHECK constraint.
MACHINE_ACTORS: frozenset[ActorKind] = frozenset({ActorKind.POLICY_SERVICE, ActorKind.SEED_IMPORT})


class AmbiguousDecisionSet(Exception):
    """Two standing decisions contradict and neither supersedes the other.

    REFUSED rather than resolved, and this is the single most consequential design choice in
    the module. SPEC §5.5: "Do not select the last-fetched webpage, a model's preferred
    answer, or an **arbitrary score** as an undocumented conflict resolution rule."

    "Latest wins" is also simply unimplementable here: `review_decisions.recorded_at` is
    caller-supplied with no server default and no uniqueness, `revision` is shared by every
    decision appended in one command, and the only index is non-unique. **There is no total
    order to order by.** A fallback to `ORDER BY id` would be a lexicographic sort of a UUID
    suffix deciding whether a named representative sits on a subcommittee.

    So reversal must be EXPLICIT: a decision that overrides an earlier one carries
    `supersedes_decision_id`. The supersession DAG replaces the timestamp, and the standing
    set is its leaves.

    This previously added "— which also means no ordering is needed anywhere in this
    module", and that sentence was wrong in a way that cost a defect (gov_os-m2y.6.3). No
    ordering is needed to RESOLVE a contradiction, which is this class's subject. A total
    order over `decision_id` is nonetheless needed to pick a WITNESS from several equally
    valid accepts, or the reduction is a function of the caller's query order. The two are
    different because the sort decides the outcome in one case and only the citation in the
    other; see `_candidate_accept`.
    """


@dataclass(frozen=True, slots=True)
class CheckRecord:
    """One recorded policy check. SPEC §5.4 requires machine acceptance to record them."""

    name: str
    passed: bool


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """A `review_decisions` row, as the reducer sees it.

    `publication_mode` is OPTIONAL here even though the column is currently NOT NULL
    (gov_os-9oz). A `supersede` closing a tenure grants no publication, so forcing it to
    stamp one makes a reducer that reads "the mode on the latest decision" either publish a
    dead fact or drop a live one. The reducer therefore reads mode ONLY from accepts, and
    treats any mode on a non-accept as the artefact it is.
    """

    decision_id: str
    kind: DecisionKind
    actor_kind: ActorKind
    publication_mode: PublicationMode | None = None
    supersedes_decision_id: str | None = None
    checks: tuple[CheckRecord, ...] = ()

    @property
    def failed_checks(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.checks if not c.passed)

    @property
    def attests_conflict_scan(self) -> bool:
        """Whether this decision records that the conflict scan ran AND passed."""
        return any(c.name == CONFLICT_CHECK and c.passed for c in self.checks)

    @property
    def needs_conflict_attestation(self) -> bool:
        """Whether SPEC §5.4 holds THIS decision's actor to the machine standard.

        The one place `MACHINE_ACTORS` is consulted, so the gate in `reduce` and the
        candidate ranking in `_candidate_accept` cannot drift apart. They did not drift
        before only because neither existed: the gate inlined
        `actor_kind is ActorKind.POLICY_SERVICE` (gov_os-m2y.6.2).
        """
        return self.actor_kind in MACHINE_ACTORS


@dataclass(frozen=True, slots=True)
class ConflictRecord:
    """A `conflicts` row naming this assertion. `resolved` means a resolution decision exists."""

    conflict_id: str
    resolved: bool


@dataclass(frozen=True, slots=True)
class ReadSet:
    """Everything the reduction may read. Nothing else enters.

    The exclusions each have their own grounding, and they matter because each is something
    a reasonable person would otherwise reach for:

    - model confidence — SPEC §5.3 "never manufacture a numerical probability"; §5.4
      "Automatic acceptance is not 'the model said confidence > 0.95.'"
    - recency of retrieval — SPEC §6.2 "Stale data does not prove removal."
    - evidence COUNT — SPEC §5.5 "Repetition of one source by multiple agents is not
      independent corroboration."
    - `production_method` / `claim_kind` — these shape which decision a POLICY may write.
      Reading them here would let the reducer re-litigate a decision already made, and
      would mean an LLM-extracted claim could never be institutional, which SPEC §5.2
      explicitly permits.
    """

    decisions: tuple[DecisionRecord, ...] = ()
    conflicts: tuple[ConflictRecord, ...] = ()

    #: ADR'd as a decision, because SPEC resolves nothing here (brief D4). True when another
    #: assertion points at this one via `supersedes_assertion_id` AND that assertion itself
    #: reduces to `accepted`.
    #:
    #: THE GUARD IS THE WHOLE POINT. `assertions.supersedes_assertion_id` is a plain nullable
    #: self-FK that any `record_assertion` payload can set, with no actor, no reason and no
    #: policy CHECK. Unguarded, an unreviewed submitter demotes a human-accepted
    #: institutional fact by adding a field to its payload — SPEC §5.4's named attack with
    #: the sign flipped. Guarded, a thirty-year sourced tenure closes when, and only when,
    #: the correcting assertion is itself accepted.
    superseded_by_accepted_assertion: bool = False

    @property
    def unresolved_conflicts(self) -> tuple[str, ...]:
        """The ids of conflicts no resolution decision has closed, SORTED.

        Sorted for the same reason the witness is chosen by a total order (gov_os-m2y.6.3):
        this lands in `AssessmentResult.disputing_conflicts`, which the publication
        explanation carries into a content-derived `publication_id`. Returned in input order,
        two readers of one unchanged dataset — a command transaction and a GET handler whose
        `conflicts` scan came back in a different heap order — would derive different
        publication ids for the same facts, which is the spurious-`fact_version` failure
        POSTGRES_PROJECTION.md §3's idempotence requirement exists to prevent. `conflicts.id`
        is a primary key, so sorting on it is a canonical representation of the set.
        """
        return tuple(sorted(c.conflict_id for c in self.conflicts if not c.resolved))


@dataclass(frozen=True, slots=True)
class AssessmentResult:
    """The reduction's output. A PAIR, not a mode-indexed assessment.

    Settled by the spec's own fixture rather than by inference:
    `examples/policy-assessment.json` emits `"expected_assessment": "pending"` AND
    `"expected_publication_mode": "exploratory"` on the same item — so a signature like
    `accepted_for(assertion, mode)` fails the fixture it was meant to satisfy, because a
    `pending` item cannot be "accepted for" any mode yet must still yield a mode.
    """

    assessment: Assessment
    publication_mode: PublicationMode | None

    #: Which decision granted the assessment, if any. The WITNESS — `accepted` without one
    #: is the failure this module is built to make impossible, and a property test asserts
    #: it can never happen.
    witness_decision_id: str | None = None

    #: The standing decision kinds. SPEC gives no seventh `Assessment` member for `defer`,
    #: and adding one on a guess would change a closed vocabulary and its generated CHECK —
    #: so `defer` maps to `pending` (R1 refuses both identically) and this field is how the
    #: review view tells "never triaged" from "deliberately held" (brief D2).
    standing_kinds: tuple[DecisionKind, ...] = ()

    #: Conflicts forcing a demotion. A FACT ABOUT THE PREMISE SET, not a confidence — but
    #: still a summary, so the API must say what it cannot tell you: WHICH claims conflict,
    #: and whether the fact survives any particular resolution.
    disputing_conflicts: tuple[str, ...] = ()

    #: Checks a standing accept recorded as FAILED. An accept recorded despite a failed
    #: check is incoherent, so it does not grant — the reducer withholds and surfaces this
    #: rather than honouring a decision the policy's own evidence contradicts.
    withheld_for_failed_checks: tuple[str, ...] = field(default_factory=tuple)

    #: True when a machine accept recorded no PASSING conflict scan at all. Reported
    #: SEPARATELY from a failed check, because the two are different review tasks: a failed
    #: scan means the policy found something and accepted anyway (a policy bug); a missing
    #: scan means it never looked (an incomplete decision). Collapsing them would send both
    #: to the same queue with the same useless label.
    withheld_for_missing_attestation: bool = False


def standing_decisions(decisions: Iterable[DecisionRecord]) -> tuple[DecisionRecord, ...]:
    """The decisions nothing in this set supersedes — the leaves of the supersession DAG.

    This is what replaces a timestamp ordering for CONFLICT RESOLUTION, and why the module
    needs none of that.

    DELIBERATELY UNSORTED, and the reason is a testability one worth stating. The fix for
    gov_os-m2y.6.3 first sorted here AS WELL AS at each of the three selection sites that
    need a total order, on belt-and-braces grounds. Mutation testing then showed that
    removing ANY ONE of the four sorts left every test passing: the redundant sorts MASK EACH
    OTHER, so no test could pin any single one and three of them were untestable hardening.
    That is precisely the vacuous-guard failure this suite keeps finding. So the ordering
    obligation lives at the sites that consume it — `_candidate_accept`, the terminal witness
    in `reduce`, and `ReadSet.unresolved_conflicts` — where each is independently falsifiable,
    and `test_the_reduction_is_a_function_of_the_set_not_of_the_row_order` covers the whole
    reduction against any new site that forgets.

    This function computes a SET: the leaves of the supersession DAG. An order on its output
    would imply the order meant something.
    """
    superseded = {d.supersedes_decision_id for d in decisions if d.supersedes_decision_id}
    return tuple(d for d in decisions if d.decision_id not in superseded)


def reduce(read_set: ReadSet, requested_mode: PublicationMode) -> AssessmentResult:
    """Reduce a read set to `(assessment, publication_mode)` for ONE requested mode.

    Per-mode because SPEC §5.2 forbids the collapse: "Accepting a hypothesis for exploratory
    display does not make it institutional fact." An assertion accepted only at
    `exploratory` must never come back as a bare `accepted` — so the caller names the mode it
    is asking about, and the answer is specific to it.

    Raises `AmbiguousDecisionSet` when standing decisions contradict. See that class.
    """
    standing = standing_decisions(read_set.decisions)
    kinds = tuple(sorted({d.kind for d in standing}, key=lambda k: k.value))

    _refuse_if_ambiguous(kinds)

    # ── A terminal decision ends it, whatever the mode. ──────────────────────────
    for kind in kinds:
        if kind in TERMINAL_KINDS:
            return AssessmentResult(
                assessment=_TERMINAL_ASSESSMENT[kind],
                publication_mode=None,
                # `min`, not `next`: two standing decisions of ONE terminal kind are legal
                # (`_refuse_if_ambiguous` dedupes kinds, so two standing retracts are a
                # single-kind set and are not refused), and `next` over an input-ordered
                # tuple made the witness a function of query order — gov_os-m2y.6.3.
                witness_decision_id=min(d.decision_id for d in standing if d.kind is kind),
                standing_kinds=kinds,
            )

    # ── An accepted superseding assertion ends it too (the guarded second producer). ──
    if read_set.superseded_by_accepted_assertion:
        return AssessmentResult(
            assessment=Assessment.SUPERSEDED,
            publication_mode=None,
            standing_kinds=kinds,
        )

    accept = _candidate_accept(standing, requested_mode)
    if accept is None:
        # The WITHHOLDING DEFAULT. No standing accept at this mode — whether because
        # nothing was decided, because it was deferred, or because it was accepted only at
        # another mode. All three withhold; `standing_kinds` distinguishes them.
        return AssessmentResult(
            assessment=Assessment.PENDING,
            publication_mode=None,
            standing_kinds=kinds,
        )

    # ── The gates, in this order so each withholding REASON is reachable and distinct. ──
    #
    # An earlier version folded the attestation requirement into candidate selection, which
    # made the failed-check branch dead code: a failed conflict scan is also a missing
    # PASSING scan, so it was reported as "no attestation" and the more specific reason was
    # lost. A reviewer needs to tell "the policy found something and accepted anyway" from
    # "the policy never looked" — different bugs, different queues.
    if accept.failed_checks:
        return AssessmentResult(
            assessment=Assessment.PENDING,
            publication_mode=None,
            standing_kinds=kinds,
            withheld_for_failed_checks=accept.failed_checks,
        )

    # `needs_conflict_attestation`, not `actor_kind is POLICY_SERVICE`. The literal
    # comparison let every `seed_import` accept through ungated (gov_os-m2y.6.2); see
    # `MACHINE_ACTORS`.
    if accept.needs_conflict_attestation and not accept.attests_conflict_scan:
        return AssessmentResult(
            assessment=Assessment.PENDING,
            publication_mode=None,
            standing_kinds=kinds,
            withheld_for_missing_attestation=True,
        )

    unresolved = read_set.unresolved_conflicts
    if unresolved:
        # DEMOTION FROM A POSITIVE RECORD. A conflict row exists, so a contested claim does
        # not publish as institutional fact — SPEC §5.5 keeps incompatible claims with their
        # evidence rather than letting one win silently. Note the asymmetry the module rests
        # on: the GRANT came from the accept above, and this only ever takes it away.
        return AssessmentResult(
            assessment=Assessment.DISPUTED,
            publication_mode=None,
            witness_decision_id=accept.decision_id,
            standing_kinds=kinds,
            disputing_conflicts=unresolved,
        )

    return AssessmentResult(
        assessment=Assessment.ACCEPTED,
        publication_mode=requested_mode,
        witness_decision_id=accept.decision_id,
        standing_kinds=kinds,
    )


def _refuse_if_ambiguous(kinds: tuple[DecisionKind, ...]) -> None:
    """The standing set must be coherent, or the reduction refuses.

    Legal shapes: nothing; accepts only (any number, any modes — SPEC §5.2 lets one
    assertion be accepted institutionally and exploratorily); or exactly one non-accept kind.

    Anything else is two standing decisions making incompatible claims with no recorded
    relationship between them, and picking one would be the undocumented resolution rule
    §5.5 prohibits.
    """
    non_accept = tuple(k for k in kinds if k is not DecisionKind.ACCEPT)
    if DecisionKind.ACCEPT in kinds and non_accept:
        raise AmbiguousDecisionSet(
            f"a standing accept coexists with {[k.value for k in non_accept]} and neither "
            f"supersedes the other. Append a decision carrying supersedes_decision_id; the "
            f"reducer will not choose, because there is no total order over review_decisions "
            f"to choose by and SPEC §5.5 forbids an arbitrary tiebreak."
        )
    if len(non_accept) > 1:
        raise AmbiguousDecisionSet(
            f"standing decisions {[k.value for k in non_accept]} make different claims about "
            f"the same assertion. One must supersede the other explicitly."
        )


def _grant_rank(decision: DecisionRecord) -> int:
    """How close a standing accept is to actually granting. Lower is better.

    The tiers are exactly the three outcomes `reduce`'s accept-quality gates can produce, so
    ranking by them means `reduce` reaches the WORST reason only when no better candidate
    stands — a defective duplicate can never mask a grantable sibling.

    Tier 1 is actor-dependent on purpose. The predecessor filter was
    `not d.failed_checks and d.attests_conflict_scan`, applied to EVERY actor, which ranked
    a human accept (SPEC §5.4: "Human acceptance identifies the human principal", no checks
    required) below a machine accept that had never scanned for conflicts. Combined with the
    deterministic ordering added for gov_os-m2y.6.3 that would have permanently withheld a
    valid human grant whenever an incomplete machine accept happened to sort first — turning
    an order-dependent bug into a reliably wrong answer, which is worse.
    """
    if decision.failed_checks:
        return 2  # `reduce` withholds and reports `withheld_for_failed_checks`
    if decision.needs_conflict_attestation and not decision.attests_conflict_scan:
        return 1  # `reduce` withholds and reports `withheld_for_missing_attestation`
    return 0  # grants, absent an unresolved conflict


def _candidate_accept(
    standing: tuple[DecisionRecord, ...], requested_mode: PublicationMode
) -> DecisionRecord | None:
    """The standing accept for THIS MODE, before the quality gates in `reduce` run.

    Selection is deliberately narrow — kind and mode only. The quality requirements live in
    `reduce` so that failing one produces a NAMED reason rather than silently making the
    decision invisible; a defective accept is RETURNED rather than skipped, because "there is
    an accept and it is defective" and "there is no accept" are different findings and a
    reviewer needs to know which. `_grant_rank` only ORDERS candidates; it never drops one.

    # A TOTAL ORDER, NOT A POSITION — gov_os-m2y.6.3

    This returned `clean[0]` / `no_failures[0]` / `at_mode[0]` from an input-ordered tuple
    with no sort, so `witness_decision_id` was a function of the caller's query order.
    `witness_decision_id` feeds the publication explanation, which feeds a content-derived
    `publication_id` — so a heap reorder after a VACUUM minted a spurious `fact_version` on
    a republication that changed nothing, breaking the idempotence POSTGRES_PROJECTION.md §3
    requires. The reduction must be a pure function of the SET of decisions.

    Sorting by `decision_id` here is NOT the "arbitrary score as an undocumented conflict
    resolution rule" SPEC §5.5 prohibits, and the difference is the whole reason this is
    allowed where `AmbiguousDecisionSet` is not. The sort runs only WITHIN a rank, and a rank
    already fixes whether publication is granted: at rank 0 it decides which of several
    equally valid grants is cited as the witness, and at the withholding ranks it decides
    which defective decision's defect is reported. Neither decides the `(assessment,
    publication_mode)` pair. Ordering by id to choose between an accept and a reject WOULD
    decide it, which is why that case still refuses rather than sorts.

    (The withholding-rank case is not free of consequence — the reviewer is shown one of two
    defects — but both decisions are standing and both are reportable, so the choice is a
    presentation one. `reduce` reports the NEAREST miss on purpose; see the rank comments.)
    """
    at_mode = sorted(
        (
            d
            for d in standing
            if d.kind is DecisionKind.ACCEPT and d.publication_mode is requested_mode
        ),
        key=lambda d: (_grant_rank(d), d.decision_id),
    )
    return at_mode[0] if at_mode else None
