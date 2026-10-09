"""The one command boundary, against a real PostgreSQL. SPEC §9.1-§9.4.

Marked `integration`. The pure idempotency rules are unit-tested in `test_commands.py`;
what needs a database is everything that depends on the LOCK and the ORDER of steps —
and those are the parts whose failure duplicates institutional facts instead of raising.

The two tests worth reading first:

- `test_a_replay_returns_the_byte_identical_receipt` — SPEC §9.3's stability guarantee,
  asserted on the bytes rather than on a field-by-field comparison.
- `test_a_replay_outranks_a_stale_revision_precondition` — SPEC §9.1's ORDERING clause.
  It is the one rule in this file that a correct-looking implementation gets wrong, and
  getting it wrong makes a client re-submit committed work under a fresh key.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from catalyst_spine.application.command_boundary import (
    CommandContext,
    DomainEventDraft,
    Mutation,
    event_id,
    execute,
    execute_with_retry,
)
from catalyst_spine.domain.commands import (
    CommandConflict,
    CommandEnvelope,
    CommandKind,
    EpochMismatch,
    RevisionPrecondition,
)
from catalyst_spine.domain.enums import CommitState

from .conftest import seed_rules

pytestmark = pytest.mark.integration

DATASET = "test"
EPOCH = "00000000-0000-4000-8000-000000000001"


@pytest.fixture(autouse=True)
def _registered_rules(db: Connection) -> None:
    """Register the packaged rule artifacts before anything in this module publishes.

    REQUIRED, not convenience. `derivations.rule_id`/`rule_version` are a composite foreign
    key onto `rule_registry` (ADR-0009), and `publication._certify_rule` refuses to write the
    SPEC §5.5 support ledger under a rule that is unregistered, edited since registration, or
    inactive. `spine migrate postgres` does this for a real database; this is the same
    function, so a break in the bootstrap breaks these tests rather than hiding behind a
    hand-written INSERT.
    """
    seed_rules(db)


ACTOR = "urn:catalyst:gov-os:actor:test-operator"


def _envelope(command_id: str, **overrides: Any) -> CommandEnvelope:
    base: dict[str, Any] = {
        "command_id": command_id,
        "dataset_id": DATASET,
        "dataset_epoch": EPOCH,
        "kind": CommandKind.RECORD_ASSERTION,
        "payload": {"note": "a payload"},
    }
    return CommandEnvelope(**{**base, **overrides})


def _mutating(events: int = 1) -> Any:
    """A body that claims a state change and emits `events` events.

    It writes no domain rows: this file is about the BOUNDARY's behaviour — the lock,
    the revision, the outbox, the receipt — and a body that also wrote entities would
    make a failure ambiguous between the two.
    """

    def body(ctx: CommandContext) -> Mutation:
        return Mutation(
            state_changed=True,
            entity_ids=("urn:catalyst:gov-os:organization:us-federal:example",),
            events=tuple(
                DomainEventDraft(
                    event_type="spine.seed.applied.v1",
                    data={"index": index, "revision": ctx.current_revision + 1},
                    subject="urn:catalyst:gov-os:organization:us-federal:example",
                )
                for index in range(events)
            ),
        )

    return body


def _noop() -> Any:
    """A body that finds everything already present. The idempotent path."""

    def body(ctx: CommandContext) -> Mutation:  # noqa: ARG001
        return Mutation(state_changed=False)

    return body


def _ctid(db: Connection) -> str:
    """The dataset_state row's physical tuple location.

    Changes on ANY update, including one writing identical values, because MVCC creates a
    new row version rather than editing in place. That is what makes "the row was not
    written" observable inside a single transaction, where `updated_at` cannot be.
    """
    return str(
        db.execute(
            text("SELECT ctid FROM dataset_state WHERE dataset_id = :d"), {"d": DATASET}
        ).scalar_one()
    )


def _revision(db: Connection) -> int:
    return int(
        db.execute(
            text("SELECT revision FROM dataset_state WHERE dataset_id = :d"), {"d": DATASET}
        ).scalar_one()
    )


# ──────────────────────────────────────────────────────────────────────────────
# The committed path
# ──────────────────────────────────────────────────────────────────────────────


def test_a_mutation_allocates_one_revision_and_writes_a_receipt(db: Connection) -> None:
    outcome = execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())

    assert outcome.replayed is False
    assert outcome.receipt.commit_state is CommitState.COMMITTED
    assert outcome.receipt.committed_revision == 1
    assert _revision(db) == 1

    stored = db.execute(
        text("SELECT actor_id, payload_hash, commit_state FROM command_receipts")
    ).one()
    assert stored[0] == ACTOR
    assert stored[1] == _envelope("c1").payload_hash
    assert stored[2] == "committed"


def test_the_actor_comes_from_the_caller_not_the_payload(db: Connection) -> None:
    """SPEC §9.1: "Validate authenticated identity rather than trusting an arbitrary
    `actor_id` field."

    A payload claiming to be someone else is ignored, because the envelope has no actor
    field at all and `execute()` takes the authenticated one as a keyword. This asserts
    the two cannot be confused even when a submitter tries.
    """
    envelope = _envelope("c1", payload={"actor_id": "urn:someone:else", "note": "x"})
    execute(db, envelope, actor_id=ACTOR, body=_mutating())
    assert db.execute(text("SELECT actor_id FROM command_receipts")).scalar_one() == ACTOR


def test_the_projection_target_is_set_in_the_same_update(db: Connection) -> None:
    """SPEC §9.4: "The projection target is also durable in
    `dataset_state.desired_projection_revision`."

    Set in the SAME statement as the revision. Two statements would leave a window in
    which a committed change was not yet wanted in the graph, and the projector polling
    during that window would correctly read "nothing to do" and go back to sleep.
    """
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())
    row = db.execute(
        text(
            "SELECT revision, desired_projection_revision FROM dataset_state WHERE dataset_id = :d"
        ),
        {"d": DATASET},
    ).one()
    assert row[0] == row[1] == 1


def test_events_are_written_in_feed_order_with_derived_ids(db: Connection) -> None:
    """SPEC §9.4 orders the feed by `(dataset_epoch, revision, event_index)`.

    Indexes are assigned by the boundary under the lock, not by the body — a body cannot
    know its own feed position before the lock is held, and letting it guess is how two
    commands end up claiming the same one.
    """
    outcome = execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating(events=3))

    rows = db.execute(
        text(
            "SELECT event_index, event_id, event_type FROM domain_events"
            " WHERE dataset_id = :d ORDER BY event_index"
        ),
        {"d": DATASET},
    ).all()
    assert [r[0] for r in rows] == [0, 1, 2]
    assert [r[1] for r in rows] == [event_id(DATASET, EPOCH, 1, i) for i in range(3)]
    assert outcome.receipt.event_ids == tuple(r[1] for r in rows)


def test_the_envelope_is_cloudevents_shaped(db: Connection) -> None:
    """SPEC §9.4: "Use a CloudEvents-compatible envelope."

    The feed is a public interface, so the envelope's required fields are asserted
    rather than assumed. `time` is present but is NOT the ordering key — two events in
    one transaction can share a clock reading, which is why the order comes from the
    revision triple.
    """
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())
    envelope = db.execute(text("SELECT envelope FROM domain_events")).scalar_one()
    for field in ("specversion", "id", "source", "type", "time", "data"):
        assert field in envelope, f"CloudEvents field {field!r} is missing"
    assert envelope["specversion"] == "1.0"
    assert envelope["type"] == "spine.seed.applied.v1"
    assert envelope["catalystrevision"] == 1


# ──────────────────────────────────────────────────────────────────────────────
# Idempotency — SPEC §9.1, §9.3
# ──────────────────────────────────────────────────────────────────────────────


def test_a_replay_returns_the_byte_identical_receipt(db: Connection) -> None:
    """SPEC §9.3: "This receipt is stable across retries."

    Compared as canonical JSON rather than field-by-field, because "stable" is a claim
    about what the caller receives. A recomputed response that happened to match on the
    fields a test checked would pass a field comparison and still differ in one it did
    not.
    """
    first = execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())
    second = execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())

    assert second.replayed is True
    assert json.dumps(second.receipt.to_json(), sort_keys=True) == json.dumps(
        first.receipt.to_json(), sort_keys=True
    )


def test_a_replay_allocates_no_revision_and_emits_no_duplicate_events(db: Connection) -> None:
    """POSTGRES_PROJECTION.md §3: a replay "must not create duplicate domain
    facts/events or an unnecessary authoritative revision."

    The body is not even called on a replay, which is stronger than the body being
    idempotent — a body with a side effect cannot cause one here.
    """
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating(events=2))
    calls = 0

    def counting(ctx: CommandContext) -> Mutation:
        nonlocal calls
        calls += 1
        return _mutating(events=2)(ctx)

    execute(db, _envelope("c1"), actor_id=ACTOR, body=counting)

    assert calls == 0, "the body ran on a replay"
    assert _revision(db) == 1
    assert db.execute(text("SELECT count(*) FROM domain_events")).scalar_one() == 2
    assert db.execute(text("SELECT count(*) FROM command_receipts")).scalar_one() == 1


def test_the_same_key_with_a_changed_payload_is_a_conflict(db: Connection) -> None:
    """SPEC §9.1: "Reusing a key with a different payload returns `409 Conflict`."

    Not overwrite, not ignore. Either would let one idempotency key mean two different
    mutations, so a client that reused a key by mistake would get success for work that
    never happened — or for different work than it asked for.
    """
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())
    with pytest.raises(CommandConflict, match="different payload"):
        execute(db, _envelope("c1", payload={"note": "changed"}), actor_id=ACTOR, body=_mutating())


def test_a_no_op_commits_without_a_revision_or_an_event(db: Connection) -> None:
    """The idempotent import path. SPEC §9.2 step 5 allocates "for an actual
    authoritative mutation" only.

    The receipt is still written — a replay of this command must find something — but
    the revision stays put and the feed stays empty.
    """
    before = _ctid(db)
    outcome = execute(db, _envelope("c1"), actor_id=ACTOR, body=_noop())

    assert outcome.receipt.commit_state is CommitState.NO_OP
    assert outcome.receipt.committed_revision is None
    assert _revision(db) == 0
    assert db.execute(text("SELECT count(*) FROM domain_events")).scalar_one() == 0
    assert db.execute(text("SELECT count(*) FROM command_receipts")).scalar_one() == 1
    # `ctid`, not `updated_at`. The first version of this assertion compared
    # `updated_at = created_at` and COULD NOT FAIL: PostgreSQL's `now()` is
    # TRANSACTION-scoped, so an UPDATE inside the same transaction writes back the
    # identical timestamp the INSERT used. `ctid` is the physical tuple location, and
    # MVCC gives every UPDATE a new row version, so it changes on any rewrite — even one
    # storing identical values. Caught by mutation: removing the state_changed guard left
    # the timestamp version green.
    #
    # Why it matters: without the guard, a no-op writes the SAME revision back. Every
    # other assertion here still holds, so the only trace is a row reporting that it was
    # modified when nothing changed — misleading anyone diagnosing why the projector woke
    # up, and burning a dead tuple per replay on the one table every write locks.
    assert _ctid(db) == before, (
        "A no-op rewrote the dataset_state row. SPEC §9.2 allocates and writes for an "
        "ACTUAL authoritative mutation; an idempotent replay must leave the row alone."
    )


def test_a_no_op_receipt_replays_as_a_no_op(db: Connection) -> None:
    """A replay must not promote a no-op into a mutation just because state has since
    changed. The stored receipt is returned verbatim, so its `no_op` survives.
    """
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_noop())
    execute(db, _envelope("c2"), actor_id=ACTOR, body=_mutating())
    replay = execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())

    assert replay.replayed is True
    assert replay.receipt.commit_state is CommitState.NO_OP
    assert replay.receipt.committed_revision is None


# ──────────────────────────────────────────────────────────────────────────────
# THE ORDERING RULE — SPEC §9.1
# ──────────────────────────────────────────────────────────────────────────────


def test_a_replay_outranks_a_stale_revision_precondition(db: Connection) -> None:
    """SPEC §9.1: "A replay checks its receipt **before** an obsolete revision
    precondition."

    THE SCENARIO, which a correct-looking implementation gets wrong: a client submits a
    command with `expected_revision=0`, it commits, and the client's connection drops
    before the receipt arrives. Meanwhile another writer advances the dataset. The client
    retries with the same key and the same now-stale precondition.

    If the precondition were checked first, the retry would get a 409 for a command that
    HAD ALREADY COMMITTED. A naive client retries forever; a careful one re-submits under
    a fresh key and the work happens twice. Either way the failure is caused by the
    system's own step order.

    The pure half of this — that `decide()` cannot even see a revision — is
    `test_the_decision_cannot_see_the_revision_precondition`.
    """
    first = execute(db, _envelope("c1", expected_revision=0), actor_id=ACTOR, body=_mutating())
    execute(db, _envelope("c2"), actor_id=ACTOR, body=_mutating())
    assert _revision(db) == 2  # the precondition in the retry below is now stale

    replay = execute(db, _envelope("c1", expected_revision=0), actor_id=ACTOR, body=_mutating())

    assert replay.replayed is True
    assert replay.receipt == first.receipt
    assert _revision(db) == 2, "the replay must not advance the dataset"


def test_a_stale_precondition_on_a_new_command_is_refused(db: Connection) -> None:
    """The other side, so the test above is not just "preconditions are never checked".

    A genuinely new command whose precondition is stale must be refused — that is what
    optimistic locking is for. The difference is whether a receipt exists.
    """
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())
    with pytest.raises(RevisionPrecondition, match="expected_revision 0"):
        execute(db, _envelope("c2", expected_revision=0), actor_id=ACTOR, body=_mutating())


def test_a_matching_precondition_proceeds(db: Connection) -> None:
    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating())
    outcome = execute(db, _envelope("c2", expected_revision=1), actor_id=ACTOR, body=_mutating())
    assert outcome.receipt.committed_revision == 2


# ──────────────────────────────────────────────────────────────────────────────
# Epoch
# ──────────────────────────────────────────────────────────────────────────────


def test_a_command_from_another_epoch_is_refused(db: Connection) -> None:
    """POSTGRES_PROJECTION.md §2: "do not compare revisions from unrelated epochs as
    though they were a single timeline."

    A restored or reset database gets a new epoch. A command built against the old one
    carries preconditions and revision expectations that mean something else here, so
    applying it would silently reinterpret them.
    """
    with pytest.raises(EpochMismatch, match="reset or restored"):
        execute(
            db,
            _envelope("c1", dataset_epoch="ffffffff-0000-4000-8000-00000000ffff"),
            actor_id=ACTOR,
            body=_mutating(),
        )
    assert db.execute(text("SELECT count(*) FROM command_receipts")).scalar_one() == 0


def test_an_uninitialised_dataset_is_refused(bare_db: Connection) -> None:
    """A command cannot create its own dataset.

    Minting an epoch is what makes a database a NEW lineage, so it belongs to migration
    rather than to a write — a command that created one would silently start a second
    timeline whose revisions are incomparable with the first.
    """
    with pytest.raises(EpochMismatch, match="not initialised"):
        execute(bare_db, _envelope("c1"), actor_id=ACTOR, body=_mutating())


# ──────────────────────────────────────────────────────────────────────────────
# SPEC §9.2's prohibitions — the runtime tripwire
# ──────────────────────────────────────────────────────────────────────────────


def test_nothing_external_is_touched_inside_the_transaction(
    db: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SPEC §9.2: "There is no Neo4j write, HTTP fetch, LLM call, file write, or
    notification delivery inside this transaction."

    The import-linter contract proves no command CAN reach a network client, including
    commands not written yet. This proves the one path exercised here makes no such call
    — including through SQLAlchemy, which the contract does not cover and which does open
    files and sockets of its own in other code paths.

    A file write is the one most likely to arrive by accident: a body that logs to disk,
    or caches something. It would survive a crash that the transaction did not, so the
    file and the database would disagree with no record of which is right.
    """
    tripped: list[str] = []

    def trip(name: str) -> Any:
        def fire(*_args: Any, **_kwargs: Any) -> Any:
            tripped.append(name)
            raise AssertionError(f"{name} was called inside the command transaction")

        return fire

    import pathlib

    monkeypatch.setattr(pathlib.Path, "write_text", trip("Path.write_text"), raising=True)
    monkeypatch.setattr(pathlib.Path, "write_bytes", trip("Path.write_bytes"), raising=True)
    try:
        import httpx

        monkeypatch.setattr(httpx.Client, "request", trip("httpx.Client.request"), raising=True)
    except ImportError:  # pragma: no cover - httpx is a dev dependency
        pass
    try:
        import neo4j

        monkeypatch.setattr(
            neo4j.GraphDatabase, "driver", trip("neo4j.GraphDatabase.driver"), raising=True
        )
    except ImportError:  # pragma: no cover
        pass

    execute(db, _envelope("c1"), actor_id=ACTOR, body=_mutating(events=2))
    assert tripped == []


