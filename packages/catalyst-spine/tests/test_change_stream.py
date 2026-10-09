"""The change stream, and the three distinctions it exists to keep apart.

`domain_events` is written in the same transaction as every authoritative change and,
until `GET /v1/changes` and `/v1/changes/stream`, was read by nothing. The one ordered
record of what the spine did was invisible.

EVERY TEST HERE RUNS OFFLINE against a stub `SpineReads`, including the websocket ones.
That is the point rather than a convenience: the three properties being asserted are
properties of the FRAMES and of `reads.continuity`, not of the SQL, and a test that needed
a container to assert one of them is a test that gets skipped on the day it matters. The
SQL is covered separately in `test_change_stream_integration.py`.

WHAT EACH BLOCK WOULD CATCH — the three acceptance criteria, stated as the collapse each
test refuses:

1. **A REVISION GAP SMOOTHED INTO A TIDY LIST.** `348 → 351` must not arrive as two
   consecutive rows. The tests below assert the jump is reported as
   `revisions_without_events` with the exact range and count — AND that accounted silence
   is never served as `undelivered`, nor the reverse. Both directions matter: a stream
   that cries "events were lost" on every silent revision is a stream nobody reads, and 18
   of the 22 predicates map to no event type at all.

2. **A DROPPED CONNECTION RENDERED AS A QUIET SYSTEM.** "Nothing is happening" and "we
   stopped listening" are different claims. On the wire the difference is carried by the
   heartbeat: `stream_opened` publishes the cadence, every idle poll sends a frame, and a
   heartbeat whose `read.state` is `failed` has NO `authoritative_revision` field in which
   a stale head could be rendered as a current one.

3. **A COMPLETENESS CLAIM NOTHING PROVES.** Both origin shapes carry a required
   `earlier_events_delivered: false`, so no frame can spell "you have the whole feed", and
   once a discontinuity is seen `completeness.status` is `incomplete` for the socket's
   remaining life.

The fixtures are SYNTHETIC. Event ids are `e1`, `e2`; fact ids use the `example:` scope.
Nothing here is a claim about any real office, officeholder or published fact.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from catalyst_spine.api import main, reads, schemas
from catalyst_spine.api.main import app
from catalyst_spine.application import publication
from catalyst_spine.domain import fact_identity
from catalyst_spine.domain.enums import PublicationMode
from catalyst_spine.settings import settings

EFFECTIVE_ON = date(2026, 6, 1)
DATASET = "federal"
EPOCH = "00000000-0000-4000-8000-00000000beef"
CREATED_AT = datetime(2026, 5, 30, 12, 0, tzinfo=UTC)

OCCUPANCY_EVENT = "spine.occupancy.changed.v1"
FACT = "urn:catalyst:gov-os:fact:sha256:" + "a" * 64
PUBLICATION = "urn:catalyst:gov-os:publication:sha256:" + "b" * 64
SEAT = "urn:catalyst:gov-os:seat:example:seat-one"


def envelope(
    *,
    event_id: str,
    revision: int,
    subject: str | None = FACT,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A CloudEvents envelope in the shape `command_boundary._cloudevent` writes.

    Built here rather than imported so a change to the producer's envelope shows up as a
    failing assertion about the WIRE rather than as two files agreeing with each other.
    """
    return {
        "specversion": "1.0",
        "id": event_id,
        "source": "urn:catalyst:gov-os:spine",
        "type": OCCUPANCY_EVENT,
        "time": CREATED_AT.isoformat(),
        "datacontenttype": "application/json",
        "subject": subject,
        "data": (
            {
                "change": publication.PUBLISHED,
                "fact_id": FACT,
                "publication_id": PUBLICATION,
                "predicate": "OCCUPIES",
                "subject_id": SEAT,
                "publication_mode": PublicationMode.INSTITUTIONAL.value,
            }
            if data is None
            else data
        ),
        "catalystdataset": DATASET,
        "catalystepoch": EPOCH,
        "catalystrevision": revision,
    }


def event_row(
    revision: int,
    event_index: int = 0,
    *,
    event_id: str | None = None,
    data: dict[str, Any] | None = None,
    subject: str | None = FACT,
) -> reads.ChangeEventRow:
    identifier = event_id or f"e-{revision}-{event_index}"
    return reads.ChangeEventRow(
        event_id=identifier,
        revision=revision,
        event_index=event_index,
        event_type=OCCUPANCY_EVENT,
        envelope=envelope(event_id=identifier, revision=revision, subject=subject, data=data),
        created_at=CREATED_AT,
    )


# ──────────────────────────────────────────────────────────────────────────────
# A stub store
# ──────────────────────────────────────────────────────────────────────────────


