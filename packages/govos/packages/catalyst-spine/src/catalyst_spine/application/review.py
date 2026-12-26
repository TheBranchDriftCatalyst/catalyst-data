"""Recording a review decision — SPEC §5.4, §5.5, §9.1. The `RECORD_DECISION` command body.

    "Assessment is derived from append-only decisions plus explicit conflict handling."
    — SPEC §5.4

Everything downstream of that sentence already existed and nothing wrote the input.
`CommandKind.RECORD_DECISION` was a bare enum member with no handler, `review_decisions` was
read by `application/intake.py`'s docstring and by `application/publication.py` and written
nowhere outside tests, and the consequence was total rather than partial: assessment derives
from accepted decisions, publication publishes only accepted facts, and the read API serves
only published facts — so `published_facts` was empty for every input the system could be
given. This module is the missing writer.

It is a command BODY, exactly like `application/intake.py`: it appends its own rows and
returns a `Mutation`. It does NOT publish. SPEC §9.2 step 4 and `PublicationStep` put the
publication pass between the body and revision allocation precisely so that a writer cannot
forget it, and `command_boundary.execute`'s `state_changed` OR is written for THIS command in
particular:

    "A command body that appends a review decision changes nothing publishable by itself and
    honestly reports `state_changed=False`; the publication it triggers IS the authoritative
    mutation."

So this body reports only whether it inserted a row, and the fact that an accept publishes
something is the boundary's arithmetic, not this module's.

IDEMPOTENCE — TWO LAYERS, AS IN `intake.py`
───────────────────────────────────────────

1. **The same bytes.** `envelope()` derives `command_id` from the decision's own content
   digest, so re-issuing one decision is a REPLAY: `execute()` returns the original receipt,
   the body never runs, no revision is allocated.

2. **The same decision in a different envelope.** A caller who mints a fresh `command_id`
   gets past layer 1 and then finds `review_decisions.id` — content-derived by
   `fact_identity.decision_id` — already present, so the body inserts nothing and reports
   `state_changed=False`. The boundary writes a `no_op` receipt and allocates no revision,
   which POSTGRES_PROJECTION.md §3 requires: a replay "must not create duplicate domain
   facts/events or an unnecessary authoritative revision."

Both layers are needed and neither is sufficient. Layer 1 stops the duplicate work before it
starts; layer 2 is what holds when two operators independently record the same decision, or
when a client regenerates its key.

APPEND-ONLY, AND THEREFORE NO UPDATE ANYWHERE IN THIS MODULE
────────────────────────────────────────────────────────────

`review_decisions` is in `models.APPEND_ONLY_TABLES`, enforced by a trigger. **A changed mind
is a NEW decision carrying `supersedes_decision_id`, never an edit.** There is exactly one
`INSERT` here and no `UPDATE` or `DELETE` at all, so the trigger has nothing to catch — which
is the point: the trigger is the backstop, not the mechanism.

The supersession DAG is also the only reversal mechanism, because there is NO TOTAL ORDER
over decisions to fall back on. `assessment.AmbiguousDecisionSet` records why:
`recorded_at` is caller-supplied with no uniqueness, `revision` is shared by every decision
in one command, and the only index is non-numeric. So this module never compares timestamps
and never picks a winner; it hands the standing set to `assessment.reduce` and conforms to
whatever the DAG says.

A CONTRADICTORY STANDING SET IS REFUSED AT THE WRITE, NOT RESOLVED
──────────────────────────────────────────────────────────────────

`reduce` raises `AmbiguousDecisionSet` when a standing accept coexists with a reject, retract
or supersede that nothing supersedes. `domain/publication.plan` already catches that PER
ASSERTION and opens an `ambiguous_decisions` finding, so one bad set cannot abort writes for
the other 1,339 assertions. This module adds a SECOND gate, at the moment the set would
become contradictory, and refuses the command.

Twice on purpose, for the reason `publishability.require_admissible` gives for being called
twice: the write-time gate catches the decision as it is recorded, when the operator is still
there and can supply the `supersedes_decision_id` the refusal names; the plan-time catch
covers rows that are already in the table. Refusing at the write is not "resolving" the
contradiction — nothing is chosen, nothing is overwritten, and no row is appended.

WHAT THIS DELIBERATELY DOES NOT DO
──────────────────────────────────

**No `assessment` is written, anywhere.** SPEC §5.4: assessment is derived, and
`test_models.py` pins the absence of the column. `DecisionProposal` has no such field, the
canonical payload has no such key, and the `INSERT` names its columns explicitly — so there
is no field for one to arrive in.

**`publication_mode` is not the submitter's to choose.** SPEC §5.2 makes it a policy
determination, and `publishability.require_admissible` is the gate. It is called here with
the assertion's STORED `claim_kind`, read inside the transaction, and an inadmissible mode
RAISES — it is never downgraded to a weaker mode and never filtered out, because "silently
writing a weaker mode than the policy asked for would hide a policy bug behind a
working-looking publication".

**No `domain_events`.** ADR-0014 makes the R4 publication diff the only writer of the feed,
"never hand-emitted", and SPEC §9.4's `spine.assertion.assessed.v1` is a declared gap
(gov_os-9jj) rather than a type this module may invent. `Mutation.events` is empty; the
events an accept causes are the diff's, emitted by the boundary.

**No conflict rows.** SPEC §5.5's conflict records are a separate writer with a separate
command; `reduce` reads them and this module does not touch them.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, text

from catalyst_spine.application.command_boundary import CommandContext, Mutation
from catalyst_spine.domain import publishability
from catalyst_spine.domain.assessment import (
    AmbiguousDecisionSet,
    DecisionRecord,
    ReadSet,
    reduce,
)
from catalyst_spine.domain.commands import (
    CommandEnvelope,
    CommandKind,
    CommandRefused,
    payload_hash,
)
from catalyst_spine.domain.enums import (
    ActorKind,
    ClaimKind,
    DecisionKind,
    PublicationMode,
)
from catalyst_spine.domain.fact_identity import canonical_decision_payload, decision_id

#: The one `outcome` string `application/publication.py::_checks` counts as a pass. Every
#: other recorded outcome — `fail`, `skipped`, `error` — is not a pass, which is the
#: withholding direction. Named here so a writer and the reader agree on one literal.
PASS = "pass"


class DecisionRefused(CommandRefused):
    """A review decision that will not be recorded. Never a transient failure.

    A `CommandRefused`, so `execute_with_retry` propagates it on the first attempt — SPEC
    §9.2: "ordinary validation/conflict errors are not transient retries." A client that
    retried one of these would loop, and none of the conditions below becomes true on a
    second try.
    """


# ──────────────────────────────────────────────────────────────────────────────
# The decision, as a value
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class RecordedCheck:
    """One `review_decisions.checks` entry, in SPEC's own fixture shape.

    THE SHAPE IS NOT THIS MODULE'S INVENTION AND MUST NOT BECOME A SECOND ONE.
    `review_decisions.checks` carries no schema beyond `jsonb_array_length(checks) > 0`, and
    `application/publication.py::_checks` is the first and authoritative reader:

        {"check": "no_disqualifying_conflict", "outcome": "pass"}

    from `examples/policy-assessment.json`, which `assessment.CONFLICT_CHECK` also cites.
    That reader REFUSES an unreadable entry rather than guessing — it will not treat one as
    passed (which would grant machine acceptance from data nobody read) nor as failed (which
    would send a storage bug to the review queue mislabelled as a policy finding). So this
    type validates exactly the predicate the reader requires: a non-blank `check` string and
    an `outcome` string. A row this writer stores is therefore always readable, and
    `test_review_integration.py` proves it by running the real publication pass over it.

    (`test_schema_integration.py` uses a different ad-hoc shape in one place. That file is
    exercising the column's CHECK, not the reader's contract; publication's is the shape a
    decision must be written in to mean anything.)

    `outcome` is a STRING, not a boolean. `assessment.CheckRecord` reduces it to
    `passed: bool` because that is all the reducer needs, but collapsing it here would make
    `skipped` and `error` indistinguishable from `fail` in storage — and they are different
    findings about the policy that ran.
    """

    check: str
    outcome: str

    def __post_init__(self) -> None:
        if not isinstance(self.check, str) or not self.check.strip():
            raise DecisionRefused(
                f"a recorded check needs a non-blank name, got {self.check!r}. SPEC §5.4 "
                f"requires machine acceptance to record its checks, and "
                f"`application/publication.py::_checks` refuses an entry with no readable "
                f"`check` name rather than deciding acceptance from malformed data — so a "
                f"row written this way would make every later publication pass fail."
            )
        if not isinstance(self.outcome, str) or not self.outcome.strip():
            raise DecisionRefused(
                f"check {self.check!r} needs a non-blank `outcome` string, got "
                f"{self.outcome!r}. Only the literal {PASS!r} is a pass; anything else is "
                f"the withholding direction. An absent outcome is neither, and the reader "
                f"refuses it."
            )

    @property
    def passed(self) -> bool:
        """Whether this records a PASS. `==` against the one literal the reader accepts."""
        return self.outcome == PASS

    def to_json(self) -> dict[str, str]:
        """The stored entry. Exactly the two keys publication's reader looks for."""
        return {"check": self.check, "outcome": self.outcome}


