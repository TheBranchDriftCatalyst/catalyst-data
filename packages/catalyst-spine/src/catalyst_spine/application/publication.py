"""R1 publication, APPLIED — SPEC §7.1 R1, §7.4, §9.2 step 4, POSTGRES_PROJECTION.md §3.

    "Apply the relevant versioned state reducers and publication rules; persist the
    current relational state and immutable publication explanations." — SPEC §9.2 step 4

`domain/publication.py` decides WHAT should be published and writes nothing. This module
is the other half: it reads the dataset, hands it to the planner, DIFFS the plan against
what is already published, and writes the difference. The split is not tidiness — SPEC
§7.4 requires the fact set to be recomputed "within the PostgreSQL command transaction",
and `POST /v1/commands/preview` must run the same derivation "on a read snapshot without
storing accepted state or outbox events" (POSTGRES_PROJECTION.md §3). A plan fused into
its own writes cannot be reused by preview.


THE THREE RULES THIS MODULE IS BUILT AROUND
───────────────────────────────────────────

**1. A DIFF, NEVER A REBUILD.** POSTGRES_PROJECTION.md §3: an identical replay "must not
create duplicate domain facts/events or an unnecessary authoritative revision." So a
second pass over unchanged inputs issues NO statement at all — not an idempotent upsert,
not a no-change UPDATE, not a `last_seen_revision` touch. `test_a_second_pass_over_
unchanged_inputs_writes_nothing_at_all` asserts that by physical tuple location (`ctid`),
because MVCC gives a new row version even for an UPDATE writing identical values, and
that is the only way "nothing was written" is observable inside one transaction.

That is also why `last_seen_revision` is bumped only on a pass that already changed
something. A bump on a no-op pass would stamp a revision the boundary then declines to
allocate — a column pointing at a revision that does not exist.

**2. DELETE BEFORE INSERT, ON `published_tenures`.** The exclusion constraint
`no_two_substantive_occupants_of_a_singular_seat` is NOT DEFERRABLE, so it is checked per
statement rather than at commit. An ordinary succession — A leaves a cardinality-1 seat,
B arrives over an overlapping range — is a LEGAL final state that PostgreSQL refuses if
the INSERT is issued first, because at that instant both rows are live. Every DELETE this
module owes is therefore issued, as its own statement, before any INSERT into that table.
`test_the_tenure_delete_must_precede_the_insert` reorders the two and watches the database
refuse the legal outcome.

**3. APPEND-ONLY MEANS A NEW VERSION, NEVER AN UPDATE.** `fact_versions` carries a
BEFORE UPDATE OR DELETE trigger (`spine_refuse_mutation`, ERRCODE 42501). A changed fact
appends a row and REPOINTS `published_facts`; a withdrawn fact appends a TERMINAL row and
DELETES the pointer. The pointer is deleted rather than repointed deliberately — see
`models/meaning.py::FactVersion.withdrawn`: a projector that forgot `WHERE NOT withdrawn`
would DRAW a withdrawn edge under repointing, and WITHHOLD under deletion. Withholding is
recoverable.


WHAT IS NOT WRITTEN HERE, AND WHY — read this before concluding something is missing
────────────────────────────────────────────────────────────────────────────────────

**`derivations` and `derivation_premises` ARE now written — read §7.4 before changing it.**
They were not, for a reason that was true and is no longer: `derivations` carries a
composite foreign key onto `rule_registry` and nothing registered a rule, so writing the
ledger would have made every publication fail on that key. `infrastructure/db/migrate.py::
register_packaged_rules`, called by `spine migrate postgres` beside `initialise_dataset`,
now registers each packaged artifact under the digest of its own bytes — so the key is
satisfiable on any migrated database, and the ledger is written.

The cost of the omission was not theoretical. `api/reads.py::evidence_for_facts` resolves
`published fact → derivation → premise assertions → evidence`, which is the only chain
this schema has (`assertion_evidence` links evidence to ASSERTIONS). With `derivations`
empty, every published fact served `evidence: []` while 1,340 `assertion_evidence` links
sat in the same database — an ABSENCE RENDERING AS A FINDING, which is the one failure
this project exists to refuse.

What the ledger is written FOR is SPEC §7.4, and the shape follows from it:

  * **`eligible` is a flag, never a deletion.** "Several eligible derivations may support
    the same proposition. Retracting one invalidates that support path. Remove
    institutional publication only if no eligible support remains." So a support path the
    plan no longer wants is UPDATEd `eligible = false`; it is never deleted, and a fact
    another path still supports stays published and stays evidenced.
  * **The derivation id is content-derived** (`fact_identity.derivation_id` over dataset,
    fact, rule version and sorted premises), so re-publishing unchanged inputs recomputes
    the same ids and writes nothing — the diff in rule 1 extends to the ledger rather than
    being bypassed by it.
  * **`derivation_premises` is strictly append-only**, so premises are written with the
    derivation row and never again; a reinstated derivation already has its links.

**The R1 rule artifact is not executed.** `infrastructure/rules/artifacts/
r1_publication.v1.sql` cannot serve this path as written: it takes the eligible assertion
set as a bound parameter (ADR-0009 Decision 3 — "`Eligible` is computed by the spine …
and supplied as input"), but eligibility here is computed INSIDE `plan()` by the reducer,
so producing that parameter would mean running the reduction twice from two places. It
also omits `claim_kind`, which the planner requires for the admissibility gate. The
artifact's own docstring already records the deeper half of this gap: `rule_version`
"certifies PREMISE SELECTION ONLY", and the Python that decides the outcome "is versioned
by nothing the registry sees" (gov_os-7g7). The assertions are therefore read by a plain
SELECT in this module, and that SELECT is subject to review rather than to a digest.

It is, however, now VERIFIED before any derivation cites it — see `_certify_rule`. Not
executed; verified. Every `derivations` row this module writes names
`(r1_publication, v1)`, so `loader.load` is called first to establish that the row exists,
that the bytes on disk still hash to the registered digest, and that the version is active.
The alternative was letting the composite foreign key refuse the write as an opaque
`IntegrityError`, and letting a moved artifact go entirely unnoticed.

**`ReadSet.superseded_by_accepted_assertion` is always False.** No code anywhere computes
it (gov_os-m2y.6.8): it is true when another assertion points at this one via
`supersedes_assertion_id` AND that assertion itself reduces to `accepted`, which needs a
fixpoint over the supersession graph — and the fixpoint is not monotone, because setting
the flag makes an assertion `superseded` and therefore NOT accepted, which can unset the
flag it caused. Until that is designed, an assertion superseded only by the unreviewed
`supersedes_assertion_id` field still publishes. The REVIEWED route — a standing
`supersede` decision — works, because the reducer reads it directly.

**Occupancy overlaps the narrowed exclusion no longer refuses are not surfaced.** Two
substantive published occupants of a cardinality-1 seat trip NOTHING in the database when
either carries `end_unknown` or `ended_date_unrecorded`, or when either has an unknown
start (no representable tenure row at all). That detection is application work and it is
filed (gov_os-tgd); it is not done here. This module does not pretend otherwise — the
planner already marks every such publication `exclusivity_state = not_evaluated` with an
actionable note, and those notes become `publication_findings` rows.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any, Final

from sqlalchemy import Connection, text

from catalyst_spine.domain import fact_identity, publishability
from catalyst_spine.domain import publication as domain_publication
from catalyst_spine.domain.assessment import (
    CheckRecord,
    ConflictRecord,
    DecisionRecord,
    ReadSet,
)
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
    TemporalKind,
)
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import DatedInterval, Observation, TemporalExtent, UnknownTime
from catalyst_spine.infrastructure.rules import loader as rule_loader

#: The rule this module applies, and the pair stamped into every explanation it writes.
#: Spelled to match `infrastructure/rules/artifacts/r1_publication.v1.sql` so that when the
#: artifact can finally be executed on this path the two already agree; see the module
#: docstring for why it is not executed today.
R1_RULE_ID: Final = "r1_publication"
R1_RULE_VERSION: Final = "v1"

#: The feed's event types, as a TOTAL map over `Predicate`. A published-fact change at a
#: predicate mapped to `None` emits NO event, and that is a DECLARED GAP rather than an
#: oversight: SPEC §9.4's eight examples describe no change to a structural or authority
#: fact, and ADR-0014 Decision 5 refused a proposed generic type because it "would emit
#: events for actions whose permitted effect is explicitly nil, putting non-changes into
#: the domain-change feed".
#:
#: ONE type is added beyond SPEC §9.4's examples — `PROCEEDING_EVENT`, for a chamber's
#: disposition of a question. Its justification is at the constant, and the test that bounds
#: this map enumerates it as a singleton extension so a SECOND addition still fails.
#:
#: TOTAL, and `test_every_predicate_has_an_event_decision` asserts it: a predicate added to
#: the enum and forgotten here must FAIL rather than fall through to "no event", because
#: falling through is a committed institutional change that never reaches the public feed —
#: a finding silently not reported, by the slowest possible route. The count of changes that
#: could not be announced is reported on `PublicationOutcome.unannounced` so a caller can
#: see it rather than infer it.
#:
#: Widening the feed is gov_os-9jj. Two further SPEC §9.4 types —
#: `spine.assertion.assessed.v1` and `spine.assertion.conflicted.v1` — are not reachable
#: from a published-fact diff AT ALL, and are blocked behind the supersession fixpoint
#: (gov_os-m2y.6.8); R1 ships with the published-facts slice only.
OCCUPANCY_EVENT: Final = "spine.occupancy.changed.v1"
LEADERSHIP_EVENT: Final = "spine.leadership.changed.v1"

#: A CHAMBER'S DISPOSITION OF A QUESTION — "the House passed H.R. 3944". NOT in SPEC §9.4's
#: list, which gives "Example event types" and names nothing for a proceeding; added under
#: the owner's decision that CURRENT congressional voting is in scope (ADR-0018 §0).
#:
#: ADR-0014 Decision 5's "**No new `spine.*` event type is added**" is not contradicted by
#: this, and the distinction is the one Decision 5 itself draws. What it refused was a
#: generic `spine.institutional_action.recorded.v1` that "would emit events for actions
#: whose permitted effect is explicitly nil, putting non-changes into the domain-change
#: feed". A chamber resolving a bill is the opposite of a nil effect: the measure's state
#: changes, and before this entry `PROCEEDING_OUTCOME` mapped to `None` — so the single
#: most consequential institutional change Congress produces was classified as something
#: the public feed does not announce.
#:
#: The PER-MEMBER half stays `None`, and that is Decision 5 applied rather than evaded; see
#: `Predicate.RECORDED_POSITION` below.
PROCEEDING_EVENT: Final = "spine.proceeding.resolved.v1"

EVENT_TYPE_BY_PREDICATE: Final[Mapping[Predicate, str | None]] = {
    # Occupancy, reported occupancy and vacancy all answer "who holds this seat", so they
    # share one event type — gov_os-9jj names exactly this grouping.
    Predicate.OCCUPIES: OCCUPANCY_EVENT,
    Predicate.REPORTED_OCCUPANT: OCCUPANCY_EVENT,
    Predicate.VACANCY_STATUS: OCCUPANCY_EVENT,
    # Derived leadership and the seat-leads-organisation premise behind it.
    Predicate.HEADS: LEADERSHIP_EVENT,
    Predicate.LEADS: LEADERSHIP_EVENT,
    # A chamber's disposition of a question IS a change in institutional state.
    Predicate.PROCEEDING_OUTCOME: PROCEEDING_EVENT,
    # ── No SPEC §9.4 type names a change to any of these. ────────────────────────
    Predicate.COMPONENT_OF: None,
    # The observation half of containment, for COMPONENT_OF's reason and one more: an
    # observation is not an institutional change at all. A file nesting one body under
    # another on the day we fetched it changes no published state — what would is the
    # derived COMPONENT_OF above, and that is already `None` because SPEC §9.4 names no
    # type for a structural change.
    Predicate.REPORTED_COMPONENT_OF: None,
    Predicate.IN_SCOPE: None,
    Predicate.SEAT_OF: None,
    Predicate.MEMBER_OF: None,
    Predicate.SERVES_ON: None,
    Predicate.REPORTED_MEMBER_OF: None,
    Predicate.NOMINATES_FOR: None,
    Predicate.CONSENTS_FOR: None,
    Predicate.APPOINTS_TO: None,
    Predicate.REVIEWS_DECISIONS_OF: None,
    Predicate.ADVISES: None,
    Predicate.REGULATES: None,
    Predicate.FUNDS: None,
    Predicate.OWNS: None,
    Predicate.GOVERNS: None,
    Predicate.CLASSIFIED_AS: None,
    Predicate.BROADER_THAN: None,
    Predicate.LIFECYCLE_STATUS: None,
    # ── `None` BY DECISION, and this one is the decision, not a gap. ─────────────
    #
    # A per-member position is an ASSERTION, never an EVENT. One member's Yea changes no
    # published institutional state — what changes state is the chamber's disposition
    # above — so an event per position would announce ~220k–300k House rows a year plus
    # ~66k Senate, none of which is a change anyone can act on. ADR-0014 Decision 5
    # refused exactly this: a generic type that "would emit events for actions whose
    # permitted effect is explicitly nil, putting non-changes into the domain-change feed".
    #
    # These publications are therefore counted on `PublicationOutcome.unannounced` rather
    # than silently dropped, which is what keeps "no event" a visible decision.
    Predicate.RECORDED_POSITION: None,
}

#: The three verbs a published-fact change can carry. gov_os-9jj: "the 'changed' verb
#: collapses publish / withdraw / demote, so the payload must carry which." A consumer that
#: reads `spine.occupancy.changed.v1` and cannot tell a new officeholder from a withdrawn
#: one has been told nothing it can act on.
PUBLISHED: Final = "published"
REPUBLISHED: Final = "republished"
WITHDRAWN: Final = "withdrawn"

#: The exclusivity note on a TERMINAL `fact_versions` row. The biconditional
#: `an_unevaluated_exclusivity_states_why` requires a non-empty note whenever the state is
#: `not_evaluated`, and a withdrawal evaluates nothing — so the honest state needs its own
#: honest sentence rather than a copy of the live version's.
_WITHDRAWN_EXCLUSIVITY_NOTE: Final = (
    "this version withdraws the fact, so occupancy exclusivity was not evaluated for it"
)


class PublicationRefused(Exception):
    """A stored row this module cannot read as the domain type it must become.

    RAISED, not defaulted and not swallowed. Each case below is a row the schema admits and
    no reader has ever had to interpret before, so the honest answer is a refusal naming the
    row — never a plausible substitute value, which would publish an institutional fact from
    data nobody has read correctly.

    Distinct from `domain.publication.Finding`: a finding is a conclusion ABOUT A CLAIM that
    a reviewer acts on, and `FindingKind` is a closed vocabulary owned by the planner. These
    are malformed storage, which is a different queue and a different remedy.
    """


# ──────────────────────────────────────────────────────────────────────────────
# What a pass concluded
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class PublishedFactChange:
    """One published-fact change, as the R4 diff sees it. Ordered by `fact_id`.

    Carries everything an event payload needs, so the command boundary — which owns the
    CloudEvents envelope and the feed position — needs no second query and makes no second
    decision about what changed.
    """

    change: str
    fact_id: str
    publication_id: str
    predicate: Predicate
    subject_id: str
    publication_mode: PublicationMode | None

    @property
    def event_type(self) -> str | None:
        """The SPEC §9.4 type for this change, or `None` when none names it."""
        return EVENT_TYPE_BY_PREDICATE[self.predicate]

    @property
    def data(self) -> dict[str, Any]:
        """The event payload. Identifiers only — no display names, no timestamps.

        SPEC §10.2 keeps display text out of the projection and POSTGRES_PROJECTION.md §2
        keeps it out of a `fact_id`; an event is read by machines and resolved against
        PostgreSQL, so a name here would be a copy that goes stale with nothing to notice.
        """
        return {
            "change": self.change,
            "fact_id": self.fact_id,
            "publication_id": self.publication_id,
            "predicate": self.predicate.value,
            "subject_id": self.subject_id,
            "publication_mode": None
            if self.publication_mode is None
            else self.publication_mode.value,
        }


@dataclass(frozen=True, slots=True)
class PublicationOutcome:
    """What one R1 pass changed. The command boundary reads `state_changed` and `changes`.

    Counts rather than row contents, because the caller's question is "was this an
    authoritative mutation" — except for `changes`, which the outbox needs, and
    `unannounced`, which is the one number a reader would otherwise have to infer.
    """

    published: tuple[str, ...] = ()
    republished: tuple[str, ...] = ()
    withdrawn: tuple[str, ...] = ()
    #: A publication whose `fact_versions` row was ALREADY stored — a fact withdrawn and
    #: then republished on identical support recomputes the identical content-derived
    #: `publication_id`, so only the pointer is rewritten. Counted separately so "the
    #: append was skipped" is visible rather than looking like a lost write.
    reinstated: tuple[str, ...] = ()
    #: The SPEC §5.5 support ledger. Three counts rather than one, because the three are
    #: different events: a NEW support path, a previously retracted path that the plan wants
    #: again, and a path §7.4 requires be invalidated. Collapsing them would make "two
    #: supports became one" indistinguishable from "one support was added".
    derivations_written: int = 0
    derivations_reinstated: int = 0
    derivations_invalidated: int = 0
    tenures_removed: int = 0
    tenures_written: int = 0
    findings_opened: int = 0
    findings_refreshed: int = 0
    findings_resolved: int = 0
    changes: tuple[PublishedFactChange, ...] = ()
    #: Predicates whose changes could not be announced, sorted and deduplicated. See
    #: `EVENT_TYPE_BY_PREDICATE`.
    unannounced: tuple[str, ...] = ()

    @property
    def state_changed(self) -> bool:
        """Whether this pass was an AUTHORITATIVE MUTATION owing a revision.

        `findings_refreshed` is deliberately NOT part of this. A re-detected finding is the
        same finding; its `last_seen_revision` moves only because the pass was already
        allocating a revision for something else, and counting it would make every pass
        after the first finding allocate revisions forever.
        """
        return bool(
            self.published
            or self.republished
            or self.withdrawn
            or self.reinstated
            # The ledger counts, because every `derivations` row carries `revision` and an
            # `eligible` flip is SPEC §7.4's invalidation — an authoritative change to what
            # supports a published fact. They can also be the ONLY thing a pass changes: a
            # database published before this module wrote the ledger has facts whose support
            # rows are missing, and the first pass after the fix backfills them from the same
            # content-derived ids. That pass owes a revision, so it must say so here.
            or self.derivations_written
            or self.derivations_reinstated
            or self.derivations_invalidated
            or self.tenures_removed
            or self.tenures_written
            or self.findings_opened
            or self.findings_resolved
        )

    @property
    def publication_ids(self) -> tuple[str, ...]:
        """Every publication this pass made current or terminal, for the receipt.

        SPEC §9.3's receipt carries `publication_ids`; a withdrawal's terminal id is
        included because the withdrawal IS the change the caller needs to be able to cite.
        """
        return self.published + self.republished + self.reinstated + self.withdrawn


# ──────────────────────────────────────────────────────────────────────────────
# The pass
# ──────────────────────────────────────────────────────────────────────────────


def publish(connection: Connection, *, dataset_id: str, revision: int) -> PublicationOutcome:
    """Recompute R1 for one dataset and write the difference. SPEC §7.4.

    `revision` is the revision this pass would allocate — `current_revision + 1`, read under
    the dataset lock. Stamping it is safe BEFORE the boundary decides whether to allocate it,
    because the only rows that carry it are rows this pass actually writes, and it writes
    nothing unless it changed something. `CommandContext` documents the same convention for
    a command body.

    Runs on the CALLER'S connection inside the caller's transaction, so it sees rows the
    command body appended moments earlier. ADR-0009's Objection 2 settles that this is the
    only correct arrangement: derivation "is in-process, on the same connection", because
    step 4's inputs include rows appended by step 3 of the same uncommitted transaction.
    """
    plan = domain_publication.plan(
        dataset_id=dataset_id,
        assertions=_assertions(connection, dataset_id),
        read_sets=_read_sets(connection, dataset_id),
        seat_policies=_seat_policies(connection, dataset_id),
        rule_id=R1_RULE_ID,
        rule_version=R1_RULE_VERSION,
    )

    desired = _merge_support(dataset_id=dataset_id, plan=plan)
    current = _published_facts(connection, dataset_id)

    inserts = tuple(fact_id for fact_id in sorted(desired) if fact_id not in current)
    updates = tuple(
        fact_id
        for fact_id in sorted(desired)
        if fact_id in current and current[fact_id].publication_id != desired[fact_id].publication_id
    )
    retractions = tuple(fact_id for fact_id in sorted(current) if fact_id not in desired)

    # THE SUPPORT LEDGER DIFF. SPEC §5.5, §7.4. Keyed by `derivation_id`, which is a digest
    # over (dataset, fact, rule version, sorted premises) — so an unchanged input set
    # recomputes the same keys and produces three empty tuples, and the ledger cannot
    # reintroduce the rebuild that rule 1 forbids.
    desired_support = _desired_support(plan)
    stored_support = _stored_support(connection, dataset_id)
    support_writes = tuple(sorted(set(desired_support) - set(stored_support)))
    support_reinstatements = tuple(
        sorted(
            derivation_id
            for derivation_id in set(desired_support) & set(stored_support)
            if not stored_support[derivation_id]
        )
    )
    # §7.4: "Invalidate affected derivations when their premises are retracted or
    # superseded." A stored-and-eligible path the plan no longer produces is exactly that.
    # NOT a delete: §7.2 requires an existing `fact_versions.explanation` to stay resolvable,
    # and `derivations` is never deleted (`DERIVATION_MUTABLE_COLUMNS`).
    support_invalidations = tuple(
        sorted(
            derivation_id
            for derivation_id, eligible in stored_support.items()
            if eligible and derivation_id not in desired_support
        )
    )

    desired_tenures = _desired_tenures(dataset_id=dataset_id, desired=desired)
    stored_tenures = _stored_tenures(connection, dataset_id)
    tenure_removals = tuple(
        sorted(
            row_id
            for row_id, stored in stored_tenures.items()
            if desired_tenures.get(row_id) != stored
        )
    )
    tenure_writes = tuple(
        row_id
        for row_id in sorted(desired_tenures)
        if stored_tenures.get(row_id) != desired_tenures[row_id]
    )

    stored_findings = _stored_findings(connection, dataset_id)
    derived_findings = {
        fact_identity.finding_id(
            dataset_id=dataset_id,
            kind=finding.kind.value,
            assertion_id=finding.assertion_id,
            detail=finding.detail,
        ): finding
        for finding in plan.findings
    }
    findings_opened = tuple(sorted(set(derived_findings) - set(stored_findings)))
    findings_resolved = tuple(sorted(set(stored_findings) - set(derived_findings)))
    findings_refreshed = tuple(
        sorted(
            finding_id
            for finding_id in set(derived_findings) & set(stored_findings)
            if stored_findings[finding_id] != revision
        )
    )

    if not (
        inserts
        or updates
        or retractions
        or support_writes
        or support_reinstatements
        or support_invalidations
        or tenure_removals
        or tenure_writes
        or findings_opened
        or findings_resolved
    ):
        # THE IDEMPOTENT PATH, and it issues no statement. Not an upsert that happens to
        # change nothing — MVCC would still write a new tuple, the dataset would still owe a
        # revision by any `rowcount`-based reading, and the public feed would carry an event
        # for a change that did not happen.
        return PublicationOutcome()

    # ── WRITES. The order below is load-bearing; see rule 2 in the module docstring. ──
    #
    # 1. Every owed DELETE from `published_tenures`, FIRST and as its own statement. The
    #    exclusion constraint is not deferrable, so a supersession whose INSERT is issued
    #    first is refused even though the final state is legal.
    for row_id in tenure_removals:
        connection.execute(
            text("DELETE FROM published_tenures WHERE dataset_id = :dataset_id AND id = :row_id"),
            {"dataset_id": dataset_id, "row_id": row_id},
        )

    # 2. Withdrawals: append the terminal version, then DELETE the pointer. `fact_versions`
    #    is append-only, so the withdrawal cannot edit the version it withdraws.
    withdrawn_ids: list[str] = []
    for fact_id in retractions:
        withdrawn_ids.append(
            _withdraw(connection, dataset_id=dataset_id, revision=revision, stored=current[fact_id])
        )

    # 3. New and re-versioned facts: append the version, then point at it. The pointer's
    #    composite foreign key targets `(publication_id, dataset_id, fact_id)`, so the
    #    version has to exist first.
    already_stored = _existing_versions(
        connection,
        dataset_id,
        tuple(desired[fact_id].publication_id for fact_id in inserts + updates),
    )
    published_ids: list[str] = []
    republished_ids: list[str] = []
    reinstated_ids: list[str] = []
    for fact_id in inserts + updates:
        target = desired[fact_id]
        if target.publication_id in already_stored:
            reinstated_ids.append(target.publication_id)
        else:
            _append_version(connection, dataset_id=dataset_id, revision=revision, fact=target)
            (published_ids if fact_id in inserts else republished_ids).append(target.publication_id)
        _point_at(
            connection,
            dataset_id=dataset_id,
            revision=revision,
            fact_id=fact_id,
            publication_id=target.publication_id,
            inserting=fact_id in inserts,
        )

    # 4. The SPEC §5.5 support ledger. Certify the rule FIRST — every row below cites
    #    `(r1_publication, v1)` as a composite foreign key onto `rule_registry`, and this is
    #    where an unregistered or edited artifact becomes a named refusal instead of an
    #    `IntegrityError` three statements later.
    #
    #    THE CONDITION IS NOT "the ledger changed" — it is "a derivation is being ASSERTED".
    #    An INVALIDATION asserts nothing and is deliberately exempt: it flips `eligible` on a
    #    row that already exists, and §7.4 requires it to happen so that a fact whose last
    #    support is gone is withdrawn. Gating it on the rule being active would mean
    #    DEACTIVATING a rule version froze the retraction of its own derivations, leaving
    #    unsupported facts published — the exact outcome the deactivation was presumably
    #    meant to cause. A pass with nothing publishable likewise needs no registered rule.
    if support_writes or support_reinstatements:
        _certify_rule(connection, dataset_id)
    #    INSERTS BEFORE INVALIDATIONS, which is not arbitrary: §7.4 withdraws a fact only
    #    when NO eligible support remains, so a replacement path exists before the path it
    #    replaces stops counting. Inside one transaction no observer sees the gap, but the
    #    order is the one a reader has to be able to trust from the code.
    for derivation_id in support_writes:
        _insert_support(
            connection,
            dataset_id=dataset_id,
            revision=revision,
            support=desired_support[derivation_id],
        )
    for derivation_id in support_reinstatements:
        _set_eligible(connection, dataset_id=dataset_id, derivation_id=derivation_id, eligible=True)
    for derivation_id in support_invalidations:
        _set_eligible(
            connection, dataset_id=dataset_id, derivation_id=derivation_id, eligible=False
        )

    # 5. Tenures, AFTER their `fact_versions` row exists (foreign key) and after every
    #    DELETE above has been issued (exclusion constraint).
    for row_id in tenure_writes:
        _insert_tenure(
            connection,
            dataset_id=dataset_id,
            revision=revision,
            row_id=row_id,
            tenure=desired_tenures[row_id],
        )

    # 6. The findings queue. `publication_findings` is a current-state projection, so a
    #    finding no longer derived has been resolved and its row goes; the append-only
    #    history lives in the decision or assertion that fixed the cause.
    for finding_id in findings_resolved:
        connection.execute(
            text(
                "DELETE FROM publication_findings"
                " WHERE dataset_id = :dataset_id AND finding_id = :finding_id"
            ),
            {"dataset_id": dataset_id, "finding_id": finding_id},
        )
    for finding_id in findings_refreshed:
        # `first_seen_revision` is UNTOUCHED. A finding outstanding for two hundred revisions
        # is a different problem from one raised by the command just run, and that
        # distinction is the only way into a queue of a hundred items.
        connection.execute(
            text(
                "UPDATE publication_findings SET last_seen_revision = :revision"
                " WHERE dataset_id = :dataset_id AND finding_id = :finding_id"
            ),
            {"revision": revision, "dataset_id": dataset_id, "finding_id": finding_id},
        )
    for finding_id in findings_opened:
        finding = derived_findings[finding_id]
        connection.execute(
            text(
                "INSERT INTO publication_findings (dataset_id, finding_id, kind, assertion_id,"
                " detail, first_seen_revision, last_seen_revision)"
                " VALUES (:dataset_id, :finding_id, :kind, :assertion_id, :detail,"
                " :revision, :revision)"
            ),
            {
                "dataset_id": dataset_id,
                "finding_id": finding_id,
                "kind": finding.kind.value,
                "assertion_id": finding.assertion_id,
                "detail": finding.detail,
                "revision": revision,
            },
        )

    changes = _changes(
        desired=desired,
        current=current,
        inserts=inserts,
        updates=updates,
        retractions=retractions,
        withdrawn_ids=tuple(withdrawn_ids),
    )
    return PublicationOutcome(
        published=tuple(published_ids),
        republished=tuple(republished_ids),
        withdrawn=tuple(withdrawn_ids),
        reinstated=tuple(reinstated_ids),
        derivations_written=len(support_writes),
        derivations_reinstated=len(support_reinstatements),
        derivations_invalidated=len(support_invalidations),
        tenures_removed=len(tenure_removals),
        tenures_written=len(tenure_writes),
        findings_opened=len(findings_opened),
        findings_refreshed=len(findings_refreshed),
        findings_resolved=len(findings_resolved),
        changes=changes,
        unannounced=tuple(sorted({c.predicate.value for c in changes if c.event_type is None})),
    )


# ──────────────────────────────────────────────────────────────────────────────
# The merged desired set
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _Desired:
    """One PROPOSITION's desired publication, with every support path folded in."""

    fact_id: str
    publication_id: str
    publication_mode: PublicationMode
    subject_id: str
    predicate: Predicate
    value_kind: ValueKind
    value: str
    qualifiers: Mapping[str, Any]
    temporal: TemporalExtent
    via_seat_id: str | None
    exclusivity_state: ExclusivityState
    exclusivity_note: str | None
    tenure: domain_publication.TenureRow | None
    explanation: Mapping[str, Any]