@dataclass
class StubReads:
    """An in-memory `SpineReads` over the change-stream and digest reads.

    Holds the same frozen row types `PostgresReads` produces, so a test constructs the
    DATABASE'S OUTPUT rather than the handler's — a changed row shape stops these tests
    compiling instead of letting them assert a shape the database no longer emits.

    `fail_after` makes the store start raising, which is how the "a failed poll is not a
    quiet one" property is exercised with no container: the real failure is an unreachable
    PostgreSQL, and `OperationalError` is what SQLAlchemy raises for it.
    """

    header: reads.DatasetHeader | None = reads.DatasetHeader(DATASET, EPOCH, 42)
    event_rows: list[reads.ChangeEventRow] = field(default_factory=list)
    evidence_counts: reads.EvidenceDigestCounts = reads.EvidenceDigestCounts(0, 0)
    artifact_rows: list[reads.RuleArtifactRow] = field(default_factory=list)
    checkpoint_row: reads.GraphCheckpointRow | None = None
    #: Reads to serve before every read raises. `None` means never fail. The socket's
    #: OPENING read of `dataset_state` is the first one, so `fail_after=1` is "the stream
    #: opened and then the database went away" — the case that distinguishes blind from
    #: quiet, and the one a pushed stream could not report at all.
    fail_after: int | None = None
    served: int = 0

    def _maybe_fail(self) -> None:
        self.served += 1
        if self.fail_after is not None and self.served > self.fail_after:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def dataset(self) -> reads.DatasetHeader | None:
        self._maybe_fail()
        return self.header

    def change_events(
        self, *, epoch: str, after: tuple[int, int] | None, limit: int
    ) -> list[reads.ChangeEventRow]:
        self._maybe_fail()
        rows = sorted(self.event_rows, key=lambda r: (r.revision, r.event_index))
        if after is not None:
            rows = [r for r in rows if (r.revision, r.event_index) > after]
        return rows[:limit]

    def change_start_position(self, *, epoch: str, back: int) -> tuple[int, int] | None:
        # Deliberately NOT counted by `_maybe_fail`: this read happens once, while the
        # socket is opening, and a failure there is a refused connection rather than a
        # blind stream. That path is covered by the `_read_engine` tests instead, which
        # keeps `fail_after` meaning "polls served before the database went away".
        rows = sorted(self.event_rows, key=lambda r: (r.revision, r.event_index), reverse=True)
        if back >= len(rows):
            return None
        row = rows[back]
        return (row.revision, row.event_index)

    def evidence_digest_counts(self) -> reads.EvidenceDigestCounts:
        self._maybe_fail()
        return self.evidence_counts

    def rule_artifacts(self) -> list[reads.RuleArtifactRow]:
        self._maybe_fail()
        return list(self.artifact_rows)

    def graph_checkpoint(self, *, epoch: str) -> reads.GraphCheckpointRow | None:
        self._maybe_fail()
        return self.checkpoint_row


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client with the effective date pinned and the stream's timings made instant.

    The poll interval is driven to zero so a websocket test is not a sleep, and the
    heartbeat window is left long enough that an idle poll's heartbeat is the only one
    sent — a test that depends on wall-clock racing is a test that flakes.
    """
    monkeypatch.setattr(main, "_effective_on", lambda: EFFECTIVE_ON)
    monkeypatch.setattr(settings, "dataset_id", DATASET)
    monkeypatch.setattr(settings, "stream_poll_seconds", 0.0)
    monkeypatch.setattr(settings, "stream_heartbeat_seconds", 30.0)
    monkeypatch.setattr(settings, "stream_batch_limit", 100)
    with TestClient(app) as c:
        yield c


def use(client: TestClient, store: StubReads) -> None:
    app.dependency_overrides[main.canonical_reads] = lambda: store

    @contextmanager
    def _session() -> Iterator[StubReads]:
        yield store

    app.dependency_overrides[main.change_stream_sessions] = lambda: _session
    client.app.dependency_overrides = app.dependency_overrides  # type: ignore[union-attr]


@pytest.fixture(autouse=True)
def _clear_overrides() -> Iterator[None]:
    yield
    app.dependency_overrides.clear()


def frames(client: TestClient, count: int, **query: Any) -> list[dict[str, Any]]:
    """Open the socket, take `count` frames, and close.

    The socket is closed by leaving the context, which is what makes these tests
    terminate: the server loop runs until its send fails.
    """
    received: list[dict[str, Any]] = []
    with client.websocket_connect("/v1/changes/stream", params=query) as socket:
        for _ in range(count):
            message = socket.receive_json()
            assert isinstance(message, dict)
            received.append(message)
    return received


def entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = payload["data"]["items"]
    assert isinstance(items, list)
    return items


# ──────────────────────────────────────────────────────────────────────────────
# ACCEPTANCE 1 — a revision gap is VISIBLE, not smoothed
# ──────────────────────────────────────────────────────────────────────────────


def test_a_revision_gap_is_reported_and_not_smoothed_into_a_tidy_list(
    client: TestClient,
) -> None:
    """THE GAP TEST. 348 → 351 must not arrive as two consecutive rows.

    This is the one that fails if the distinction collapses. The assertion is deliberately
    on BOTH halves: the entry does not claim to be contiguous, AND it names the exact range
    it skipped. A version that reported "something is missing" without the range would pass
    a weaker test and tell an operator nothing they can act on; a version that reported the
    events in order with no continuity at all would render as an unbroken sequence, which
    is the failure mode this endpoint exists to prevent.
    """
    use(client, StubReads(event_rows=[event_row(348), event_row(351)]))
    payload = client.get("/v1/changes").json()
    items = entries(payload)
    assert [item["event"]["position"]["revision"] for item in items] == [348, 351]

    first, second = items
    assert first["continuity"]["status"] == "revisions_without_events"
    assert first["continuity"]["from_revision"] == 1
    assert first["continuity"]["to_revision"] == 347

    assert second["continuity"]["status"] != "contiguous", (
        "revision 351 was served as following 348 with nothing in between. The jump is "
        "invisible and the page reads as an unbroken sequence."
    )
    assert second["continuity"]["status"] == "revisions_without_events"
    assert second["continuity"]["from_revision"] == 349
    assert second["continuity"]["to_revision"] == 350
    assert second["continuity"]["count"] == 2

    # And at page level, so the accounted silence is visible without walking every item.
    assert payload["data"]["window"]["revisions_without_events"] == 347 + 2


def test_a_gap_on_the_websocket_is_reported_on_the_frame_that_crosses_it(
    client: TestClient,
) -> None:
    """The same property on the socket, where a tidy list is even easier to produce.

    A stream that pushed events as they arrived with no continuity would be indistinguishable
    from one that had delivered every intervening event. The frame crossing the gap must say
    so itself — a viewer cannot be expected to diff revision numbers.
    """
    use(client, StubReads(event_rows=[event_row(348), event_row(351)]))
    opened, first, second = frames(client, 3, backfill="25")
    assert opened["type"] == "stream_opened"
    assert first["type"] == "change"
    assert first["entry"]["continuity"]["status"] == "revisions_without_events"
    assert second["entry"]["continuity"]["status"] != "contiguous", (
        "the frame crossing the gap claimed to follow its predecessor directly."
    )
    assert second["entry"]["continuity"] == {
        "status": "revisions_without_events",
        "from_revision": 349,
        "to_revision": 350,
        "count": 2,
    }


def test_consecutive_revisions_are_contiguous_so_the_gap_report_is_not_vacuous(
    client: TestClient,
) -> None:
    """The control. Without it, a version that reported EVERY entry as a gap would pass.

    The same vacuity class `tests/README.md` records: an alarm that always fires is an
    alarm nobody reads, and `revisions_without_events` is the NORMAL case only because
    most committed revisions announce nothing — it must not also be the answer for a
    revision that follows its predecessor directly.
    """
    use(client, StubReads(event_rows=[event_row(1), event_row(2), event_row(3)]))
    items = entries(client.get("/v1/changes").json())
    assert [item["continuity"]["status"] for item in items] == ["contiguous"] * 3
    assert client.get("/v1/changes").json()["data"]["window"]["revisions_without_events"] == 0


def test_two_events_in_one_revision_are_contiguous(client: TestClient) -> None:
    """A command that publishes twelve facts writes twelve events at one revision.

    `event_index` ordering within a revision is the feed's own, so index 0 → 1 is
    contiguous. A keyset on the revision alone would also have skipped these entirely,
    which is why the cursor is a composite.
    """
    use(client, StubReads(event_rows=[event_row(1, 0), event_row(1, 1), event_row(1, 2)]))
    items = entries(client.get("/v1/changes").json())
    assert [item["event"]["position"]["event_index"] for item in items] == [0, 1, 2]
    assert {item["continuity"]["status"] for item in items} == {"contiguous"}

    # And at a revision that is NOT the first: the slice is still contiguous within
    # itself, while the revisions before it are reported as the silence they are.
    use(client, StubReads(event_rows=[event_row(10, 0), event_row(10, 1)]))
    items = entries(client.get("/v1/changes").json())
    assert items[0]["continuity"] == {
        "status": "revisions_without_events",
        "from_revision": 1,
        "to_revision": 9,
        "count": 9,
    }
    assert items[1]["continuity"]["status"] == "contiguous"


def test_accounted_silence_is_never_served_as_a_loss(client: TestClient) -> None:
    """The gap's TWO readings must not collapse into each other, in EITHER direction.

    "Those revisions committed and announced nothing" is provable — revisions are
    allocated as `current + 1` under the `dataset_state` lock, so commit order is revision
    order and a contiguous keyset read that returns no row for 349 has established that
    349 emitted no event. "Something was missed" is a different claim and the stream makes
    it with a different shape. A renderer handed one when the other is true either cries
    wolf on every silent revision or hides a real hole.
    """
    use(client, StubReads(event_rows=[event_row(5), event_row(400)]))
    second = entries(client.get("/v1/changes").json())[1]
    assert second["continuity"]["status"] == "revisions_without_events"
    assert "undelivered" not in json.dumps(second["continuity"])
    assert "after" not in second["continuity"], (
        "accounted silence was served with an `undelivered` field. The two statuses carry "
        "different fields precisely so a consumer cannot read one as the other."
    )


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        (None, (1, 0), "contiguous"),
        (None, (3, 0), "revisions_without_events"),
        ((348, 0), (349, 0), "contiguous"),
        ((348, 0), (348, 1), "contiguous"),
        ((348, 0), (351, 0), "revisions_without_events"),
        # Unreachable through the schema, and reported rather than smoothed: indexes are
        # assigned from 0 with `enumerate` inside one transaction.
        ((348, 0), (348, 5), "undelivered"),
        ((348, 0), (349, 3), "undelivered"),
        ((348, 0), (347, 0), "undelivered"),
        ((348, 1), (348, 0), "undelivered"),
    ],
)
def test_continuity_is_total_over_the_shapes_a_jump_can_take(
    previous: tuple[int, int] | None, current: tuple[int, int], expected: str
) -> None:
    """The pure function, exhaustively. No HTTP, no store, no clock.

    `reads.continuity` is where the gap rule lives, so it is asserted directly as well as
    through the endpoint — the endpoint test would still pass if the function returned the
    right answer for the one case the fixture happens to exercise.
    """
    assert reads.continuity(previous, current).status.value == expected


# ──────────────────────────────────────────────────────────────────────────────
# ACCEPTANCE 2 — a dropped connection is DISTINGUISHABLE from a quiet system
# ──────────────────────────────────────────────────────────────────────────────


def test_a_quiet_stream_says_so_positively_rather_than_going_silent(
    client: TestClient,
) -> None:
    """THE DROPPED-CONNECTION TEST, first half: quiet is a POSITIVE claim.

    A socket that said nothing when nothing happened would make "the government is quiet"
    byte-identical to "the TCP connection died" — the websocket form of the
    empty-page-versus-failed-read rule that already governs the REST surface. So the
    server promises a cadence in `stream_opened` and sends a heartbeat on every idle poll,
    carrying `read.state == "ok"`: we looked, just now, and there is nothing new.

    This fails if the heartbeat is removed, if the cadence stops being published, or if an
    idle poll sends nothing.
    """
    use(client, StubReads(event_rows=[]))
    opened, beat = frames(client, 2)

    assert opened["type"] == "stream_opened"
    assert opened["heartbeat_seconds"] > 0, (
        "the server did not publish a heartbeat cadence, so a client has no threshold at "
        "which silence becomes evidence of a broken connection."
    )

    assert beat["type"] == "heartbeat"
    assert beat["read"]["state"] == "ok"
    assert "authoritative_revision" in beat["read"]
    assert beat["read"]["authoritative_revision"] == 42
    assert beat["completeness"]["status"] == "complete_since_origin"


def test_a_failed_poll_is_reported_as_blind_and_never_as_quiet(client: TestClient) -> None:
    """THE DROPPED-CONNECTION TEST, second half: blind is not quiet either.

    Three states, not two. A heartbeat with `read.state == "ok"` says "we looked and there
    is nothing"; one with `"failed"` says "we could not look"; silence says the connection
    is gone. Collapsing the first two would let a database outage render as a calm system
    for as long as it lasted.

    `StreamReadFailed` HAS NO `authoritative_revision` FIELD, and that absence is asserted
    here rather than left to review. Carrying the last value a successful poll saw is
    exactly how a blind stream renders as a current one — the same rule as
    `OccupancyUnknown` having no occupant field.
    """
    use(client, StubReads(event_rows=[], fail_after=1))
    opened, beat = frames(client, 2)

    assert opened["type"] == "stream_opened"
    assert beat["type"] == "heartbeat"
    assert beat["read"]["state"] == "failed", (
        "a failed database poll was reported as a healthy quiet one. An outage is now "
        "indistinguishable from a system with nothing to say."
    )
    assert beat["read"]["reason"]
    assert "authoritative_revision" not in beat["read"], (
        "a failed read carried a revision. There is no field in which to put a stale head "
        "precisely so a blind stream cannot be rendered as a current one."
    )


def test_an_unreachable_database_closes_the_stream_with_a_reason_not_an_empty_feed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stream that cannot even open must not look like a stream with nothing to send.

    The websocket counterpart of `_unavailable`: an empty stream asserts "we are listening
    and nothing has happened", which the spine has not established on the strength of a
    failed connection. So the socket sends a terminal `stream_closed` carrying the reason —
    a close code alone cannot say which deliberate reason applied, and a client must be
    able to tell a server decision from a dropped connection.
    """

    def _fail() -> Any:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(main, "_read_engine", _fail)
    app.dependency_overrides.clear()

    closed = frames(client, 1)[0]
    assert closed["type"] == "stream_closed"
    assert "unavailable" in closed["reason"]
    assert "entry" not in closed