def test_a_failing_body_leaves_no_receipt_and_no_revision(db: Connection) -> None:
    """The transaction is the unit. POSTGRES_PROJECTION.md §1 point 2: "Every accepted
    mutation, its evidence/decision records, publication changes, receipt, and outbox
    records commit in ONE PostgreSQL transaction."

    A receipt written for a mutation that rolled back would be the worst possible
    outcome: the next retry would find it, replay, and report success for work that was
    never applied.
    """

    def exploding(ctx: CommandContext) -> Mutation:  # noqa: ARG001
        raise RuntimeError("a bug in the body")

    savepoint = db.begin_nested()
    with pytest.raises(RuntimeError, match="a bug in the body"):
        execute(db, _envelope("c1"), actor_id=ACTOR, body=exploding)
    savepoint.rollback()

    assert db.execute(text("SELECT count(*) FROM command_receipts")).scalar_one() == 0
    assert _revision(db) == 0


# ──────────────────────────────────────────────────────────────────────────────
# Retry — SPEC §9.2
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def committing_engine(migrated_url: str) -> Iterator[Any]:
    """A real engine with its own dataset, for the paths that must actually COMMIT.

    `execute_with_retry` owns its transaction, so the rollback fixture cannot be used:
    testing a retry requires the first attempt's transaction to really end. Each test
    gets a fresh `dataset_id` so committed rows cannot leak between them — the container
    is a throwaway, so there is nothing to clean up.
    """
    engine = create_engine(migrated_url)
    dataset = f"retry-{uuid.uuid4().hex[:8]}"
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
                " VALUES (:d, :e, 'test')"
            ),
            {"d": dataset, "e": EPOCH},
        )
    yield engine, dataset
    engine.dispose()


