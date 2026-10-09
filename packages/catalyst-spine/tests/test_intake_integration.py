"""Intake end to end, through `execute()`, against a real PostgreSQL.

The offline half lives in `test_intake.py`. This file exists for the claims only a real
database can settle: that the rows satisfy every CHECK, that the three idempotence layers
actually produce zero new rows, and that the derived `assessment` of everything written is
`pending`.

Reads the committed fixture. No network, here or anywhere in the package.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, text

from catalyst_spine.application.command_boundary import execute
from catalyst_spine.application.intake import IntakeRun, envelope
from catalyst_spine.domain.enums import (
    ClaimKind,
    EntityType,
    LifecycleStatus,
    Predicate,
    ProductionMethod,
    SourceKind,
    TemporalKind,
)
from catalyst_spine.domain.fact_identity import is_content_id
from catalyst_spine.domain.identifiers import parse
from catalyst_spine.domain.intake import IntakeBatch
from catalyst_spine.infrastructure.intake import congress_legislators as cl
from catalyst_spine.infrastructure.intake import load

from .conftest import DATASET, EPOCH

pytestmark = [pytest.mark.integration, pytest.mark.repo_tree]

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "congress-legislators"

#: What the fixture holds. Pinned as literals rather than recomputed from the batch, so a
#: parser change that quietly drops records fails here instead of agreeing with itself.
PARENT_COMMITTEES = 3
SUBCOMMITTEES = 11
COMMITTEES = PARENT_COMMITTEES + SUBCOMMITTEES
PEOPLE = 18
#: 23 `REPORTED_MEMBER_OF` roster rows + 11 `REPORTED_COMPONENT_OF` parentage observations.
MEMBERSHIPS = 23
PARENTAGE = SUBCOMMITTEES
OBSERVATIONS = MEMBERSHIPS + PARENTAGE
#: 3 committee + 11 subcommittee + 17 legislator + 23 membership. Each subcommittee record
#: is cited twice — by the entity whose name it states and by the parentage observation whose
#: nesting it states — and collapses to ONE evidence row, which is the whole of
#: `evidence_records`' uniqueness on `(record, version)`.
RECORDS = 54
#: 3 parent committees + 11 subcommittees + 18 people + 1 source system.
ENTITIES = COMMITTEES + PEOPLE + 1


@pytest.fixture(scope="module")
def batch() -> IntakeBatch:
    return cl.build(load(FIXTURE))


#: The source system URN every row this batch writes hangs off.
SOURCE_SYSTEM = "urn:catalyst:gov-os:source_system:us-federal:congress-legislators"


def _counts(db: Connection) -> dict[str, int]:
    """Row counts SCOPED TO THIS BATCH, never whole-table counts.

    Scoped because `dataset_id` is `"test"` for every integration test in this suite and the
    session shares one container, so a whole-table count is a count of whatever else ran
    first. A test that fails when an unrelated test is added is a test nobody trusts — and
    the claim here is about the rows intake wrote, not about the table being empty.
    """
    scoped = {
        # The source system itself plus everything reachable from it.
        "entities": (
            "SELECT count(*) FROM entities e WHERE e.id = :s OR EXISTS ("
            " SELECT 1 FROM external_identifiers x"
            " WHERE x.entity_id = e.id AND x.source_system_id = :s)"
        ),
        "external_identifiers": (
            "SELECT count(*) FROM external_identifiers WHERE source_system_id = :s"
        ),
        "evidence_records": "SELECT count(*) FROM evidence_records WHERE source_system_id = :s",
        "assertions": "SELECT count(*) FROM assertions WHERE asserted_by = :s",
        "assertion_evidence": (
            "SELECT count(*) FROM assertion_evidence ae"
            " JOIN assertions a ON a.id = ae.assertion_id WHERE a.asserted_by = :s"
        ),
        # Decisions and facts ABOUT this batch's claims. Intake writes none of either, and
        # the scoping is what makes that provable rather than dependent on an empty table.
        "review_decisions": (
            "SELECT count(*) FROM review_decisions r"
            " JOIN assertions a ON a.id = r.assertion_id WHERE a.asserted_by = :s"
        ),
        "fact_versions": (
            "SELECT count(*) FROM fact_versions f WHERE f.subject_id IN ("
            " SELECT subject_id FROM assertions WHERE asserted_by = :s)"
        ),
    }
    return {
        name: db.execute(text(sql), {"s": SOURCE_SYSTEM}).scalar_one()
        for name, sql in scoped.items()
    }


def _entity_ids(db: Connection, entity_type: EntityType) -> list[str]:
    """This batch's entities of one type, by id.

    Scoped through `external_identifiers.source_system_id`, which is what makes every count
    in this file a statement about intake rather than about whatever ran first in the shared
    session container. `test_command_boundary_integration.py` legitimately COMMITS — it
    exercises `execute_with_retry`, which owns its own transaction — so rows from earlier
    files are visible here, and a whole-table count would include them. A test that breaks
    when an unrelated test is added is a test nobody trusts.
    """
    return list(
        db.execute(
            text(
                "SELECT DISTINCT e.id FROM entities e"
                " JOIN external_identifiers x ON x.entity_id = e.id"
                " WHERE x.source_system_id = :s AND e.entity_type = :t ORDER BY e.id"
            ),
            {"s": SOURCE_SYSTEM, "t": entity_type.value},
        ).scalars()
    )


def _revision(db: Connection) -> int:
    return db.execute(
        text("SELECT revision FROM dataset_state WHERE dataset_id = :d"), {"d": DATASET}
    ).scalar_one()


def _apply(db: Connection, batch: IntakeBatch) -> tuple[Any, IntakeRun]:
    run = IntakeRun(batch=batch)
    outcome = execute(
        db,
        envelope(batch, dataset_id=DATASET, dataset_epoch=EPOCH),
        actor_id="test:intake",
        body=run.body,
    )
    return outcome, run


@pytest.fixture
def applied(db: Connection, batch: IntakeBatch) -> Iterator[tuple[Any, IntakeRun]]:
    yield _apply(db, batch)


# ──────────────────────────────────────────────────────────────────────────────
# 1. The first run
# ──────────────────────────────────────────────────────────────────────────────


def test_the_first_run_writes_the_rows_the_batch_proposed(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    outcome, run = applied
    assert outcome.replayed is False
    assert outcome.receipt.commit_state.value == "committed"
    assert outcome.receipt.committed_revision == 1
    assert _revision(db) == 1

    assert run.result is not None
    assert run.result.entities_created == ENTITIES
    assert run.result.evidence_created == RECORDS
    assert run.result.assertions_created == OBSERVATIONS
    assert run.result.evidence_links_created == OBSERVATIONS

    counts = _counts(db)
    assert counts["entities"] == ENTITIES
    assert counts["evidence_records"] == RECORDS
    assert counts["assertions"] == OBSERVATIONS
    assert counts["assertion_evidence"] == OBSERVATIONS
    # The two things intake must never produce, scoped to this batch's own claims.
    assert counts["review_decisions"] == 0
    assert counts["fact_versions"] == 0


def test_intake_emits_no_domain_event(applied: tuple[Any, IntakeRun]) -> None:
    """ADR-0014: the spine's feed carries committed DOMAIN changes written by the
    publication diff, "never hand-emitted", and no new `spine.*` event type is added.
    Intake moves no published fact, so by gate G10 it emits nothing.

    Asserted on the RECEIPT rather than on `count(*) FROM domain_events`, because
    `execute()` runs a publication pass of its own between the body and revision allocation
    — so a whole-table count would attribute someone else's event to this body. The receipt
    lists the events THIS command produced, which is the claim.
    """
    outcome, _ = applied
    assert outcome.receipt.event_ids == ()


def test_nothing_written_is_published_or_accepted(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """SPEC §5.4: "A submitter cannot assign itself privileged acceptance by adding a field
    to its payload", and ADR-0014's gate G7 names the specific form — "no roster difference
    may auto-accept as a tenure change".

    With no `review_decisions` row, every assertion's derived assessment is `pending`, so
    nothing here reaches the institutional view.
    """
    counts = _counts(db)
    assert counts["assertions"] == OBSERVATIONS, "the control: the claims ARE stored"
    assert counts["review_decisions"] == 0
    assert counts["fact_versions"] == 0

    # And no published pointer names a fact over a subject this batch introduced.
    # `published_facts` keys on `(dataset_id, fact_id)` and carries no subject, so the join
    # goes through `fact_versions`, which does.
    published = db.execute(
        text(
            "SELECT count(*) FROM published_facts p"
            " JOIN fact_versions f ON f.fact_id = p.fact_id"
            " WHERE f.subject_id IN (SELECT subject_id FROM assertions WHERE asserted_by = :s)"
        ),
        {"s": SOURCE_SYSTEM},
    ).scalar_one()
    assert published == 0


def test_every_assertion_is_an_observation_with_no_interval(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """The claim this whole slice rests on. 23 roster rows and 11 nestings become 34
    observations, zero of them intervals.

    **A missing end is not "still in office".** There is no interval at all, so there is no
    `end_openness` to misread as `continues` — a stronger guarantee than setting it to
    `end_unknown` would be.

    The same holds for the STRUCTURAL claims and is why they are counted here beside the
    roster ones: `REPORTED_COMPONENT_OF` is stored with `temporal_kind = observed_on` and no
    `valid_from`, so "the file nested this body under that one on the day we looked" has no
    stored form in which it could become "this body has been a component since".
    """
    rows = db.execute(
        text(
            "SELECT predicate, temporal_kind, observed_on, valid_from, valid_to,"
            " end_openness, start_openness, production_method, claim_kind, qualifiers,"
            " interpretation_run_id, supersedes_assertion_id FROM assertions"
            " WHERE asserted_by = :s"
        ),
        {"s": SOURCE_SYSTEM},
    ).all()
    assert len(rows) == OBSERVATIONS
    stored = Counter(row.predicate for row in rows)
    assert stored == {
        Predicate.REPORTED_MEMBER_OF.value: MEMBERSHIPS,
        Predicate.REPORTED_COMPONENT_OF.value: PARENTAGE,
    }
    for row in rows:
        assert row.temporal_kind == TemporalKind.OBSERVED_ON.value
        assert row.observed_on == datetime(2026, 10, 5, tzinfo=UTC).date()
        assert row.valid_from is None
        assert row.valid_to is None
        assert row.end_openness is None
        assert row.start_openness is None
        assert row.production_method == ProductionMethod.STRUCTURED_EXTRACTION.value
        assert row.claim_kind == ClaimKind.REPORTED_OBSERVATION.value
        assert row.qualifiers == {}
        assert row.interpretation_run_id is None
        assert row.supersedes_assertion_id is None


def test_no_seat_row_was_created(db: Connection, applied: tuple[Any, IntakeRun]) -> None:
    """`SEAT_OF` requires an establishing instrument and this source is a `public_dataset`,
    so the registry refuses it. No Seat is minted, so no occupancy is claimed."""
    assert _entity_ids(db, EntityType.SEAT) == []
    assert (
        db.execute(
            text("SELECT count(*) FROM seats WHERE id = ANY(:ids)"),
            {"ids": _entity_ids(db, EntityType.SEAT)},
        ).scalar_one()
        == 0
    )
    # The control: this batch DID create entities, just none of them a Seat.
    assert len(_entity_ids(db, EntityType.ORGANIZATION)) == COMMITTEES


def test_every_committee_is_stored_unresolved(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """So SPEC §11.2's "not published by default" holds at the row level, not just in prose."""
    rows = db.execute(
        text(
            "SELECT id, canonical_name, lifecycle_status FROM entities"
            " WHERE id = ANY(:ids) ORDER BY id"
        ),
        {"ids": _entity_ids(db, EntityType.ORGANIZATION)},
    ).all()
    assert len(rows) == COMMITTEES
    for row in rows:
        assert row.lifecycle_status == LifecycleStatus.UNRESOLVED.value
        parse(row.id)  # the URN parses as an entity, which the CHECK also enforces
    assert "House Committee on Agriculture" in {r.canonical_name for r in rows}