def test_a_closing_reason_carries_no_credential(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SPEC §15 forbids returning credentials. psycopg echoes the whole DSN on a reject."""

    def _fail() -> Any:
        raise OperationalError(
            "connect", {}, Exception(f"password={settings.postgres_password} rejected")
        )

    monkeypatch.setattr(main, "_read_engine", _fail)
    app.dependency_overrides.clear()

    closed = frames(client, 1)[0]
    assert settings.postgres_password not in json.dumps(closed)
    assert "***" in closed["reason"]


def test_an_uninitialised_dataset_closes_rather_than_streaming_nothing(
    client: TestClient,
) -> None:
    """No `dataset_state` row means no epoch, and the feed is ordered WITHIN an epoch.

    Streaming "nothing" would claim the spine has done nothing. An unmigrated or unseeded
    database has made no such claim, so the socket says which kind of nothing it is.
    """
    use(client, StubReads(header=None))
    closed = frames(client, 1)[0]
    assert closed["type"] == "stream_closed"
    assert "dataset_state" in closed["reason"]


# ──────────────────────────────────────────────────────────────────────────────
# ACCEPTANCE 3 — the stream never implies completeness it cannot prove
# ──────────────────────────────────────────────────────────────────────────────


def test_no_frame_can_claim_the_whole_feed_was_delivered(client: TestClient) -> None:
    """THE COMPLETENESS TEST. The strongest available claim is explicitly RELATIVE.

    A socket that opened at the head has not delivered the 350 revisions before it, and
    there must be no way to spell otherwise. `earlier_events_delivered` is a required
    `false` on both origin shapes and `backfill_endpoint` names where the rest lives, so a
    viewer that renders this stream as a complete history has to IGNORE a value rather
    than merely fail to read one.

    This fails if the field is dropped, made optional, or allowed to be `true`.
    """
    use(client, StubReads(event_rows=[event_row(r) for r in (348, 349, 350)]))
    opened = frames(client, 1, backfill="0")[0]

    assert opened["origin"]["origin"] == "live_head"
    assert opened["origin"]["earlier_events_delivered"] is False, (
        "a frame claimed earlier events were delivered. The socket started at the head; "
        "everything before it is only at GET /v1/changes."
    )
    assert opened["origin"]["starts_after"] == {"revision": 350, "event_index": 0}
    assert "/v1/changes" in opened["backfill_endpoint"]


def test_a_backfill_starts_after_the_predecessor_of_its_window(client: TestClient) -> None:
    """The reason there is no newest-first page anywhere on this surface.

    A descending page's oldest item has a predecessor OUTSIDE the page, so its continuity
    would have to be a fourth, un-assertable state. Reading one row further back instead
    makes every backfilled event's continuity exact — which is why `change_start_position`
    takes `back` and offsets, rather than returning the first row of the window.
    """
    use(client, StubReads(event_rows=[event_row(r) for r in (10, 11, 12, 13)]))
    opened, first = frames(client, 2, backfill="2")

    assert opened["origin"]["starts_after"] == {"revision": 11, "event_index": 0}
    assert first["entry"]["event"]["position"] == {"revision": 12, "event_index": 0}
    assert first["entry"]["continuity"]["status"] == "contiguous"


def test_a_backfill_reaching_the_start_of_the_feed_says_so(client: TestClient) -> None:
    """The one case in which a socket really has delivered every event for this epoch.

    `starts_after: null` is that statement, and it is the only honest way to make it —
    `earlier_events_delivered` stays `false` because there is no way to spell the
    stronger claim, and a null lower bound is what tells a reader there is nothing
    earlier to fetch.
    """
    use(client, StubReads(event_rows=[event_row(1), event_row(2)]))
    opened, first = frames(client, 2, backfill="50")

    assert opened["origin"]["starts_after"] is None
    assert first["entry"]["event"]["position"] == {"revision": 1, "event_index": 0}
    assert first["entry"]["continuity"]["status"] == "contiguous"


def test_a_discontinuity_makes_the_stream_permanently_incomplete(
    client: TestClient,
) -> None:
    """Once something is missed, no later frame may say the record is whole.

    A completeness value that recovered would let a viewer that glanced away conclude it
    had everything: later events cannot fill a hole. So `incomplete` is sticky for the
    life of the socket, and `first_discontinuity` is where the record stopped being whole
    so a consumer can re-read exactly that interval from `GET /v1/changes`.
    """
    # An `event_index` that does not start at 0 for a new revision is a HOLE rather than a
    # silent revision: indexes are assigned from 0 in one transaction.
    use(client, StubReads(event_rows=[event_row(20, 0), event_row(21, 4), event_row(22, 0)]))
    opened, first, second, third = frames(client, 4, backfill="25")

    assert first["completeness"]["status"] == "complete_since_origin"
    assert second["entry"]["continuity"]["status"] == "undelivered"
    assert second["completeness"]["status"] == "incomplete", (
        "the frame that carried a hole also claimed the record was complete."
    )
    assert second["completeness"]["first_discontinuity"] == {"revision": 20, "event_index": 0}
    assert third["completeness"]["status"] == "incomplete", (
        "completeness recovered after a discontinuity. A hole cannot be filled by later "
        "events, and a viewer that looked away would now believe it had the whole record."
    )
    assert opened["origin"]["earlier_events_delivered"] is False


def test_the_heartbeat_keeps_reporting_incompleteness_after_the_gap(
    client: TestClient,
) -> None:
    """A viewer that joins the frames only through heartbeats must still learn of the hole."""
    use(client, StubReads(event_rows=[event_row(20, 0), event_row(21, 4)]))
    _, _, _, beat = frames(client, 4, backfill="25")
    assert beat["type"] == "heartbeat"
    assert beat["completeness"]["status"] == "incomplete"
    assert beat["completeness"]["reason"]


def test_the_rest_window_states_its_bounds_rather_than_implying_the_whole_feed(
    client: TestClient,
) -> None:
    """`GET /v1/changes` proves completeness over its WINDOW, and says which window.

    What it cannot prove is that nothing has been appended since, which is why the head is
    reported separately in the provenance rather than merged into the page.
    """
    use(client, StubReads(event_rows=[event_row(r) for r in (5, 6, 7)]))
    payload = client.get("/v1/changes", params={"limit": 2}).json()
    window = payload["data"]["window"]

    assert window["after"] is None
    assert window["through"] == {"revision": 6, "event_index": 0}
    assert payload["data"]["next_cursor"] is not None
    assert payload["provenance"]["authoritative_revision"] == 42

    rest = client.get(
        "/v1/changes", params={"limit": 2, "cursor": payload["data"]["next_cursor"]}
    ).json()
    assert rest["data"]["window"]["after"] == {"revision": 6, "event_index": 0}
    assert rest["data"]["window"]["through"] == {"revision": 7, "event_index": 0}
    assert rest["data"]["next_cursor"] is None


# ──────────────────────────────────────────────────────────────────────────────
# The REST endpoint's own contract
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unreachable_database_is_503_and_never_an_empty_change_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An outage must not be answered with "the spine has done nothing".

    Asserted on both halves, as for every other canonical read: the status code, and the
    absence of a payload. An empty `items` here is a stronger claim than elsewhere — it
    says the spine made no change at all.
    """

    def _fail() -> Any:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(main, "_read_engine", _fail)
    app.dependency_overrides.clear()

    for path in ("/v1/changes", "/v1/digests"):
        response = client.get(path)
        assert response.status_code == 503, f"{path} answered {response.status_code}"
        assert "data" not in response.json(), f"{path} returned a payload for an outage"


def test_an_empty_feed_is_an_honest_empty_page(client: TestClient) -> None:
    """The control for the 503 rule. An honest empty page is a 200 with a real revision."""
    use(client, StubReads(event_rows=[]))
    payload = client.get("/v1/changes").json()
    assert payload["data"]["items"] == []
    assert payload["data"]["returned"] == 0
    assert payload["data"]["next_cursor"] is None
    assert payload["data"]["window"] == {
        "after": None,
        "through": None,
        "revisions_without_events": 0,
    }
    assert payload["provenance"]["authoritative_revision"] == 42


def test_an_uninitialised_dataset_reports_a_null_revision_rather_than_zero(
    client: TestClient,
) -> None:
    """No `dataset_state` row means no epoch, so no event can be correctly scoped.

    An empty page with a NULL revision is the honest answer: "no revision was read" is a
    different statement from "revision 0" and must not render as one.
    """
    use(client, StubReads(header=None, event_rows=[event_row(1)]))
    payload = client.get("/v1/changes").json()
    assert payload["data"]["items"] == []
    assert payload["provenance"]["authoritative_revision"] is None
    assert payload["provenance"]["dataset_epoch"] is None


def test_a_cursor_from_another_epoch_is_refused(client: TestClient) -> None:
    """SPEC §13.1: reject paging when the snapshot changes.

    Especially here: the feed's order is `(dataset_epoch, revision, event_index)`, so a
    cursor replayed against a new epoch would page across two unrelated timelines and
    every gap it reported would be meaningless.
    """
    use(client, StubReads(event_rows=[event_row(1)]))
    stale = reads.encode_cursor("00000000-0000-4000-8000-000000000000", [1, 0])
    response = client.get("/v1/changes", params={"cursor": stale})
    assert response.status_code == 409
    assert "epoch" in response.json()["detail"]


@pytest.mark.parametrize("cursor", ["not-base64!!", "", "e30", "W10"])
def test_a_malformed_cursor_is_refused_rather_than_ignored(client: TestClient, cursor: str) -> None:
    """Silently ignoring a bad cursor restarts the stream from the top without saying so."""
    use(client, StubReads(event_rows=[event_row(1)]))
    assert client.get("/v1/changes", params={"cursor": cursor}).status_code == 409


def test_the_limit_is_capped(client: TestClient) -> None:
    use(client, StubReads())
    assert client.get("/v1/changes", params={"limit": reads.MAX_LIMIT + 1}).status_code == 422
    assert client.get("/v1/changes", params={"limit": 0}).status_code == 422


def test_a_cursor_round_trips_through_the_stream(client: TestClient) -> None:
    """The socket's cursor is the REST endpoint's cursor. One feed, two views.

    That is what makes the stream degrade to `GET /v1/changes` rather than to silence: a
    client whose socket dies resumes the exact interval it missed.
    """
    use(client, StubReads(event_rows=[event_row(r) for r in (7, 8, 9)]))
    page = client.get("/v1/changes", params={"limit": 1}).json()["data"]
    cursor = page["next_cursor"]
    assert cursor is not None

    opened, first = frames(client, 2, cursor=cursor)
    assert opened["origin"]["origin"] == "resumed"
    assert opened["origin"]["starts_after"] == {"revision": 7, "event_index": 0}
    assert first["entry"]["event"]["position"] == {"revision": 8, "event_index": 0}


def test_a_cursor_and_a_backfill_together_are_refused(client: TestClient) -> None:
    """Two different starting points. The stream will not silently prefer one."""
    use(client, StubReads(event_rows=[event_row(1)]))
    cursor = reads.encode_cursor(EPOCH, [1, 0])
    closed = frames(client, 1, cursor=cursor, backfill="10")[0]
    assert closed["type"] == "stream_closed"
    assert "both" in closed["reason"]


def test_the_stream_never_writes(client: TestClient) -> None:
    """`domain_events` is APPEND-ONLY by trigger, and the stream's port cannot write.

    Asserted on the Protocol rather than by grepping the module: `SpineReads` is the only
    thing `api/stream.py` is handed, so a method that could write would have to appear
    here first. A `commit`, `execute` or `insert` on the port is the shape that change
    would take.
    """
    forbidden = {"commit", "execute", "insert", "update", "delete", "connection"}
    exposed = {name for name in dir(reads.SpineReads) if not name.startswith("_")}
    assert not exposed & forbidden, f"the read port exposes a write surface: {exposed & forbidden}"


# ──────────────────────────────────────────────────────────────────────────────
# The payload — read, or declared unreadable. Never half-read.
# ──────────────────────────────────────────────────────────────────────────────


def test_the_published_fact_payload_carries_the_verb_that_the_event_type_collapses(
    client: TestClient,
) -> None:
    """gov_os-9jj: `spine.occupancy.changed.v1` collapses publish / withdraw / demote.

    A consumer that cannot tell a new officeholder from a withdrawn one has been told
    nothing it can act on, so the verb is the payload's most load-bearing field.
    """
    use(client, StubReads(event_rows=[event_row(1)]))
    event = entries(client.get("/v1/changes").json())[0]["event"]
    assert event["event_type"] == OCCUPANCY_EVENT
    assert event["subject"] == FACT
    assert event["payload"] == {
        "shape": "published_fact_change",
        "change": "published",
        "fact_id": FACT,
        "publication_id": PUBLICATION,
        "predicate": "OCCUPIES",
        "subject_id": SEAT,
        "publication_mode": "institutional",
    }


def test_the_verbs_match_the_producers_own_spelling() -> None:
    """The wire vocabulary and `application/publication`'s constants must not drift.

    `PublishedFactChangeVerb` is API-local — no CHECK constraint carries these values — so
    nothing but this test keeps the reader's vocabulary equal to the writer's. A renamed
    constant on the producer would otherwise make every event `unrecognised`, which is a
    silent, total loss of payload.
    """
    assert {verb.value for verb in schemas.PublishedFactChangeVerb} == {
        publication.PUBLISHED,
        publication.REPUBLISHED,
        publication.WITHDRAWN,
    }


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        (None, None),
        ({"change": "published"}, "R4 publication diff"),
        (
            {
                "change": "demoted",
                "fact_id": FACT,
                "publication_id": PUBLICATION,
                "predicate": "OCCUPIES",
                "subject_id": SEAT,
            },
            "published / republished / withdrawn",
        ),
    ],
)
def test_an_unreadable_payload_is_declared_and_not_half_read(
    client: TestClient, data: dict[str, Any] | None, fragment: str | None
) -> None:
    """An envelope this version cannot read must be REPORTABLE, not dropped and not guessed.

    `domain_events` is append-only, so an event written by a future or a retired writer
    stays in the feed forever. Dropping it would make a committed change invisible;
    half-reading it would state something nobody wrote — a payload with no `change` verb
    cannot tell a publication from a withdrawal.

    The `None` case here is an envelope with no `data` object at all, which is what the
    seed command's own event looks like.
    """
    row = event_row(1, data=data or {})
    if data is None:
        row = reads.ChangeEventRow(
            event_id="e1",
            revision=1,
            event_index=0,
            event_type="spine.seed.applied.v1",
            envelope={"specversion": "1.0", "id": "e1", "type": "spine.seed.applied.v1"},
            created_at=CREATED_AT,
        )
    use(client, StubReads(event_rows=[row]))
    event = entries(client.get("/v1/changes").json())[0]["event"]

    assert event["payload"]["shape"] == "unrecognised"
    assert event["payload"]["reason"]
    if fragment is not None:
        assert fragment in event["payload"]["reason"]
    # The position and the type are still reported: an unreadable row is still a committed
    # change, and its place in the feed is what makes the next event's continuity provable.
    assert event["position"] == {"revision": 1, "event_index": 0}
    assert event["event_type"]


