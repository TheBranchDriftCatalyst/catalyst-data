"""THE FULL CHAIN, end to end, for the first time — SPEC §5.4 → §7.1 R1 → §9.2 → §17.3.

Every link in this system already worked except one. `CommandKind.RECORD_DECISION` was a bare
enum member with no handler, so `review_decisions` was read by `application/publication.py`
and written by nothing. Assessment derives from accepted decisions, publication publishes only
accepted facts, and the canonical read API serves only published facts — so `published_facts`
was empty for every input the system could be given, and the institutional map was correctly,
permanently blank.

`test_the_whole_chain_from_a_pending_assertion_to_the_read_api` is the test that proves the
chain now closes: a stored assertion, a recorded accept, the publication pass that
`execute()` runs as SPEC §9.2 step 4, and an HTTP read over the same connection that returns
the officeholder. It asserts the BEFORE state too — zero published facts, no officials — so it
cannot pass against a fixture that was already published.

`test_a_real_congress_assertion_publishes_through_this_writer` runs the same writer over the
committed `congress-legislators` fixture, which is a verbatim subset of a retrieved snapshot.
It is there because the synthetic case proves the mechanism and only real data proves the
mechanism reaches the data this deployment actually holds.

The remaining tests are the properties a writer for an APPEND-ONLY, no-total-order,
refuse-rather-than-resolve table has to have, each of which needs a real database:

- the append-only TRIGGER, the composite supersession FOREIGN KEY, and the
  `machine_acceptance_needs_policy_and_checks` CHECK exist nowhere else;
- `review_decisions.checks` has no schema beyond `jsonb_array_length > 0`, so the only proof
  that this writer's shape is readable is `application/publication.py::_checks` reading it;
- idempotence is a claim about rows and revisions, which means `dataset_state` and a receipt.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from catalyst_spine.api import main, reads
from catalyst_spine.api.main import app as fastapi_app
from catalyst_spine.application import intake as app_intake
from catalyst_spine.application.command_boundary import CommandOutcome, execute
from catalyst_spine.application.review import (
    PASS,
    DecisionProposal,
    DecisionRefused,
    DecisionRun,
    RecordedCheck,
    envelope,
)
from catalyst_spine.domain.assessment import CONFLICT_CHECK
from catalyst_spine.domain.enums import (
    ActorKind,
    Capacity,
    CardinalityOpenness,
    ClaimKind,
    CommitState,
    ConflictKind,
    DecisionKind,
    EndOpenness,
    EntityType,
    ExclusivityState,
    LifecycleStatus,
    Predicate,
    ProductionMethod,
    PublicationMode,
    SelectionMethod,
    TemporalKind,
)
from catalyst_spine.domain.publishability import InadmissibleClaimKind
from catalyst_spine.infrastructure.intake import congress_legislators as cl
from catalyst_spine.infrastructure.intake import load
from catalyst_spine.settings import settings

from .conftest import DATASET, EPOCH, seed_dataset, seed_rules

pytestmark = pytest.mark.integration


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


ACTOR = "urn:catalyst:gov-os:actor:test-reviewer"
OTHER_ACTOR = "urn:catalyst:gov-os:actor:someone-else"
REASON = "the chamber's own published membership page states the same thing"

#: Pinned so `covers_effective_on` and `supports_current_tenure` are decided rather than
#: dependent on the day the suite runs.
EFFECTIVE_ON = dt.date(2026, 6, 1)
FROM = dt.date(2025, 1, 20)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "congress-legislators"


# ──────────────────────────────────────────────────────────────────────────────
# Row builders. Minimal valid rows, so a failure is about the thing under test.
#
# Duplicated from the neighbouring integration modules rather than shared, for the reason
# recorded there: pytest runs with `--import-mode=importlib`, and cross-test-module helper
# imports are not a supported path. `conftest` is.
# ──────────────────────────────────────────────────────────────────────────────


def _entity(db: Connection, entity_type: EntityType, slug: str, *, dataset: str = DATASET) -> str:
    entity_id = f"urn:catalyst:gov-os:{entity_type.value}:us-federal:{slug}"
    db.execute(
        text(
            "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
            " lifecycle_status) VALUES (:i, :d, :t, :n, :l)"
        ),
        {
            "i": entity_id,
            "d": dataset,
            "t": entity_type.value,
            "n": slug.replace("-", " ").title(),
            "l": LifecycleStatus.ACTIVE.value,
        },
    )
    return entity_id


def _seat(db: Connection, slug: str, *, dataset: str = DATASET) -> str:
    seat_id = _entity(db, EntityType.SEAT, slug, dataset=dataset)
    db.execute(
        text(
            "INSERT INTO seats (id, dataset_id, entity_type, cardinality,"
            " cardinality_basis, cardinality_openness, selection_method)"
            " VALUES (:i, :d, 'seat', 1, :b, :o, :s)"
        ),
        {
            "i": seat_id,
            "d": dataset,
            # `fixed_cardinality_requires_a_retrieved_basis` is a biconditional.
            "b": "22 U.S.C. §2651a",
            "o": CardinalityOpenness.FIXED.value,
            "s": SelectionMethod.PRESIDENTIAL_NOMINATION_SENATE_CONSENT.value,
        },
    )
    return seat_id


def _occupies(
    db: Connection,
    person_id: str,
    seat_id: str,
    *,
    dataset: str = DATASET,
    claim_kind: ClaimKind = ClaimKind.INSTITUTIONAL_EVENT,
) -> str:
    """One stored, PENDING `OCCUPIES` assertion. Open-ended, so it covers `EFFECTIVE_ON`."""
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, end_openness, asserted_by,"
            " production_method, claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, :p, :o, :k, :vf, NULL, :eo, 'test', :pm, :ck,"
            " CAST(:q AS jsonb))"
        ),
        {
            "i": assertion_id,
            "d": dataset,
            "s": person_id,
            "p": Predicate.OCCUPIES.value,
            "o": seat_id,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": FROM,
            "eo": EndOpenness.CONTINUES.value,
            "pm": ProductionMethod.STRUCTURED_EXTRACTION.value,
            "ck": claim_kind.value,
            "q": f'{{"capacity": "{Capacity.SUBSTANTIVE.value}"}}',
        },
    )
    return assertion_id


def _proposal(
    assertion_id: str,
    kind: DecisionKind = DecisionKind.ACCEPT,
    *,
    mode: PublicationMode | None = PublicationMode.INSTITUTIONAL,
    actor: str = ACTOR,
    actor_kind: ActorKind = ActorKind.HUMAN,
    reason: str = REASON,
    supersedes: str | None = None,
    policy_id: str | None = None,
    policy_version: str | None = None,
    checks: tuple[RecordedCheck, ...] = (),
) -> DecisionProposal:
    return DecisionProposal(
        assertion_id=assertion_id,
        decision=kind,
        decision_actor_id=actor,
        actor_kind=actor_kind,
        reason=reason,
        publication_mode=mode if kind is DecisionKind.ACCEPT else None,
        supersedes_decision_id=supersedes,
        policy_id=policy_id,
        policy_version=policy_version,
        checks=checks,
    )


def _record(
    db: Connection,
    proposal: DecisionProposal,
    *,
    command_id: str | None = None,
    actor_id: str | None = None,
) -> tuple[CommandOutcome, DecisionRun]:
    """Run one `RECORD_DECISION` through the REAL boundary, with the REAL publication step.

    `publication` is left at its default on purpose. A stub would make every assertion about
    `published_facts` below a statement about the stub.
    """
    built = envelope(proposal, dataset_id=DATASET, dataset_epoch=EPOCH)
    if command_id is not None:
        # A DIFFERENT KEY FOR THE SAME CONTENT, which is the only way to reach idempotence
        # layer 2: `envelope()` derives the key from the content, so the layers cannot be
        # tested apart without overriding it here.
        built = dataclasses.replace(built, command_id=command_id)
    run = DecisionRun(proposal=proposal)
    outcome = execute(
        db,
        built,
        actor_id=actor_id if actor_id is not None else proposal.decision_actor_id,
        body=run.body,
    )
    return outcome, run


def _count(db: Connection, table: str, where: str = "") -> int:
    clause = f" AND {where}" if where else ""
    return int(
        db.execute(
            text(f"SELECT count(*) FROM {table} WHERE dataset_id = :d{clause}"), {"d": DATASET}
        ).scalar_one()
    )


def _revision(db: Connection) -> int:
    return int(
        db.execute(
            text("SELECT revision FROM dataset_state WHERE dataset_id = :d"), {"d": DATASET}
        ).scalar_one()
    )


@pytest.fixture
def client(db: Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The real read handlers over the test transaction, with the effective date pinned.

    Same arrangement as `test_canonical_reads_integration.py`: the dependency is overridden
    with a `PostgresReads` built on the fixture's connection, so the whole stack — SQL,
    mapping, response model — runs against the rows this module's commands just wrote, inside
    the same uncommitted transaction.
    """
    monkeypatch.setattr(main, "_effective_on", lambda: EFFECTIVE_ON)
    monkeypatch.setattr(settings, "dataset_id", DATASET)
    fastapi_app.dependency_overrides[main.canonical_reads] = lambda: reads.PostgresReads(
        db, DATASET
    )
    try:
        with TestClient(fastapi_app) as test_client:
            yield test_client
    finally:
        fastapi_app.dependency_overrides.clear()


