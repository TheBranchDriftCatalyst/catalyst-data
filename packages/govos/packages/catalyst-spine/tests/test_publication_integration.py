"""The R1 publication WRITE PATH, against a real PostgreSQL. SPEC §7.1 R1, §7.4, §9.2.

The planner is unit-tested in `test_publication.py` and needs no database. Everything here
needs one, because every claim in this file is about something only a live PostgreSQL can
decide:

- `test_a_second_pass_over_unchanged_inputs_writes_nothing_at_all` — IDEMPOTENCE, asserted
  on physical tuple locations. MVCC gives a new `ctid` for an UPDATE that writes identical
  values, so `ctid` is the only way to tell "nothing was written" from "written again with
  the same content" inside one transaction. Without it, an upsert-everything implementation
  passes every other test in this file.
- `test_the_database_refuses_an_insert_before_the_delete` — the reason the write order is
  what it is. The exclusion constraint on `published_tenures` is NOT DEFERRABLE, so an
  ordinary succession is a legal final state that PostgreSQL refuses mid-transaction if the
  INSERT is issued first. This test watches it refuse.
- the append-only trigger on `fact_versions`, the composite pointer foreign key, and the
  `exclusivity_follows_cardinality` CHECK — none of which exists outside a real database.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text

from catalyst_spine.api import reads, schemas
from catalyst_spine.application import publication as app_publication
from catalyst_spine.application.command_boundary import (
    CommandContext,
    Mutation,
    execute,
)
from catalyst_spine.domain import fact_identity
from catalyst_spine.domain.assessment import CONFLICT_CHECK
from catalyst_spine.domain.commands import CommandEnvelope, CommandKind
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
    SourceKind,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import DatedInterval

from .conftest import seed_rules

pytestmark = pytest.mark.integration

# Duplicated rather than imported from `conftest`, for the reason recorded in
# `test_schema_integration.py`: pytest runs with `--import-mode=importlib`, under which
# `from conftest import ...` is not a supported import path.
DATASET = "test"
EPOCH = "00000000-0000-4000-8000-000000000001"
ACTOR = "urn:catalyst:gov-os:actor:test-operator"

FROM = dt.date(2021, 1, 20)
TO = dt.date(2025, 1, 20)
#: Overlaps `[FROM, TO)` deliberately — a successor arriving before the predecessor's
#: recorded end is what makes the exclusion constraint fire if the INSERT comes first.
LATER_FROM = dt.date(2023, 1, 20)

#: The tables a publication writes about the FACT, as opposed to about its support. Restored
#: together by `_restore` to reconstruct a pre-ledger published state.
_PUBLISHED_FACT_TABLES = ("fact_versions", "published_facts", "published_tenures")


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


# ──────────────────────────────────────────────────────────────────────────────
# Row builders. Minimal valid rows, so a failure is about the thing under test.
# ──────────────────────────────────────────────────────────────────────────────


def _entity(db: Connection, entity_type: EntityType, slug: str) -> str:
    entity_id = f"urn:catalyst:gov-os:{entity_type.value}:us-federal:{slug}"
    db.execute(
        text(
            "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
            " lifecycle_status) VALUES (:i, :d, :t, :n, :l)"
        ),
        {
            "i": entity_id,
            "d": DATASET,
            "t": entity_type.value,
            "n": slug.replace("-", " ").title(),
            "l": LifecycleStatus.ACTIVE.value,
        },
    )
    return entity_id


def _seat(
    db: Connection,
    slug: str,
    *,
    cardinality: int = 1,
    openness: CardinalityOpenness = CardinalityOpenness.FIXED,
) -> str:
    seat_id = _entity(db, EntityType.SEAT, slug)
    db.execute(
        text(
            "INSERT INTO seats (id, dataset_id, entity_type, cardinality,"
            " cardinality_basis, cardinality_openness, selection_method)"
            " VALUES (:i, :d, 'seat', :c, :b, :o, :s)"
        ),
        {
            "i": seat_id,
            "d": DATASET,
            "c": cardinality,
            # `fixed_cardinality_requires_a_retrieved_basis` is a biconditional: `fixed`
            # is unavailable without a retrieved instrument, and nothing else may carry one.
            "b": "28 U.S.C. §1" if openness is CardinalityOpenness.FIXED else None,
            "o": openness.value,
            "s": SelectionMethod.PRESIDENTIAL_NOMINATION_SENATE_CONSENT.value,
        },
    )
    return seat_id


def _occupies(
    db: Connection,
    person_id: str,
    seat_id: str,
    *,
    valid_from: dt.date | None = FROM,
    valid_to: dt.date | None = TO,
    end_openness: EndOpenness | None = None,
    start_openness: StartOpenness | None = None,
    capacity: str | None = Capacity.SUBSTANTIVE.value,
) -> str:
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, end_openness, start_openness,"
            " asserted_by, production_method, claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, :eo, :so, 'test', :pm, :ck,"
            " CAST(:q AS jsonb))"
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": person_id,
            "p": Predicate.OCCUPIES.value,
            "o": seat_id,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": valid_from,
            "vt": valid_to,
            "eo": end_openness.value if end_openness else None,
            "so": start_openness.value if start_openness else None,
            "pm": ProductionMethod.STRUCTURED_EXTRACTION.value,
            "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
            "q": "{}" if capacity is None else f'{{"capacity": "{capacity}"}}',
        },
    )
    return assertion_id


def _heads(
    db: Connection,
    person_id: str,
    org_id: str,
    *,
    via_seat: str | None,
) -> str:
    """One stored `HEADS` assertion. `via_seat` is the QUALIFIER, because there is no column.

    `assertions` has no `via_seat_id`; the seat reaches the planner only through the
    `qualifiers` JSONB, as `PREDICATES[HEADS].required_qualifiers` declares. And `via_seat=None`
    really does insert — `ck_assertions_predicate_enum` admits `HEADS`, the qualifier
    requirement is enforced in `domain/intake.py` and `domain/validation.py` rather than here,
    and nothing on this table ties the two together. That the INSERT succeeds is half the
    point of the test below.
    """
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    qualifiers: dict[str, str] = {"leadership_kind": "executive_head"}
    if via_seat is not None:
        qualifiers["via_seat"] = via_seat
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, asserted_by, production_method,"
            " claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, 'test', :pm, :ck,"
            " CAST(:q AS jsonb))"
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": person_id,
            "p": Predicate.HEADS.value,
            "o": org_id,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": FROM,
            "vt": TO,
            "pm": ProductionMethod.RULE_DERIVATION.value,
            "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
            "q": json.dumps(qualifiers, sort_keys=True),
        },
    )
    return assertion_id


def _decide(
    db: Connection,
    assertion_id: str,
    kind: DecisionKind,
    *,
    mode: PublicationMode | None = PublicationMode.INSTITUTIONAL,
    supersedes: str | None = None,
    checks: str | None = None,
) -> str:
    """One `review_decisions` row.

    An ACCEPT carries the attested conflict scan in SPEC's own fixture shape —
    `{"check": ..., "outcome": "pass"}` — because the reducer refuses to infer "no
    conflict" from an empty table, so an accept without it withholds and every test here
    would see zero facts.
    """
    decision_id = f"urn:decision:{uuid.uuid4()}"
    if checks is None:
        checks = f'[{{"check": "{CONFLICT_CHECK}", "outcome": "pass"}}]'
    db.execute(
        text(
            "INSERT INTO review_decisions (id, dataset_id, assertion_id, decision,"
            " decision_actor_id, actor_kind, reason, recorded_at, revision,"
            " supersedes_decision_id, checks, publication_mode)"
            " VALUES (:i, :d, :a, :k, 'a-human', :ak, 'because a test said so', :now, 1,"
            " :sup, CAST(:c AS jsonb), :m)"
        ),
        {
            "i": decision_id,
            "d": DATASET,
            "a": assertion_id,
            "k": kind.value,
            "ak": ActorKind.HUMAN.value,
            "now": datetime.now(UTC),
            "sup": supersedes,
            "c": checks,
            # `only_an_accept_grants_a_publication_mode` is a biconditional.
            "m": mode.value if kind is DecisionKind.ACCEPT and mode is not None else None,
        },
    )
    return decision_id


def _publish(db: Connection, revision: int = 1) -> app_publication.PublicationOutcome:
    return app_publication.publish(db, dataset_id=DATASET, revision=revision)


def _ctids(db: Connection) -> dict[str, list[tuple[str, str]]]:
    """Every row this module writes, as `(key, ctid)` pairs per table.

    The physical tuple location CHANGES ON ANY WRITE, including an UPDATE that stores
    identical values, because MVCC creates a new row version rather than editing in place.
    That is what makes "no statement was issued" observable inside a single transaction,
    where `updated_at` and row counts both cannot see it.
    """
    return {
        table: [
            (str(row[0]), str(row[1]))
            for row in db.execute(
                text(f"SELECT {key}, ctid FROM {table} WHERE dataset_id = :d ORDER BY {key}"),
                {"d": DATASET},
            )
        ]
        for table, key in (
            ("published_facts", "fact_id"),
            ("fact_versions", "publication_id"),
            ("published_tenures", "id"),
            ("publication_findings", "finding_id"),
        )
    }


def _one(db: Connection, sql: str, **params: Any) -> Any:
    return db.execute(text(sql), {"d": DATASET, **params}).one()


def _count(db: Connection, table: str) -> int:
    return int(
        db.execute(
            text(f"SELECT count(*) FROM {table} WHERE dataset_id = :d"), {"d": DATASET}
        ).scalar_one()
    )


# ──────────────────────────────────────────────────────────────────────────────
# The control: a publication actually happens
# ──────────────────────────────────────────────────────────────────────────────


def test_an_accepted_assertion_publishes_a_version_a_pointer_and_a_tenure(
    db: Connection,
) -> None:
    """THE CONTROL FOR EVERY OTHER TEST HERE.

    If no input could ever produce a published fact, the idempotence test below would pass
    against a `publish()` that returned immediately — which is a worse defect than the one
    it checks for and would be invisible without this.

    `exclusivity_state` is asserted to be `enforced_by_database` AND the note asserted
    absent: the whole point of the three-valued state is that "published and silently
    unchecked" must be distinguishable from "published and verified", so a control that
    accepted either would pin nothing.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    _decide(db, _occupies(db, person, seat), DecisionKind.ACCEPT)

    outcome = _publish(db)

    assert outcome.state_changed is True
    assert len(outcome.published) == 1
    assert outcome.republished == ()
    assert outcome.withdrawn == ()
    assert outcome.tenures_written == 1
    assert outcome.tenures_removed == 0
    assert outcome.findings_opened == 0

    pointer = _one(
        db,
        "SELECT fact_id, publication_id, revision FROM published_facts WHERE dataset_id = :d",
    )
    assert pointer.publication_id == outcome.published[0]
    assert pointer.revision == 1

    version = _one(
        db,
        "SELECT * FROM fact_versions WHERE dataset_id = :d AND publication_id = :p",
        p=pointer.publication_id,
    )
    assert version.fact_id == pointer.fact_id
    assert version.subject_id == person
    assert version.object_id == seat
    assert version.literal_value is None
    assert version.predicate == Predicate.OCCUPIES.value
    assert version.publication_mode == PublicationMode.INSTITUTIONAL.value
    assert version.withdrawn is False
    assert version.withdrawal_reason is None
    assert version.valid_from == FROM
    assert version.valid_to == TO
    assert version.exclusivity_state == ExclusivityState.ENFORCED_BY_DATABASE.value
    assert version.exclusivity_note is None, "an enforced state must carry no excuse"
    assert version.explanation["rule"] == {
        "id": app_publication.R1_RULE_ID,
        "version": app_publication.R1_RULE_VERSION,
    }

    tenure = _one(db, "SELECT * FROM published_tenures WHERE dataset_id = :d")
    assert tenure.seat_id == seat
    assert tenure.person_id == person
    assert tenure.capacity == Capacity.SUBSTANTIVE.value
    assert tenure.cardinality_at_publication == 1
    assert tenure.exclusivity_enforced is True
    assert tenure.publication_id == pointer.publication_id
    # Half-open, and stored as written. An inclusive upper bound would be canonicalised to
    # `[a, b+1)` and would then overlap a successor starting on `b` — the silent day shift
    # `published_tenures` records, which no CHECK can see because the row is already
    # normalised by the time a constraint runs. Asserted on the BOUNDS, not on `str()`,
    # since the driver's rendering is not the thing under test.
    assert (tenure.tenure.lower, tenure.tenure.upper) == (FROM, TO)
    assert tenure.tenure.bounds == "[)"