def _merge_support(
    *, dataset_id: str, plan: domain_publication.PublicationPlan
) -> dict[str, _Desired]:
    """Fold the plan's per-ASSERTION facts into one desired publication per PROPOSITION.

    THE PLANNER EMITS ONE `DesiredFact` PER ASSERTION, and two assertions can state the
    identical proposition — two independent sources both recording "X occupies seat S from
    A to B, substantive" mint the SAME `fact_id` and DIFFERENT `publication_id`s, because
    each carries its own single derivation. `published_facts` holds exactly one pointer per
    `fact_id`, so the diff needs exactly one publication per proposition and the choice
    cannot be left to whichever row the loop reached last.

    Picking one and dropping the other was rejected: SPEC §7.2 keeps "several eligible
    derivations … for the same proposition" and §7.4 withdraws "only when NO eligible
    support remains", so discarding a support path would withdraw a still-supported fact
    the moment the kept assertion was retracted. The supports are therefore MERGED —
    every derivation, every decision — and the `publication_id` is re-minted over the union.

    For the single-support case this reproduces the planner's own `publication_id` exactly,
    and `test_a_single_support_merge_reproduces_the_planners_publication_id` pins that: the
    merge must be an identity on the common path, or the plan's ids are advisory and the
    idempotence argument rests on nothing.

    `disputing_conflict_ids` is empty by construction, not by omission. `assessment.reduce`
    returns `DISPUTED` whenever an unresolved conflict stands, so no published fact can
    carry one — the planner passes its own always-empty value for the same reason.

    The mode is the STRONGEST on the ladder among the group's supports: SPEC §5.2 permits
    one proposition to be accepted at several modes, and §7.1 R1 publishes "a fact in its
    permitted publication mode", so an institutional support standing alongside an
    exploratory one publishes institutionally. `publishability.strongest_mode` owns that
    partial order — `forecast` and `review_only` are unranked and the planner never
    produces them, so a group containing one would raise rather than silently win.
    """
    grouped: dict[str, list[domain_publication.DesiredFact]] = {}
    for fact in plan.desired:
        grouped.setdefault(fact.fact_id, []).append(fact)

    merged: dict[str, _Desired] = {}
    for fact_id, group in grouped.items():
        head = group[0]
        mode = publishability.strongest_mode(f.publication_mode for f in group)
        if mode is None:  # pragma: no cover - plan() never emits a fact without a mode
            raise PublicationRefused(
                f"fact {fact_id!r} has {len(group)} support(s) and no publication mode. "
                f"`plan()` mints a DesiredFact only for a chosen mode, so this is a planner "
                f"invariant breaking, not a data problem."
            )
        decisions: set[str] = set()
        derivations: set[str] = set()
        premises: set[str] = set()
        for fact in group:
            derivations.add(fact.derivation_id)
            premises.update(fact.premise_assertion_ids)
            decisions.update(_explained_decisions(fact))
        merged[fact_id] = _Desired(
            fact_id=fact_id,
            publication_id=fact_identity.publication_id(
                dataset_id=dataset_id,
                fact_id=fact_id,
                publication_mode=mode,
                eligible_derivation_ids=sorted(derivations),
                rule_versions=((R1_RULE_ID, R1_RULE_VERSION),),
                decision_ids=sorted(decisions),
            ),
            publication_mode=mode,
            subject_id=head.subject_id,
            predicate=head.predicate,
            value_kind=head.value_kind,
            value=head.value,
            qualifiers=head.qualifiers,
            temporal=head.temporal,
            via_seat_id=head.via_seat_id,
            # Identical across the group by construction: every one of these is derived from
            # fields that are part of `fact_id` (or, for the tenure, from those plus the
            # seat policy, which is a property of the seat rather than of the assertion).
            exclusivity_state=head.exclusivity_state,
            exclusivity_note=head.exclusivity_note,
            tenure=head.tenure,
            explanation={
                "rule": {"id": R1_RULE_ID, "version": R1_RULE_VERSION},
                "premises": sorted(premises),
                "decisions": sorted(decisions),
                "derivations": sorted(derivations),
                "exclusivity": {
                    "state": head.exclusivity_state.value,
                    "note": head.exclusivity_note,
                    "actionable": head.exclusivity_actionable,
                },
            },
        )
    return merged