def test_a_withdrawal_reports_a_null_mode_rather_than_inventing_one(
    client: TestClient,
) -> None:
    """A withdrawal has no publication mode. Null, not `institutional`."""
    use(
        client,
        StubReads(
            event_rows=[
                event_row(
                    1,
                    data={
                        "change": publication.WITHDRAWN,
                        "fact_id": FACT,
                        "publication_id": PUBLICATION,
                        "predicate": "OCCUPIES",
                        "subject_id": SEAT,
                        "publication_mode": None,
                    },
                )
            ]
        ),
    )
    payload = entries(client.get("/v1/changes").json())[0]["event"]["payload"]
    assert payload["change"] == "withdrawn"
    assert payload["publication_mode"] is None


# ──────────────────────────────────────────────────────────────────────────────
# `/v1/digests` — four kinds, four shapes, four questions
# ──────────────────────────────────────────────────────────────────────────────


def test_the_four_digest_kinds_keep_four_distinct_shapes(client: TestClient) -> None:
    """THE FLATTENING TEST. Four questions, four shapes, never one `hash` column.

    `content_sha256` is integrity of retrieved bytes; `artifact_digest` is integrity of
    the rule that ran; a content-derived id is IDENTITY and not integrity at all; and the
    state fingerprints are fingerprints of two different things at two different
    revisions. A uniform `{label, hash}` row is how a matching `fact_id` comes to look
    like a verified download.

    Asserted as four differently-keyed blocks: no two of them share a field set, so there
    is no shape a renderer could put them in one table under.
    """
    use(
        client,
        StubReads(
            evidence_counts=reads.EvidenceDigestCounts(
                evidence_records=1340, with_content_sha256=1338
            ),
            artifact_rows=[
                reads.RuleArtifactRow("r1", "v1", "c" * 64, True, CREATED_AT),
                reads.RuleArtifactRow("r4", "v2", "d" * 64, False, CREATED_AT),
            ],
            checkpoint_row=reads.GraphCheckpointRow(applied_revision=40, graph_digest="e" * 64),
            header=reads.DatasetHeader(DATASET, EPOCH, 42, "f" * 64, 3),
        ),
    )
    data = client.get("/v1/digests").json()["data"]

    assert set(data) == {
        "content_bytes",
        "rule_artifacts",
        "content_derived_ids",
        "state_fingerprints",
    }
    assert data["content_bytes"]["kind"] == "content_sha256"
    assert data["rule_artifacts"]["kind"] == "artifact_digest"
    assert data["content_derived_ids"]["kind"] == "content_derived_id"
    assert data["state_fingerprints"]["kind"] == "state_fingerprint"

    shapes = [frozenset(block) for block in data.values()]
    assert len(set(shapes)) == 4, (
        "two digest blocks share a field set, so a renderer can put them in one column. "
        "The four answer different questions and three of them are not integrity claims."
    )