# ──────────────────────────────────────────────────────────────────────────────
# THE DELIVERABLE
# ──────────────────────────────────────────────────────────────────────────────


def test_the_whole_chain_from_a_pending_assertion_to_the_read_api(
    client: TestClient, db: Connection
) -> None:
    """A stored assertion → an accept → publication → `published_facts` → `/v1/officials`.

    THE BEFORE STATE IS ASSERTED FIRST, and that half is not ceremony. Without it this test
    passes against a fixture that arrived already published, and it is the only test in the
    suite whose subject is the TRANSITION rather than a steady state.

    Publication is not invoked here. `execute()` runs it as SPEC §9.2 step 4, between the
    command body and revision allocation — so the fact that the accept publishes is the
    boundary's arithmetic, which is exactly what `state_changed = mutation.state_changed or
    published.state_changed` is written for: this body appends a decision and honestly reports
    `state_changed=False`, and the publication it triggers IS the authoritative mutation.
    """
    seat = _seat(db, "secretary-of-state")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)

    # ── BEFORE: the state this project was stuck in. ──────────────────────────
    assert _count(db, "review_decisions") == 0
    assert _count(db, "published_facts") == 0
    assert _count(db, "fact_versions") == 0
    assert client.get("/v1/officials").json()["data"]["items"] == []
    assert _revision(db) == 0

    outcome, run = _record(db, _proposal(assertion))

    # ── The command. ──────────────────────────────────────────────────────────
    assert run.result is not None and run.result.created is True
    assert outcome.replayed is False
    assert outcome.receipt.commit_state is CommitState.COMMITTED
    assert outcome.receipt.committed_revision == 1
    assert len(outcome.receipt.publication_ids) == 1, (
        f"the receipt carries no publication, so SPEC §9.2 step 4 did not run or published "
        f"nothing: {outcome.receipt.to_json()}"
    )

    # ── The decision row, append-only, with the derived id the receipt implies. ──
    stored = db.execute(
        text(
            "SELECT id, decision, publication_mode, decision_actor_id, actor_kind, revision"
            " FROM review_decisions WHERE dataset_id = :d"
        ),
        {"d": DATASET},
    ).one()
    assert stored.id == run.result.decision_id
    assert stored.decision == DecisionKind.ACCEPT.value
    assert stored.publication_mode == PublicationMode.INSTITUTIONAL.value
    # SPEC §9.1: from the authenticated context, never from the payload.
    assert stored.decision_actor_id == ACTOR
    assert stored.actor_kind == ActorKind.HUMAN.value
    # `CommandContext`'s documented convention: the revision this command is about to allocate.
    assert stored.revision == 1

    # ── Publication. ──────────────────────────────────────────────────────────
    assert _count(db, "published_facts") == 1
    published = db.execute(
        text(
            "SELECT v.predicate, v.publication_mode, v.exclusivity_state, v.withdrawn"
            " FROM published_facts AS p"
            " JOIN fact_versions AS v ON v.publication_id = p.publication_id"
            " WHERE p.dataset_id = :d"
        ),
        {"d": DATASET},
    ).one()
    assert published.predicate == Predicate.OCCUPIES.value
    assert published.publication_mode == PublicationMode.INSTITUTIONAL.value
    assert published.withdrawn is False
    # The three-valued state, pinned: "published and silently unchecked" must stay
    # distinguishable from "published and verified".
    assert published.exclusivity_state == ExclusivityState.ENFORCED_BY_DATABASE.value
    assert _count(db, "published_tenures") == 1

    # ── The read API. The link that was empty forever. ────────────────────────
    officials = client.get("/v1/officials")
    assert officials.status_code == 200, officials.text
    items = officials.json()["data"]["items"]
    assert [item["person_id"] for item in items] == [person], officials.text
    holding = items[0]["holdings"][0]
    assert holding["seat_id"] == seat
    assert holding["seat_name"] == "Secretary Of State"
    assert holding["capacity"] == Capacity.SUBSTANTIVE.value
    assert holding["covers_effective_on"] == "yes"
    assert holding["supports_current_tenure"] is True

    seats = client.get("/v1/seats")
    assert seats.status_code == 200, seats.text
    seat_item = next(i for i in seats.json()["data"]["items"] if i["seat_id"] == seat)
    assert seat_item["occupancy"]["status"] == "occupied", seats.text
    assert seat_item["occupancy"]["occupants"][0]["person_id"] == person