def test_a_withheld_assertion_publishes_nothing(db: Connection) -> None:
    """THE CONTROL IN THE OTHER DIRECTION, and the withholding default.

    An assertion with no decisions reduces to `pending`, which publishes nothing and is not
    a finding — "never triaged" is not a defect. Without this, a `publish()` that published
    everything it read would pass the control above.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")
    _occupies(db, person, seat)

    outcome = _publish(db)

    assert outcome.state_changed is False
    assert outcome.changes == ()
    assert _count(db, "published_facts") == 0
    assert _count(db, "fact_versions") == 0
    assert _count(db, "publication_findings") == 0


# ──────────────────────────────────────────────────────────────────────────────
# IDEMPOTENCE — the point of the whole module
# ──────────────────────────────────────────────────────────────────────────────


def test_a_second_pass_over_unchanged_inputs_writes_nothing_at_all(db: Connection) -> None:
    """POSTGRES_PROJECTION.md §3: a replay "must not create duplicate domain facts/events
    or an unnecessary authoritative revision."

    ASSERTED ON `ctid`, not on row counts. Counts are satisfied by an upsert that rewrites
    every row with identical values, and so is `updated_at` inside one transaction — but
    MVCC gives a rewritten row a new physical location, so `ctid` catches it. An
    implementation that "reconciles" by rebuilding the current-state tables fails here and
    passes everything else in this file.

    The fixture deliberately produces BOTH a published tenure and a FINDING, because the
    two no-ops have different mechanisms: the fact diff compares content-derived ids, while
    a re-detected finding is found by its content-derived `finding_id` and must not have its
    `last_seen_revision` touched — a bump would stamp a revision the boundary then declines
    to allocate.
    """
    singular = _seat(db, "attorney-general")
    collective = _seat(db, "associate-justice", cardinality=8)
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")
    _decide(db, _occupies(db, first, singular), DecisionKind.ACCEPT)
    _decide(db, _occupies(db, second, collective), DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    assert opening.state_changed is True
    assert len(opening.published) == 2
    assert opening.tenures_written == 2
    assert opening.findings_opened == 1, (
        "the collective seat's tenure is not covered by the partial exclusion constraint, "
        "so the planner owes an actionable finding"
    )

    before = _ctids(db)
    first_seen = _one(
        db,
        "SELECT first_seen_revision, last_seen_revision FROM publication_findings"
        " WHERE dataset_id = :d",
    )

    replay = _publish(db, revision=2)

    assert replay.state_changed is False, "an unchanged recompute is not a mutation"
    assert replay == app_publication.PublicationOutcome(), (
        f"a no-op pass must report nothing at all, got {replay}"
    )
    assert _ctids(db) == before, "a no-op pass rewrote at least one row"
    after = _one(
        db,
        "SELECT first_seen_revision, last_seen_revision FROM publication_findings"
        " WHERE dataset_id = :d",
    )
    assert (after.first_seen_revision, after.last_seen_revision) == (
        first_seen.first_seen_revision,
        first_seen.last_seen_revision,
    ), "a re-detected finding must not move either revision on a no-op pass"


def test_a_changing_pass_bumps_last_seen_but_never_first_seen(db: Connection) -> None:
    """THE CONTROL FOR THE FINDING HALF OF THE TEST ABOVE.

    "Never bump `last_seen_revision`" would satisfy that assertion and make the column dead.
    So a pass that DOES change something must move it — and must leave `first_seen_revision`
    alone, because "outstanding for two hundred revisions" and "raised by the command you
    just ran" are different problems and the distinction is the only way into a long queue.
    """
    collective = _seat(db, "associate-justice", cardinality=8)
    singular = _seat(db, "attorney-general")
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")
    _decide(db, _occupies(db, first, collective), DecisionKind.ACCEPT)

    _publish(db, revision=1)
    standing = _one(
        db, "SELECT finding_id, first_seen_revision FROM publication_findings WHERE dataset_id = :d"
    )

    # A second, unrelated publication. The finding above is still derived and unchanged.
    _decide(db, _occupies(db, second, singular), DecisionKind.ACCEPT)
    outcome = _publish(db, revision=2)

    assert outcome.state_changed is True
    assert outcome.findings_opened == 0
    assert outcome.findings_refreshed == 1
    refreshed = _one(
        db,
        "SELECT first_seen_revision, last_seen_revision FROM publication_findings"
        " WHERE dataset_id = :d AND finding_id = :f",
        f=standing.finding_id,
    )
    assert refreshed.first_seen_revision == standing.first_seen_revision == 1
    assert refreshed.last_seen_revision == 2


def test_a_finding_no_longer_derived_is_deleted(db: Connection) -> None:
    """`publication_findings` is a CURRENT-STATE work queue, not an audit log.

    A pass recomputes the whole dataset, so a finding that is no longer re-derived has been
    resolved and its row goes; the append-only history lives in the decision that fixed the
    cause. Keeping resolved findings here would turn a work queue into a log nobody can
    filter.
    """
    collective = _seat(db, "associate-justice", cardinality=8)
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, collective)
    accept = _decide(db, assertion, DecisionKind.ACCEPT)

    _publish(db, revision=1)
    assert _count(db, "publication_findings") == 1

    # SUPERSEDING, not merely appending. A standing {accept, retract} pair contradicts and
    # the reducer refuses to pick — correctly, since SPEC §5.5 forbids an arbitrary
    # tiebreak — so the retraction must name the decision it reverses.
    _decide(db, assertion, DecisionKind.RETRACT, supersedes=accept)
    outcome = _publish(db, revision=2)

    assert outcome.findings_resolved == 1
    assert outcome.findings_opened == 0
    assert _count(db, "publication_findings") == 0


def test_a_findings_only_pass_is_still_an_authoritative_mutation(db: Connection) -> None:
    """A pass whose ONLY output is a discovered problem must still be persisted.

    `PublicationPlan.has_content` counts findings for exactly this reason: under the obvious
    `bool(desired)` reading, the one pass that found something would be the one pass that
    wrote nothing. Here the contradiction publishes no fact at all, and the pass is still a
    mutation.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    # Two STANDING decisions that contradict, neither superseding the other. `assertions`
    # and `review_decisions` happily store this; `reduce` refuses to resolve it.
    _decide(db, assertion, DecisionKind.ACCEPT)
    _decide(db, assertion, DecisionKind.REJECT)

    outcome = _publish(db, revision=1)

    assert outcome.state_changed is True
    assert outcome.published == ()
    assert outcome.findings_opened == 1
    assert outcome.changes == (), "nothing published, so nothing to announce"
    finding = _one(db, "SELECT * FROM publication_findings WHERE dataset_id = :d")
    assert finding.kind == "ambiguous_decisions"
    assert finding.assertion_id == assertion
    assert "supersedes" in finding.detail, "the finding must name the remedy"
    assert _count(db, "published_facts") == 0


