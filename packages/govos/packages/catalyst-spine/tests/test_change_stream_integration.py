"""The change stream's SQL, against real PostgreSQL.

`test_change_stream.py` next door asserts the FRAMES and the continuity rule offline,
because those are properties of the mapping. This file asserts the two things only a real
database can establish:

1. **The keyset is on the COMPOSITE key.** A command that publishes twelve facts writes
   twelve events at one revision. A cursor on the revision alone would skip eleven of
   them, and — worse — the skip would be invisible, because the next page's first entry
   would report a contiguous revision. Paging is therefore walked exhaustively here and
   the recovered sequence compared to the inserted one.

2. **The feed is scoped to ONE epoch.** POSTGRES_PROJECTION.md §2 forbids comparing
   revisions from unrelated epochs as though they were a single timeline. A restored
   backup's revision 40 and the live revision 40 are different events, and an unscoped
   read would interleave them into a sequence whose gaps mean nothing at all.

Plus the digest reads, which are counts and joins over four tables and are exactly the
kind of query a stub cannot keep honest.

ROWS ARE INSERTED DIRECTLY. `domain_events` is append-only by trigger and the boundary is
the only legitimate writer, but a test that drove the boundary to produce a REVISION GAP
would have to make a command fail after allocating a revision — which cannot happen, since
the allocation and the events share one transaction. The gap being tested is the one that
exists in production because most revisions announce nothing, and inserting the rows is
how a test states that shape directly.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from catalyst_spine.api import main, reads
from catalyst_spine.api.main import app
from catalyst_spine.settings import settings

from .conftest import DATASET, EPOCH

pytestmark = pytest.mark.integration

EFFECTIVE_ON = date(2026, 6, 1)
OTHER_EPOCH = "00000000-0000-4000-8000-0000000000ff"
OCCUPANCY_EVENT = "spine.occupancy.changed.v1"
FACT = "urn:catalyst:gov-os:fact:sha256:" + "a" * 64
PUBLICATION = "urn:catalyst:gov-os:publication:sha256:" + "b" * 64
SEAT = "urn:catalyst:gov-os:seat:example:seat-one"


def _event(
    db: Connection,
    *,
    revision: int,
    event_index: int = 0,
    epoch: str = EPOCH,
    event_type: str = OCCUPANCY_EVENT,
    data: str | None = None,
) -> str:
    """Append one `domain_events` row. INSERT only — the trigger refuses the rest."""
    event_id = f"{epoch[-4:]}-{revision}-{event_index}"
    payload = data or (
        '{"change": "published", "fact_id": "' + FACT + '",'
        ' "publication_id": "' + PUBLICATION + '",'
        ' "predicate": "OCCUPIES", "subject_id": "' + SEAT + '",'
        ' "publication_mode": "institutional"}'
    )
    db.execute(
        text(
            "INSERT INTO domain_events (event_id, dataset_id, dataset_epoch, revision,"
            " event_index, event_type, envelope)"
            " VALUES (:i, :d, :e, :r, :x, :t,"
            " CAST(:env AS jsonb))"
        ),
        {
            "i": event_id,
            "d": DATASET,
            "e": epoch,
            "r": revision,
            "x": event_index,
            "t": event_type,
            "env": (
                '{"specversion": "1.0", "id": "'
                + event_id
                + '", "type": "'
                + event_type
                + '", "subject": "'
                + FACT
                + '", "data": '
                + payload
                + "}"
            ),
        },
    )
    return event_id


@pytest.fixture
def store(db: Connection) -> reads.PostgresReads:
    return reads.PostgresReads(db, DATASET)


@pytest.fixture
def client(db: Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The real handlers over the test transaction, with the effective date pinned."""
    monkeypatch.setattr(main, "_effective_on", lambda: EFFECTIVE_ON)
    monkeypatch.setattr(settings, "dataset_id", DATASET)
    app.dependency_overrides[main.canonical_reads] = lambda: reads.PostgresReads(db, DATASET)
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()


# ──────────────────────────────────────────────────────────────────────────────
# The keyset
# ──────────────────────────────────────────────────────────────────────────────