def test_a_rejected_assertion_publishes_nothing_and_serves_nothing(
    client: TestClient, db: Connection
) -> None:
    """THE CONTROL FOR THE TEST ABOVE, and it is not optional.

    An implementation that published on ANY recorded decision — or one that published
    unconditionally and ignored the decision entirely — passes the chain test and fails here.
    Without this, "the chain works" and "publication stopped reading decisions" are
    indistinguishable.
    """
    seat = _seat(db, "deputy-secretary-of-state")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")
    assertion = _occupies(db, person, seat)

    outcome, run = _record(db, _proposal(assertion, DecisionKind.REJECT))

    assert run.result is not None and run.result.created is True
    assert _count(db, "review_decisions") == 1
    # The decision row IS an authoritative mutation even though nothing published.
    assert outcome.receipt.commit_state is CommitState.COMMITTED
    assert outcome.receipt.publication_ids == ()
    assert _count(db, "published_facts") == 0
    assert client.get("/v1/officials").json()["data"]["items"] == []
    assert client.get("/v1/seats").json()["data"]["items"][0]["occupancy"]["status"] == "unknown"


def test_a_real_congress_assertion_publishes_through_this_writer(
    client: TestClient, db: Connection
) -> None:
    """The same writer, over real retrieved congressional data.

    The fixture is a verbatim subset of the `congress-legislators` snapshot whose digests
    `docs/grounding/authorities/MANIFEST.json` records — not synthetic rows. The intake lands
    every one of its observations `pending`, as `application/intake.py` says it must; one
    accept here publishes one of them.

    WHAT THIS DOES **NOT** SHOW, stated because the absence is the live finding: the
    `congress-legislators` adapter proposes `REPORTED_MEMBER_OF` observations (person →
    committee) and nothing else, and `/v1/officials` answers from published `OCCUPIES` facts.
    So the fact below is genuinely published and genuinely not served by this endpoint — and
    the reason asserted is the DATA (no `OCCUPIES` fact exists), not the read surface's
    coverage, so this test stays true if `REPORTED_MEMBER_OF` later gets a surface of its own.
    """
    batch = cl.build(load(FIXTURE))
    intake_run = app_intake.IntakeRun(batch=batch)
    execute(
        db,
        app_intake.envelope(batch, dataset_id=DATASET, dataset_epoch=EPOCH),
        actor_id="cli:intake:congress-legislators",
        body=intake_run.body,
    )
    assert intake_run.result is not None and intake_run.result.assertions_created > 0
    assert _count(db, "review_decisions") == 0
    assert _count(db, "published_facts") == 0, "intake published something, which it must not"

    assertion = db.execute(
        text(
            "SELECT id, claim_kind FROM assertions"
            " WHERE dataset_id = :d AND predicate = :p ORDER BY id LIMIT 1"
        ),
        {"d": DATASET, "p": Predicate.REPORTED_MEMBER_OF.value},
    ).one()
    assert assertion.claim_kind == ClaimKind.REPORTED_OBSERVATION.value

    outcome, run = _record(db, _proposal(assertion.id))

    assert run.result is not None and run.result.created is True
    assert len(outcome.receipt.publication_ids) == 1, outcome.receipt.to_json()
    assert _count(db, "published_facts") == 1
    published = db.execute(
        text(
            "SELECT v.predicate, v.subject_id, v.object_id, v.exclusivity_note"
            " FROM published_facts AS p"
            " JOIN fact_versions AS v ON v.publication_id = p.publication_id"
            " WHERE p.dataset_id = :d"
        ),
        {"d": DATASET},
    ).one()
    assert published.predicate == Predicate.REPORTED_MEMBER_OF.value
    assert published.exclusivity_note == "not an occupancy fact: exclusivity does not apply"

    # The measured consequence for the institutional map, and WHY.
    assert _count(db, "fact_versions", f"predicate = '{Predicate.OCCUPIES.value}'") == 0
    assert client.get("/v1/officials").json()["data"]["items"] == [], (
        "an officeholder appeared without any published OCCUPIES fact, which would mean "
        "`/v1/officials` is answering from something other than published tenure"
    )


