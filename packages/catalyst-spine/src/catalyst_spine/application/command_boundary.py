"""THE one command boundary — SPEC §9.1-§9.4, POSTGRES_PROJECTION.md §3.

    "Seed import, manual editing, fixture replay, later Dagster ingestion, and MCP
    tools call the same typed application services. No adapter writes canonical
    PostgreSQL tables directly and no submitter writes Neo4j edges." — SPEC §9.1

Everything that changes authoritative state goes through `execute()`. A command body
appends its own domain rows and returns a `Mutation` describing what changed; the
boundary owns the parts that must be identical for every writer — the dataset lock,
the idempotency decision, SPEC §9.2 step 4's publication pass, revision allocation, the
outbox, and the receipt.

PUBLICATION IS A STEP HERE, NOT A BODY'S RESPONSIBILITY. SPEC §9.2 step 4 — "apply the
relevant versioned state reducers and publication rules" — is listed between appending
domain rows and allocating a revision, and `PublicationStep` is that slot. If a body had
to call it, the body that forgot would append an accepted assertion that silently never
published; `state_changed` is therefore the OR of what the body changed and what the
publication diff changed, because either is an authoritative mutation.

WHAT IS FORBIDDEN INSIDE THE TRANSACTION, from SPEC §9.2:

    "There is no Neo4j write, HTTP fetch, LLM call, file write, or notification
    delivery inside this transaction. Prepare external evidence/interpretation before
    issuing the command."

Enforced three ways, because a comment is not enforcement:
  1. an import-linter contract forbids `catalyst_spine.application` from importing
     `neo4j`, `httpx` or `urllib.request` at all (pyproject.toml);
  2. a runtime tripwire test patches the drivers and a file-write path, runs a real
     command against a real database, and asserts none of them fire;
  3. nothing here accepts a driver, client or path argument, so a body has nothing to
     reach for.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from catalyst_spine.application.publication import PublicationOutcome, publish
from catalyst_spine.domain.commands import (
    CommandConflict,
    CommandEnvelope,
    Disposition,
    EpochMismatch,
    Receipt,
    RevisionPrecondition,
    decide,
    next_revision,
)
from catalyst_spine.domain.enums import CommitState

#: SQLSTATEs that mean "try the same command again". SPEC §9.2: "Retry
#: serialization/deadlock failures with the same command identity; **ordinary
#: validation/conflict errors are not transient retries**." The distinction matters in
#: both directions — retrying a validation error loops forever, and failing to retry a
#: serialization error turns ordinary contention into a user-visible failure.
RETRYABLE_SQLSTATES = frozenset(
    {
        "40001",  # serialization_failure
        "40P01",  # deadlock_detected
    }
)

#: CloudEvents `source` for everything the spine emits (SPEC §9.4).
EVENT_SOURCE = "urn:catalyst:gov-os:spine"


@dataclass(frozen=True, slots=True)
class DomainEventDraft:
    """An event a command body wants emitted, before the boundary assigns its position.

    The body does not choose `revision` or `event_index` — those are allocated under the
    dataset lock, because SPEC §9.4 makes `(dataset_epoch, revision, event_index)` the
    feed's ordering contract and a body cannot know its own position before the lock is
    held.
    """

    event_type: str
    data: Mapping[str, Any] = field(default_factory=dict)
    subject: str | None = None


@dataclass(frozen=True, slots=True)
class Mutation:
    """What a command body changed. The boundary reads `state_changed` and nothing else
    to decide whether a revision is allocated.

    `state_changed=False` is the idempotent path and it is not an error: an import that
    finds every row already present has done its job. POSTGRES_PROJECTION.md §3: such a
    replay "must not create duplicate domain facts/events or an unnecessary
    authoritative revision."
    """

    state_changed: bool
    entity_ids: tuple[str, ...] = ()
    publication_ids: tuple[str, ...] = ()
    events: tuple[DomainEventDraft, ...] = ()

    def __post_init__(self) -> None:
        if self.events and not self.state_changed:
            raise ValueError(
                "a no-op emitted events. SPEC §9.4 puts 'ordered outbox records for "
                "ACTUAL semantic changes' in the feed, and the public feed is "
                "consumed — an event for a change that did not happen is a false "
                "notification that no downstream consumer can distinguish from a real "
                "one."
            )


@dataclass(frozen=True, slots=True)
class CommandContext:
    """What a command body is given. Deliberately narrow.

    There is no Neo4j driver, no HTTP client and no filesystem path here, so SPEC
    §9.2's prohibitions are not something a body has to remember — it has nothing to
    reach for. `current_revision` is the value read UNDER the lock, so a body that
    needs to stamp a row with the revision it is about to create uses
    `current_revision + 1` rather than re-reading.
    """

    connection: Connection
    envelope: CommandEnvelope
    actor_id: str
    current_revision: int


CommandBody = Callable[[CommandContext], Mutation]


class PublicationStep(Protocol):
    """SPEC §9.2 STEP 4, as a seam: "apply the relevant versioned state reducers and
    publication rules" between the command body and revision allocation.

    A STEP RATHER THAN A BODY'S RESPONSIBILITY, and that is the whole point. SPEC §9.1
    requires seed import, manual editing, fixture replay, ingestion and tool-driven
    writes to call the same typed service; if publication were something a body did,
    every one of those writers would have to remember it, and the one that forgot would
    append an accepted assertion that silently never published. The boundary owns it for
    the same reason it owns the revision counter.

    ORDERED AFTER THE BODY, BEFORE ALLOCATION, and both halves matter:

    - after, because step 4's inputs include the rows step 3 appended. The step runs on
      the SAME connection inside the SAME uncommitted transaction, which ADR-0009's
      Objection 2 settles as the only correct arrangement — "derivation is in-process, on
      the same connection", because a subprocess cannot see uncommitted rows and forking
      one while holding `SELECT … FOR UPDATE` converts a hang into a held lock on the
      most critical path in the system;
    - before, because whether a revision is owed is a fact about what was ACTUALLY
      changed, and a publication pass is as capable of changing authoritative state as a
      body is. A body that appends a decision changes nothing publishable by itself; the
      publication it triggers is the authoritative mutation.

    A `Protocol` rather than a `Callable` alias so the keyword arguments are part of the
    type: a stub that took them positionally would type-check and then be called wrongly.
    """

    def __call__(
        self, connection: Connection, *, dataset_id: str, revision: int
    ) -> PublicationOutcome: ...


@dataclass(frozen=True, slots=True)
class CommandOutcome:
    receipt: Receipt
    #: True when the receipt came from storage rather than from this execution. The API
    #: layer reports the same 200 either way — SPEC §9.1 requires a replay to return
    #: "the original committed receipt", not a different status.
    replayed: bool


def is_retryable(exc: BaseException) -> bool:
    """Whether this failure means "run the same command again".

    Checked by SQLSTATE rather than by exception class, because psycopg maps several
    distinct conditions onto the same Python type and only two of them are transient.
    """
    if not isinstance(exc, DBAPIError):
        return False
    sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return sqlstate in RETRYABLE_SQLSTATES


def event_id(dataset_id: str, dataset_epoch: str, revision: int, index: int) -> str:
    """A deterministic event id, derived from the FULL feed position.

    Derived rather than generated, so a retry reaching the same position produces the
    same id and the UNIQUE constraint on
    `(dataset_id, dataset_epoch, revision, event_index)` catches a double-write instead
    of silently accepting two rows with different random ids at one position.

    `dataset_id` IS PART OF THE KEY, and omitting it was a real bug caught by an
    integration test. `domain_events.event_id` is the PRIMARY KEY — globally unique —
    while the positional constraint is unique per DATASET. An id derived from
    `(epoch, revision, index)` alone therefore collides the moment two datasets in one
    database share an epoch, which POSTGRES_PROJECTION.md §2 explicitly anticipates:
    "P0 uses one dataset per deployment... **Use consistent dataset references even
    though the immediate deployment is single-dataset**." The derived id has to be as
    specific as the constraint it is meant to agree with.

    Eight segments, so `identifiers.parse()` REFUSES it — an event is not an entity and
    must not be resolvable as one. A test asserts that refusal.
    """
    return f"urn:catalyst:gov-os:event:{dataset_id}:{dataset_epoch}:{revision}:{index}"


def execute(
    connection: Connection,
    envelope: CommandEnvelope,
    *,
    actor_id: str,
    body: CommandBody,
    publication: PublicationStep = publish,
) -> CommandOutcome:
    """Apply one command inside the caller's transaction. POSTGRES_PROJECTION.md §3.

    The caller owns the transaction so that a composite operation — a seed import that
    is one command — commits or rolls back as a unit. `execute_with_retry` is the
    wrapper that owns one.

    Step order is the spec's, and three of the steps are ordered rather than merely
    present:

    - the receipt is consulted BEFORE `expected_revision` (SPEC §9.1), so a retry that
      arrives after another writer advanced the dataset replays instead of reporting a
      conflict for a command that already committed;
    - publication runs AFTER the body and BEFORE allocation (SPEC §9.2 step 4). See
      `PublicationStep`;
    - the revision is allocated AFTER both ran (SPEC §9.2 step 5), because whether a
      revision is owed is a fact about what was ACTUALLY changed, by either of them.

    `publication` is a parameter with a real default rather than an optional extra. The
    default is the live R1 pass, so a writer gets publication by calling `execute` and
    cannot forget it; the parameter exists so a test can substitute a stub and assert the
    boundary's own arithmetic — `state_changed` is the OR of the two, and a test whose
    only publication step is the real one cannot tell that OR from "the body decides".
    """
    locked = connection.execute(
        text(
            # SPEC §9.2: "P0 serializes authoritative writes per dataset using
            # SELECT ... FOR UPDATE on dataset_state." This is the primitive the whole
            # protocol rests on: the revision counter lives in this row, so holding it
            # is what makes "allocate the next revision" safe without a sequence that
            # hands out numbers before commit.
            "SELECT dataset_epoch, revision, desired_projection_revision"
            " FROM dataset_state WHERE dataset_id = :dataset_id FOR UPDATE"
        ),
        {"dataset_id": envelope.dataset_id},
    ).one_or_none()
    if locked is None:
        raise EpochMismatch(
            f"dataset {envelope.dataset_id!r} is not initialised. A dataset_state row is "
            f"created by `spine migrate postgres`; a command cannot create one, because "
            f"minting an epoch is what makes a database a NEW lineage."
        )

    stored_epoch, current_revision, _ = locked
    if str(stored_epoch) != envelope.dataset_epoch:
        raise EpochMismatch(
            f"command names epoch {envelope.dataset_epoch} but the database is "
            f"{stored_epoch}. The database was reset or restored, so revision numbers "
            f"from the two lineages are not comparable (POSTGRES_PROJECTION.md §2) and "
            f"this command's preconditions mean nothing here."
        )

    stored = connection.execute(
        text(
            "SELECT payload_hash, response FROM command_receipts"
            " WHERE dataset_id = :dataset_id AND dataset_epoch = :epoch"
            " AND command_id = :command_id"
        ),
        {
            "dataset_id": envelope.dataset_id,
            "epoch": envelope.dataset_epoch,
            "command_id": envelope.command_id,
        },
    ).one_or_none()

    stored_hash: str | None = stored[0] if stored is not None else None
    stored_response: Mapping[str, Any] | None = stored[1] if stored is not None else None

    disposition = decide(stored_hash, envelope)
    if disposition is Disposition.REPLAY:
        # The ORIGINAL body, rebuilt from storage — not recomputed. SPEC §9.3: "do not
        # recompute a different response because graph lag changed."
        assert stored_response is not None  # decide() returns REPLAY only with a receipt
        return CommandOutcome(receipt=Receipt.from_json(stored_response), replayed=True)
    if disposition is Disposition.CONFLICT:
        raise CommandConflict(
            f"command_id {envelope.command_id!r} was already used with a different "
            f"payload. Reusing a key with changed content is a 409 (SPEC §9.1) — issue "
            f"a new command_id for different content."
        )

    # Only now, on the PROCEED path, is the precondition consulted.
    if envelope.expected_revision is not None and envelope.expected_revision != current_revision:
        raise RevisionPrecondition(
            f"expected_revision {envelope.expected_revision} but the dataset is at "
            f"{current_revision}. This is the POSTGRESQL revision, not the graph's "
            f"(SPEC §9.1) — re-read, re-decide, and submit a new command."
        )

    mutation = body(
        CommandContext(
            connection=connection,
            envelope=envelope,
            actor_id=actor_id,
            current_revision=current_revision,
        )
    )

    # ── SPEC §9.2 STEP 4, between the body and allocation. See `PublicationStep`. ──
    #
    # `current_revision + 1` is the revision this command WOULD allocate, and stamping it
    # before the decision is safe because publication writes nothing unless it changed
    # something — so no row can carry a revision the boundary then declines to allocate.
    # `CommandContext` documents the same convention for a body.
    published = publication(
        connection, dataset_id=envelope.dataset_id, revision=current_revision + 1
    )

    # THE OR, and it is the load-bearing line. A command body that appends a review
    # decision changes nothing publishable by itself and honestly reports
    # `state_changed=False`; the publication it triggers IS the authoritative mutation.
    # Reading only the body's flag would commit a published fact with no revision, no
    # event and a `no_op` receipt — a change that happened and that nothing announced.
    state_changed = mutation.state_changed or published.state_changed

    # The body's events first, then the diff's. The body describes what a writer did; the
    # R4 diff describes what the dataset now says, which is downstream of it. Within the
    # publication slice the order is the diff's own (`fact_id`), so `event_index` is a
    # deterministic function of the dataset rather than of a dict's iteration order.
    drafts = mutation.events + _publication_events(published)

    revision = next_revision(current_revision, state_changed=state_changed)
    event_ids: list[str] = []

    if state_changed:
        for index, draft in enumerate(drafts):
            identifier = event_id(envelope.dataset_id, envelope.dataset_epoch, revision, index)
            connection.execute(
                text(
                    "INSERT INTO domain_events (event_id, dataset_id, dataset_epoch,"
                    " revision, event_index, event_type, envelope)"
                    " VALUES (:event_id, :dataset_id, :epoch, :revision, :index,"
                    " :event_type, CAST(:envelope AS jsonb))"
                ),
                {
                    "event_id": identifier,
                    "dataset_id": envelope.dataset_id,
                    "epoch": envelope.dataset_epoch,
                    "revision": revision,
                    "index": index,
                    "event_type": draft.event_type,
                    "envelope": _cloudevent(identifier, draft, envelope, revision),
                },
            )
            event_ids.append(identifier)

        connection.execute(
            text(
                # `desired_projection_revision` is set in the SAME statement. SPEC §9.4:
                # "The projection target is also durable in
                # dataset_state.desired_projection_revision; polling is sufficient for
                # P0." Setting it separately would leave a window where a committed
                # change was not yet wanted in the graph, and the projector would read
                # that as "nothing to do".
                "UPDATE dataset_state"
                " SET revision = :revision,"
                "     desired_projection_revision = :revision,"
                "     updated_at = now()"
                " WHERE dataset_id = :dataset_id"
            ),
            {"revision": revision, "dataset_id": envelope.dataset_id},
        )

    receipt = Receipt(
        command_id=envelope.command_id,
        dataset_id=envelope.dataset_id,
        dataset_epoch=envelope.dataset_epoch,
        commit_state=CommitState.COMMITTED if state_changed else CommitState.NO_OP,
        committed_revision=revision if state_changed else None,
        entity_ids=mutation.entity_ids,
        # SPEC §9.3's receipt carries `publication_ids`, and a caller that published a
        # fact needs to be able to cite it. The body's own list is kept ahead of the
        # diff's rather than merged into a set, so a body that names a publication it
        # wrote directly still appears first.
        publication_ids=mutation.publication_ids + published.publication_ids,
        event_ids=tuple(event_ids),
    )

    connection.execute(
        text(
            "INSERT INTO command_receipts (dataset_id, dataset_epoch, command_id,"
            " payload_hash, actor_id, commit_state, committed_revision, response)"
            " VALUES (:dataset_id, :epoch, :command_id, :payload_hash, :actor_id,"
            " :commit_state, :committed_revision, CAST(:response AS jsonb))"
        ),
        {
            "dataset_id": envelope.dataset_id,
            "epoch": envelope.dataset_epoch,
            "command_id": envelope.command_id,
            "payload_hash": envelope.payload_hash,
            # SPEC §9.1: "Validate authenticated identity rather than trusting an
            # arbitrary actor_id field." This value comes from the authenticated
            # context, never from the payload — CommandEnvelope has no actor field.
            "actor_id": actor_id,
            "commit_state": receipt.commit_state.value,
            "committed_revision": receipt.committed_revision,
            "response": _json(receipt.to_json()),
        },
    )
    return CommandOutcome(receipt=receipt, replayed=False)


def _publication_events(outcome: PublicationOutcome) -> tuple[DomainEventDraft, ...]:
    """The R4 published-facts slice, as drafts. ADR-0014: the diff is the ONLY writer.

    "Writers: **the R4 diff only** — never hand-emitted." Converting here rather than in
    `application/publication.py` keeps the event vocabulary and the CloudEvents envelope
    in one module and leaves the publication pass with no dependency on the boundary.

    A change at a predicate no SPEC §9.4 type names is SKIPPED, and that skip is
    `PublicationOutcome.unannounced`'s whole reason for existing — the alternative was
    inventing an event type, which ADR-0014 Decision 5 forbids in those words. It is a
    declared gap (gov_os-9jj), not silence: the predicate is counted and reported, and
    `EVENT_TYPE_BY_PREDICATE` is asserted total over `Predicate` so a new predicate fails
    a test rather than quietly joining the unannounced set.

    `subject` is the `fact_id`. CloudEvents' `subject` names "the subject of the event in
    the context of the event producer", and what changed is the published PROPOSITION —
    not the person, who may be the subject of twenty unaffected facts.
    """
    return tuple(
        DomainEventDraft(event_type=change.event_type, data=change.data, subject=change.fact_id)
        for change in outcome.changes
        if change.event_type is not None
    )


def execute_with_retry(
    engine: Any,
    envelope: CommandEnvelope,
    *,
    actor_id: str,
    body: CommandBody,
    publication: PublicationStep = publish,
    attempts: int = 3,
) -> CommandOutcome:
    """Own the transaction, and retry ONLY serialization and deadlock failures.

    "Retry serialization/deadlock failures with the same command identity" — SPEC §9.2.
    The same identity is what makes the retry safe: whichever attempt commits writes
    the receipt, and any later attempt finds it and replays.

    A `CommandRefused` is never retried. It propagates on the first attempt, because a
    validation error or a 409 does not become true on the second try and a client stuck
    retrying one is in a loop.
    """
    last: BaseException | None = None
    for attempt in range(attempts):
        try:
            with engine.begin() as connection:
                return execute(
                    connection,
                    envelope,
                    actor_id=actor_id,
                    body=body,
                    publication=publication,
                )
        except Exception as exc:  # noqa: BLE001 - re-raised unless provably transient
            if not is_retryable(exc) or attempt == attempts - 1:
                raise
            last = exc
    raise AssertionError(f"unreachable: retry loop exhausted without raising ({last!r})")


def _json(value: Mapping[str, Any] | Sequence[Any]) -> str:
    import json

    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _cloudevent(
    identifier: str,
    draft: DomainEventDraft,
    envelope: CommandEnvelope,
    revision: int,
) -> str:
    """A CloudEvents 1.0 envelope. SPEC §9.4: "Use a CloudEvents-compatible envelope."

    `time` is informational; `domain_events.created_at` is the authoritative timestamp
    and is stamped by the database, so every event in one transaction shares it. The
    feed's ORDER comes from `(dataset_epoch, revision, event_index)`, never from a
    timestamp — SPEC §9.4 orders the public feed by exactly those three, and two events
    in one transaction can share a clock reading.
    """
    return _json(
        {
            "specversion": "1.0",
            "id": identifier,
            "source": EVENT_SOURCE,
            "type": draft.event_type,
            "time": datetime.now(UTC).isoformat(),
            "datacontenttype": "application/json",
            "subject": draft.subject,
            "data": dict(draft.data),
            # Not CloudEvents core: the position this event occupies in the feed, so a
            # consumer that reads an envelope in isolation can still order it.
            "catalystdataset": envelope.dataset_id,
            "catalystepoch": envelope.dataset_epoch,
            "catalystrevision": revision,
        }
    )