def test_a_serialization_failure_is_retried_and_commits_exactly_once(
    committing_engine: Any,
) -> None:
    """SPEC §9.2: "Retry serialization/deadlock failures with the same command identity."

    The same identity is what makes the retry safe: whichever attempt commits writes the
    receipt, so a later attempt finds it and replays rather than applying twice. Asserted
    here as exactly one receipt and exactly one revision after a failed first attempt.

    THE FAILURE IS INJECTED, and that is a real limitation stated plainly: a genuine
    40001 cannot be produced through this boundary, because `SELECT ... FOR UPDATE` under
    READ COMMITTED BLOCKS rather than failing. The retry path is therefore defensive —
    correct against SERIALIZABLE isolation or a deadlock, and not routinely exercised by
    the protocol as written. What this test proves is that the machinery works and that
    the second attempt does not double-apply.
    """
    engine, dataset = committing_engine
    envelope = CommandEnvelope(
        command_id="c-retry",
        dataset_id=dataset,
        dataset_epoch=EPOCH,
        kind=CommandKind.SEED_IMPORT,
        payload={"note": "retry me"},
    )
    attempts = 0

    class _Orig(Exception):
        sqlstate = "40001"

    def flaky(ctx: CommandContext) -> Mutation:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise DBAPIError("stmt", {}, _Orig())  # type: ignore[arg-type]
        return _mutating()(ctx)

    outcome = execute_with_retry(engine, envelope, actor_id=ACTOR, body=flaky, attempts=3)

    assert attempts == 2
    assert outcome.receipt.committed_revision == 1
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM command_receipts WHERE dataset_id = :d"),
                {"d": dataset},
            ).scalar_one()
            == 1
        )
        assert (
            connection.execute(
                text("SELECT revision FROM dataset_state WHERE dataset_id = :d"), {"d": dataset}
            ).scalar_one()
            == 1
        )