@dataclass(frozen=True, slots=True)
class DecisionProposal:
    """One decision, before it has an id, a revision or a timestamp.

    A value with no connection and no clock, so every refusal below is reachable from a unit
    test with no database — which matters because these are the refusals that decide whether
    a claim becomes institutional fact.

    `decision_actor_id` IS a field here and that is not a contradiction of SPEC §9.1's "validate
    authenticated identity rather than trusting an arbitrary `actor_id` field". The field that
    rule is about is a field on the COMMAND PAYLOAD, which a submitter controls;
    `CommandEnvelope` accordingly has none and cannot grow one. This value is built BY the
    adapter FROM its authenticated context — for the CLI, the operator the operating system
    authenticated — and `DecisionRun.body` refuses to write unless it matches the `actor_id`
    the boundary was given independently. A mismatch is a refusal, not a preference: without
    the cross-check a receipt could name one principal while the stored decision named
    another, and SPEC §5.4 makes the principal part of what a human acceptance IS.

    There is no `assessment` field and no `recorded_at` field. The first is derived (SPEC
    §5.4) and the second is stamped at write time — a caller-supplied timestamp would make
    the content digest, and therefore `command_id`, move on every retry and destroy the
    idempotence this module is built on.
    """

    assertion_id: str
    decision: DecisionKind
    decision_actor_id: str
    actor_kind: ActorKind
    reason: str
    publication_mode: PublicationMode | None = None
    supersedes_decision_id: str | None = None
    policy_id: str | None = None
    policy_version: str | None = None
    checks: tuple[RecordedCheck, ...] = ()

    def __post_init__(self) -> None:
        for name in ("assertion_id", "decision_actor_id", "reason"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise DecisionRefused(
                    f"{name} is required and must be non-blank, got {value!r}. "
                    f"`a_decision_states_its_reason` is a database CHECK on `reason`, and a "
                    f"decision with no principal or no subject is not a decision."
                )

        # The biconditional, mirroring the CHECK `only_an_accept_grants_a_publication_mode`.
        # Checked here as well as there because the two refusals are not interchangeable: an
        # IntegrityError tells an operator a constraint name, this tells them which half of
        # the biconditional they tripped. The CHECK remains the authority.
        grants = self.decision is DecisionKind.ACCEPT
        if grants and self.publication_mode is None:
            raise DecisionRefused(
                "an accept must name the publication_mode it grants. SPEC §5.2 forbids the "
                "collapse — 'Accepting a hypothesis for exploratory display does not make it "
                "institutional fact' — so there is no default mode to fall back on, and "
                "`only_an_accept_grants_a_publication_mode` refuses the row anyway."
            )
        if not grants and self.publication_mode is not None:
            raise DecisionRefused(
                f"a {self.decision.value!r} decision carries publication_mode="
                f"{self.publication_mode.value!r}, which grants a publication it does not "
                f"make. `review_decisions.publication_mode` is nullable precisely so a "
                f"supersede closing a tenure does not have to stamp an affirmative grant; "
                f"`assessment.DecisionRecord` reads a mode only from accepts."
            )

        # SPEC §5.4 made structural, mirroring `machine_acceptance_needs_policy_and_checks`:
        # "Machine acceptance requires a registered policy-service identity, policy/version,
        # and recorded checks." The database CHECK covers `policy_service` for every decision
        # kind, not only accepts, and so does this.
        #
        # `ActorKind.SEED_IMPORT` is NOT held to this standard here, because neither is the
        # CHECK. `assessment.MACHINE_ACTORS` nonetheless holds it to the machine ATTESTATION
        # standard, so a `seed_import` accept with no passing conflict scan stores and then
        # withholds. That asymmetry is recorded and deferred in `assessment.MACHINE_ACTORS`;
        # widening it here would decide a closed-vocabulary question this command does not own.
        if self.actor_kind is ActorKind.POLICY_SERVICE:
            missing = [
                name
                for name, value in (
                    ("policy_id", self.policy_id),
                    ("policy_version", self.policy_version),
                )
                if not value
            ]
            if not self.checks:
                missing.append("checks")
            if missing:
                raise DecisionRefused(
                    f"a policy_service decision is missing {missing}. SPEC §5.4: 'Machine "
                    f"acceptance requires a registered policy-service identity, "
                    f"policy/version, and recorded checks' — so the privilege cannot be "
                    f"claimed by an actor that merely says it is a policy service, which is "
                    f"§5.4's named attack. The CHECK "
                    f"`machine_acceptance_needs_policy_and_checks` refuses the row too."
                )

        if self.supersedes_decision_id is not None and not self.supersedes_decision_id.strip():
            raise DecisionRefused(
                "supersedes_decision_id is blank. Omit it to record a decision that "
                "supersedes nothing; a blank string names a decision that cannot exist."
            )

    @property
    def checks_json(self) -> str:
        """The `checks` column value. Canonical JSON, in publication's expected shape."""
        return json.dumps(
            [c.to_json() for c in self.checks],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    def canonical_payload(self, *, dataset_id: str) -> dict[str, Any]:
        """The payload both this decision's id and its `command_id` are digests of."""
        return canonical_decision_payload(
            dataset_id=dataset_id,
            assertion_id=self.assertion_id,
            decision=self.decision.value,
            decision_actor_id=self.decision_actor_id,
            actor_kind=self.actor_kind.value,
            reason=self.reason,
            publication_mode=(
                None if self.publication_mode is None else self.publication_mode.value
            ),
            supersedes_decision_id=self.supersedes_decision_id,
            policy_id=self.policy_id,
            policy_version=self.policy_version,
            checks=[c.to_json() for c in self.checks],
        )

    def identifier(self, *, dataset_id: str) -> str:
        """This decision's `review_decisions.id`. Content-derived; see `decision_id`."""
        return decision_id(
            dataset_id=dataset_id,
            assertion_id=self.assertion_id,
            decision=self.decision.value,
            decision_actor_id=self.decision_actor_id,
            actor_kind=self.actor_kind.value,
            reason=self.reason,
            publication_mode=(
                None if self.publication_mode is None else self.publication_mode.value
            ),
            supersedes_decision_id=self.supersedes_decision_id,
            policy_id=self.policy_id,
            policy_version=self.policy_version,
            checks=[c.to_json() for c in self.checks],
        )


@dataclass(frozen=True, slots=True)
class DecisionResult:
    """What one `RECORD_DECISION` body did. The authoritative result is still the receipt.

    `created=False` is the idempotent path and not an error: the decision was already
    recorded, so there is nothing to do and no revision is owed.
    """

    decision_id: str
    created: bool

    @property
    def changed(self) -> bool:
        return self.created


# ──────────────────────────────────────────────────────────────────────────────
# The envelope
# ──────────────────────────────────────────────────────────────────────────────


def envelope(
    proposal: DecisionProposal,
    *,
    dataset_id: str,
    dataset_epoch: str,
    expected_revision: int | None = None,
) -> CommandEnvelope:
    """The command envelope for one decision. `command_id` is DERIVED, never generated.

    A `uuid4()` key would make every re-issue a new command, so the only thing standing
    between a double-clicked accept and two standing decisions would be layer 2 — which
    holds, but by then the body has run, taken the dataset lock and re-read the assertion.
    SPEC §12.3 names the generated-key version as the wrong answer in a neighbouring context
    ("not a newly generated Dagster retry run ID") and the argument is the same one.

    The digest is over the FULL canonical decision payload, INCLUDING `decision_actor_id`.
    That is what keeps two principals recording the same disposition on the same assertion
    two distinct commands rather than one, where the second would replay the first's receipt
    and silently never be recorded.

    The envelope PAYLOAD omits the actor, because `CommandEnvelope` has no actor field and
    must not grow one (SPEC §9.1). Omitting it from the payload costs nothing: the key
    already pins the actor, so two actors can never collide on one key and then be compared
    by payload hash. What the payload hash still buys is SPEC §9.1's 409 — reusing this key
    with different content.

    The `command_id`'s type segment is `command`, which is not an `EntityType`, so
    `identifiers.parse()` refuses it. A command is not an institutional entity and must not
    be resolvable as one — the same property `intake.envelope` and `command_boundary.event_id`
    have, for the same reason.

    `expected_revision` defaults to `None` — "no precondition". SPEC §9.1 calls that "correct
    for an idempotent import and wrong for an operator edit", and a decision is nearer the
    second: a reviewer who read the dataset at revision N and wants to be sure nothing moved
    SHOULD pass it. It is not defaulted to a value because there is no honest default — the
    writer, not this function, knows whether it read anything first.
    """
    payload = proposal.canonical_payload(dataset_id=dataset_id)
    digest = payload_hash(payload)
    return CommandEnvelope(
        command_id=f"urn:catalyst:gov-os:command:decision:{digest}",
        dataset_id=dataset_id,
        dataset_epoch=dataset_epoch,
        kind=CommandKind.RECORD_DECISION,
        payload={key: value for key, value in payload.items() if key != "decision_actor_id"},
        expected_revision=expected_revision,
    )


# ──────────────────────────────────────────────────────────────────────────────
# The command body
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class DecisionRun:
    """One decision, ready to execute, with what it wrote afterwards.

    A handle rather than a bare function for the reason `intake.IntakeRun` is one:
    `CommandBody` is typed `(CommandContext) -> Mutation` and the result has to come back
    somehow. `result` stays `None` on a REPLAY, which is correct — the body did not run, so
    there is nothing to report, and a zero-filled result would be indistinguishable from a
    body that ran and found the row already there.
    """

    proposal: DecisionProposal
    result: DecisionResult | None = field(default=None, init=False)

    def body(self, context: CommandContext) -> Mutation:
        """The command body. Matches `CommandBody` exactly."""
        result, mutation = _apply(context, self.proposal)
        self.result = result
        return mutation


def _apply(context: CommandContext, proposal: DecisionProposal) -> tuple[DecisionResult, Mutation]:
    connection = context.connection
    dataset_id = context.envelope.dataset_id

    # SPEC §9.1's authenticated-identity rule, enforced rather than trusted. See
    # `DecisionProposal`'s docstring: the adapter supplies the same authenticated principal
    # twice, and a divergence means the receipt and the stored decision would name different
    # people. Refused, never reconciled — there is no way to tell which of the two is the
    # real principal, and guessing picks a signature for a decision.
    if context.actor_id != proposal.decision_actor_id:
        raise DecisionRefused(
            f"the boundary was given actor_id {context.actor_id!r} but the decision names "
            f"{proposal.decision_actor_id!r}. SPEC §5.4 makes the principal part of what a "
            f"human acceptance is, so a receipt naming one actor and a stored decision "
            f"naming another is two different records of one event. Pass the same "
            f"authenticated identity to both."
        )

    claim_kind = _claim_kind_of(connection, dataset_id=dataset_id, proposal=proposal)

    # SPEC §5.2's policy gate, on the assertion's STORED claim kind. An inadmissible mode
    # RAISES — `publishability.PublishabilityRefused` propagates untouched, because it is
    # neither retryable nor this module's to translate, and a weaker mode written in its
    # place "would hide a policy bug behind a working-looking publication".
    if proposal.publication_mode is not None:
        publishability.require_admissible(claim_kind, proposal.publication_mode)

    identifier = proposal.identifier(dataset_id=dataset_id)

    # IDEMPOTENCE LAYER 2, and it is a SELECT rather than an `ON CONFLICT DO NOTHING`
    # because the two are not equivalent here: the row already existing means this decision
    # is already recorded, which has to be reported as `created=False` so the boundary
    # allocates no revision. A silent upsert would also be an UPDATE on an append-only
    # table, which the trigger refuses.
    #
    # Race-free under the dataset lock `execute()` already holds — SPEC §9.2 serialises
    # authoritative writes per dataset, so no second writer can insert between this read and
    # the write below.
    existing = connection.execute(
        text("SELECT 1 FROM review_decisions WHERE id = :id"), {"id": identifier}
    ).one_or_none()
    if existing is not None:
        return DecisionResult(decision_id=identifier, created=False), Mutation(state_changed=False)

    if proposal.supersedes_decision_id is not None:
        _require_superseded_decision(connection, dataset_id=dataset_id, proposal=proposal)

    _refuse_a_contradictory_standing_set(
        connection, dataset_id=dataset_id, proposal=proposal, identifier=identifier
    )

    connection.execute(
        text(
            # Columns named explicitly, and the list is the whole of what a decision may
            # say. There is no `assessment` column to name (SPEC §5.4 — a test pins its
            # absence), so no payload can smuggle one in through this statement.
            "INSERT INTO review_decisions (id, dataset_id, assertion_id, decision,"
            " decision_actor_id, actor_kind, reason, recorded_at, revision,"
            " supersedes_decision_id, policy_id, policy_version, checks, publication_mode)"
            " VALUES (:id, :dataset_id, :assertion, :decision, :actor, :actor_kind, :reason,"
            " now(), :revision, :supersedes, :policy_id, :policy_version,"
            " CAST(:checks AS jsonb), :mode)"
        ),
        {
            "id": identifier,
            "dataset_id": dataset_id,
            "assertion": proposal.assertion_id,
            "decision": proposal.decision.value,
            # From the authenticated context, cross-checked against the proposal above.
            "actor": context.actor_id,
            "actor_kind": proposal.actor_kind.value,
            "reason": proposal.reason,
            "revision": context.current_revision + 1,
            "supersedes": proposal.supersedes_decision_id,
            "policy_id": proposal.policy_id,
            "policy_version": proposal.policy_version,
            "checks": proposal.checks_json,
            "mode": None if proposal.publication_mode is None else proposal.publication_mode.value,
        },
    )

    result = DecisionResult(decision_id=identifier, created=True)
    return result, Mutation(
        state_changed=result.changed,
        # No events. ADR-0014 makes the R4 publication diff the only writer of
        # `domain_events` — "never hand-emitted" — and SPEC §9.4's
        # `spine.assertion.assessed.v1` is a declared gap (gov_os-9jj), not a type to
        # invent here. The events an accept causes are the diff's, and the boundary emits
        # them from the publication outcome.
        events=(),
    )


# `recorded_at` is `now()`, stamped by the DATABASE inside the command transaction, so every
# decision appended by one command shares it and no caller can supply one. A caller-supplied
# timestamp would enter the content digest (or be deliberately excluded from it and then
# differ between two "identical" records), and either way idempotence would break. It is
# never read as an ordering: `assessment.AmbiguousDecisionSet` records that there is no total
# order over these rows and the supersession DAG is the only reversal mechanism.


def _claim_kind_of(
    connection: Connection, *, dataset_id: str, proposal: DecisionProposal
) -> ClaimKind:
    """The assertion's stored `claim_kind`, and the proof it is in THIS dataset.

    The dataset check is not belt-and-braces: `review_decisions.assertion_id` is a plain
    foreign key onto `assertions.id` alone, so the database will happily accept a decision in
    dataset `demo` on an assertion in dataset `federal` — and `application/publication.py`
    reads decisions `WHERE d.dataset_id = :dataset_id`, so such a decision would be invisible
    to the publication pass of BOTH datasets. SPEC §17.3's isolation row forbids mixing them.
    `uq_assertions_dataset_id` exists so this check is an index lookup.

    The CLAIM KIND is read from storage rather than taken from the caller for the same reason
    `publication_mode` is not the submitter's: SPEC §5.2's gate is only a gate if it runs
    against what the assertion actually is.
    """
    row = connection.execute(
        text("SELECT dataset_id, claim_kind FROM assertions WHERE id = :id"),
        {"id": proposal.assertion_id},
    ).one_or_none()
    if row is None:
        raise DecisionRefused(
            f"no assertion {proposal.assertion_id!r} exists. A decision is ABOUT a claim; "
            f"recording one against nothing would create a review record that no "
            f"assessment can ever read."
        )
    stored_dataset, stored_kind = row
    if str(stored_dataset) != dataset_id:
        raise DecisionRefused(
            f"assertion {proposal.assertion_id!r} is in dataset {str(stored_dataset)!r} but "
            f"this command is for {dataset_id!r}. SPEC §17.3 keeps datasets isolated, and "
            f"the publication pass reads decisions by dataset — so a cross-dataset decision "
            f"would be stored and then read by neither."
        )
    try:
        return ClaimKind(stored_kind)
    except ValueError as exc:
        raise DecisionRefused(
            f"assertion {proposal.assertion_id!r} stores claim_kind {stored_kind!r}, which "
            f"is not a ClaimKind member. The vocabulary is CLOSED (domain/enums.py) and "
            f"`ck_assertions_claim_kind_enum` enforces it, so this row should not exist; "
            f"refused rather than defaulted, because every default here is a publishability "
            f"decision made by accident."
        ) from exc


def _require_superseded_decision(
    connection: Connection, *, dataset_id: str, proposal: DecisionProposal
) -> None:
    """The superseded decision must exist, on this assertion, in this dataset.

    `fk_review_decisions_supersedes_same_assertion` already covers existence AND the
    same-assertion requirement — the foreign key was widened to `(id, assertion_id)` for
    exactly that, after a decision on assertion A could supersede one on assertion B and B's
    reduction would never see the override.

    What the foreign key does NOT cover is the DATASET, for the same reason
    `_claim_kind_of` has to check it. And the reachability of this refusal is not
    theoretical for the other two either: `_refuse_a_contradictory_standing_set` below reads
    the standing set BEFORE the insert, and a `supersedes_decision_id` naming a row that does
    not exist would leave the decision it claims to override still standing in that
    computation — so the coherence gate would be evaluated against a set that the insert then
    fails to produce. Checking first makes the gate's input the real one.
    """
    row = connection.execute(
        text("SELECT dataset_id, assertion_id FROM review_decisions WHERE id = :id"),
        {"id": proposal.supersedes_decision_id},
    ).one_or_none()
    if row is None:
        raise DecisionRefused(
            f"supersedes_decision_id {proposal.supersedes_decision_id!r} names no recorded "
            f"decision. A supersession is an edge in a DAG, and an edge to nothing reverses "
            f"nothing — the earlier decision it was meant to override would keep standing."
        )
    stored_dataset, stored_assertion = row
    if str(stored_dataset) != dataset_id or str(stored_assertion) != proposal.assertion_id:
        raise DecisionRefused(
            f"supersedes_decision_id {proposal.supersedes_decision_id!r} is a decision on "
            f"assertion {str(stored_assertion)!r} in dataset {str(stored_dataset)!r}; this "
            f"decision is on {proposal.assertion_id!r} in {dataset_id!r}. A decision may "
            f"only supersede one on the SAME assertion "
            f"(`fk_review_decisions_supersedes_same_assertion`) — otherwise the reduction, "
            f"which queries by assertion_id, never sees the override and a reversed decision "
            f"keeps standing."
        )


_STANDING = """
SELECT id, decision, publication_mode, supersedes_decision_id
  FROM review_decisions
 WHERE dataset_id = :dataset_id AND assertion_id = :assertion_id
 ORDER BY id
"""


def _refuse_a_contradictory_standing_set(
    connection: Connection,
    *,
    dataset_id: str,
    proposal: DecisionProposal,
    identifier: str,
) -> None:
    """Refuse a decision that would leave two standing decisions contradicting.

    `assessment.reduce` raises `AmbiguousDecisionSet` for a standing accept beside a standing
    reject, retract or supersede, and for two different standing non-accept kinds. It refuses
    rather than resolving because SPEC §5.5 forbids "an arbitrary score as an undocumented
    conflict resolution rule" and because there is no total order over `review_decisions` to
    tiebreak by. This function relays that refusal to the writer, at the one moment the
    writer can fix it — by naming the decision it supersedes.

    IT DOES NOT CHOOSE A WINNER AND IT DOES NOT MUTATE ANYTHING. The refusal happens before
    the `INSERT`, so the standing set is left exactly as it was.

    ONE MODE IS ENOUGH, and that is a claim about `reduce`'s structure rather than a
    shortcut. `reduce` computes the standing set, derives its KINDS, and calls
    `_refuse_if_ambiguous(kinds)` as its first act — before any mode is consulted, before
    any check is read and before the conflict table matters. Ambiguity is therefore a
    function of the standing kinds alone, and asking at a second mode could only produce the
    same answer. The mode passed is `institutional` because it is the mode P0's read surface
    serves; nothing here depends on which it is.

    FOR THE SAME REASON `checks` IS NOT READ BACK. The read below selects four columns, and
    `DecisionRecord.checks` is left empty for the existing rows — not because checks do not
    matter, but because they cannot change THIS answer: they are consulted only after
    `_refuse_if_ambiguous` has already returned. Parsing them here would be a second
    implementation of `application/publication.py::_checks`, which is the one shape-imposing
    reader, and the two would drift the moment either was edited. Everything that DOES affect
    ambiguity — the kind and the supersession edge — is read faithfully.
    """
    records: list[DecisionRecord] = [
        DecisionRecord(
            decision_id=str(row.id),
            kind=DecisionKind(row.decision),
            # Any actor: `_refuse_if_ambiguous` does not read it, and the attestation gate it
            # would feed runs strictly later. `HUMAN` rather than a machine kind so this
            # cannot be mistaken for an attestation decision made here.
            actor_kind=ActorKind.HUMAN,
            publication_mode=(
                None if row.publication_mode is None else PublicationMode(row.publication_mode)
            ),
            supersedes_decision_id=row.supersedes_decision_id,
        )
        for row in connection.execute(
            text(_STANDING), {"dataset_id": dataset_id, "assertion_id": proposal.assertion_id}
        )
    ]
    records.append(
        DecisionRecord(
            decision_id=identifier,
            kind=proposal.decision,
            actor_kind=proposal.actor_kind,
            publication_mode=proposal.publication_mode,
            supersedes_decision_id=proposal.supersedes_decision_id,
        )
    )

    try:
        reduce(ReadSet(decisions=tuple(records)), PublicationMode.INSTITUTIONAL)
    except AmbiguousDecisionSet as exc:
        raise DecisionRefused(
            f"recording this decision would leave the standing set contradictory: {exc} "
            f"Nothing was written. Either supersede the decision you are overriding — pass "
            f"its id as supersedes_decision_id — or leave it standing; this writer will not "
            f"choose between them, and `domain/publication.plan` would open an "
            f"`ambiguous_decisions` finding and publish nothing for this assertion."
        ) from exc


def parse_checks(entries: Iterable[str]) -> tuple[RecordedCheck, ...]:
    """`name=outcome` strings into `RecordedCheck`s. For a CLI or a config file.

    Refuses a malformed entry rather than guessing an outcome. Defaulting a missing `=` to
    `pass` would let `--check no_disqualifying_conflict` — a plausible typo — attest a scan
    nobody ran, which is SPEC §5.4's named attack reached by a shell quoting error.
    """
    parsed: list[RecordedCheck] = []
    for entry in entries:
        name, separator, outcome = entry.partition("=")
        if not separator:
            raise DecisionRefused(
                f"check {entry!r} has no `=`. Write `name=outcome`, e.g. "
                f"`no_disqualifying_conflict={PASS}`. An outcome is never assumed: "
                f"defaulting to {PASS!r} would record an attestation that nothing produced."
            )
        parsed.append(RecordedCheck(check=name.strip(), outcome=outcome.strip()))
    return tuple(parsed)