def test_paging_covers_every_event_exactly_once(store: reads.PostgresReads) -> None:
    """THE COMPOSITE-KEY TEST. Twelve events at one revision must not be skipped.

    A keyset on `revision` alone passes a casual test — the first page looks right — and
    then silently drops every event after the first at each revision. It is invisible
    because the NEXT page's first entry reports a contiguous revision, so the gap rule
    cannot catch it either. So the sequence is walked exhaustively and compared.
    """
    expected: list[tuple[int, int]] = []
    for revision in (1, 2, 5):
        for index in range(4):
            _event(store._connection, revision=revision, event_index=index)  # noqa: SLF001
            expected.append((revision, index))

    seen: list[tuple[int, int]] = []
    after: tuple[int, int] | None = None
    for _ in range(20):  # bounded: a non-terminating loop must fail, not hang
        rows = store.change_events(epoch=EPOCH, after=after, limit=5)
        if not rows:
            break
        seen.extend((row.revision, row.event_index) for row in rows)
        after = (rows[-1].revision, rows[-1].event_index)
    else:
        pytest.fail("paging did not terminate")

    assert seen == expected
    assert len(seen) == len(set(seen)), "an event was served on two pages"


def test_the_feed_is_ordered_by_revision_then_index(store: reads.PostgresReads) -> None:
    """Insertion order is not feed order, and the feed's contract IS its order (SPEC §9.4)."""
    for revision, index in ((5, 1), (1, 0), (5, 0), (2, 3)):
        _event(store._connection, revision=revision, event_index=index)  # noqa: SLF001
    rows = store.change_events(epoch=EPOCH, after=None, limit=100)
    assert [(r.revision, r.event_index) for r in rows] == [(1, 0), (2, 3), (5, 0), (5, 1)]


def test_a_cursor_mid_revision_resumes_inside_that_revisions_slice(
    store: reads.PostgresReads,
) -> None:
    """`after=(5, 1)` must return `(5, 2)`, not `(6, 0)`.

    The failure this pins is the one a single-column keyset produces: resuming at the next
    REVISION rather than the next POSITION, which drops the rest of a command's events.
    """
    for index in range(4):
        _event(store._connection, revision=5, event_index=index)  # noqa: SLF001
    _event(store._connection, revision=6)  # noqa: SLF001

    rows = store.change_events(epoch=EPOCH, after=(5, 1), limit=100)
    assert [(r.revision, r.event_index) for r in rows] == [(5, 2), (5, 3), (6, 0)]


# ──────────────────────────────────────────────────────────────────────────────
# The epoch
# ──────────────────────────────────────────────────────────────────────────────


def test_events_from_another_epoch_are_never_interleaved(
    store: reads.PostgresReads,
) -> None:
    """A restored backup's revision 40 is not this timeline's revision 40.

    Reading the feed unscoped would interleave two histories into one sequence, and every
    gap the stream then reported would be an artefact of the merge rather than a fact
    about either dataset. POSTGRES_PROJECTION.md §2 forbids the comparison in those terms.
    """
    _event(store._connection, revision=1, epoch=EPOCH)  # noqa: SLF001
    _event(store._connection, revision=2, epoch=OTHER_EPOCH)  # noqa: SLF001
    _event(store._connection, revision=3, epoch=EPOCH)  # noqa: SLF001

    live = store.change_events(epoch=EPOCH, after=None, limit=100)
    assert [r.revision for r in live] == [1, 3]

    other = store.change_events(epoch=OTHER_EPOCH, after=None, limit=100)
    assert [r.revision for r in other] == [2]


def test_the_endpoint_scopes_the_feed_to_the_datasets_own_epoch(
    client: TestClient, db: Connection
) -> None:
    """End to end: `GET /v1/changes` reads the epoch from `dataset_state`, not the query."""
    _event(db, revision=1, epoch=EPOCH)
    _event(db, revision=2, epoch=OTHER_EPOCH)

    payload = client.get("/v1/changes").json()
    assert [item["event"]["position"]["revision"] for item in payload["data"]["items"]] == [1]
    assert payload["provenance"]["dataset_epoch"] == EPOCH


def test_a_revision_gap_survives_the_round_trip_through_sql(
    client: TestClient, db: Connection
) -> None:
    """The acceptance property, asserted against the real table rather than a stub.

    The offline test proves the mapping reports a gap; this proves the QUERY does not
    quietly fill one in — an `ORDER BY` or a join that duplicated or dropped rows would
    change the sequence the mapping sees, and the gap report would then be wrong about a
    real database while right about the fixture.
    """
    _event(db, revision=348)
    _event(db, revision=351)

    items = client.get("/v1/changes").json()["data"]["items"]
    assert [item["event"]["position"]["revision"] for item in items] == [348, 351]
    assert items[1]["continuity"] == {
        "status": "revisions_without_events",
        "from_revision": 349,
        "to_revision": 350,
        "count": 2,
    }