# ──────────────────────────────────────────────────────────────────────────────
# Idempotence — both layers, against rows and revisions
# ──────────────────────────────────────────────────────────────────────────────


def test_the_same_command_twice_replays_and_writes_nothing_the_second_time(
    db: Connection,
) -> None:
    """LAYER 1. `command_id` is derived, so a re-issue is a REPLAY: the body never runs.

    SPEC §9.1: "The same key and canonical payload return the original committed receipt."
    Asserted on the receipt BYTES rather than field by field, so a recomputed response that
    merely looks similar fails.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000003"),
        _seat(db, "under-secretary-of-state"),
    )
    proposal = _proposal(assertion)

    first, first_run = _record(db, proposal)
    second, second_run = _record(db, proposal)

    assert first.replayed is False and second.replayed is True
    assert second.receipt.to_json() == first.receipt.to_json()
    assert second_run.result is None, (
        "the body ran on a replay. `result` must stay None, because a zero-filled result is "
        "indistinguishable from a body that ran and found the row already there."
    )
    assert first_run.result is not None
    assert _count(db, "review_decisions") == 1
    assert _count(db, "published_facts") == 1
    assert _revision(db) == 1


def test_a_fresh_command_id_on_the_same_decision_allocates_no_revision(db: Connection) -> None:
    """LAYER 2, and this is the one that holds when a client regenerates its key.

    The body DOES run, finds `review_decisions.id` — content-derived — already present, and
    reports `state_changed=False`. POSTGRES_PROJECTION.md §3: such a replay "must not create
    duplicate domain facts/events or an unnecessary authoritative revision."

    The `no_op` receipt is the other half: `Receipt.__post_init__` refuses a no-op that
    carries a revision, so a committed receipt here would be a type error rather than a
    silently extra revision.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000004"),
        _seat(db, "assistant-secretary-of-state"),
    )
    proposal = _proposal(assertion)

    _record(db, proposal)
    assert _revision(db) == 1

    second, run = _record(db, proposal, command_id="urn:catalyst:gov-os:command:decision:fresh")

    assert second.replayed is False, "a different key must not replay"
    assert run.result is not None and run.result.created is False
    assert second.receipt.commit_state is CommitState.NO_OP
    assert second.receipt.committed_revision is None
    assert _count(db, "review_decisions") == 1
    assert _count(db, "published_facts") == 1
    assert _revision(db) == 1
    assert _count(db, "domain_events") == 1, "a no-op emitted an event"