def test_the_dataset_lock_serialises_two_concurrent_writers(committing_engine: Any) -> None:
    """SPEC §9.2: "P0 serializes authoritative writes per dataset using
    `SELECT ... FOR UPDATE` on `dataset_state`... PostgreSQL transaction isolation and
    retry behavior **must be tested** for the chosen implementation."

    THIS IS THE ONLY TEST IN THE FILE THAT CAN SEE THE LOCK. Everything else runs
    sequentially, and `FOR UPDATE` is unobservable without a second writer: deleting it
    from the query left all 57 other tests green. Verified by mutation.

    Two commands against ONE dataset, from two connections, at the same time. With the
    lock, the second blocks until the first commits, reads revision 1, and allocates 2.
    Without it both read revision 0 and both allocate 1 — so one update is lost and the
    two events collide on `pk_domain_events`, because `event_id` is derived from the feed
    position and both writers believe they are at the same one.

    That collision is a *lucky* failure: the PK catches it. The lost update it would
    otherwise hide is the real hazard — two institutional changes sharing one revision,
    with the change feed reporting only one of them, and a consumer that reads the feed
    permanently missing the other.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor

    engine, dataset = committing_engine
    start = threading.Barrier(2)

    def submit(suffix: str) -> int | None:
        envelope = CommandEnvelope(
            command_id=f"c-concurrent-{suffix}",
            dataset_id=dataset,
            dataset_epoch=EPOCH,
            kind=CommandKind.SEED_IMPORT,
            payload={"writer": suffix},
        )

        def body(ctx: CommandContext) -> Mutation:
            return Mutation(
                state_changed=True,
                events=(DomainEventDraft(event_type="spine.seed.applied.v1", data={"w": suffix}),),
            )

        with engine.begin() as connection:
            # Both writers reach the lock at the same moment, so the serialisation is
            # genuinely contested rather than accidentally sequential.
            start.wait(timeout=10)
            return execute(
                connection, envelope, actor_id=ACTOR, body=body
            ).receipt.committed_revision

    with ThreadPoolExecutor(max_workers=2) as pool:
        revisions = sorted(f.result() for f in [pool.submit(submit, "a"), pool.submit(submit, "b")])

    assert revisions == [1, 2], (
        f"Both writers got {revisions}. The dataset lock did not serialise them, so one "
        f"authoritative change shares a revision with another and the change feed "
        f"reports only one of them."
    )
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT revision FROM dataset_state WHERE dataset_id = :d"), {"d": dataset}
            ).scalar_one()
            == 2
        )
        assert (
            connection.execute(
                text("SELECT count(*) FROM domain_events WHERE dataset_id = :d"), {"d": dataset}
            ).scalar_one()
            == 2
        )


def test_a_refusal_is_not_retried(committing_engine: Any) -> None:
    """SPEC §9.2: "ordinary validation/conflict errors are not transient retries."

    A 409 does not become true on the second try. Retrying one would turn a clear
    rejection into a slow one, and a client watching latency would diagnose a database
    problem rather than its own duplicate key.

    TRANSACTIONS ARE COUNTED, not just body calls. FOUND BY MUTATION: the first version
    asserted only `attempts == 0`, and the body is never called on the conflict path —
    so a retry loop that silently re-ran refused commands twice more before re-raising
    passed it. The body counter cannot see a retry that refuses before the body; the
    number of transactions opened is the only observable that can.
    """
    engine, dataset = committing_engine
    first = CommandEnvelope(
        command_id="c-dup",
        dataset_id=dataset,
        dataset_epoch=EPOCH,
        kind=CommandKind.SEED_IMPORT,
        payload={"note": "original"},
    )
    execute_with_retry(engine, first, actor_id=ACTOR, body=_mutating())

    attempts = 0

    def counting(ctx: CommandContext) -> Mutation:
        nonlocal attempts
        attempts += 1
        return _mutating()(ctx)

    class _CountingEngine:
        """Counts `begin()` calls — one per attempt, by `execute_with_retry`'s shape."""

        def __init__(self, inner: Any) -> None:
            self._inner = inner
            self.transactions = 0

        def begin(self) -> Any:
            self.transactions += 1
            return self._inner.begin()

    watched = _CountingEngine(engine)
    changed = CommandEnvelope(
        command_id="c-dup",
        dataset_id=dataset,
        dataset_epoch=EPOCH,
        kind=CommandKind.SEED_IMPORT,
        payload={"note": "CHANGED"},
    )
    with pytest.raises(CommandConflict):
        execute_with_retry(watched, changed, actor_id=ACTOR, body=counting, attempts=3)

    assert attempts == 0, "a conflict must be detected before the body runs"
    assert watched.transactions == 1, (
        f"the refused command opened {watched.transactions} transactions. A refusal is "
        f"final on the first attempt (SPEC §9.2); re-running it is retrying a 409."
    )