# ──────────────────────────────────────────────────────────────────────────────
# DELETE BEFORE INSERT — the non-deferrable exclusion constraint
# ──────────────────────────────────────────────────────────────────────────────


def _swap_fixture(db: Connection) -> tuple[str, str]:
    """One cardinality-1 seat, occupant A published, occupant B accepted and A retracted.

    A and B's intervals OVERLAP, which is what makes the final state legal and the
    intermediate state illegal. Returns `(seat, b_person)`.
    """
    seat = _seat(db, "attorney-general")
    a_person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    b_person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")
    a_assertion = _occupies(db, a_person, seat)
    a_accept = _decide(db, a_assertion, DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    assert opening.tenures_written == 1, "the predecessor must actually be published"

    _decide(db, a_assertion, DecisionKind.RETRACT, supersedes=a_accept)
    _decide(db, _occupies(db, b_person, seat, valid_from=LATER_FROM), DecisionKind.ACCEPT)
    return seat, b_person


def test_one_pass_swaps_two_occupants_of_a_cardinality_one_seat(db: Connection) -> None:
    """THE ORDERING TEST. A supersession on a singular seat, in a single pass.

    A's tenure is removed and B's inserted over an OVERLAPPING range. The final state is
    legal — one substantive occupant — but the exclusion constraint is not deferrable, so
    this only commits if every DELETE is issued before the INSERT that replaces it.

    Reordering the two statements in `application/publication.py` makes this test fail with
    `no_two_substantive_occupants_of_a_singular_seat`; see the next test, which pins that
    the database really does refuse the other order rather than this passing by luck.
    """
    seat, b_person = _swap_fixture(db)

    outcome = _publish(db, revision=2)

    assert outcome.state_changed is True
    assert outcome.tenures_removed == 1
    assert outcome.tenures_written == 1
    assert len(outcome.withdrawn) == 1
    assert len(outcome.published) == 1

    tenure = _one(db, "SELECT * FROM published_tenures WHERE dataset_id = :d")
    assert tenure.person_id == b_person
    assert tenure.seat_id == seat
    assert (tenure.tenure.lower, tenure.tenure.upper) == (LATER_FROM, TO)
    assert _count(db, "published_tenures") == 1
    assert _count(db, "published_facts") == 1


def test_the_database_refuses_an_insert_before_the_delete(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """WHY THE ORDER IS LOAD-BEARING, pinned permanently rather than by experiment.

    The test above passes with the correct order; on its own it cannot say whether the order
    MATTERS. This one takes the same fixture and issues the successor's INSERT while the
    predecessor's row is still live — which is exactly what an implementation that inserted
    first would do — and watches PostgreSQL refuse a final state that is perfectly legal.

    A savepoint is required, not tidy: PostgreSQL aborts the whole transaction on a
    constraint violation, so without one the second half of this test would fail with
    `InFailedSqlTransaction` and blame the schema for the test's own bookkeeping.
    """
    seat, b_person = _swap_fixture(db)

    stale = _one(db, "SELECT id, publication_id FROM published_tenures WHERE dataset_id = :d")
    overlapping = {
        "i": f"urn:tenure:{uuid.uuid4()}",
        "d": DATASET,
        "s": seat,
        "p": b_person,
        "c": Capacity.SUBSTANTIVE.value,
        "pub": stale.publication_id,
    }
    insert = text(
        "INSERT INTO published_tenures (id, dataset_id, seat_id, person_id, capacity,"
        " tenure, end_openness, cardinality_at_publication, exclusivity_enforced,"
        " publication_id, revision)"
        " VALUES (:i, :d, :s, :p, :c,"
        f" daterange(DATE '{LATER_FROM.isoformat()}', DATE '{TO.isoformat()}', '[)'),"
        " NULL, 1, true, :pub, 2)"
    )

    with refuses("no_two_substantive_occupants_of_a_singular_seat"):
        db.execute(insert, overlapping)

    # The same two statements in the other order commit without complaint, so the refusal
    # above is about the ORDER and not about the rows.
    db.execute(
        text("DELETE FROM published_tenures WHERE dataset_id = :d AND id = :i"),
        {"d": DATASET, "i": stale.id},
    )
    db.execute(insert, overlapping)
    assert _count(db, "published_tenures") == 1, (
        "the refusal above must be about the ORDER, not about the rows — if this half also "
        "failed, the test would be pinning an illegal final state instead of a legal one"
    )


# ──────────────────────────────────────────────────────────────────────────────
# Re-versioning and withdrawal — `fact_versions` is append-only
# ──────────────────────────────────────────────────────────────────────────────


def test_a_changed_explanation_appends_a_version_and_repoints_the_pointer(
    db: Connection,
) -> None:
    """SPEC §10.1: publication content is append-only; the current pointer is mutable.

    A second accept changes the DECISION SET, which `publication_id` hashes — so the
    proposition keeps its `fact_id` and gains a version. The pointer moves; the old version
    stays addressable, which is what §7.2's "an old graph edge can still be explained by its
    original immutable records" rests on.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    _decide(db, assertion, DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    _decide(db, assertion, DecisionKind.ACCEPT, mode=PublicationMode.EXPLORATORY)

    outcome = _publish(db, revision=2)

    assert len(outcome.republished) == 1
    assert outcome.published == ()
    assert outcome.republished[0] != opening.published[0]
    assert _count(db, "fact_versions") == 2, "the old version must still be addressable"
    assert _count(db, "published_facts") == 1, "one pointer per proposition"

    pointer = _one(db, "SELECT publication_id, revision FROM published_facts WHERE dataset_id = :d")
    assert pointer.publication_id == outcome.republished[0]
    assert pointer.revision == 2
    # Two standing accepts, institutional and exploratory: SPEC §5.2 permits both, and
    # §7.1 R1 publishes the stronger one.
    mode = db.execute(
        text("SELECT publication_mode FROM fact_versions WHERE publication_id = :p"),
        {"p": pointer.publication_id},
    ).scalar_one()
    assert mode == PublicationMode.INSTITUTIONAL.value
    assert outcome.tenures_removed == 1, "the tenure cites the publication, so it is rebuilt"
    assert outcome.tenures_written == 1
    tenure = _one(db, "SELECT publication_id FROM published_tenures WHERE dataset_id = :d")
    assert tenure.publication_id == pointer.publication_id


def test_withdrawal_appends_a_terminal_version_and_deletes_the_pointer(db: Connection) -> None:
    """SPEC §7.4: "Withdraw a published fact only when no eligible support remains."

    The pointer is DELETED rather than repointed at the terminal version, and that is the
    load-bearing half: a projector that forgot `WHERE NOT withdrawn` would DRAW a withdrawn
    edge under repointing, whereas with the pointer gone the same omission makes the row
    absent from the join and the projector withholds. Withholding is recoverable.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    accept = _decide(db, assertion, DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    _decide(db, assertion, DecisionKind.RETRACT, supersedes=accept)

    outcome = _publish(db, revision=2)

    assert len(outcome.withdrawn) == 1
    assert outcome.tenures_removed == 1
    assert _count(db, "published_facts") == 0
    assert _count(db, "published_tenures") == 0
    assert _count(db, "fact_versions") == 2, "the withdrawal APPENDS; it never deletes"

    terminal = _one(
        db,
        "SELECT * FROM fact_versions WHERE dataset_id = :d AND publication_id = :p",
        p=outcome.withdrawn[0],
    )
    assert terminal.withdrawn is True
    assert terminal.publication_mode is None, "a withdrawn version publishes in no mode"
    assert opening.published[0] in terminal.withdrawal_reason, (
        "the reason must name the publication it withdraws, or two withdrawals of one fact "
        "mint the same publication_id and the second append fails on the primary key"
    )
    # The terminal version RESTATES the proposition: the XOR on object/literal, the
    # HEADS/via_seat biconditional and the temporal shape CHECK all refuse a blanked row.
    assert terminal.subject_id == person
    assert terminal.object_id == seat
    assert terminal.valid_from == FROM
    assert terminal.exclusivity_state == ExclusivityState.NOT_EVALUATED.value
    assert terminal.exclusivity_note


def test_republishing_identical_support_reuses_the_stored_version(db: Connection) -> None:
    """A withdrawn fact republished on IDENTICAL support recomputes the SAME publication_id.

    `fact_versions` is append-only, so the withdrawal never removed that row — a blind
    INSERT would fail on the primary key. POSTGRES_PROJECTION.md §3 names the intended
    behaviour: "re-publishing an unchanged explanation collides on the primary key, which is
    the idempotent no-op rather than a lost write." Here the collision is anticipated rather
    than absorbed by `ON CONFLICT`, so the skip is counted and reportable.

    THE ROUTE MATTERS, and the obvious one does not work: retracting and re-accepting
    APPENDS decisions, and `publication_id` hashes the decision set, so the second accept
    mints a different id. The reachable route is SPEC §5.5's conflict cycle —
    `publication_id` hashes `disputing_conflict_ids`, an unresolved conflict demotes the
    assertion to `disputed` so the fact is withdrawn, and resolving that conflict through a
    decision recorded against the OTHER member leaves this assertion's own decision set
    untouched. The explanation then recomputes byte-for-byte.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    other = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")
    assertion = _occupies(db, person, seat)
    rival = _occupies(db, other, seat, valid_from=LATER_FROM)
    _decide(db, assertion, DecisionKind.ACCEPT)
    opening = _publish(db, revision=1)
    assert len(opening.published) == 1

    conflict_id = f"urn:conflict:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO conflicts (id, dataset_id, conflict_kind, detected_at_revision)"
            " VALUES (:i, :d, :k, 2)"
        ),
        {"i": conflict_id, "d": DATASET, "k": ConflictKind.OCCUPANCY_EXCLUSIVITY.value},
    )
    for member in (assertion, rival):
        db.execute(
            text("INSERT INTO conflict_members (conflict_id, assertion_id) VALUES (:c, :a)"),
            {"c": conflict_id, "a": member},
        )

    demoted = _publish(db, revision=2)
    assert len(demoted.withdrawn) == 1, "an unresolved conflict demotes the assertion"
    assert _count(db, "published_facts") == 0

    # Resolved by a decision on the RIVAL, so this assertion's decision set is unchanged.
    resolution = _decide(db, rival, DecisionKind.REJECT)
    db.execute(
        text("UPDATE conflicts SET resolution_decision_id = :r WHERE id = :i"),
        {"r": resolution, "i": conflict_id},
    )

    outcome = _publish(db, revision=3)

    assert outcome.reinstated == opening.published, (
        f"the identical explanation must be recognised, got {outcome.reinstated}"
    )
    assert outcome.published == ()
    assert outcome.state_changed is True
    assert _count(db, "published_facts") == 1
    assert _count(db, "fact_versions") == 2, "nothing new was appended; only the pointer moved"
    pointer = _one(db, "SELECT publication_id FROM published_facts WHERE dataset_id = :d")
    assert pointer.publication_id == opening.published[0]


# ──────────────────────────────────────────────────────────────────────────────
# The seat-policy correction — gov_os-m2y.6.9
# ──────────────────────────────────────────────────────────────────────────────


def test_a_corrected_seat_cardinality_rebuilds_the_tenure_it_invalidated(
    db: Connection,
) -> None:
    """gov_os-m2y.6.9, and the reason the tenure diff is keyed on CONTENT.

    Correcting a seat from cardinality 1 to 8 — the Associate Justice case ADR-0016 §4
    anticipates — leaves `publication_id` UNTOUCHED, because cardinality is not part of fact
    identity. An upsert guarded on `publication_id` therefore pins
    `cardinality_at_publication` and `exclusivity_enforced` to their first-published values
    forever, and the exclusion constraint's WHERE keys on that flag: the corrected policy
    would silently fail to take effect for every already-published tenure.

    THE KNOWN GAP THIS TEST ALSO PINS: `fact_versions.exclusivity_state` still reads
    `enforced_by_database` afterwards. That column lives on an APPEND-ONLY row and
    `publication_id` does not hash the seat policy, so there is no representable way to
    append a corrected version — the only honest surfaces for the change are the rebuilt
    tenure (asserted here) and the actionable finding (asserted here). Pinned rather than
    left to be rediscovered.
    """
    seat = _seat(db, "associate-justice")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    _decide(db, _occupies(db, person, seat), DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    before = _one(db, "SELECT * FROM published_tenures WHERE dataset_id = :d")
    assert before.cardinality_at_publication == 1
    assert before.exclusivity_enforced is True
    assert _count(db, "publication_findings") == 0

    db.execute(
        text("UPDATE seats SET cardinality = 8 WHERE dataset_id = :d AND id = :i"),
        {"d": DATASET, "i": seat},
    )
    outcome = _publish(db, revision=2)

    assert outcome.state_changed is True
    assert outcome.tenures_removed == 1
    assert outcome.tenures_written == 1
    assert outcome.findings_opened == 1

    after = _one(db, "SELECT * FROM published_tenures WHERE dataset_id = :d")
    assert after.cardinality_at_publication == 8
    assert after.exclusivity_enforced is False, (
        "`exclusivity_follows_cardinality` ties the flag to the number, and the exclusion "
        "constraint's WHERE requires the flag — so a stale flag is a claimed assurance the "
        "database is no longer making"
    )
    assert after.id == before.id, "the surrogate id is derived from the proposition"
    assert after.publication_id == opening.published[0]

    finding = _one(db, "SELECT kind, detail FROM publication_findings WHERE dataset_id = :d")
    assert finding.kind == "exclusivity_not_evaluated"
    assert "cardinality is 8" in finding.detail

    stale = _one(
        db,
        "SELECT exclusivity_state FROM fact_versions WHERE dataset_id = :d AND publication_id = :p",
        p=opening.published[0],
    )
    assert stale.exclusivity_state == ExclusivityState.ENFORCED_BY_DATABASE.value, (
        "KNOWN GAP, not a passing assertion of correctness: fact_versions is append-only "
        "and publication_id does not hash the seat policy, so the exclusivity verdict on an "
        "already-published version cannot be corrected in place or superseded"
    )


# ──────────────────────────────────────────────────────────────────────────────
# Two supports for one proposition
# ──────────────────────────────────────────────────────────────────────────────


def test_two_assertions_of_one_proposition_publish_one_pointer_with_both_premises(
    db: Connection,
) -> None:
    """ORDINARY CORROBORATION, which the planner emits as TWO `DesiredFact`s.

    Two independent sources recording the identical occupancy mint the SAME `fact_id` and
    DIFFERENT `publication_id`s, because each carries its own single derivation.
    `published_facts` holds one pointer per `fact_id`, so the supports are MERGED rather
    than one being dropped — SPEC §7.4 withdraws "only when no eligible support remains",
    and discarding a support path would withdraw a still-supported fact the moment the kept
    assertion was retracted. This test asserts exactly that survival.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    first = _occupies(db, person, seat)
    second = _occupies(db, person, seat)
    first_accept = _decide(db, first, DecisionKind.ACCEPT)
    _decide(db, second, DecisionKind.ACCEPT)

    outcome = _publish(db, revision=1)

    assert len(outcome.published) == 1
    assert _count(db, "published_facts") == 1
    assert _count(db, "fact_versions") == 1
    assert _count(db, "published_tenures") == 1, (
        "one proposition is one tenure, however many assertions support it"
    )
    version = _one(db, "SELECT explanation FROM fact_versions WHERE dataset_id = :d")
    assert sorted(version.explanation["premises"]) == sorted([first, second])
    assert len(version.explanation["derivations"]) == 2
    assert len(version.explanation["decisions"]) == 2

    # Retracting ONE support must not withdraw the fact: the other still stands.
    _decide(db, first, DecisionKind.RETRACT, supersedes=first_accept)
    survived = _publish(db, revision=2)

    assert survived.withdrawn == (), "a fact with remaining eligible support is not withdrawn"
    assert len(survived.republished) == 1
    assert _count(db, "published_facts") == 1
    remaining = _one(
        db,
        "SELECT explanation FROM fact_versions WHERE publication_id = :p",
        p=survived.republished[0],
    )
    assert remaining.explanation["premises"] == [second]


# ──────────────────────────────────────────────────────────────────────────────
# The SPEC §5.5 support ledger, and the evidence chain it is the only route to
# ──────────────────────────────────────────────────────────────────────────────
#
# WHY THESE ARE HERE AND NOT NEXT DOOR. `test_canonical_reads_integration.py` asserts the
# read query over a HAND-BUILT ledger, which is the right shape for testing the query and
# useless for testing whether anything ever writes the ledger — and nothing did. Every
# published fact served `evidence: []` while 1,340 `assertion_evidence` links sat in the same
# database, because `derivations` was empty and the chain `published fact -> derivation ->
# premise assertions -> evidence` starts at a table publication never wrote. These tests run
# the real `publish()` and then resolve evidence through the real reader, so the write and
# the read have to agree with nothing in between to paper over a gap.


def _evidence(db: Connection, assertion_id: str, *, slug: str) -> str:
    """One `evidence_records` row linked to one assertion. Returns its id.

    `assertion_evidence` is the ONLY link between evidence and anything else: there is no
    column anywhere joining evidence to a published fact, which is why the derivation ledger
    is load-bearing rather than merely tidy (SPEC §5.5).
    """
    source_system = _entity(db, EntityType.SOURCE_SYSTEM, f"system-{slug}")
    evidence_id = f"urn:evidence:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO evidence_records (id, dataset_id, source_system_id, source_record_id,"
            " source_kind, source_url, retrieved_at, excerpt)"
            " VALUES (:i, :d, :ss, :sr, :sk, :u, :r, :x)"
        ),
        {
            "i": evidence_id,
            "d": DATASET,
            "ss": source_system,
            "sr": f"record-{slug}",
            "sk": SourceKind.OFFICIAL_PUBLICATION.value,
            "u": "https://example.invalid/notice",
            "r": datetime(2026, 5, 1, tzinfo=UTC),
            "x": "A synthetic excerpt.",
        },
    )
    db.execute(
        text(
            "INSERT INTO assertion_evidence (assertion_id, evidence_id, dataset_id)"
            " VALUES (:a, :e, :d)"
        ),
        {"a": assertion_id, "e": evidence_id, "d": DATASET},
    )
    return evidence_id


def _resolved(db: Connection, fact_id: str) -> reads.FactEvidence:
    """The evidence the production reader finds for one published fact."""
    return reads.PostgresReads(db, DATASET).evidence_for_facts([fact_id])


def test_a_published_facts_evidence_resolves_end_to_end_through_the_real_chain(
    db: Connection,
) -> None:
    """THE P0 TEST. One accepted, evidenced assertion; one publication; evidence resolves.

    THE COUNT IS ASSERTED EXACTLY, not as "non-empty". The bug this covers served an empty
    list, so `>= 1` would catch it — but the DISTINCT in `evidence_for_facts` and the
    one-row-per-premise shape of `derivation_premises` both fail in the other direction, by
    duplicating, and a non-empty assertion is blind to that.

    Every link in the chain is asserted separately as well as end to end, because a single
    end-to-end assertion cannot say WHICH link broke, and the chain has five.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    evidence_id = _evidence(db, assertion, slug="only")
    _decide(db, assertion, DecisionKind.ACCEPT)

    outcome = _publish(db, revision=1)

    assert len(outcome.published) == 1
    assert outcome.derivations_written == 1, (
        "one accepted assertion is one support path, and it must be WRITTEN — this count "
        "was structurally zero for the whole life of the publication path"
    )
    assert outcome.derivations_invalidated == 0
    assert _count(db, "derivations") == 1
    assert db.execute(text("SELECT count(*) FROM derivation_premises")).scalar_one() == 1, (
        "the premise link is what makes the evidence reachable; a derivation alone resolves nothing"
    )

    fact_id = _one(db, "SELECT fact_id FROM published_facts WHERE dataset_id = :d").fact_id
    ledger = _one(
        db,
        "SELECT d.id, d.eligible, d.rule_id, d.rule_version, p.assertion_id"
        " FROM derivations AS d JOIN derivation_premises AS p ON p.derivation_id = d.id"
        " WHERE d.dataset_id = :d",
    )
    assert ledger.eligible is True
    assert (ledger.rule_id, ledger.rule_version) == (
        app_publication.R1_RULE_ID,
        app_publication.R1_RULE_VERSION,
    )
    assert ledger.assertion_id == assertion
    # THE RECONCILIATION. `fact_versions.explanation` snapshots the same support, and the two
    # must agree the moment they are written or §7.2's "an old edge can still be explained by
    # its original records" resolves to a different support set than the ledger holds.
    version = _one(
        db, "SELECT explanation FROM fact_versions WHERE dataset_id = :d AND NOT withdrawn"
    )
    assert version.explanation["derivations"] == [ledger.id]
    assert version.explanation["premises"] == [assertion]

    answer = _resolved(db, fact_id)
    assert len(answer.rows) == 1, f"expected exactly one evidence record, got {answer.rows}"
    assert answer.rows[0].evidence_id == evidence_id
    assert answer.supported == frozenset({fact_id})
    served = reads.group_evidence(answer)[fact_id]
    assert isinstance(served, schemas.EvidenceLinked)
    assert len(served.records) == 1


def test_two_eligible_derivations_sharing_a_premise_yield_that_evidence_once(
    db: Connection,
) -> None:
    """The `DISTINCT` in `evidence_for_facts`, asserted against a real second derivation.

    SPEC §5.5: "Repetition of one source by multiple agents is not independent
    corroboration." Two support paths over the SAME premise assertion reach the same evidence
    record, and a reader counting support must see it ONCE — a duplicate would read as
    corroboration that does not exist, which is the dangerous direction.

    R1 emits one premise per derivation, so the second path is inserted directly rather than
    produced by the planner. That is deliberate: this test is about the READ collapsing
    duplicates, and manufacturing the duplicate is the only way to find out whether it does.
    The first path is still the real one `publish()` wrote, so the join it exercises is the
    production shape.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    evidence_id = _evidence(db, assertion, slug="shared")
    _decide(db, assertion, DecisionKind.ACCEPT)
    _publish(db, revision=1)

    fact_id = _one(db, "SELECT fact_id FROM published_facts WHERE dataset_id = :d").fact_id
    second = f"urn:second-path:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO derivations (id, dataset_id, fact_id, rule_id, rule_version,"
            " eligible, revision) VALUES (:i, :d, :f, :r, :v, true, 1)"
        ),
        {
            "i": second,
            "d": DATASET,
            "f": fact_id,
            "r": app_publication.R1_RULE_ID,
            "v": app_publication.R1_RULE_VERSION,
        },
    )
    db.execute(
        text("INSERT INTO derivation_premises (derivation_id, assertion_id) VALUES (:dv, :a)"),
        {"dv": second, "a": assertion},
    )

    answer = _resolved(db, fact_id)
    assert db.execute(text("SELECT count(*) FROM derivations")).scalar_one() == 2, (
        "guard the guard: with one derivation this test would pass while checking nothing"
    )
    assert [row.evidence_id for row in answer.rows] == [evidence_id], (
        "two eligible paths over one premise served the same evidence record twice — "
        "repetition of one source is not independent corroboration (SPEC §5.5)"
    )