# ──────────────────────────────────────────────────────────────────────────────
# Append-only, and the supersession DAG
# ──────────────────────────────────────────────────────────────────────────────


def test_a_changed_mind_appends_a_superseding_decision_and_withdraws_the_fact(
    client: TestClient, db: Connection
) -> None:
    """THE REVERSAL PATH, which is an append and never an edit.

    `review_decisions` is append-only by trigger, so there is no UPDATE to make. A reject
    carrying `supersedes_decision_id` removes the accept from the standing set — the leaves of
    the supersession DAG, `assessment.standing_decisions` — and R1 then withdraws the fact:
    the pointer is DELETED rather than repointed, so a reader that forgets a filter withholds
    instead of drawing a retracted institutional edge.

    THE ORIGINAL ROW IS ASSERTED UNCHANGED BY ITS PHYSICAL TUPLE LOCATION. MVCC gives a new
    `ctid` for an UPDATE writing identical values, so `ctid` is the only way to tell "not
    touched" from "rewritten with the same content" inside one transaction — and an
    implementation that reversed a decision by editing it in place would pass every other
    assertion here.
    """
    seat = _seat(db, "ambassador-at-large")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000005")
    assertion = _occupies(db, person, seat)

    _, accept_run = _record(db, _proposal(assertion))
    assert accept_run.result is not None
    accept_id = accept_run.result.decision_id
    assert _count(db, "published_facts") == 1

    before_ctid = db.execute(
        text("SELECT ctid FROM review_decisions WHERE id = :i"), {"i": accept_id}
    ).scalar_one()

    outcome, reject_run = _record(
        db,
        _proposal(
            assertion,
            DecisionKind.REJECT,
            reason="the committee reorganised; this roster row was superseded upstream",
            supersedes=accept_id,
        ),
    )

    assert reject_run.result is not None and reject_run.result.created is True
    assert _count(db, "review_decisions") == 2, "a reversal wrote one row, so it was an edit"
    assert (
        db.execute(
            text("SELECT ctid FROM review_decisions WHERE id = :i"), {"i": accept_id}
        ).scalar_one()
        == before_ctid
    ), "the superseded decision's row was rewritten. It is append-only; nothing may touch it."

    assert outcome.receipt.commit_state is CommitState.COMMITTED
    assert _count(db, "published_facts") == 0, "the pointer survived a reject"
    # The terminal VERSION remains — withdrawal appends, it does not delete history.
    assert _count(db, "fact_versions", "withdrawn") == 1
    assert client.get("/v1/officials").json()["data"]["items"] == []
    assert client.get("/v1/seats").json()["data"]["items"][0]["occupancy"]["status"] == "unknown"


def test_a_supersession_naming_another_assertions_decision_is_refused(db: Connection) -> None:
    """A decision may only supersede one on the SAME assertion.

    `fk_review_decisions_supersedes_same_assertion` is the authority — the foreign key was
    widened to `(id, assertion_id)` because a decision on assertion A superseding one on B
    left B's reduction, which queries by `assertion_id`, blind to the override. Refused here
    before the INSERT so the coherence gate below is evaluated against the real standing set.
    """
    seat = _seat(db, "chief-of-protocol")
    first = _occupies(
        db, _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000001"), seat
    )
    other_seat = _seat(db, "chief-of-mission")
    second = _occupies(
        db, _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002"), other_seat
    )

    _, run = _record(db, _proposal(first))
    assert run.result is not None

    with pytest.raises(DecisionRefused, match="only supersede one on the SAME assertion"):
        _record(db, _proposal(second, DecisionKind.REJECT, supersedes=run.result.decision_id))
    assert _count(db, "review_decisions") == 1


def test_a_supersession_naming_nothing_is_refused(db: Connection) -> None:
    """An edge to a decision that does not exist reverses nothing."""
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000003"),
        _seat(db, "legal-adviser"),
    )
    with pytest.raises(DecisionRefused, match="names no recorded decision"):
        _record(
            db,
            _proposal(
                assertion,
                DecisionKind.REJECT,
                supersedes="urn:catalyst:gov-os:decision:sha256:" + "ff" * 32,
            ),
        )
    assert _count(db, "review_decisions") == 0