def test_a_body_bug_is_not_retried(committing_engine: Any) -> None:
    """A bug must surface on the first attempt, not be run three times.

    Running a buggy body repeatedly is how a partial side effect gets applied more than
    once — and the exception the caller finally sees would be the third one, not the
    first.
    """
    engine, dataset = committing_engine
    envelope = CommandEnvelope(
        command_id="c-bug",
        dataset_id=dataset,
        dataset_epoch=EPOCH,
        kind=CommandKind.SEED_IMPORT,
        payload={},
    )
    attempts = 0

    def buggy(ctx: CommandContext) -> Mutation:  # noqa: ARG001
        nonlocal attempts
        attempts += 1
        raise ValueError("a bug")

    with pytest.raises(ValueError, match="a bug"):
        execute_with_retry(engine, envelope, actor_id=ACTOR, body=buggy, attempts=3)
    assert attempts == 1


# ──────────────────────────────────────────────────────────────────────────────
# Bootstrap — a freshly migrated database must accept a command (gov_os-6uc)
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def fresh_database(migrated_url: str) -> Iterator[str]:
    """A brand-new, freshly migrated database inside the session's container.

    NOT the shared `migrated_url`, and not the `db` fixture, for two separate reasons.

    `db` seeds the `dataset_state` row itself, so a bootstrap test using it would pass whether
    or not the bootstrap existed — it would assert nothing.

    And the shared database cannot be cleaned up afterwards: `domain_events` and
    `command_receipts` are APPEND-ONLY and their trigger refuses DELETE, which is the guard
    working exactly as intended. The first version of this test tried to delete its own rows
    and was correctly refused. Leaving them instead is not an option either — a sibling test
    reads `command_receipts` unscoped with `.one()`, so one extra committed row would break it.

    So: a real `CREATE DATABASE`, migrated from empty, dropped at the end. That is also the
    honest way to test "a freshly migrated database" rather than an approximation of one.
    """
    from catalyst_spine.infrastructure.db import migrate

    name = f"fresh_{uuid.uuid4().hex[:16]}"
    base, _, _ = migrated_url.rpartition("/")
    new_url = f"{base}/{name}"

    # CREATE DATABASE cannot run inside a transaction block.
    admin = create_engine(migrated_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        admin.dispose()

    migrate.upgrade(url=new_url)
    try:
        yield new_url
    finally:
        admin = create_engine(migrated_url, isolation_level="AUTOCOMMIT")
        try:
            with admin.connect() as connection:
                connection.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                        " WHERE datname = :n AND pid <> pg_backend_pid()"
                    ),
                    {"n": name},
                )
                connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        finally:
            admin.dispose()