# ──────────────────────────────────────────────────────────────────────────────
# The backfill origin
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("back", "expected"),
    [(0, (5, 1)), (1, (5, 0)), (2, (2, 0)), (3, None), (99, None)],
)
def test_the_backfill_offset_returns_the_predecessor_of_its_window(
    store: reads.PostgresReads, back: int, expected: tuple[int, int] | None
) -> None:
    """`OFFSET back` over a DESCENDING read is what makes a backfill's continuity exact.

    `back=0` is the head itself, so the socket delivers only what arrives next. `back=2`
    is the predecessor of the last two events. Past the end of the feed the answer is
    `None` — the window reaches the beginning, which is the one case where a socket really
    does deliver everything there is.
    """
    _event(store._connection, revision=2, event_index=0)  # noqa: SLF001
    _event(store._connection, revision=5, event_index=0)  # noqa: SLF001
    _event(store._connection, revision=5, event_index=1)  # noqa: SLF001

    assert store.change_start_position(epoch=EPOCH, back=back) == expected


def test_an_empty_feed_has_no_start_position(store: reads.PostgresReads) -> None:
    assert store.change_start_position(epoch=EPOCH, back=0) is None


# ──────────────────────────────────────────────────────────────────────────────
# The payload, as JSONB actually stores it
# ──────────────────────────────────────────────────────────────────────────────


def test_the_payload_reads_back_through_jsonb(client: TestClient, db: Connection) -> None:
    """JSONB does not preserve key order and drops duplicates. The read must not care.

    This is why the payload is addressed by key rather than positionally anywhere in the
    mapping — `domain/fact_identity`'s module docstring records the same hazard as one of
    the four collision routes it exists to close.
    """
    _event(db, revision=1)
    event = client.get("/v1/changes").json()["data"]["items"][0]["event"]
    assert event["payload"] == {
        "shape": "published_fact_change",
        "change": "published",
        "fact_id": FACT,
        "publication_id": PUBLICATION,
        "predicate": "OCCUPIES",
        "subject_id": SEAT,
        "publication_mode": "institutional",
    }
    assert event["subject"] == FACT
    assert event["created_at"], "the database's own timestamp was not served"


def test_an_envelope_with_no_data_object_is_reported_not_dropped(
    client: TestClient, db: Connection
) -> None:
    """`spine.seed.applied.v1` is written with no payload. A committed change is still one."""
    db.execute(
        text(
            "INSERT INTO domain_events (event_id, dataset_id, dataset_epoch, revision,"
            " event_index, event_type, envelope)"
            " VALUES ('bare', :d, :e, 1, 0, 'spine.seed.applied.v1', '{}'::jsonb)"
        ),
        {"d": DATASET, "e": EPOCH},
    )
    event = client.get("/v1/changes").json()["data"]["items"][0]["event"]
    assert event["payload"]["shape"] == "unrecognised"
    assert event["event_type"] == "spine.seed.applied.v1"
    assert event["position"] == {"revision": 1, "event_index": 0}


# ──────────────────────────────────────────────────────────────────────────────
# `/v1/digests`
# ──────────────────────────────────────────────────────────────────────────────


def test_the_rule_artifact_digests_come_from_the_production_bootstrap(
    client: TestClient, db: Connection
) -> None:
    """Registered through `migrate.register_packaged_rules`, which is what the CLI calls.

    A hand-written `rule_registry` INSERT would keep this test passing while the real
    bootstrap was broken — the same reason `conftest.seed_rules` exists rather than a
    fixture with its own INSERT.
    """
    from .conftest import seed_rules

    seed_rules(db)
    block = client.get("/v1/digests").json()["data"]["rule_artifacts"]

    assert block["kind"] == "artifact_digest"
    assert block["registrations"], "no rule artifact was registered"
    for registration in block["registrations"]:
        assert len(registration["artifact_digest"]) == 64
        assert registration["artifact_digest"] == registration["artifact_digest"].lower()
        assert registration["rule_id"]
        assert registration["rule_version"].startswith("v")
    assert block["compared_to_disk_at_read"] is False


def test_the_evidence_digest_counts_are_read_from_the_ledger(
    client: TestClient, db: Connection
) -> None:
    """Two numbers over a NULLABLE column, which is exactly where a stub cannot be trusted.

    `count(*)` and `count(column)` differ only on NULLs, and swapping one for the other
    would make a partly-digested ledger report as a fully-digested one.
    """
    source = "urn:catalyst:gov-os:source_system:example:clerk"
    db.execute(
        text(
            "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
            " lifecycle_status)"
            " VALUES (:i, :d, 'source_system', 'Example Clerk', 'active')"
        ),
        {"i": source, "d": DATASET},
    )
    for index, digest in enumerate((None, "c" * 64, "d" * 64)):
        db.execute(
            text(
                "INSERT INTO evidence_records (id, dataset_id, source_system_id,"
                " source_record_id, source_kind, retrieved_at, content_sha256)"
                " VALUES (:i, :d, :s, :r, 'public_dataset', now(), :h)"
            ),
            {
                "i": f"urn:catalyst:gov-os:evidence:sha256:{index:064d}",
                "d": DATASET,
                "s": source,
                "r": f"rec-{index}",
                "h": digest,
            },
        )

    block = client.get("/v1/digests").json()["data"]["content_bytes"]
    assert block["evidence_records"] == 3
    assert block["with_digest"] == 2
    assert block["without_digest"] == 1
    assert block["recomputed_at_read"] is False