def test_retracting_one_of_two_supports_leaves_the_fact_published_and_still_evidenced(
    db: Connection,
) -> None:
    """SPEC §7.4, the hard constraint: `eligible` is load-bearing.

    Two independently evidenced assertions state one proposition. Retracting one must
    invalidate THAT PATH and nothing else: the fact stays published because the other path
    stands, the retracted path's evidence stops being served, and the surviving path's
    evidence keeps being served. A ledger that deleted the invalidated row, or that withdrew
    the fact, would fail here — and so would one that left the retracted path eligible, which
    is the quiet failure: the evidence list gets LONGER, which looks like corroboration.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    first = _occupies(db, person, seat)
    second = _occupies(db, person, seat)
    first_evidence = _evidence(db, first, slug="first")
    second_evidence = _evidence(db, second, slug="second")
    first_accept = _decide(db, first, DecisionKind.ACCEPT)
    _decide(db, second, DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    assert opening.derivations_written == 2
    fact_id = _one(db, "SELECT fact_id FROM published_facts WHERE dataset_id = :d").fact_id
    both = _resolved(db, fact_id)
    assert sorted(row.evidence_id for row in both.rows) == sorted([first_evidence, second_evidence])

    _decide(db, first, DecisionKind.RETRACT, supersedes=first_accept)
    survived = _publish(db, revision=2)

    assert survived.withdrawn == (), "a fact with remaining eligible support is not withdrawn"
    assert _count(db, "published_facts") == 1
    assert survived.derivations_invalidated == 1
    assert survived.derivations_written == 0, (
        "the surviving path's id is content-derived from unchanged inputs, so it is the SAME "
        "row — a second insert here would mean the ledger rebuilds rather than diffs"
    )
    assert _count(db, "derivations") == 2, "an invalidated derivation is flagged, never deleted"
    eligibility = {
        row.id: row.eligible
        for row in db.execute(
            text("SELECT id, eligible FROM derivations WHERE dataset_id = :d"), {"d": DATASET}
        )
    }
    assert sorted(eligibility.values()) == [False, True]
    # The premise links of the invalidated path are UNTOUCHED: `derivation_premises` is
    # strictly append-only, and §7.2 needs the retracted path to stay explainable.
    assert db.execute(text("SELECT count(*) FROM derivation_premises")).scalar_one() == 2

    remaining = _resolved(db, fact_id)
    assert [row.evidence_id for row in remaining.rows] == [second_evidence], (
        "the retracted path's evidence is still served, or the surviving path's is not"
    )
    served = reads.group_evidence(remaining)[fact_id]
    assert isinstance(served, schemas.EvidenceLinked)
    assert len(served.records) == 1


def _rows_of(db: Connection, table: str) -> list[dict[str, Any]]:
    """Every row of one table in this dataset, as plain dicts."""
    result = db.execute(text(f"SELECT * FROM {table} WHERE dataset_id = :d"), {"d": DATASET})
    return [dict(row) for row in result.mappings()]


def _restore(db: Connection, table: str, rows: list[dict[str, Any]]) -> None:
    """Re-INSERT captured rows. Used to reconstruct a PRE-LEDGER published state.

    Every statement is an INSERT, so nothing here needs or gets an exemption from the
    append-only triggers — which is the point: `derivation_premises` refuses DELETE and
    `derivations` refuses both DELETE and an identity UPDATE, so the state a database
    published before the ledger existed CANNOT be reached by deleting rows. It is reached by
    rolling back to a savepoint and restoring only the fact tables, which is what this does.
    """
    for row in rows:
        columns = sorted(row)
        # JSONB comes back as a dict and has to go back as text with an explicit cast; psycopg
        # will not adapt a dict. Re-serialised with `sort_keys` so the restored bytes are the
        # ones `publish()` wrote — the next pass compares content, not row identity.
        values = {
            column: json.dumps(row[column], sort_keys=True)
            if isinstance(row[column], dict | list)
            else row[column]
            for column in columns
        }
        placeholders = ", ".join(
            f"CAST(:{column} AS jsonb)" if isinstance(row[column], dict | list) else f":{column}"
            for column in columns
        )
        db.execute(
            text(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"), values
        )


def test_a_second_pass_writes_no_ledger_row(db: Connection) -> None:
    """The ledger joins rule 1 — "a diff, never a rebuild" — rather than excepting itself.

    A `derivation_id` is a content digest over (dataset, fact, rule version, sorted
    premises), so an unchanged recompute finds every id already present and issues no
    statement. An implementation that inserted-or-updated the ledger each pass would pass
    every other test in this file and make every command an authoritative revision.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    _evidence(db, assertion, slug="replay")
    _decide(db, assertion, DecisionKind.ACCEPT)

    opening = _publish(db, revision=1)
    assert opening.derivations_written == 1, "the control: the first pass did write the ledger"

    replay = _publish(db, revision=2)
    assert replay == app_publication.PublicationOutcome(), (
        f"an unchanged recompute rewrote the ledger, got {replay}"
    )