@dataclass(frozen=True, slots=True)
class _Support:
    """One support path the plan wants eligible, and the premises it consumed.

    A value type rather than a bare tuple because `derivation_premises` has a foreign key
    per premise: the `fact_id` and the premise list must travel together or the ledger row
    and its links can be written from different sources and disagree.
    """

    derivation_id: str
    fact_id: str
    premise_assertion_ids: tuple[str, ...]


def _desired_support(plan: domain_publication.PublicationPlan) -> dict[str, _Support]:
    """Every derivation the plan asserts, keyed by `derivation_id`.

    Built from `plan.desired` rather than from the merged `_Desired` set, and the difference
    matters: `_merge_support` folds several supports of ONE PROPOSITION into one publication
    and keeps only the union of their premises, which is the right input for
    `publication_id` and the wrong one for this table. SPEC §5.5 wants the premises OF EACH
    PATH — "two derivations over the same premise assertions are not two supports", a check
    that reads `derivation_premises` and cannot run if the paths were already unioned.

    `domain.publication.premises_of` is the planner's own view of the same mapping and is
    used as the authority on the premise lists, so this function cannot drift into a second
    opinion about what a derivation consumed. It is cross-checked rather than trusted: a
    `derivation_id` the planner stamped on a `DesiredFact` but omitted from `premises_of`
    would mean the two disagree, and a ledger row with no premises is precisely the dangling
    lineage §5.5 forbids — so it raises instead.
    """
    premises = domain_publication.premises_of(plan)
    support: dict[str, _Support] = {}
    for fact in plan.desired:
        if fact.derivation_id not in premises:
            raise PublicationRefused(
                f"derivation {fact.derivation_id!r} for fact {fact.fact_id!r} is absent from "
                f"`premises_of`, so the ledger row would have to be written with no premises. "
                f"SPEC §5.5: 'source lineage and assumptions survive every propagation step' — "
                f"a derivation with no premise link is lineage that does not survive, and "
                f"inventing one would be fabricating support."
            )
        if not premises[fact.derivation_id]:
            raise PublicationRefused(
                f"derivation {fact.derivation_id!r} for fact {fact.fact_id!r} carries an EMPTY "
                f"premise list. A support path that consumed nothing supports nothing; R1 "
                f"publishes 'an eligible, accepted assertion' (SPEC §7.1 R1), so there is "
                f"always at least one premise and its absence is a planner invariant breaking."
            )
        support[fact.derivation_id] = _Support(
            derivation_id=fact.derivation_id,
            fact_id=fact.fact_id,
            premise_assertion_ids=premises[fact.derivation_id],
        )
    return support