def test_each_digest_block_denies_the_verification_it_did_not_perform(
    client: TestClient,
) -> None:
    """None of the four is verified by this read, and each says so STRUCTURALLY.

    A required `false` literal rather than prose, because prose is what a renderer drops.
    `establishes_integrity: false` on the content-derived ids is the most important of the
    three: it is the field that stops a matching `fact_id` reading as a checked download.
    """
    use(client, StubReads())
    data = client.get("/v1/digests").json()["data"]
    assert data["content_bytes"]["recomputed_at_read"] is False
    assert data["rule_artifacts"]["compared_to_disk_at_read"] is False
    assert data["content_derived_ids"]["establishes_integrity"] is False


def test_every_content_derived_id_kind_is_listed_with_its_permanence(
    client: TestClient,
) -> None:
    """All nine, from `fact_identity.CONTENT_ID_SEGMENTS` — never a hand-written subset.

    `FINDING_SEGMENT` was once missing from that tuple while `finding_id` minted it, and
    the omission was invisible because every test over the tuple passes on a subset. So
    this asserts the SET, and that the permanence classification is total over it: the
    first four are permanent promises an external consumer may hold forever, and the other
    five identify rows a pass recomputes.
    """
    use(client, StubReads())
    block = client.get("/v1/digests").json()["data"]["content_derived_ids"]

    assert {kind["segment"] for kind in block["kinds"]} == set(fact_identity.CONTENT_ID_SEGMENTS)
    permanence = {kind["segment"]: kind["permanence"] for kind in block["kinds"]}
    assert permanence["fact"] == "permanent"
    assert permanence["publication"] == "permanent"
    assert permanence["derivation"] == "permanent"
    assert permanence["conflict"] == "permanent"
    assert permanence["finding"] == "recomputable"
    assert permanence["tenure"] == "recomputable"
    for kind in block["kinds"]:
        assert kind["urn_prefix"].endswith(":sha256:")
        assert fact_identity.is_content_id(kind["urn_prefix"] + "0" * 64)


