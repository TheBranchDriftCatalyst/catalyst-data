"""The change stream's websocket loop — a CURSOR POLL over `domain_events`.

# WHY A POLL AND NOT `LISTEN`/`NOTIFY`

SPEC §9.2 forbids notification delivery inside the command transaction, and both
plausible NOTIFY designs put it there:

* an `AFTER INSERT` trigger on `domain_events` calling `pg_notify` runs in the writing
  transaction, so a slow or failing notification is a slow or failing COMMAND; and
* a `pg_notify` call from `application/command_boundary` is the prohibited delivery
  written out in Python.

A poll reads the committed table over a separate connection. The write path is
untouched: the stream cannot slow a commit, and a stream outage cannot fail one.

Three further properties decided it, beyond the prohibition:

1. **The cursor IS the completeness proof.** NOTIFY gives a consumer a payload and no
   way to establish that it received every payload — notifications sent while nobody is
   listening are discarded, the payload is capped at 8000 bytes, and a dropped
   connection loses the queue silently. A keyset position over a revision-ordered table
   is a durable statement of exactly what has been delivered, which is what
   `StreamCompleteness` reports and what `ContinuityRevisionsWithoutEvents` needs in
   order to be an assertion rather than a guess.
2. **It degrades to the REST endpoint, not to silence.** The position a socket carries
   is a cursor for `GET /v1/changes`, so a client whose socket dies re-reads the exact
   interval it missed. A NOTIFY consumer that misses a notification has nothing to
   resume from.
3. **No new infrastructure and no new connection mode for P0.** The poll uses the same
   engine, the same `SpineReads` port and the same SQL discipline as every canonical
   read, so the stream and `GET /v1/changes` cannot disagree about what the feed says.

The cost is bounded staleness — `settings.stream_poll_seconds` — which is the right
trade for an operational view of a feed whose writer is a human-paced review loop.

# WHAT THIS MODULE MUST NEVER DO

**It never writes.** `domain_events` is append-only by trigger; the stream reads. There
is no INSERT, no UPDATE and no advisory lock anywhere below, and the port it is handed
(`reads.SpineReads`) exposes no way to perform one.

# THE THREE HONESTY PROPERTIES, AND WHERE EACH IS ENFORCED

* **A revision gap is visible.** Every `change` frame carries `reads.continuity`'s
  answer, computed against the position actually delivered before it. A jump cannot
  arrive as a tidy list, and accounted silence (`revisions_without_events`) is a
  different wire shape from a loss (`undelivered`).
* **A dropped connection is distinguishable from a quiet system.** The server promises a
  frame every `heartbeat_seconds` and publishes that cadence in `stream_opened`, so
  silence past it is evidence about the CONNECTION. A heartbeat also carries
  `StreamReadOk` or `StreamReadFailed`, separating "we looked and there is nothing" from
  "we could not look" — and the failed variant has no revision field, so a blind stream
  cannot render as a current one.
* **Completeness is never implied.** Both origin shapes carry a required
  `earlier_events_delivered: false`, and once a discontinuity is seen the completeness
  value is `incomplete` for the rest of the socket's life. `_Delivery` is the little
  state machine that makes the stickiness structural rather than remembered.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, TypeGuard

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from catalyst_spine.api import reads, schemas

#: Where a client reads the events a socket does not deliver. Named once, here, because
#: it is a promise made in the `stream_opened` frame and a wrong string there sends a
#: consumer looking for history at an endpoint that does not exist.
BACKFILL_ENDPOINT: Final = "GET /v1/changes"

#: Close codes. 1008 is "policy violation" and 1011 "internal error" (RFC 6455 §7.4);
#: 1000 is a normal closure. A terminal `stream_closed` frame is sent BEFORE each of
#: them, because a close code alone cannot say which deliberate reason applied — and a
#: client must be able to tell a server decision from a dropped TCP connection.
_CLOSE_NORMAL: Final = 1000
_CLOSE_POLICY: Final = 1008
_CLOSE_ERROR: Final = 1011

#: A session factory rather than a session: a socket outlives any sensible connection
#: checkout, so each poll takes a connection and gives it straight back. Holding one for
#: the life of the socket would park a pool slot per viewer, and an idle transaction on
#: the same connection would sit under `idle_in_transaction_session_timeout`.
ReadSessionFactory = Callable[[], AbstractContextManager[reads.SpineReads]]

_UNINITIALISED = (
    "no `dataset_state` row exists for this dataset, so the feed has no epoch to scope a "
    "stream to. The change stream is closed rather than served empty: an empty stream "
    "would claim the spine has done nothing, and an unmigrated or unseeded database has "
    "not made that claim. Migrate and seed, then reconnect."
)
_EPOCH_CHANGED = (
    "the dataset epoch changed while this stream was open, so the feed this socket was "
    "reading no longer exists. POSTGRES_PROJECTION.md §2 forbids comparing revisions from "
    "unrelated epochs as though they were one timeline, so the stream closes instead of "
    "continuing across the boundary. Reconnect without a cursor."
)
_CURSOR_AND_BACKFILL = (
    "a cursor and a backfill window were both supplied. They are two different starting "
    "points and the stream will not silently prefer one: a cursor resumes exactly where a "
    "previous reader stopped, while a backfill starts a fixed distance behind the head. "
    "Send one."
)


@dataclass(frozen=True, slots=True)
class _Poll:
    """What one poll of the database saw. A value, so the loop has no hidden state."""

    header: reads.DatasetHeader | None
    rows: tuple[reads.ChangeEventRow, ...]
    at: datetime


class _Delivery:
    """What this socket has delivered, and whether it can still account for all of it.

    A tiny class rather than two locals, because the sticky rule is the point: once
    `fail` has been called the completeness value is `incomplete` forever. A pair of
    mutable locals would let a later frame report `complete_since_origin` again, and a
    viewer that glanced away would then conclude it had the whole record.
    """

    def __init__(self, position: tuple[int, int] | None) -> None:
        #: The last position delivered. Starts at the ORIGIN — the position the socket
        #: begins after — so the first event's continuity is computed against a real
        #: predecessor rather than against "nothing".
        self.position = position
        self._delivered: tuple[int, int] | None = None
        self._discontinuity: tuple[int, int] | None = None
        self._reason: str | None = None

    def advance(self, position: tuple[int, int]) -> None:
        self.position = position
        self._delivered = position

    def fail(self, after: tuple[int, int], reason: str) -> None:
        if self._discontinuity is None:
            self._discontinuity = after
            self._reason = reason

    @property
    def completeness(self) -> schemas.StreamCompleteness:
        delivered = reads.feed_position(*self._delivered) if self._delivered is not None else None
        if self._discontinuity is None:
            return schemas.StreamCompleteSinceOrigin(
                status=schemas.StreamCompletenessStatus.COMPLETE_SINCE_ORIGIN,
                delivered_through=delivered,
            )
        assert self._reason is not None  # set together with `_discontinuity`
        return schemas.StreamIncomplete(
            status=schemas.StreamCompletenessStatus.INCOMPLETE,
            delivered_through=delivered,
            first_discontinuity=reads.feed_position(*self._discontinuity),
            reason=self._reason,
        )


def _now() -> datetime:
    return datetime.now(UTC)


async def run_change_stream(
    websocket: WebSocket,
    *,
    sessions: ReadSessionFactory,
    dataset_id: str,
    cursor: str | None,
    backfill: int,
    poll_seconds: float,
    heartbeat_seconds: float,
    batch_limit: int,
    redact: Callable[[Exception], str],
    now: Callable[[], datetime] = _now,
) -> None:
    """Serve one socket until the client goes away or the server decides to stop.

    The clock and the session factory are parameters so the loop is exercisable offline
    with a stub store and a pinned time. That is the same reason `reads.SpineReads` is a
    Protocol: the distinctions this surface exists to preserve live in the FRAMES, and a
    test that needs a container to assert one of them is a test that gets skipped.
    """
    await websocket.accept()

    if cursor is not None and backfill > 0:
        await _close(websocket, now(), _CURSOR_AND_BACKFILL, None, _CLOSE_POLICY)
        return

    # ── The opening read. Establishes the epoch, which scopes everything after it. ──
    try:
        opening = await asyncio.to_thread(_read, sessions, epoch=None, after=None, limit=0)
    except Exception as exc:  # noqa: BLE001 — every storage failure is the same report
        # NOT an empty stream. An empty stream asserts "we are listening and nothing has
        # happened", which is a claim the spine has not made on the strength of a failed
        # connection — the websocket form of `main._unavailable`'s 503-and-never-an-empty-
        # page rule.
        await _close(
            websocket,
            now(),
            f"PostgreSQL unavailable for the change stream: {redact(exc)}",
            None,
            _CLOSE_ERROR,
        )
        return

    header = opening.header
    if header is None:
        await _close(websocket, now(), _UNINITIALISED, None, _CLOSE_NORMAL)
        return

    epoch = header.dataset_epoch
    try:
        origin, start = _origin(sessions, epoch=epoch, cursor=cursor, backfill=backfill)
    except reads.CursorError as exc:
        await _close(websocket, now(), str(exc), None, _CLOSE_POLICY)
        return
    except Exception as exc:  # noqa: BLE001
        await _close(
            websocket,
            now(),
            f"PostgreSQL unavailable for the change stream: {redact(exc)}",
            None,
            _CLOSE_ERROR,
        )
        return

    delivery = _Delivery(start)
    await websocket.send_json(
        schemas.StreamOpened(
            type=schemas.StreamFrameType.OPENED,
            provenance=reads.provenance(dataset_id, header, now().date()),
            origin=origin,
            heartbeat_seconds=heartbeat_seconds,
            backfill_endpoint=BACKFILL_ENDPOINT,
        ).model_dump(mode="json")
    )

    last_spoke = now()
    try:
        while True:
            try:
                poll = await asyncio.to_thread(
                    _read, sessions, epoch=epoch, after=delivery.position, limit=batch_limit
                )
                read: schemas.StreamRead = schemas.StreamReadOk(
                    state=schemas.StreamReadState.OK,
                    at=poll.at,
                    authoritative_revision=(
                        poll.header.authoritative_revision if poll.header else None
                    ),
                )
            except Exception as exc:  # noqa: BLE001
                # ALIVE AND BLIND, which is not quiet. The cursor does not advance, so the
                # next successful poll resumes exactly here and nothing is lost.
                poll = _Poll(header=None, rows=(), at=now())
                read = schemas.StreamReadFailed(
                    state=schemas.StreamReadState.FAILED, at=poll.at, reason=redact(exc)
                )

            if isinstance(read, schemas.StreamReadOk):
                if poll.header is None:
                    await _close(
                        websocket, now(), _UNINITIALISED, delivery.completeness, _CLOSE_NORMAL
                    )
                    return
                if poll.header.dataset_epoch != epoch:
                    await _close(
                        websocket, now(), _EPOCH_CHANGED, delivery.completeness, _CLOSE_NORMAL
                    )
                    return

            for row in poll.rows:
                await _send_change(websocket, row, delivery)
                last_spoke = now()

            if not poll.rows or (now() - last_spoke).total_seconds() >= heartbeat_seconds:
                await websocket.send_json(
                    schemas.StreamHeartbeat(
                        type=schemas.StreamFrameType.HEARTBEAT,
                        at=poll.at,
                        read=read,
                        completeness=delivery.completeness,
                    ).model_dump(mode="json")
                )
                last_spoke = now()

            # A FULL batch means there is probably more waiting, so catch up without
            # sleeping. Only a short page means the stream is at the head.
            if len(poll.rows) >= batch_limit:
                continue
            await asyncio.sleep(poll_seconds)
    except WebSocketDisconnect:
        return
    except asyncio.CancelledError:
        # Server shutdown. Re-raised rather than swallowed: suppressing cancellation makes
        # a graceful shutdown hang on every open socket.
        raise


async def _send_change(
    websocket: WebSocket, row: reads.ChangeEventRow, delivery: _Delivery
) -> None:
    """One event, with its continuity and the socket's completeness AT THAT MOMENT.

    The completeness is read AFTER the continuity has been recorded, so the frame that
    carries an `undelivered` continuity also carries the `incomplete` completeness it
    caused. Computing it first would hand a viewer a hole and the claim that there is
    none, in the same message.
    """
    current = (row.revision, row.event_index)
    how = reads.continuity(delivery.position, current)
    if isinstance(how, schemas.ContinuityUndelivered):
        delivery.fail((how.after.revision, how.after.event_index), how.reason)
    delivery.advance(current)
    await websocket.send_json(
        schemas.StreamChange(
            type=schemas.StreamFrameType.CHANGE,
            entry=schemas.ChangeEntry(event=reads.change_event(row), continuity=how),
            completeness=delivery.completeness,
        ).model_dump(mode="json")
    )


def _origin(
    sessions: ReadSessionFactory, *, epoch: str, cursor: str | None, backfill: int
) -> tuple[schemas.StreamOrigin, tuple[int, int] | None]:
    """Where this socket starts, as a declared origin and as a keyset position.

    Both branches produce a position whose SUCCESSOR is the first event delivered, which
    is what lets every entry's continuity be exact. For the backfill branch that means
    reading one row further back than the window
    (`reads.PostgresReads.change_start_position`), not the first row of it.
    """
    if cursor is not None:
        key = reads.decode_cursor(cursor, epoch)
        if len(key) != 2:
            raise reads.CursorError(
                f"malformed cursor: expected 2 key component(s), got {len(key)}. A "
                f"change-stream cursor is a (revision, event_index) pair."
            )
        revision, event_index = key
        if not _is_position_component(revision) or not _is_position_component(event_index):
            raise reads.CursorError(
                "malformed cursor: a change-stream cursor's components must both be "
                "integers. Restart from GET /v1/changes rather than guessing a position."
            )
        resumed = (revision, event_index)
        return (
            schemas.StreamOriginResumed(
                origin=schemas.StreamOriginKind.RESUMED,
                starts_after=reads.feed_position(*resumed),
            ),
            resumed,
        )

    with sessions() as store:
        head = store.change_start_position(epoch=epoch, back=backfill)
    return (
        schemas.StreamOriginLiveHead(
            origin=schemas.StreamOriginKind.LIVE_HEAD,
            starts_after=reads.feed_position(*head) if head is not None else None,
            backfill_requested=backfill,
        ),
        head,
    )


def _is_position_component(value: object) -> TypeGuard[int]:
    """An integer, and NOT a bool.

    `True` is an `int` in Python, so a cursor carrying `[true, false]` would otherwise
    decode to revision 1, event_index 0 and resume a stream at a position nobody asked
    for — a malformed token answered rather than refused.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def _read(
    sessions: ReadSessionFactory,
    *,
    epoch: str | None,
    after: tuple[int, int] | None,
    limit: int,
) -> _Poll:
    """One poll: the dataset header, and the next batch of events.

    The header is re-read every time on purpose. It is how an epoch change is noticed
    (the stream closes rather than splicing two timelines) and how the heartbeat's
    `authoritative_revision` stays current — a value cached at open would let a stream
    report a head from minutes ago as the head now.

    Runs on a worker thread (`asyncio.to_thread`), because `SpineReads` is synchronous
    SQLAlchemy Core and a blocking query on the event loop stops every other socket.
    """
    with sessions() as store:
        header = store.dataset()
        rows: tuple[reads.ChangeEventRow, ...] = ()
        if epoch is not None and limit > 0:
            rows = tuple(store.change_events(epoch=epoch, after=after, limit=limit))
    return _Poll(header=header, rows=rows, at=_now())


async def _close(
    websocket: WebSocket,
    at: datetime,
    reason: str,
    completeness: schemas.StreamCompleteness | None,
    code: int,
) -> None:
    """Say why, THEN close. A close code cannot carry a reason a client can act on.

    Best-effort: if the client has already gone, the send fails and there is nothing left
    to tell. Swallowed only here, where the alternative is an exception during teardown
    that replaces a clear server-side reason with a stack trace.
    """
    with suppress(WebSocketDisconnect, RuntimeError):
        await websocket.send_json(
            schemas.StreamClosed(
                type=schemas.StreamFrameType.CLOSED,
                at=at,
                reason=reason,
                completeness=completeness,
            ).model_dump(mode="json")
        )
    if websocket.client_state is not WebSocketState.DISCONNECTED:
        with suppress(RuntimeError):
            await websocket.close(code=code)


__all__ = [
    "BACKFILL_ENDPOINT",
    "ReadSessionFactory",
    "run_change_stream",
]