# ──────────────────────────────────────────────────────────────────────────────
# A contradictory standing set is REFUSED, not resolved
# ──────────────────────────────────────────────────────────────────────────────


def test_a_decision_that_would_contradict_a_standing_accept_is_refused(db: Connection) -> None:
    """SPEC §5.5: no "arbitrary score as an undocumented conflict resolution rule".

    `assessment.reduce` raises `AmbiguousDecisionSet` for a standing accept beside a standing
    reject, and refuses rather than resolving because there is NO TOTAL ORDER over
    `review_decisions` to tiebreak by — `recorded_at` is not unique, `revision` is shared by
    every decision in one command, and ordering by `id` would be a lexicographic sort of a
    digest deciding whether a named representative holds office.

    So the writer refuses too, at the one moment the operator can fix it, and the refusal
    NAMES the remedy. Nothing is written, nothing is chosen, and the standing set is left
    exactly as it was — which is what distinguishes "refused" from "resolved".
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "cccccccc-0000-4000-8000-000000000001"),
        _seat(db, "inspector-general"),
    )
    _record(db, _proposal(assertion))
    revision_before = _revision(db)

    with pytest.raises(DecisionRefused, match="supersede the decision you are overriding"):
        _record(db, _proposal(assertion, DecisionKind.REJECT))

    assert _count(db, "review_decisions") == 1
    assert _count(db, "published_facts") == 1, "the refused write disturbed the standing set"
    assert _revision(db) == revision_before


def test_two_accepts_at_different_modes_are_not_contradictory(db: Connection) -> None:
    """THE CONTROL. SPEC §5.2 lets one assertion stand accepted at several modes.

    Without this, the refusal above is satisfied by a writer that refuses every second
    decision — a worse defect than the one it guards. `strongest_publishable_mode` then
    publishes the institutional one, so the pair must also produce exactly one fact.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "cccccccc-0000-4000-8000-000000000002"),
        _seat(db, "counselor"),
    )
    _record(db, _proposal(assertion, mode=PublicationMode.EXPLORATORY))
    outcome, run = _record(db, _proposal(assertion, mode=PublicationMode.INSTITUTIONAL))

    assert run.result is not None and run.result.created is True
    assert _count(db, "review_decisions") == 2
    assert _count(db, "published_facts") == 1
    assert (
        db.execute(
            text(
                "SELECT v.publication_mode FROM published_facts AS p"
                " JOIN fact_versions AS v ON v.publication_id = p.publication_id"
                " WHERE p.dataset_id = :d"
            ),
            {"d": DATASET},
        ).scalar_one()
        == PublicationMode.INSTITUTIONAL.value
    )
    assert outcome.receipt.commit_state is CommitState.COMMITTED


def test_one_contradictory_assertion_does_not_block_an_unrelated_write(db: Connection) -> None:
    """A refusal is scoped to the assertion it is about.

    `domain/publication.plan` already catches `AmbiguousDecisionSet` per assertion so one bad
    set cannot abort the dataset's other writes. The write-time gate must have the same
    scope: a dataset carrying a contradictory set — written before this gate existed, or by
    the seed — must stay writable for every other claim.
    """
    poisoned = _occupies(
        db,
        _entity(db, EntityType.PERSON, "cccccccc-0000-4000-8000-000000000003"),
        _seat(db, "ombudsman"),
    )
    healthy_seat = _seat(db, "archivist")
    healthy_person = _entity(db, EntityType.PERSON, "cccccccc-0000-4000-8000-000000000004")
    healthy = _occupies(db, healthy_person, healthy_seat)

    # A contradictory pair written DIRECTLY, the way rows that predate this gate exist.
    for kind, mode in (
        (DecisionKind.ACCEPT, PublicationMode.INSTITUTIONAL),
        (DecisionKind.REJECT, None),
    ):
        db.execute(
            text(
                "INSERT INTO review_decisions (id, dataset_id, assertion_id, decision,"
                " decision_actor_id, actor_kind, reason, recorded_at, revision,"
                " checks, publication_mode)"
                " VALUES (:i, :d, :a, :k, :actor, 'human', 'written before the gate', now(),"
                " 1, '[]'::jsonb, :m)"
            ),
            {
                "i": f"urn:legacy:{kind.value}",
                "d": DATASET,
                "a": poisoned,
                "k": kind.value,
                "actor": ACTOR,
                "m": None if mode is None else mode.value,
            },
        )

    outcome, run = _record(db, _proposal(healthy))

    assert run.result is not None and run.result.created is True
    assert len(outcome.receipt.publication_ids) == 1, (
        f"one assertion's contradictory decision set stopped an unrelated claim from "
        f"publishing: {outcome.receipt.to_json()}"
    )
    # The poisoned assertion is reported, not silently skipped.
    assert _count(db, "publication_findings", "kind = 'ambiguous_decisions'") == 1