def test_a_fact_published_before_the_ledger_existed_is_backfilled_by_the_next_pass(
    db: Connection,
) -> None:
    """THE DEV-CLUSTER STATE, reconstructed, and the reason no backfill script is needed.

    346 published facts exist with `derivations` empty, because publication wrote the fact
    tables and not the ledger. That state cannot be created by deleting rows — both ledger
    tables refuse DELETE — so it is reconstructed the only legal way: publish inside a
    SAVEPOINT, capture the three fact tables, roll the savepoint back, and restore the fact
    tables ALONE.

    The next pass must then write the missing support, report `state_changed` (the rows carry
    `revision`, so the boundary owes one), and change NOTHING about the fact — the
    publication id is recomputed from the same inputs, so there is nothing to republish.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion = _occupies(db, person, seat)
    evidence_id = _evidence(db, assertion, slug="legacy")
    _decide(db, assertion, DecisionKind.ACCEPT)

    savepoint = db.begin_nested()
    _publish(db, revision=1)
    captured = {table: _rows_of(db, table) for table in _PUBLISHED_FACT_TABLES}
    savepoint.rollback()

    assert _count(db, "derivations") == 0, "the rollback must leave the ledger empty"
    for table in _PUBLISHED_FACT_TABLES:
        _restore(db, table, captured[table])
    fact_id = _one(db, "SELECT fact_id FROM published_facts WHERE dataset_id = :d").fact_id
    assert reads.group_evidence(_resolved(db, fact_id))[fact_id].resolution is (
        schemas.EvidenceResolution.UNRESOLVABLE
    ), (
        "a published fact with no ledger row must read as UNRESOLVABLE. If this says "
        "none_linked, the API is telling a reader that a supported claim is unsupported, "
        "which is the original defect rather than its fix."
    )

    backfill = _publish(db, revision=2)

    assert backfill.derivations_written == 1
    assert backfill.state_changed is True, (
        "the backfilled rows carry `revision`, so the pass owes one and must say so"
    )
    assert backfill.published == () and backfill.republished == () and backfill.withdrawn == (), (
        "nothing about the FACT changed — only its support ledger was restored"
    )
    assert [row.evidence_id for row in _resolved(db, fact_id).rows] == [evidence_id]
    served = reads.group_evidence(_resolved(db, fact_id))[fact_id]
    assert isinstance(served, schemas.EvidenceLinked)


# ──────────────────────────────────────────────────────────────────────────────
# Malformed storage is refused, never interpreted
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unreadable_recorded_check_is_refused_rather_than_guessed(db: Connection) -> None:
    """`review_decisions.checks` has no schema beyond `jsonb_array_length(checks) > 0`.

    This module is the first reader to impose a shape on it, and both plausible leniencies
    decide acceptance from data nobody has read: treating an unreadable entry as PASSED
    grants machine acceptance from malformed input — SPEC §5.4's named attack with the sign
    flipped — and treating it as FAILED sends a storage bug to the review queue labelled as
    a policy finding.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    _decide(
        db,
        _occupies(db, person, seat),
        DecisionKind.ACCEPT,
        checks='[{"name": "no_disqualifying_conflict", "passed": true}]',
    )

    with pytest.raises(app_publication.PublicationRefused, match="no readable"):
        _publish(db, revision=1)