def test_a_freshly_migrated_database_accepts_a_command(fresh_database: str) -> None:
    """THE ACCEPTANCE CRITERION, and it failed before `initialise_dataset` existed.

    `execute()` opens with `SELECT ... FOR UPDATE` on `dataset_state` and raises
    `EpochMismatch` when the row is absent. Nothing in shipped code created that row — only
    test fixtures did — so a clean install refused every command while the error directed the
    operator to `spine migrate postgres`, which did not create it either. Two defects: a
    missing bootstrap step, and guidance naming a command that would not fix it.
    """
    from catalyst_spine.infrastructure.db import migrate

    dataset = "federal"
    epoch, minted = migrate.initialise_dataset(dataset, url=fresh_database)
    assert minted is True, "a dataset absent from a fresh database must be minted"
    uuid.UUID(epoch)  # raises if it is not a real UUID

    engine = create_engine(fresh_database)
    try:
        with engine.begin() as connection:
            outcome = execute(
                connection,
                _envelope("bootstrap-cmd", dataset_id=dataset, dataset_epoch=epoch),
                actor_id=ACTOR,
                body=_mutating(),
            )
        assert outcome.receipt.commit_state is CommitState.COMMITTED
        assert outcome.receipt.committed_revision == 1
    finally:
        engine.dispose()