def test_each_subcommittee_is_its_own_row_inside_its_own_parent(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """11 subcommittees, 11 DISTINCT rows, each with a stored `REPORTED_COMPONENT_OF` whose
    object is its parent committee's row.

    THE ROW COUNT IS THE LOAD-BEARING ASSERTION. `entities` is inserted with
    `ON CONFLICT (id) DO NOTHING`, so two subcommittees whose URNs collided would resolve to
    ONE row with both composite identifiers attached and NOTHING raised — the silent merge
    that the composite in the slug exists to prevent. Offline, `test_intake.py` runs that
    mutation; here the proof is that the writer produced a row per body.

    The join is asserted through `external_identifiers`, which is how a reader finds these:
    the subcommittee by its 6-character composite in `thomas_subcommittee_id`, the parent by
    its 4-character code in `thomas_id`.
    """
    rows = db.execute(
        text(
            "SELECT sub.value AS composite, parent.value AS parent_code,"
            " a.subject_id, a.object_id"
            " FROM assertions a"
            " JOIN external_identifiers sub"
            "   ON sub.entity_id = a.subject_id AND sub.namespace = :sub_ns"
            " JOIN external_identifiers parent"
            "   ON parent.entity_id = a.object_id AND parent.namespace = :parent_ns"
            " WHERE a.asserted_by = :s AND a.predicate = :p"
            " ORDER BY sub.value"
        ),
        {
            "s": SOURCE_SYSTEM,
            "p": Predicate.REPORTED_COMPONENT_OF.value,
            "sub_ns": cl.SUBCOMMITTEE_NAMESPACE,
            "parent_ns": cl.COMMITTEE_NAMESPACE,
        },
    ).all()
    assert len(rows) == SUBCOMMITTEES
    assert len({row.subject_id for row in rows}) == SUBCOMMITTEES
    assert len({row.composite for row in rows}) == SUBCOMMITTEES
    for row in rows:
        assert row.composite.startswith(row.parent_code)
        assert row.subject_id != row.object_id
        # The composite is in the URN, which is what keeps five bodies named "Oversight and
        # Investigations" from collapsing into one row in the full snapshot.
        assert row.composite.lower() in row.subject_id
    assert {row.parent_code for row in rows} == {"HSAG", "SSAF"}


def test_every_person_has_an_opaque_urn_and_a_stored_bioguide(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """SPEC §3.1: "For newly discovered people, use opaque generated IDs." The bioguide is in
    `external_identifiers`, which is where `identifiers.mint`'s own error message sends it."""
    ids = _entity_ids(db, EntityType.PERSON)
    assert len(ids) == PEOPLE
    for identifier in ids:
        assert parse(identifier).is_opaque, identifier
        bioguides = db.execute(
            text(
                "SELECT value, identifies_entity FROM external_identifiers"
                " WHERE entity_id = :e AND namespace = 'bioguide'"
            ),
            {"e": identifier},
        ).all()
        assert len(bioguides) == 1
        assert bioguides[0].identifies_entity is True


def test_fec_identifiers_are_stored_as_record_level(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """An FEC committee id identifies a campaign committee, so the partial unique index must
    not cover it. The control is the bioguide assertion in the test above."""
    rows = db.execute(
        text(
            "SELECT identifies_entity FROM external_identifiers"
            " WHERE namespace = 'fec' AND source_system_id = :s"
        ),
        {"s": SOURCE_SYSTEM},
    ).all()
    assert rows, "the fixture should contain fec identifiers"
    assert all(row.identifies_entity is False for row in rows)


def test_every_evidence_row_carries_its_provenance(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """SPEC §5.1's four dates kept separate, and the completeness pair recorded.

    `artifact_ref` is NULL on purpose: ADR-0013 §5 keeps the spine from claiming bytes are
    retrievable from a stone store it has never seen.
    """
    rows = db.execute(
        text(
            "SELECT id, source_kind, source_url, source_published_at, source_updated_at,"
            " retrieved_at, content_sha256, artifact_ref, excerpt, locator"
            " FROM evidence_records WHERE source_system_id = :s"
        ),
        {"s": SOURCE_SYSTEM},
    ).all()
    assert len(rows) == RECORDS
    for row in rows:
        assert is_content_id(row.id, segment="evidence")
        assert row.source_kind == SourceKind.PUBLIC_DATASET.value
        assert row.source_url.startswith("https://raw.githubusercontent.com/")
        # The source publishes no as-of date; ours is the only observation date.
        assert row.source_published_at is None
        assert row.source_updated_at is None
        assert row.retrieved_at == datetime(2026, 10, 5, 20, 48, 57, tzinfo=UTC)
        assert row.content_sha256 is not None
        assert row.artifact_ref is None
        assert row.excerpt
        assert row.locator["population_scope"]
        assert row.locator["window"]
        assert row.locator["pointer"].startswith("/")


def test_a_membership_evidence_row_keeps_rank_as_a_locator(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """ADR-0014: `rank` is a source locator, not a fact. It is recorded, in the column for
    locators, and it is in no assertion's qualifiers."""
    row = db.execute(
        text(
            "SELECT locator FROM evidence_records"
            " WHERE source_system_id = :s"
            " AND source_record_id LIKE 'committee-membership:%' LIMIT 1"
        ),
        {"s": SOURCE_SYSTEM},
    ).one()
    assert "source_rank" in row.locator
    assert (
        db.execute(
            text("SELECT count(*) FROM assertions WHERE asserted_by = :s AND qualifiers ? 'rank'"),
            {"s": SOURCE_SYSTEM},
        ).scalar_one()
        == 0
    )


def test_the_source_system_is_a_source_system_entity(
    db: Connection, applied: tuple[Any, IntakeRun]
) -> None:
    """`evidence_records.source_system_id` has a foreign key to `entities`, so the row must
    exist and must be typed `source_system`."""
    row = db.execute(
        text("SELECT id, canonical_name, entity_type FROM entities WHERE id = :s"),
        {"s": SOURCE_SYSTEM},
    ).one()
    assert row.canonical_name == cl.SOURCE_SYSTEM_NAME
    assert row.entity_type == EntityType.SOURCE_SYSTEM.value
    assert parse(row.id).entity_type is EntityType.SOURCE_SYSTEM
    # Every evidence row behind this batch's claims hangs off that one entity.
    linked = (
        db.execute(
            text(
                "SELECT DISTINCT e.source_system_id FROM evidence_records e"
                " JOIN assertion_evidence ae ON ae.evidence_id = e.id"
                " JOIN assertions a ON a.id = ae.assertion_id"
                " WHERE a.asserted_by = :s"
            ),
            {"s": SOURCE_SYSTEM},
        )
        .scalars()
        .all()
    )
    assert linked == [SOURCE_SYSTEM]


# ──────────────────────────────────────────────────────────────────────────────
# 2. Idempotence, one test per layer
# ──────────────────────────────────────────────────────────────────────────────


def test_layer_one_the_same_snapshot_replays_the_original_receipt(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """Same bytes -> same derived command id -> REPLAY. The body never runs.

    SPEC §12.3: batch idempotency rests on "stable source/snapshot/partition/binding/
    interpretation identity and canonical payload — not a newly generated Dagster retry run
    ID".
    """
    first, _ = applied
    before = _counts(db)

    second, run = _apply(db, batch)

    assert second.replayed is True
    assert second.receipt.to_json() == first.receipt.to_json()
    assert run.result is None, "the body must not have run on a replay"
    assert _counts(db) == before
    assert _revision(db) == 1


def test_layer_two_and_three_new_bytes_with_unchanged_records_write_nothing(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """A re-capture of the same content. The digests differ, so layer 1 does NOT fire — the
    command is new and the body runs — and then every evidence row and every assertion is
    found already present.

    This is the layer that matters in production: a poll that re-downloads an unchanged
    roster must cost zero rows and zero revisions.
    """
    before = _counts(db)
    recaptured = dataclasses.replace(
        batch,
        snapshots=tuple(
            dataclasses.replace(
                snapshot,
                content_sha256=("f" * 63) + str(index),
                retrieved_at=datetime(2026, 12, 1, 9, 0, 0, tzinfo=UTC),
            )
            for index, snapshot in enumerate(batch.snapshots)
        ),
    )
    assert recaptured.batch_digest != batch.batch_digest

    outcome, run = _apply(db, recaptured)

    assert outcome.replayed is False, "a different snapshot digest is a different command"
    assert outcome.receipt.commit_state.value == "no_op"
    assert outcome.receipt.committed_revision is None
    assert run.result is not None
    assert run.result.changed is False
    assert run.result.evidence_created == 0
    assert run.result.assertions_created == 0
    assert run.result.entities_created == 0
    assert run.result.external_identifiers_created == 0
    assert _counts(db) == before
    assert _revision(db) == 1, "a no-op must not burn a revision (SPEC §9.2 step 5)"


def test_a_recapture_does_not_re_date_an_unchanged_claim(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """`observed_on` is read back from the stored evidence row, never recomputed.

    The re-capture above declares `retrieved_at = 2026-12-01`. Every assertion must still
    say `2026-10-05`, because for this record version nothing distinguishes the second look
    from the first — and `evidence_records` is append-only, so stamping the new date on the
    claim would leave the claim and its own evidence disagreeing about when it was observed.
    """
    recaptured = dataclasses.replace(
        batch,
        snapshots=tuple(
            dataclasses.replace(
                snapshot,
                content_sha256=("e" * 63) + str(index),
                retrieved_at=datetime(2026, 12, 1, 9, 0, 0, tzinfo=UTC),
            )
            for index, snapshot in enumerate(batch.snapshots)
        ),
    )
    _apply(db, recaptured)

    dates = (
        db.execute(
            text("SELECT DISTINCT observed_on FROM assertions WHERE asserted_by = :s"),
            {"s": SOURCE_SYSTEM},
        )
        .scalars()
        .all()
    )
    assert dates == [datetime(2026, 10, 5, tzinfo=UTC).date()]
    stored = (
        db.execute(
            text("SELECT DISTINCT retrieved_at FROM evidence_records WHERE source_system_id = :s"),
            {"s": SOURCE_SYSTEM},
        )
        .scalars()
        .all()
    )
    assert stored == [datetime(2026, 10, 5, 20, 48, 57, tzinfo=UTC)]


def test_a_changed_record_costs_one_evidence_row_and_no_duplicate_claim(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """One roster row's `title` changes. Its record version changes, so a second evidence row
    is stored — but the CLAIM is unchanged (title is in no qualifier), so the assertion is
    found already present and gains a SECOND evidence link.

    One claim, two pieces of evidence. Two assertions would read as a disagreement, which is
    what SPEC §5.5's lineage requirement exists to prevent.

    The target is picked BY PREDICATE rather than by index. A `REPORTED_COMPONENT_OF`
    observation shares its source record with the subcommittee entity that record names, so
    revising one side's version and not the other's cites one `source_record_id` with two
    contents — which `IntakeBatch.records()` refuses outright, and which is a defect in the
    TEST rather than the behaviour under test.
    """
    before = _counts(db)
    target = next(o for o in batch.observations if o.predicate is Predicate.REPORTED_MEMBER_OF)
    changed = dataclasses.replace(
        target,
        record=dataclasses.replace(target.record, source_version="d" * 64),
    )
    revised = dataclasses.replace(
        batch,
        observations=tuple(changed if o is target else o for o in batch.observations),
        snapshots=tuple(
            dataclasses.replace(snapshot, content_sha256=("c" * 63) + str(index))
            for index, snapshot in enumerate(batch.snapshots)
        ),
    )

    outcome, run = _apply(db, revised)

    assert run.result is not None
    assert run.result.evidence_created == 1
    assert run.result.assertions_created == 0
    assert run.result.evidence_links_created == 1
    assert outcome.receipt.commit_state.value == "committed"

    after = _counts(db)
    assert after["evidence_records"] == before["evidence_records"] + 1
    assert after["assertions"] == before["assertions"]
    assert after["assertion_evidence"] == before["assertion_evidence"] + 1


def test_the_same_person_is_never_minted_twice(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """Identity resolution is a lookup on `external_identifiers` by the SOURCE key — no name
    comparison, no similarity threshold. `catalyst-data` merged two "John Smith"s on
    `exact_name` alone; this cannot, because it never looks at a name.
    """
    before = _entity_ids(db, EntityType.PERSON)
    recaptured = dataclasses.replace(
        batch,
        snapshots=tuple(
            dataclasses.replace(snapshot, content_sha256=("b" * 63) + str(index))
            for index, snapshot in enumerate(batch.snapshots)
        ),
    )
    _apply(db, recaptured)
    assert _entity_ids(db, EntityType.PERSON) == before


def test_a_renamed_committee_keeps_its_identifier_and_its_stored_name(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """ADR-0005 §3: "a rename keeps one IRI and gets no ChangeEvent", and SPEC §3.1 requires
    an explicit sourced decision before a name moves.

    So a later snapshot calling the committee something else resolves to the SAME row and
    does NOT overwrite `canonical_name`. Silently overwriting would make that decision by
    default — and would let a reviewer's `lifecycle_status` be knocked back too.
    """
    original = next(e for e in batch.entities if e.key.value == "HSAG")
    renamed_entity = dataclasses.replace(original, canonical_name="Agriculture Committee")
    renamed = dataclasses.replace(
        batch,
        entities=tuple(renamed_entity if e.key == original.key else e for e in batch.entities),
        snapshots=tuple(
            dataclasses.replace(snapshot, content_sha256=("a" * 63) + str(index))
            for index, snapshot in enumerate(batch.snapshots)
        ),
    )
    _apply(db, renamed)

    row = db.execute(
        text(
            "SELECT e.canonical_name, e.lifecycle_status FROM entities e"
            " JOIN external_identifiers x ON x.entity_id = e.id"
            " WHERE x.namespace = 'thomas_id' AND x.value = 'HSAG'"
        )
    ).one()
    assert row.canonical_name == "House Committee on Agriculture"
    assert row.lifecycle_status == LifecycleStatus.UNRESOLVED.value
    assert len(_entity_ids(db, EntityType.ORGANIZATION)) == COMMITTEES


# ──────────────────────────────────────────────────────────────────────────────
# 3. The boundary's own guarantees, exercised by a real caller for the first time
# ──────────────────────────────────────────────────────────────────────────────


def test_the_command_id_does_not_parse_as_an_entity(batch: IntakeBatch) -> None:
    """A command is not an institutional entity. Same property `event_id` has."""
    from catalyst_spine.domain.identifiers import IdentifierError

    command = envelope(batch, dataset_id=DATASET, dataset_epoch=EPOCH).command_id
    with pytest.raises(IdentifierError):
        parse(command)


def test_an_uninitialised_dataset_refuses_the_command(
    bare_db: Connection, batch: IntakeBatch
) -> None:
    """`execute()` opens with `SELECT ... FOR UPDATE` on `dataset_state`; minting an epoch is
    what makes a database a new lineage, so a command cannot do it."""
    from catalyst_spine.domain.commands import EpochMismatch

    with pytest.raises(EpochMismatch, match="not initialised"):
        _apply(bare_db, batch)


def test_reusing_the_command_id_with_different_content_is_a_conflict(
    db: Connection, batch: IntakeBatch, applied: tuple[Any, IntakeRun]
) -> None:
    """SPEC §9.1's third case. The digest is over the snapshot INPUTS, so a parser change
    over the same bytes keeps the command id and changes the payload — and that must be a
    409 rather than a silent replay of a different result.
    """
    from catalyst_spine.domain.commands import CommandConflict

    fewer = dataclasses.replace(batch, observations=batch.observations[:-1])
    assert fewer.batch_digest == batch.batch_digest
    run = IntakeRun(batch=fewer)
    with pytest.raises(CommandConflict, match="already used with a different payload"):
        execute(
            db,
            envelope(fewer, dataset_id=DATASET, dataset_epoch=EPOCH),
            actor_id="test:intake",
            body=run.body,
        )