# ──────────────────────────────────────────────────────────────────────────────
# `publication_mode` is policy's — SPEC §5.2, §5.4
# ──────────────────────────────────────────────────────────────────────────────


def test_an_inadmissible_mode_raises_rather_than_being_downgraded(db: Connection) -> None:
    """SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it
    institutional fact."

    The claim kind is read from STORAGE inside the transaction, not taken from the caller —
    the gate is only a gate if it runs against what the assertion actually is. And it RAISES:
    writing `exploratory` instead "would hide a policy bug behind a working-looking
    publication", and filtering the mode out would publish nothing while reporting success.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "dddddddd-0000-4000-8000-000000000001"),
        _seat(db, "special-envoy"),
        claim_kind=ClaimKind.HYPOTHESIS,
    )
    with pytest.raises(InadmissibleClaimKind, match="may not be accepted at"):
        _record(db, _proposal(assertion, mode=PublicationMode.INSTITUTIONAL))
    assert _count(db, "review_decisions") == 0
    assert _revision(db) == 0


def test_the_admissible_mode_for_the_same_hypothesis_is_recorded(db: Connection) -> None:
    """THE CONTROL for the refusal above: `hypothesis` at `exploratory` is legal (SPEC §5.2).

    It also publishes, at `exploratory` — and `/v1/officials` would not serve it, because the
    read surface is institutional-only. That separation is the point of the mode.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "dddddddd-0000-4000-8000-000000000002"),
        _seat(db, "roving-ambassador"),
        claim_kind=ClaimKind.HYPOTHESIS,
    )
    _, run = _record(db, _proposal(assertion, mode=PublicationMode.EXPLORATORY))

    assert run.result is not None and run.result.created is True
    assert _count(db, "published_facts") == 1
    assert (
        db.execute(
            text(
                "SELECT v.exclusivity_note FROM published_facts AS p"
                " JOIN fact_versions AS v ON v.publication_id = p.publication_id"
                " WHERE p.dataset_id = :d"
            ),
            {"d": DATASET},
        ).scalar_one()
        == "published at a non-institutional mode: exclusivity applies to institutional tenures only"
    )


# ──────────────────────────────────────────────────────────────────────────────
# SPEC §5.4's recorded checks, read back by the ONE reader that imposes a shape
# ──────────────────────────────────────────────────────────────────────────────