# ──────────────────────────────────────────────────────────────────────────────
# The seam in execute() and the R4 published-facts slice
# ──────────────────────────────────────────────────────────────────────────────


def _appends(assertion: Callable[[Connection], None]) -> Callable[[CommandContext], Mutation]:
    """A body that appends rows and HONESTLY reports no publishable change of its own.

    That honesty is the whole test: appending an accepted assertion changes nothing
    publishable by itself, so if `execute` read only the body's flag the published fact
    would commit with no revision, no event and a `no_op` receipt.
    """

    def body(ctx: CommandContext) -> Mutation:
        assertion(ctx.connection)
        return Mutation(state_changed=False)

    return body


def _envelope(command_id: str) -> CommandEnvelope:
    return CommandEnvelope(
        command_id=command_id,
        dataset_id=DATASET,
        dataset_epoch=EPOCH,
        kind=CommandKind.RECORD_ASSERTION,
        payload={"note": "a payload"},
    )


def test_publication_alone_allocates_the_revision_and_emits_the_event(db: Connection) -> None:
    """SPEC §9.2 steps 4 and 5, and the OR that joins them.

    The body reports `state_changed=False` — truthfully, since it only appended claims — and
    the publication pass is the authoritative mutation. The revision, the receipt's
    `committed_revision`, the outbox row and `desired_projection_revision` must all follow
    the publication rather than the body.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")

    def append(connection: Connection) -> None:
        _decide(connection, _occupies(connection, person, seat), DecisionKind.ACCEPT)

    outcome = execute(db, _envelope("urn:command:one"), actor_id=ACTOR, body=_appends(append))

    assert outcome.receipt.commit_state is CommitState.COMMITTED
    assert outcome.receipt.committed_revision == 1
    assert len(outcome.receipt.publication_ids) == 1
    assert len(outcome.receipt.event_ids) == 1

    event = _one(
        db,
        "SELECT event_type, event_index, revision, envelope FROM domain_events"
        " WHERE dataset_id = :d",
    )
    assert event.event_type == app_publication.OCCUPANCY_EVENT
    assert (event.revision, event.event_index) == (1, 0)
    assert event.envelope["data"]["change"] == app_publication.PUBLISHED
    assert event.envelope["data"]["predicate"] == Predicate.OCCUPIES.value
    assert event.envelope["data"]["subject_id"] == person
    # CloudEvents' `subject` names what changed, which is the PROPOSITION — not the person,
    # who may be the subject of twenty unaffected facts.
    assert event.envelope["subject"] == event.envelope["data"]["fact_id"]
    assert event.envelope["subject"].startswith("urn:catalyst:gov-os:fact:")

    state = _one(
        db,
        "SELECT revision, desired_projection_revision FROM dataset_state WHERE dataset_id = :d",
    )
    assert (state.revision, state.desired_projection_revision) == (1, 1)


def test_a_command_that_changes_nothing_publishable_is_a_no_op(db: Connection) -> None:
    """THE CONTROL FOR THE OR. If `state_changed` were hardcoded true, the test above passes.

    A second command over an unchanged dataset — a fresh `command_id`, so not a replay —
    publishes nothing, allocates nothing, emits nothing, and writes a `no_op` receipt. This
    is POSTGRES_PROJECTION.md §3's idempotence requirement at the boundary rather than
    inside the pass.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")

    def append(connection: Connection) -> None:
        _decide(connection, _occupies(connection, person, seat), DecisionKind.ACCEPT)

    execute(db, _envelope("urn:command:one"), actor_id=ACTOR, body=_appends(append))

    def nothing(connection: Connection) -> None:  # noqa: ARG001
        return None

    replay = execute(db, _envelope("urn:command:two"), actor_id=ACTOR, body=_appends(nothing))

    assert replay.receipt.commit_state is CommitState.NO_OP
    assert replay.receipt.committed_revision is None
    assert replay.receipt.event_ids == ()
    assert replay.receipt.publication_ids == ()
    assert _count(db, "domain_events") == 1, "the no-op must not add a second event"
    state = _one(db, "SELECT revision FROM dataset_state WHERE dataset_id = :d")
    assert state.revision == 1