def test_a_command_still_fails_on_a_migrated_but_UNINITIALISED_database(
    fresh_database: str,
) -> None:
    """THE CONTROL, and without it the test above proves nothing.

    If `execute()` accepted a command against a database with no `dataset_state` row, the
    bootstrap would be decorative and the test above would pass for the wrong reason. The
    refusal is the behaviour the bootstrap exists to resolve, so it has to be demonstrated
    separately — on the same freshly migrated database, before anything initialises it.
    """
    engine = create_engine(fresh_database)
    try:
        with engine.begin() as connection, pytest.raises(EpochMismatch, match="not initialised"):
            execute(
                connection,
                _envelope("no-dataset", dataset_id="federal"),
                actor_id=ACTOR,
                body=_mutating(),
            )
    finally:
        engine.dispose()


def test_initialising_twice_keeps_the_first_epoch(fresh_database: str) -> None:
    """CREATE IF ABSENT, NEVER MODIFY — the half that protects a restored backup.

    Minting an epoch declares a new lineage: POSTGRES_PROJECTION.md §2 says a fresh database
    gets a new epoch and that revisions from unrelated epochs must not be compared as one
    timeline. A second call must return the SAME epoch and report minting nothing.

    If it re-minted, every receipt and projection marker written under the old epoch would
    silently start being compared against revisions from a new one — a fused lineage, worse
    than any error because nothing would report it.
    """
    from catalyst_spine.infrastructure.db import migrate

    first, minted_first = migrate.initialise_dataset("federal", url=fresh_database)
    second, minted_second = migrate.initialise_dataset("federal", url=fresh_database)

    assert minted_first is True
    assert minted_second is False, "the second call must not mint"
    assert second == first, (
        f"the epoch changed on re-initialisation ({first} -> {second}). That fuses two "
        f"lineages and nothing downstream would report it."
    )

    engine = create_engine(fresh_database)
    try:
        with engine.connect() as connection:
            count = connection.execute(
                text("SELECT count(*) FROM dataset_state WHERE dataset_id = 'federal'")
            ).scalar_one()
        assert count == 1, "re-initialisation inserted a second row"
    finally:
        engine.dispose()