def test_the_graph_fingerprint_is_scoped_to_this_epoch(client: TestClient, db: Connection) -> None:
    """A checkpoint from a previous incarnation of the database is not progress on this one."""
    db.execute(
        text(
            "INSERT INTO projection_checkpoints (dataset_id, dataset_epoch,"
            " applied_revision, graph_digest)"
            " VALUES (:d, :e, 7, :g)"
        ),
        {"d": DATASET, "e": OTHER_EPOCH, "g": "e" * 64},
    )
    graph = client.get("/v1/digests").json()["data"]["state_fingerprints"]["graph"]
    assert graph["state"] == "unavailable", (
        "a checkpoint from another epoch was served as this epoch's graph fingerprint."
    )

    db.execute(
        text(
            "INSERT INTO projection_checkpoints (dataset_id, dataset_epoch,"
            " applied_revision, graph_digest)"
            " VALUES (:d, :e, 9, :g)"
        ),
        {"d": DATASET, "e": EPOCH, "g": "f" * 64},
    )
    graph = client.get("/v1/digests").json()["data"]["state_fingerprints"]["graph"]
    assert graph == {"state": "recorded", "graph_digest": "f" * 64, "applied_revision": 9}


def test_the_configuration_fingerprint_comes_from_the_dataset_row(
    client: TestClient, db: Connection
) -> None:
    """`conftest.seed_dataset` writes `configuration_digest = 'test'`."""
    configuration = client.get("/v1/digests").json()["data"]["state_fingerprints"]["configuration"]
    assert configuration["state"] == "recorded"
    assert configuration["configuration_digest"] == "test"
    assert configuration["configuration_revision"] == 0


# ──────────────────────────────────────────────────────────────────────────────
# The stream never writes
# ──────────────────────────────────────────────────────────────────────────────


def test_reading_the_feed_leaves_the_table_untouched(client: TestClient, db: Connection) -> None:
    """A read that advanced a server-side cursor row would be a write to the feed's store.

    There is no such row by design: the cursor lives in the CLIENT's token, which is also
    what lets two readers follow the feed at different positions without coordinating.
    """
    for revision in (1, 2, 3):
        _event(db, revision=revision)
    before = _snapshot(db)

    client.get("/v1/changes", params={"limit": 2})
    client.get("/v1/changes")
    client.get("/v1/digests")

    assert _snapshot(db) == before


def _snapshot(db: Connection) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in db.execute(
            text(
                "SELECT event_id, revision, event_index, event_type, created_at"
                " FROM domain_events ORDER BY revision, event_index"
            )
        ).all()
    ]


def test_the_appended_only_trigger_is_still_in_force(db: Connection) -> None:
    """Guard the guard. The stream's "it never writes" claim rests on this trigger.

    If the trigger were ever dropped, every test above would still pass while the feed
    became mutable — so the constraint the design depends on is asserted rather than
    assumed. Not a weakening of anything: this only checks the refusal still happens.
    """
    _event(db, revision=1)
    savepoint = db.begin_nested()
    try:
        with pytest.raises(Exception, match="append|immutable|update|delete"):
            db.execute(text("DELETE FROM domain_events WHERE dataset_id = :d"), {"d": DATASET})
    finally:
        savepoint.rollback()


def test_created_at_is_the_databases_own_clock(store: reads.PostgresReads) -> None:
    """`created_at` is stamped by `now()`, so every event in one transaction shares it.

    Which is why it can never order the feed — SPEC §9.4 orders by the revision triple,
    and two events in one transaction would be indistinguishable by timestamp.
    """
    _event(store._connection, revision=1, event_index=0)  # noqa: SLF001
    _event(store._connection, revision=1, event_index=1)  # noqa: SLF001
    rows = store.change_events(epoch=EPOCH, after=None, limit=10)
    assert rows[0].created_at == rows[1].created_at
    assert rows[0].created_at.tzinfo is not None
    assert rows[0].created_at < datetime.now(UTC).replace(year=2100)