def test_a_change_at_an_unannounced_predicate_commits_and_is_counted(db: Connection) -> None:
    """A published change at a predicate NO SPEC §9.4 EVENT TYPE NAMES.

    SPEC §9.4 lists eight types and none describes a structural fact; ADR-0014 Decision 5
    forbids inventing one. So the change commits, allocates a revision, and emits NO event —
    and the predicate is COUNTED on the outcome rather than dropped silently. Pinned because
    the alternative readings are both worse: inventing a type breaks ADR-0014, and refusing
    the write makes the entire structural seed unpublishable.

    Widening the feed is gov_os-9jj.
    """
    parent = _entity(db, EntityType.ORGANIZATION, "department-of-justice")
    child = _entity(db, EntityType.ORGANIZATION, "federal-bureau-of-investigation")
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, asserted_by, production_method,"
            " claim_kind) VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, 'test', :pm, :ck)"
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": child,
            "p": Predicate.COMPONENT_OF.value,
            "o": parent,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": FROM,
            "vt": TO,
            "pm": ProductionMethod.STRUCTURED_EXTRACTION.value,
            "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
        },
    )
    _decide(db, assertion_id, DecisionKind.ACCEPT)

    outcome = _publish(db, revision=1)

    assert len(outcome.published) == 1
    assert outcome.unannounced == (Predicate.COMPONENT_OF.value,)
    assert len(outcome.changes) == 1
    assert outcome.changes[0].event_type is None
    assert _count(db, "published_facts") == 1
    assert _count(db, "published_tenures") == 0, "COMPONENT_OF is not occupancy"