def _explained_decisions(fact: domain_publication.DesiredFact) -> tuple[str, ...]:
    """The decision ids the planner hashed into this fact's `publication_id`.

    Read back off `DesiredFact.explanation` rather than recomputed from the read sets,
    because the merge must reproduce the planner's id byte-for-byte on the single-support
    path and the planner's input is the authority on what it hashed. A recomputation here
    would be a second implementation of "which decisions count", free to drift.

    Typed loosely because `explanation` is `Mapping[str, Any]`, so the shape is checked
    rather than trusted — a planner that stopped carrying the list must fail here rather
    than mint publication ids over an empty decision set.
    """
    decisions = fact.explanation.get("decisions")
    if not isinstance(decisions, list) or not all(isinstance(d, str) for d in decisions):
        raise PublicationRefused(
            f"the plan's explanation for {fact.fact_id!r} carries no decision id list "
            f"(got {decisions!r}). `publication_id` hashes the relevant decisions "
            f"(POSTGRES_PROJECTION.md §2), so merging supports without them would mint an "
            f"id that disagrees with the planner's for the same inputs."
        )
    return tuple(decisions)


# ──────────────────────────────────────────────────────────────────────────────
# Reads
# ──────────────────────────────────────────────────────────────────────────────

_ASSERTIONS = """
SELECT a.id, a.subject_id, a.predicate, a.object_id, a.literal_value, a.qualifiers,
       a.temporal_kind, a.valid_from, a.valid_to, a.end_openness, a.start_openness,
       a.observed_on, a.claim_kind
  FROM assertions AS a
 WHERE a.dataset_id = :dataset_id
 ORDER BY a.id
"""