def test_a_machine_accept_grants_only_with_an_attested_conflict_scan(db: Connection) -> None:
    """THE PROOF THAT THIS WRITER'S `checks` SHAPE IS THE ONE PUBLICATION READS.

    `review_decisions.checks` carries no schema beyond `jsonb_array_length > 0`, so
    `application/publication.py::_checks` is the first and authoritative reader — and it
    REFUSES an entry it cannot read rather than guessing. If this writer's shape were wrong,
    the publication pass below would raise `PublicationRefused` instead of publishing, so this
    test is the shape contract rather than a restatement of it.

    The behaviour it pins is SPEC §5.4's: machine acceptance needs a recorded, PASSING conflict
    scan, because the reducer refuses to infer "no conflict" from an empty conflict table.
    `no_disqualifying_conflict` is the spec fixture's own check name.
    """
    seat = _seat(db, "chief-financial-officer")
    person = _entity(db, EntityType.PERSON, "eeeeeeee-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)

    # A machine accept whose scan is recorded as FAILED: stored, and withholding.
    outcome, run = _record(
        db,
        _proposal(
            assertion,
            actor_kind=ActorKind.POLICY_SERVICE,
            policy_id="roster-policy",
            policy_version="v1",
            checks=(RecordedCheck(check=CONFLICT_CHECK, outcome="fail"),),
        ),
    )
    assert run.result is not None and run.result.created is True
    assert outcome.receipt.publication_ids == (), "a failed check granted publication"
    assert _count(db, "published_facts") == 0
    stored = db.execute(
        text("SELECT checks FROM review_decisions WHERE id = :i"), {"i": run.result.decision_id}
    ).scalar_one()
    assert stored == [{"check": CONFLICT_CHECK, "outcome": "fail"}]

    # The PASSING scan, as a second decision superseding the first. One accept stands.
    second, second_run = _record(
        db,
        _proposal(
            assertion,
            actor_kind=ActorKind.POLICY_SERVICE,
            policy_id="roster-policy",
            policy_version="v2",
            reason="re-ran the conflict scan after the roster corrected upstream",
            supersedes=run.result.decision_id,
            checks=(RecordedCheck(check=CONFLICT_CHECK, outcome=PASS),),
        ),
    )
    assert second_run.result is not None and second_run.result.created is True
    assert len(second.receipt.publication_ids) == 1, (
        f"an attested machine accept published nothing: {second.receipt.to_json()}"
    )
    assert _count(db, "published_facts") == 1


def test_a_machine_accept_with_no_recorded_checks_is_refused_at_the_write(db: Connection) -> None:
    """SPEC §5.4's machine standard, before the row exists.

    `machine_acceptance_needs_policy_and_checks` refuses it in the database too; this refusal
    is reachable without triggering an IntegrityError, so the operator is told which of the
    three requirements is missing rather than a constraint name.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "eeeeeeee-0000-4000-8000-000000000002"),
        _seat(db, "chief-information-officer"),
    )
    with pytest.raises(DecisionRefused, match="checks"):
        _record(
            db,
            _proposal(
                assertion,
                actor_kind=ActorKind.POLICY_SERVICE,
                policy_id="roster-policy",
                policy_version="v1",
            ),
        )
    assert _count(db, "review_decisions") == 0


# ──────────────────────────────────────────────────────────────────────────────
# The actor, and dataset isolation
# ──────────────────────────────────────────────────────────────────────────────


def test_a_decision_naming_a_different_actor_than_the_boundary_is_refused(
    db: Connection,
) -> None:
    """SPEC §5.4 makes the principal part of what a human acceptance IS.

    `execute()` is given the authenticated actor independently of the proposal, so a receipt
    naming one principal while the stored decision named another is two records of one event.
    There is no way to tell which is the real principal, so this refuses rather than picking —
    picking would be forging a signature on a decision.
    """
    assertion = _occupies(
        db,
        _entity(db, EntityType.PERSON, "ffffffff-0000-4000-8000-000000000001"),
        _seat(db, "chief-economist"),
    )
    with pytest.raises(DecisionRefused, match="Pass the same authenticated identity"):
        _record(db, _proposal(assertion, actor=ACTOR), actor_id=OTHER_ACTOR)
    assert _count(db, "review_decisions") == 0


def test_a_decision_on_an_assertion_in_another_dataset_is_refused(db: Connection) -> None:
    """SPEC §17.3's isolation row, which no foreign key covers.

    `review_decisions.assertion_id` points at `assertions.id` alone, so the database will
    accept a `demo` decision on a `federal` assertion — and the publication pass reads
    decisions `WHERE dataset_id = :dataset_id`, so such a row would be read by neither
    dataset's pass. Stored and invisible is worse than refused.
    """
    seed_dataset(db, dataset_id="other", epoch="00000000-0000-4000-8000-00000000beef")
    foreign_seat = _seat(db, "foreign-seat", dataset="other")
    foreign_person = _entity(
        db, EntityType.PERSON, "ffffffff-0000-4000-8000-000000000002", dataset="other"
    )
    foreign = _occupies(db, foreign_person, foreign_seat, dataset="other")

    with pytest.raises(DecisionRefused, match="is in dataset 'other'"):
        _record(db, _proposal(foreign))
    assert _count(db, "review_decisions") == 0


def test_a_decision_on_no_assertion_at_all_is_refused(db: Connection) -> None:
    """A decision is ABOUT a claim. One about nothing is a review record nothing can read."""
    with pytest.raises(DecisionRefused, match="no assertion"):
        _record(db, _proposal("urn:assertion:does-not-exist"))
    assert _count(db, "review_decisions") == 0


# ──────────────────────────────────────────────────────────────────────────────
# Nothing published is not a failure
# ──────────────────────────────────────────────────────────────────────────────


def test_an_accept_under_an_unresolved_conflict_is_demoted_not_published(
    client: TestClient, db: Connection
) -> None:
    """SPEC §5.5: a contested claim does not publish as institutional fact.

    The writer records the accept — it is a real decision and refusing it would lose it — and
    the reducer demotes to `disputed`. This is the one path where a committed decision
    publishes nothing and that is the correct answer, so the receipt's empty
    `publication_ids` must not be read as a failure.
    """
    seat = _seat(db, "comptroller")
    person = _entity(db, EntityType.PERSON, "11111111-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    conflict = f"urn:catalyst:gov-os:conflict:sha256:{'1a' * 32}"
    db.execute(
        text(
            "INSERT INTO conflicts (id, dataset_id, conflict_kind, detected_at_revision)"
            " VALUES (:i, :d, :k, 1)"
        ),
        {"i": conflict, "d": DATASET, "k": ConflictKind.OCCUPANCY_EXCLUSIVITY.value},
    )
    db.execute(
        text("INSERT INTO conflict_members (conflict_id, assertion_id) VALUES (:c, :a)"),
        {"c": conflict, "a": assertion},
    )

    outcome, run = _record(db, _proposal(assertion))

    assert run.result is not None and run.result.created is True
    assert outcome.receipt.commit_state is CommitState.COMMITTED
    assert outcome.receipt.publication_ids == ()
    assert _count(db, "published_facts") == 0
    assert client.get("/v1/seats").json()["data"]["items"][0]["occupancy"]["status"] == "unknown"