# ──────────────────────────────────────────────────────────────────────────────
# HEADS — the seat lives in the qualifiers and the column both
# ──────────────────────────────────────────────────────────────────────────────


def test_a_heads_assertion_publishes_through_its_seat_qualifier(db: Connection) -> None:
    """THE CONTROL, and it is the whole chain: stored qualifier → column → minted id → row.

    `assertions` has no `via_seat_id` column, so `application/publication.py` must lift the
    seat out of the `qualifiers` JSONB. It did not, so `AssertionRow.via_seat_id` defaulted to
    `None`, `fact_id`'s mirror of `only_heads_names_a_via_seat` refused, and — because R1's
    read set is the whole dataset (SPEC §7.4) — the pass died. Nothing with a `HEADS` assertion
    in it could publish anything at all.

    The `fact_id` is checked against `fact_identity.fact_id` recomputed from the STORED ROW,
    which is the property the hashing comment claims ("an id recomputed from a row reproduces
    the stored one") and the one that makes an append-only table safe to write to.
    """
    seat = _seat(db, "attorney-general")
    org = _entity(db, EntityType.ORGANIZATION, "department-of-justice")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    _decide(db, _heads(db, person, org, via_seat=seat), DecisionKind.ACCEPT)

    outcome = _publish(db)

    assert outcome.state_changed is True
    assert len(outcome.published) == 1
    assert outcome.findings_opened == 0, "a seated HEADS claim is not a finding"
    # Not occupancy, so no tenure row and no exclusivity claim — and no queue entry either.
    assert outcome.tenures_written == 0

    version = _one(
        db,
        "SELECT * FROM fact_versions WHERE dataset_id = :d AND publication_id = :p",
        p=outcome.published[0],
    )
    assert version.predicate == Predicate.HEADS.value
    assert version.subject_id == person
    assert version.object_id == org
    assert version.via_seat_id == seat, (
        "the seat must reach the column; `only_heads_names_a_via_seat` is a biconditional"
    )
    # STILL IN THE QUALIFIERS, because the digest hashes them as stored. Removing it here
    # would mint a different id for the same proposition and leave the published fact in
    # breach of `PREDICATES[HEADS].required_qualifiers`.
    assert version.qualifiers["via_seat"] == seat

    assert version.fact_id == fact_identity.fact_id(
        dataset_id=DATASET,
        subject_id=version.subject_id,
        predicate=version.predicate,
        value_kind=ValueKind.ENTITY,
        value=version.object_id,
        qualifiers=version.qualifiers,
        temporal=DatedInterval(version.valid_from, version.valid_to),
        via_seat_id=version.via_seat_id,
    ), "the stored id must be recomputable from the stored row"

    pointer = _one(db, "SELECT fact_id, publication_id FROM published_facts WHERE dataset_id = :d")
    assert pointer.fact_id == version.fact_id
    assert outcome.changes and all(
        change.event_type == app_publication.LEADERSHIP_EVENT for change in outcome.changes
    )


def test_one_seatless_heads_assertion_does_not_stop_the_dataset(db: Connection) -> None:
    """ONE STORED ROW MUST NOT BE A TOTAL WRITE OUTAGE — against the real table that holds it.

    The INSERT of a `HEADS` assertion with no `via_seat` qualifier SUCCEEDS: `assertions` has
    no column for the seat, `ck_assertions_predicate_enum` admits `HEADS`, and
    `required_qualifiers` is enforced on the intake and validation paths only. So this is a row
    production can really contain, and before the fix its mere presence made every command in
    the dataset fail — including this unrelated occupancy, which touches nothing to do with it.

    **The second half is the point.** A `publish()` that swallowed the whole pass would satisfy
    the finding assertion on its own, so the occupancy is asserted to have genuinely landed: a
    `published_facts` pointer, a `fact_versions` row, a `published_tenures` row, and an
    announced change. Not merely "no exception was raised".
    """
    seat = _seat(db, "attorney-general")
    org = _entity(db, EntityType.ORGANIZATION, "department-of-justice")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    other = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000002")

    seatless = _heads(db, person, org, via_seat=None)
    _decide(db, seatless, DecisionKind.ACCEPT)
    occupancy = _occupies(db, other, seat)
    _decide(db, occupancy, DecisionKind.ACCEPT)

    outcome = _publish(db)

    assert outcome.state_changed is True
    assert outcome.findings_opened == 1
    finding = _one(db, "SELECT * FROM publication_findings WHERE dataset_id = :d")
    assert finding.kind == "heads_seat_missing"
    assert finding.assertion_id == seatless
    assert "via_seat_id" in finding.detail, "the finding must name the missing field"
    assert finding.first_seen_revision == 1

    # The unrelated occupancy LANDED — four separate pieces of evidence, because "it did not
    # crash" is not the claim being made.
    assert len(outcome.published) == 1
    assert outcome.tenures_written == 1
    pointer = _one(db, "SELECT fact_id, publication_id FROM published_facts WHERE dataset_id = :d")
    version = _one(
        db,
        "SELECT * FROM fact_versions WHERE dataset_id = :d AND publication_id = :p",
        p=pointer.publication_id,
    )
    assert version.predicate == Predicate.OCCUPIES.value
    assert version.subject_id == other
    assert version.object_id == seat
    assert version.via_seat_id is None, "the biconditional's other half"
    assert version.exclusivity_state == ExclusivityState.ENFORCED_BY_DATABASE.value
    tenure = _one(db, "SELECT * FROM published_tenures WHERE dataset_id = :d")
    assert tenure.person_id == other
    assert [c.event_type for c in outcome.changes] == [app_publication.OCCUPANCY_EVENT]

    # And the seatless row published NOTHING, which is the correct direction: a leadership
    # claim that cannot say which seat it runs through must not become a published fact.
    assert _count(db, "published_facts") == 1