def _assertions(connection: Connection, dataset_id: str) -> list[domain_publication.AssertionRow]:
    """Every assertion in the dataset, as the planner's value type.

    THE WHOLE DATASET, not a delta. SPEC §7.4 requires the fact set to be recomputed, and
    ADR-0009 chose "bounded snapshot recomputation, not incremental maintenance": export a
    consistent snapshot, evaluate, reconcile. A delta would have to know which facts a new
    decision could affect, which is the hand-written invalidation function ADR-0009 rejects.

    `ORDER BY a.id` so the read is not a function of PostgreSQL's physical row order. The
    planner sorts its own output too, so this is belt-and-braces at the READ rather than a
    second sort of the same list — a heap scan returning rows in a different order after a
    vacuum must not change anything, and pinning it here makes the SQL reviewable.
    """
    rows: list[domain_publication.AssertionRow] = []
    for row in connection.execute(text(_ASSERTIONS), {"dataset_id": dataset_id}):
        value_kind, value = _value(row)
        rows.append(
            domain_publication.AssertionRow(
                assertion_id=row.id,
                subject_id=row.subject_id,
                predicate=_enum(Predicate, row.predicate, "assertions.predicate", row.id),
                value_kind=value_kind,
                value=value,
                qualifiers=row.qualifiers,
                temporal=_temporal(
                    kind=row.temporal_kind,
                    valid_from=row.valid_from,
                    valid_to=row.valid_to,
                    end_openness=row.end_openness,
                    start_openness=row.start_openness,
                    observed_on=row.observed_on,
                    row_id=row.id,
                ),
                claim_kind=_enum(ClaimKind, row.claim_kind, "assertions.claim_kind", row.id),
                via_seat_id=_via_seat(row),
            )
        )
    return rows


def _via_seat(row: Any) -> str | None:
    """The seat a HEADS claim runs through, lifted out of the `qualifiers` JSONB.

    `assertions` HAS NO `via_seat_id` COLUMN — `fact_versions` does, and the seat reaches this
    layer only as `PREDICATES[HEADS].required_qualifiers`' `via_seat` entry. So the qualifier is
    the whole of the available evidence, and not reading it threw the seat away and left
    `AssertionRow.via_seat_id` at `None`, which `fact_id`'s mirror of
    `only_heads_names_a_via_seat` then refused — aborting the whole pass over one row.

    `HEADS` ONLY, because the constraint is a BICONDITIONAL: no other predicate may carry a
    `via_seat_id`, and `PREDICATES` gives `via_seat` to no other predicate either. Keying on the
    predicate rather than on "the qualifier happens to be present" means a stray `via_seat` on a
    `LEADS` row cannot mint a column value the database would refuse.

    The qualifier is LEFT IN `qualifiers`, not moved out of it. `canonical_fact_payload` hashes
    qualifiers "AS STORED, including a duplicated `via_seat`, so an id recomputed from a row
    reproduces the stored one" — and `_append_version` writes `fact.qualifiers` verbatim, so
    stripping here would store a HEADS fact whose own qualifiers no longer satisfy its predicate
    contract. `fact_identity` already expects both spellings and refuses only when they DISAGREE
    (`test_a_seat_recorded_twice_may_not_disagree_with_itself`), which is unreachable from here
    because both come from the same value.

    A non-string or blank qualifier returns `None` rather than being passed through: `_required`
    would raise the GENERIC `FactIdentityError` on it, which the planner does not catch, so one
    malformed JSONB value would restore the outage this function exists to end. `None` sends the
    row down the `HEADS_SEAT_MISSING` finding path instead — the same choice, for the same reason,
    that `AssertionRow.capacity` makes for an unrecognised capacity.
    """
    if row.predicate != Predicate.HEADS.value:
        return None
    seat = row.qualifiers.get("via_seat") if isinstance(row.qualifiers, Mapping) else None
    if not isinstance(seat, str) or not seat.strip():
        return None
    return seat


def _value(row: Any) -> tuple[ValueKind, str]:
    """SPEC §5.2's discriminated union, resolved ONCE at the boundary.

    `exactly_one_of_object_or_literal` is an XOR, so exactly one branch is reachable from a
    stored row — but this function is the only place that assumption is made, and it is
    checked rather than assumed. `fact_identity` hashes the DISCRIMINATOR alongside the
    value (collision route 1), so guessing wrong here would mint the id of a different
    proposition.
    """
    if (row.object_id is None) == (row.literal_value is None):
        raise PublicationRefused(
            f"assertion {row.id!r} has {'both' if row.object_id is not None else 'neither'} "
            f"object_id and literal_value. SPEC §5.2 requires a discriminated union and "
            f"`exactly_one_of_object_or_literal` enforces it, so this row should not exist."
        )
    if row.object_id is not None:
        return ValueKind.ENTITY, row.object_id
    return ValueKind.LITERAL, row.literal_value


def _temporal(
    *,
    kind: str,
    valid_from: date | None,
    valid_to: date | None,
    end_openness: str | None,
    start_openness: str | None,
    observed_on: date | None,
    row_id: str,
) -> TemporalExtent:
    """SPEC §6.1's three forms, from the six columns.

    The domain types re-check the openness biconditionals in `__post_init__`, which is the
    point of using them rather than passing six loose columns on: a self-contradictory
    extent cannot reach `fact_identity`, and no copy of `_temporal_columns_check`'s SQL has
    to live in Python to keep it out.
    """
    temporal_kind = _enum(TemporalKind, kind, "temporal_kind", row_id)
    if temporal_kind is TemporalKind.DATED_INTERVAL:
        return DatedInterval(
            valid_from=valid_from,
            valid_to=valid_to,
            end_openness=_optional_enum(EndOpenness, end_openness, "end_openness", row_id),
            start_openness=_optional_enum(StartOpenness, start_openness, "start_openness", row_id),
        )
    if temporal_kind is TemporalKind.OBSERVED_ON:
        if observed_on is None:
            raise PublicationRefused(
                f"row {row_id!r} is temporal_kind 'observed_on' with no observed_on date. "
                f"`{TemporalKind.OBSERVED_ON.value}` requires it and the shape CHECK "
                f"enforces it, so this row should not exist."
            )
        return Observation(observed_on=observed_on)
    return UnknownTime()


_DECISIONS = """
SELECT d.id, d.assertion_id, d.decision, d.actor_kind, d.publication_mode,
       d.supersedes_decision_id, d.checks
  FROM review_decisions AS d
 WHERE d.dataset_id = :dataset_id
 ORDER BY d.assertion_id, d.id
"""

_CONFLICTS = """
SELECT m.assertion_id, c.id, (c.resolution_decision_id IS NOT NULL) AS resolved
  FROM conflicts AS c
  JOIN conflict_members AS m ON m.conflict_id = c.id
 WHERE c.dataset_id = :dataset_id
 ORDER BY m.assertion_id, c.id
"""


def _read_sets(connection: Connection, dataset_id: str) -> dict[str, ReadSet]:
    """The reducer's input, per assertion. NO REDUCTION HAPPENS HERE.

    `assessment.reduce` and `assessment.standing_decisions` own the supersession DAG, the
    ambiguity refusal, the attestation gate and the conflict demotion; the planner calls
    them per mode. This function only maps rows to the value types they take. A second
    implementation of any of that would be the "SECOND implementation of acceptance policy"
    the R1 artifact's own refusal 1 forbids — "one that no `review_decisions` row explains
    and that drifts from the reducer the moment either is edited".

    `superseded_by_accepted_assertion` is left at its default `False`. See the module
    docstring: computing it needs a non-monotone fixpoint over `supersedes_assertion_id`
    (gov_os-m2y.6.8), and this is the one input here that is a KNOWN GAP rather than a
    faithful read.
    """
    decisions: dict[str, list[DecisionRecord]] = {}
    for row in connection.execute(text(_DECISIONS), {"dataset_id": dataset_id}):
        decisions.setdefault(row.assertion_id, []).append(
            DecisionRecord(
                decision_id=row.id,
                kind=_enum(DecisionKind, row.decision, "review_decisions.decision", row.id),
                actor_kind=_enum(ActorKind, row.actor_kind, "review_decisions.actor_kind", row.id),
                publication_mode=_optional_enum(
                    PublicationMode, row.publication_mode, "publication_mode", row.id
                ),
                supersedes_decision_id=row.supersedes_decision_id,
                checks=_checks(row.checks, row.id),
            )
        )

    conflicts: dict[str, list[ConflictRecord]] = {}
    for row in connection.execute(text(_CONFLICTS), {"dataset_id": dataset_id}):
        conflicts.setdefault(row.assertion_id, []).append(
            ConflictRecord(conflict_id=row.id, resolved=row.resolved)
        )

    return {
        assertion_id: ReadSet(
            decisions=tuple(decisions.get(assertion_id, ())),
            conflicts=tuple(conflicts.get(assertion_id, ())),
        )
        for assertion_id in set(decisions) | set(conflicts)
    }