@pytest.mark.parametrize(
    ("checkpoint", "state", "fragment"),
    [
        (None, "unavailable", "never written"),
        (reads.GraphCheckpointRow(7, None), "unavailable", "NULL"),
        (reads.GraphCheckpointRow(7, "a" * 64), "recorded", None),
    ],
)
def test_a_missing_graph_fingerprint_says_which_kind_of_missing(
    client: TestClient,
    checkpoint: reads.GraphCheckpointRow | None,
    state: str,
    fragment: str | None,
) -> None:
    """ "The projector never ran" and "it ran and recorded nothing" are different facts.

    A single null would make them one, and would also be readable as "the graph is
    unchanged" — which is a claim about the graph that nobody made.
    """
    use(client, StubReads(checkpoint_row=checkpoint))
    graph = client.get("/v1/digests").json()["data"]["state_fingerprints"]["graph"]
    assert graph["state"] == state
    if fragment is not None:
        assert fragment in graph["reason"]
        assert "graph_digest" not in graph
    else:
        assert graph["graph_digest"]
        assert graph["applied_revision"] == 7


def test_an_undigested_configuration_is_unavailable_and_not_an_empty_digest(
    client: TestClient,
) -> None:
    """`configuration_digest`'s column default is `''`. An empty hash still reads as a value."""
    use(client, StubReads(header=reads.DatasetHeader(DATASET, EPOCH, 42, "", 0)))
    configuration = client.get("/v1/digests").json()["data"]["state_fingerprints"]["configuration"]
    assert configuration["state"] == "unavailable"
    assert configuration["reason"]
    assert "configuration_digest" not in configuration