def _checks(raw: Any, decision_id: str) -> tuple[CheckRecord, ...]:
    """SPEC §5.4's recorded checks, from `review_decisions.checks` JSONB.

    THE SHAPE IS THE SPEC'S OWN FIXTURE — `examples/policy-assessment.json` — which is also
    the authority `assessment.CONFLICT_CHECK` cites:

        {"check": "no_disqualifying_conflict", "outcome": "pass"}

    `review_decisions` CHECKs only `jsonb_array_length(checks) > 0`, so this is the FIRST
    reader to impose a shape on the column and a malformed entry is REFUSED rather than
    interpreted. Both plausible leniencies were rejected:

    - treating an unreadable entry as PASSED grants machine acceptance from data nobody has
      read — exactly SPEC §5.4's named attack with the sign flipped;
    - treating it as FAILED withholds silently, so a typo in a policy's output reads as "the
      policy found something", sending a storage bug to the review queue mislabelled.

    Only the literal `"pass"` is a pass. Any other recorded outcome — `fail`, `skipped`,
    `error` — is NOT a pass, which is the withholding direction and the only safe one: the
    reducer refuses to infer "no conflict" from the absence of a positive attestation.
    """
    if not isinstance(raw, list):
        raise PublicationRefused(
            f"review_decisions {decision_id!r} has checks {raw!r}, which is not a JSON array."
        )
    records: list[CheckRecord] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise PublicationRefused(
                f"review_decisions {decision_id!r} records a check {entry!r} that is not an "
                f"object. SPEC's fixture shape is {{'check': <name>, 'outcome': 'pass'}}."
            )
        name = entry.get("check")
        outcome = entry.get("outcome")
        if not isinstance(name, str) or not name or not isinstance(outcome, str):
            raise PublicationRefused(
                f"review_decisions {decision_id!r} records a check {entry!r} with no readable "
                f"`check` name and `outcome` string. SPEC §5.4 requires machine acceptance to "
                f"record its checks; a check nobody can read is not a recorded check, and "
                f"reading it either way would decide acceptance from malformed data."
            )
        records.append(CheckRecord(name=name, passed=outcome == "pass"))
    return tuple(records)


_SEATS = """
SELECT s.id, s.cardinality, s.cardinality_openness
  FROM seats AS s
 WHERE s.dataset_id = :dataset_id
 ORDER BY s.id
"""


def _seat_policies(
    connection: Connection, dataset_id: str
) -> dict[str, domain_publication.SeatPolicy]:
    """Each seat's cardinality policy. ADR-0016 §3.

    A seat with NO row here gets no policy and therefore no tenure row — the planner's
    `_NO_SEAT_POLICY` path, which publishes the fact and raises an actionable finding. That
    is the designed answer rather than a default of 1: "such a seat must be able to say so
    rather than defaulting to 1", and defaulting would throw a conflict on a commission's
    second member.
    """
    return {
        row.id: domain_publication.SeatPolicy(
            seat_id=row.id,
            cardinality=row.cardinality,
            cardinality_openness=_enum(
                CardinalityOpenness, row.cardinality_openness, "seats.cardinality_openness", row.id
            ),
        )
        for row in connection.execute(text(_SEATS), {"dataset_id": dataset_id})
    }


@dataclass(frozen=True, slots=True)
class _Stored:
    """The currently published version of one proposition, as a withdrawal needs to restate it.

    A terminal `fact_versions` row RESTATES the proposition rather than blanking it, because
    every other constraint on that table requires it to — the XOR on object/literal, the
    HEADS/`via_seat_id` biconditional, and the temporal shape CHECK's `ELSE false` all refuse
    a nulled-out row. So the withdrawal is written from the stored version, not from the plan:
    the plan no longer contains the fact, which is why it is being withdrawn.
    """

    fact_id: str
    publication_id: str
    subject_id: str
    predicate: str
    object_id: str | None
    literal_value: str | None
    qualifiers: Mapping[str, Any]
    temporal_kind: str
    valid_from: date | None
    valid_to: date | None
    end_openness: str | None
    start_openness: str | None
    observed_on: date | None
    via_seat_id: str | None


_PUBLISHED = """
SELECT p.fact_id, p.publication_id, v.subject_id, v.predicate, v.object_id, v.literal_value,
       v.qualifiers, v.temporal_kind, v.valid_from, v.valid_to, v.end_openness,
       v.start_openness, v.observed_on, v.via_seat_id
  FROM published_facts AS p
  JOIN fact_versions AS v
    ON v.publication_id = p.publication_id
   AND v.dataset_id = p.dataset_id
   AND v.fact_id = p.fact_id
 WHERE p.dataset_id = :dataset_id
 ORDER BY p.fact_id
"""


def _published_facts(connection: Connection, dataset_id: str) -> dict[str, _Stored]:
    """What is published now — the pointer joined to the version it names.

    Joined on all THREE columns, matching `fk_published_facts_version_of_the_same_fact`. The
    composite is what makes the join safe: a pointer can only ever name a version of the
    same fact in the same dataset, so this cannot silently restate an unrelated proposition.
    """
    return {
        row.fact_id: _Stored(
            fact_id=row.fact_id,
            publication_id=row.publication_id,
            subject_id=row.subject_id,
            predicate=row.predicate,
            object_id=row.object_id,
            literal_value=row.literal_value,
            qualifiers=row.qualifiers,
            temporal_kind=row.temporal_kind,
            valid_from=row.valid_from,
            valid_to=row.valid_to,
            end_openness=row.end_openness,
            start_openness=row.start_openness,
            observed_on=row.observed_on,
            via_seat_id=row.via_seat_id,
        )
        for row in connection.execute(text(_PUBLISHED), {"dataset_id": dataset_id})
    }


def _existing_versions(
    connection: Connection, dataset_id: str, publication_ids: Sequence[str]
) -> frozenset[str]:
    """Which of these `publication_id`s are ALREADY stored.

    Checked rather than handled with `ON CONFLICT DO NOTHING`, because the two are not the
    same claim. `DO NOTHING` also absorbs a genuine double-write by this pass; reading the
    set first makes the skip a counted, reportable outcome (`PublicationOutcome.reinstated`)
    and leaves a real duplicate INSERT to fail loudly on the primary key.

    The case is reachable and ordinary: a fact withdrawn and later republished on identical
    support recomputes the identical content-derived `publication_id`, and that row is still
    there — `fact_versions` is append-only, so the withdrawal never removed it.
    """
    if not publication_ids:
        return frozenset()
    rows = connection.execute(
        text(
            "SELECT publication_id FROM fact_versions"
            " WHERE dataset_id = :dataset_id AND publication_id = ANY(:ids)"
        ),
        {"dataset_id": dataset_id, "ids": list(publication_ids)},
    )
    return frozenset(row.publication_id for row in rows)


@dataclass(frozen=True, slots=True)
class _Tenure:
    """A `published_tenures` row's full content, for comparison and for writing.

    Every column except the surrogate `id` is here, INCLUDING `revision`'s absence: the
    revision is provenance and must not make an otherwise unchanged row look changed, or
    every pass would rewrite every tenure. `cardinality_at_publication` and
    `exclusivity_enforced` ARE here, which is what makes a corrected seat cardinality
    rebuild the rows it invalidates (gov_os-m2y.6.9).
    """

    seat_id: str
    person_id: str
    capacity: str
    valid_from: date
    valid_to: date | None
    end_openness: str | None
    cardinality_at_publication: int
    exclusivity_enforced: bool
    publication_id: str


def _desired_tenures(*, dataset_id: str, desired: Mapping[str, _Desired]) -> dict[str, _Tenure]:
    """The tenure rows the plan calls for, keyed by their derived surrogate id."""
    rows: dict[str, _Tenure] = {}
    for fact_id, target in desired.items():
        if target.tenure is None:
            continue
        rows[fact_identity.tenure_id(dataset_id=dataset_id, fact_id=fact_id)] = _Tenure(
            seat_id=target.tenure.seat_id,
            person_id=target.tenure.person_id,
            capacity=target.tenure.capacity.value,
            valid_from=target.tenure.valid_from,
            valid_to=target.tenure.valid_to,
            end_openness=None
            if target.tenure.end_openness is None
            else target.tenure.end_openness.value,
            cardinality_at_publication=target.tenure.cardinality_at_publication,
            exclusivity_enforced=target.tenure.exclusivity_enforced,
            publication_id=target.publication_id,
        )
    return rows


_TENURES = """
SELECT t.id, t.seat_id, t.person_id, t.capacity, lower(t.tenure) AS valid_from,
       upper(t.tenure) AS valid_to, t.end_openness, t.cardinality_at_publication,
       t.exclusivity_enforced, t.publication_id
  FROM published_tenures AS t
 WHERE t.dataset_id = :dataset_id
 ORDER BY t.id
"""


def _stored_tenures(connection: Connection, dataset_id: str) -> dict[str, _Tenure]:
    """Every stored tenure, decomposed back into the fields that built it.

    `lower()`/`upper()` round-trip a half-open `[from, to)` exactly, because `daterange` is
    a DISCRETE range type and PostgreSQL canonicalises every literal to `[)` on input. That
    canonicalisation is also the hazard `published_tenures` records in full: an inclusive
    upper bound SILENTLY GAINS A DAY, so a tenure written `[a,b]` is stored as `[a,b+1)`,
    overlaps a successor starting on b and trips the exclusion on an ordinary succession. No
    CHECK can see it — the row is already normalised. This module writes `'[)'` explicitly
    for exactly that reason.

    `a_published_tenure_has_a_known_start` refuses `lower_inf`, so `valid_from` is never
    NULL here and the type says so.
    """
    stored: dict[str, _Tenure] = {}
    for row in connection.execute(text(_TENURES), {"dataset_id": dataset_id}):
        if row.valid_from is None:  # pragma: no cover - refused by a CHECK constraint
            raise PublicationRefused(
                f"published_tenures {row.id!r} has an unbounded lower bound, which "
                f"`a_published_tenure_has_a_known_start` refuses. The row should not exist."
            )
        stored[row.id] = _Tenure(
            seat_id=row.seat_id,
            person_id=row.person_id,
            capacity=row.capacity,
            valid_from=row.valid_from,
            valid_to=row.valid_to,
            end_openness=row.end_openness,
            cardinality_at_publication=row.cardinality_at_publication,
            exclusivity_enforced=row.exclusivity_enforced,
            publication_id=row.publication_id,
        )
    return stored