def test_the_evidence_digest_counts_are_two_numbers_and_not_a_ratio(
    client: TestClient,
) -> None:
    """ "Every record is digested" and "most are" are different states of the ledger."""
    use(
        client,
        StubReads(
            evidence_counts=reads.EvidenceDigestCounts(
                evidence_records=1340, with_content_sha256=1338
            )
        ),
    )
    block = client.get("/v1/digests").json()["data"]["content_bytes"]
    assert block["evidence_records"] == 1340
    assert block["with_digest"] == 1338
    assert block["without_digest"] == 2


# ──────────────────────────────────────────────────────────────────────────────
# The generated client's view of the stream
# ──────────────────────────────────────────────────────────────────────────────


def test_the_websocket_frames_reach_the_openapi_components(client: TestClient) -> None:
    """ADR-0015 §7 forbids a hand-written API type, and FastAPI emits nothing for a socket.

    OpenAPI 3.1 has no channel concept, so `main._openapi` injects the frame union into
    `components.schemas` deliberately — `openapi-typescript` emits every entry there
    whether or not a path references it. Without this the frontend would have to
    hand-write the frames, and a renamed field would then drift in silence.
    """
    document = app.openapi()
    components = document["components"]["schemas"]
    for name in (
        "ChangeStreamFrame",
        "StreamOpened",
        "StreamChange",
        "StreamHeartbeat",
        "StreamClosed",
        "StreamReadOk",
        "StreamReadFailed",
        "StreamOriginLiveHead",
        "StreamOriginResumed",
        "StreamCompleteSinceOrigin",
        "StreamIncomplete",
    ):
        assert name in components, f"{name} is missing from the generated schema."

    frame = components["ChangeStreamFrame"]
    assert frame["discriminator"]["propertyName"] == "type"
    assert set(frame["discriminator"]["mapping"]) == {
        "stream_opened",
        "change",
        "heartbeat",
        "stream_closed",
    }

    # Every `$ref` the injection introduced must resolve, or the generator emits `unknown`.
    document_text = json.dumps(document)
    for name in _referenced_components(document_text):
        assert name in components, f"dangling $ref to {name}"


def _referenced_components(document_text: str) -> Sequence[str]:
    import re

    return sorted(set(re.findall(r'"#/components/schemas/([^"]+)"', document_text)))


def test_the_websocket_route_is_absent_from_paths_but_its_frames_are_not(
    client: TestClient,
) -> None:
    """A websocket cannot be a `path`, and pretending otherwise would break the generator."""
    document = app.openapi()
    assert "/v1/changes/stream" not in document["paths"]
    assert "/v1/changes" in document["paths"]
    assert "ChangeStreamFrame" in document["components"]["schemas"]