def _stored_findings(connection: Connection, dataset_id: str) -> dict[str, int]:
    """Every open finding's id mapped to its `last_seen_revision`.

    `first_seen_revision` is deliberately not read: nothing this module does may change it,
    so reading it would only make it available to be overwritten.
    """
    rows = connection.execute(
        text(
            "SELECT finding_id, last_seen_revision FROM publication_findings"
            " WHERE dataset_id = :dataset_id ORDER BY finding_id"
        ),
        {"dataset_id": dataset_id},
    )
    return {row.finding_id: row.last_seen_revision for row in rows}


def _stored_support(connection: Connection, dataset_id: str) -> dict[str, bool]:
    """Every stored derivation's id mapped to its CURRENT `eligible` flag.

    Both eligible and ineligible rows are read, and that is the whole reason this is not a
    set of ids. `derivations` is never deleted, so a retracted path is still a row — and a
    plan that wants it again must UPDATE that row rather than INSERT a second one, which the
    primary key would refuse anyway (the id is content-derived, so a reinstatement recomputes
    the same id). Reading only the eligible ones would make reinstatement look like a new
    support path and fail on the key.

    `fact_id` is not read. It is part of the digest the id is taken over, so a row's fact is
    determined by its id; selecting it would invite a comparison that can only ever be an
    identity, and a mismatch would mean the digest function changed — which is a different
    problem with a different remedy than anything this module can do about it.
    """
    rows = connection.execute(
        text("SELECT id, eligible FROM derivations WHERE dataset_id = :dataset_id ORDER BY id"),
        {"dataset_id": dataset_id},
    )
    return {row.id: row.eligible for row in rows}


# ──────────────────────────────────────────────────────────────────────────────
# Writes
# ──────────────────────────────────────────────────────────────────────────────

_APPEND_VERSION = """
INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id, predicate,
    object_id, literal_value, qualifiers, temporal_kind, valid_from, valid_to, end_openness,
    start_openness, observed_on, publication_mode, revision, withdrawn, withdrawal_reason,
    via_seat_id, explanation, exclusivity_state, exclusivity_note)
VALUES (:publication_id, :dataset_id, :fact_id, :subject_id, :predicate,
    :object_id, :literal_value, CAST(:qualifiers AS jsonb), :temporal_kind, :valid_from,
    :valid_to, :end_openness, :start_openness, :observed_on, :publication_mode, :revision,
    :withdrawn, :withdrawal_reason, :via_seat_id, CAST(:explanation AS jsonb),
    :exclusivity_state, :exclusivity_note)
"""


def _append_version(
    connection: Connection, *, dataset_id: str, revision: int, fact: _Desired
) -> None:
    """Append one live `fact_versions` row.

    `exclusivity_state` and `exclusivity_note` are CARRIED FROM THE PLAN, never recomputed
    and never defaulted. The planner's gate has seven paths with seven different notes, and
    `an_unevaluated_exclusivity_states_why` is a biconditional — `not_evaluated` with no
    note is precisely the state a reader cannot act on and precisely what a careless writer
    produces.
    """
    columns = _temporal_columns(fact.temporal)
    connection.execute(
        text(_APPEND_VERSION),
        {
            "publication_id": fact.publication_id,
            "dataset_id": dataset_id,
            "fact_id": fact.fact_id,
            "subject_id": fact.subject_id,
            "predicate": fact.predicate.value,
            "object_id": fact.value if fact.value_kind is ValueKind.ENTITY else None,
            "literal_value": fact.value if fact.value_kind is ValueKind.LITERAL else None,
            "qualifiers": _json(dict(fact.qualifiers)),
            "publication_mode": fact.publication_mode.value,
            "revision": revision,
            "withdrawn": False,
            "withdrawal_reason": None,
            "via_seat_id": fact.via_seat_id,
            "explanation": _json(dict(fact.explanation)),
            "exclusivity_state": fact.exclusivity_state.value,
            "exclusivity_note": fact.exclusivity_note,
            **columns,
        },
    )


def _withdraw(connection: Connection, *, dataset_id: str, revision: int, stored: _Stored) -> str:
    """SPEC §7.4's withdrawal: append a TERMINAL version, then DELETE the pointer.

    The reason NAMES THE PUBLICATION IT WITHDRAWS, and that is not decoration.
    `publication_id` hashes `withdrawal_reason` (and must — "two different withdrawals of one
    fact, with the same support and the same decisions, would otherwise mint one
    `publication_id` and the second append would fail on the primary key"). A fact published,
    withdrawn, republished and withdrawn again is an ordinary sequence, and a constant reason
    string would make the second withdrawal collide with the first.

    Returns the terminal `publication_id`, which the receipt cites.
    """
    reason = (
        f"no eligible support remains (SPEC §7.4); withdraws publication {stored.publication_id}"
    )
    terminal = fact_identity.publication_id(
        dataset_id=dataset_id,
        fact_id=stored.fact_id,
        publication_mode=None,
        eligible_derivation_ids=(),
        rule_versions=((R1_RULE_ID, R1_RULE_VERSION),),
        decision_ids=(),
        withdrawal_reason=reason,
    )
    if terminal not in _existing_versions(connection, dataset_id, (terminal,)):
        connection.execute(
            text(_APPEND_VERSION),
            {
                "publication_id": terminal,
                "dataset_id": dataset_id,
                "fact_id": stored.fact_id,
                "subject_id": stored.subject_id,
                "predicate": stored.predicate,
                "object_id": stored.object_id,
                "literal_value": stored.literal_value,
                "qualifiers": _json(dict(stored.qualifiers)),
                "temporal_kind": stored.temporal_kind,
                "valid_from": stored.valid_from,
                "valid_to": stored.valid_to,
                "end_openness": stored.end_openness,
                "start_openness": stored.start_openness,
                "observed_on": stored.observed_on,
                # `only_a_live_version_has_a_publication_mode` is a biconditional: a
                # withdrawn version is not publishable in ANY mode.
                "publication_mode": None,
                "revision": revision,
                "withdrawn": True,
                "withdrawal_reason": reason,
                "via_seat_id": stored.via_seat_id,
                "explanation": _json(
                    {
                        "rule": {"id": R1_RULE_ID, "version": R1_RULE_VERSION},
                        "withdrawal": {
                            "reason": reason,
                            "withdrew_publication_id": stored.publication_id,
                        },
                    }
                ),
                "exclusivity_state": ExclusivityState.NOT_EVALUATED.value,
                "exclusivity_note": _WITHDRAWN_EXCLUSIVITY_NOTE,
            },
        )
    # DELETED, not repointed. `models/meaning.py::FactVersion.withdrawn` records why: under
    # repointing, a projector that forgot `WHERE NOT withdrawn` would DRAW a withdrawn edge;
    # with the pointer gone the same omission makes the row absent from the join, so the
    # projector withholds. Withholding is recoverable.
    connection.execute(
        text("DELETE FROM published_facts WHERE dataset_id = :dataset_id AND fact_id = :fact_id"),
        {"dataset_id": dataset_id, "fact_id": stored.fact_id},
    )
    return terminal


def _point_at(
    connection: Connection,
    *,
    dataset_id: str,
    revision: int,
    fact_id: str,
    publication_id: str,
    inserting: bool,
) -> None:
    """Move `published_facts` to the version just appended.

    INSERT and UPDATE are issued SEPARATELY rather than as one upsert, deliberately: the
    diff above already decided which this is, and an upsert would absorb a wrong decision
    silently. A primary-key violation here means the diff is wrong, which is worth a failure.
    """
    if inserting:
        connection.execute(
            text(
                "INSERT INTO published_facts (dataset_id, fact_id, publication_id, revision)"
                " VALUES (:dataset_id, :fact_id, :publication_id, :revision)"
            ),
            {
                "dataset_id": dataset_id,
                "fact_id": fact_id,
                "publication_id": publication_id,
                "revision": revision,
            },
        )
        return
    connection.execute(
        text(
            "UPDATE published_facts"
            " SET publication_id = :publication_id, revision = :revision, updated_at = now()"
            " WHERE dataset_id = :dataset_id AND fact_id = :fact_id"
        ),
        {
            "publication_id": publication_id,
            "revision": revision,
            "dataset_id": dataset_id,
            "fact_id": fact_id,
        },
    )


def _insert_tenure(
    connection: Connection, *, dataset_id: str, revision: int, row_id: str, tenure: _Tenure
) -> None:
    """Insert one `published_tenures` row.

    `'[)'` is passed explicitly. Omitting it would take PostgreSQL's default — which is also
    `[)` — but "the default happens to be right" is not a guarantee, and the failure mode is
    the silent day shift this table's own comment records: an inclusive upper bound gains a
    day during canonicalisation and trips the exclusion on an ordinary succession.
    """
    connection.execute(
        text(
            "INSERT INTO published_tenures (id, dataset_id, seat_id, person_id, capacity,"
            " tenure, end_openness, cardinality_at_publication, exclusivity_enforced,"
            " publication_id, revision)"
            " VALUES (:row_id, :dataset_id, :seat_id, :person_id, :capacity,"
            " daterange(CAST(:valid_from AS date), CAST(:valid_to AS date), '[)'),"
            " :end_openness, :cardinality, :enforced, :publication_id, :revision)"
        ),
        {
            "row_id": row_id,
            "dataset_id": dataset_id,
            "seat_id": tenure.seat_id,
            "person_id": tenure.person_id,
            "capacity": tenure.capacity,
            "valid_from": tenure.valid_from,
            "valid_to": tenure.valid_to,
            "end_openness": tenure.end_openness,
            "cardinality": tenure.cardinality_at_publication,
            "enforced": tenure.exclusivity_enforced,
            "publication_id": tenure.publication_id,
            "revision": revision,
        },
    )


def _certify_rule(connection: Connection, dataset_id: str) -> None:
    """Verify that `(r1_publication, v1)` may be cited, before anything cites it.

    `loader.load` is the only function that answers "may this artifact be executed against
    this dataset", and it answers three questions this module needs and the foreign key
    cannot ask:

      * is there a `rule_registry` row at all — which the FK also enforces, but as an
        `IntegrityError` naming a constraint rather than a refusal naming the fix;
      * do the bytes on disk still hash to the registered digest — which NOTHING else
        checks on this path. Every `fact_versions.explanation` and every `derivations` row
        stamps this `rule_version`; if the file has moved since registration, those rows
        certify SQL nobody approved and no constraint anywhere would notice;
      * is the version ACTIVE. The FK deliberately requires only registration, so that
        deactivating a version does not orphan the derivations it already produced (see
        `models/meaning.py::Derivation`). Producing a NEW one under a deactivated version is
        the opposite case, and SPEC §7.2's "registration is not activation" refuses it.

    THE ARTIFACT IS NOT RUN. The returned `RuleArtifact` is discarded on purpose, and the
    module docstring says why R1's premise fetch cannot serve this path. Verifying a rule
    whose SQL did not produce the derivation is a smaller claim than it looks, and the
    artifact's own header is blunt about its size: `rule_version` "certifies PREMISE
    SELECTION ONLY". It is still strictly more than citing a version nobody checked.

    Every refusal `load` raises is `CommandRefused`-class, so `execute_with_retry` propagates
    it on the first attempt — none of them becomes true on a second try.
    """
    rule_loader.load(connection, dataset_id, R1_RULE_ID, R1_RULE_VERSION)


def _insert_support(
    connection: Connection, *, dataset_id: str, revision: int, support: _Support
) -> None:
    """Append one `derivations` row and its `derivation_premises` links.

    ONE STATEMENT PER PREMISE rather than an executemany, matching the rest of this module:
    the premise count per R1 derivation is one (R1 publishes a single assertion), so batching
    would optimise a loop that runs once while making a failure harder to attribute.

    No `ON CONFLICT` on either insert. The caller already decided this id is absent by
    diffing against `_stored_support`, and an upsert here would absorb a wrong decision
    silently — the same reason `_point_at` issues INSERT and UPDATE separately. A primary-key
    violation means the diff is wrong, which is worth a failure.
    """
    connection.execute(
        text(
            "INSERT INTO derivations (id, dataset_id, fact_id, rule_id, rule_version,"
            " eligible, revision)"
            " VALUES (:derivation_id, :dataset_id, :fact_id, :rule_id, :rule_version,"
            " true, :revision)"
        ),
        {
            "derivation_id": support.derivation_id,
            "dataset_id": dataset_id,
            "fact_id": support.fact_id,
            "rule_id": R1_RULE_ID,
            "rule_version": R1_RULE_VERSION,
            "revision": revision,
        },
    )
    for assertion_id in support.premise_assertion_ids:
        connection.execute(
            text(
                "INSERT INTO derivation_premises (derivation_id, assertion_id)"
                " VALUES (:derivation_id, :assertion_id)"
            ),
            {"derivation_id": support.derivation_id, "assertion_id": assertion_id},
        )


def _set_eligible(
    connection: Connection, *, dataset_id: str, derivation_id: str, eligible: bool
) -> None:
    """Flip one derivation's `eligible` flag. SPEC §7.4's invalidation, and its inverse.

    The ONLY column of `derivations` this module ever updates, and the only one it may:
    `trg_derivations_identity_immutable` freezes `(id, dataset_id, fact_id, rule_id,
    rule_version, revision)` and refuses a DELETE outright, because a
    `fact_versions.explanation` already names these ids and §7.2 requires it to stay
    resolvable.

    `revision` is deliberately NOT bumped. It records the revision at which this support path
    was first established, which is what an explanation citing it needs; moving it would make
    a retraction look like a fresh derivation. The trigger would refuse the attempt anyway,
    and that agreement is the point rather than a coincidence.
    """
    connection.execute(
        text(
            "UPDATE derivations SET eligible = :eligible"
            " WHERE dataset_id = :dataset_id AND id = :derivation_id"
        ),
        {"eligible": eligible, "dataset_id": dataset_id, "derivation_id": derivation_id},
    )


# ──────────────────────────────────────────────────────────────────────────────
# The R4 slice
# ──────────────────────────────────────────────────────────────────────────────


def _changes(
    *,
    desired: Mapping[str, _Desired],
    current: Mapping[str, _Stored],
    inserts: Sequence[str],
    updates: Sequence[str],
    retractions: Sequence[str],
    withdrawn_ids: Sequence[str],
) -> tuple[PublishedFactChange, ...]:
    """The published-fact diff, as events. ADR-0014: the R4 diff is the ONLY writer.

    Sorted by `fact_id`, which is what makes the feed's `event_index` a deterministic
    function of the dataset rather than of a dict's insertion order. A fact cannot be both
    published and withdrawn in one pass — the three input sets are disjoint by construction
    — so `fact_id` alone is a total order over them.
    """
    changes: list[PublishedFactChange] = []
    for fact_id in inserts:
        changes.append(_change(PUBLISHED, desired[fact_id]))
    for fact_id in updates:
        changes.append(_change(REPUBLISHED, desired[fact_id]))
    for fact_id, terminal in zip(retractions, withdrawn_ids, strict=True):
        stored = current[fact_id]
        changes.append(
            PublishedFactChange(
                change=WITHDRAWN,
                fact_id=fact_id,
                publication_id=terminal,
                predicate=Predicate(stored.predicate),
                subject_id=stored.subject_id,
                # A withdrawn version is not publishable in any mode, so the event says so
                # rather than repeating the mode the withdrawal just revoked.
                publication_mode=None,
            )
        )
    return tuple(sorted(changes, key=lambda c: c.fact_id))


def _change(verb: str, fact: _Desired) -> PublishedFactChange:
    return PublishedFactChange(
        change=verb,
        fact_id=fact.fact_id,
        publication_id=fact.publication_id,
        predicate=fact.predicate,
        subject_id=fact.subject_id,
        publication_mode=fact.publication_mode,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Small shared helpers
# ──────────────────────────────────────────────────────────────────────────────


def _temporal_columns(temporal: TemporalExtent) -> dict[str, Any]:
    """The six temporal columns, from the three-form union.

    Every one of the six is present in the mapping for every form, as an explicit `None`
    where it does not apply. `fact_versions_temporal_shape_matches_its_kind` requires exactly
    that — the other five columns must be NULL for an observation — and a mapping that
    omitted them would leave the bind parameters unsupplied rather than null.
    """
    if isinstance(temporal, DatedInterval):
        return {
            "temporal_kind": TemporalKind.DATED_INTERVAL.value,
            "valid_from": temporal.valid_from,
            "valid_to": temporal.valid_to,
            "end_openness": None if temporal.end_openness is None else temporal.end_openness.value,
            "start_openness": None
            if temporal.start_openness is None
            else temporal.start_openness.value,
            "observed_on": None,
        }
    if isinstance(temporal, Observation):
        return {
            "temporal_kind": TemporalKind.OBSERVED_ON.value,
            "valid_from": None,
            "valid_to": None,
            "end_openness": None,
            "start_openness": None,
            "observed_on": temporal.observed_on,
        }
    return {
        "temporal_kind": TemporalKind.UNKNOWN.value,
        "valid_from": None,
        "valid_to": None,
        "end_openness": None,
        "start_openness": None,
        "observed_on": None,
    }


def _enum[E: StrEnum](enum_class: type[E], value: Any, column: str, row_id: str) -> E:
    """A stored discriminator, as its enum member — or refuse.

    `enum_check` generates a CHECK from the same enum for every one of these columns, so an
    unreadable value means the database and this code disagree about the vocabulary. That is
    a deployment or migration problem and the honest answer is a refusal naming the row, not
    a substitute member.
    """
    try:
        return enum_class(value)
    except ValueError as exc:
        raise PublicationRefused(
            f"{column} is {value!r} on row {row_id!r}, which is not a member of "
            f"{enum_class.__name__}. A CHECK constraint is generated from this enum, so the "
            f"stored vocabulary and this code have diverged."
        ) from exc


def _optional_enum[E: StrEnum](
    enum_class: type[E], value: Any, column: str, row_id: str
) -> E | None:
    """The same, for a NULLABLE discriminator. `None` stays `None` and is never substituted."""
    return None if value is None else _enum(enum_class, value, column, row_id)


def _json(value: Mapping[str, Any]) -> str:
    """Canonical JSON for a JSONB column. Sorted keys, so a digest over it is stable."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


__all__ = [
    "EVENT_TYPE_BY_PREDICATE",
    "LEADERSHIP_EVENT",
    "OCCUPANCY_EVENT",
    "PUBLISHED",
    "R1_RULE_ID",
    "R1_RULE_VERSION",
    "REPUBLISHED",
    "WITHDRAWN",
    "PublicationOutcome",
    "PublicationRefused",
    "PublishedFactChange",
    "publish",
]
