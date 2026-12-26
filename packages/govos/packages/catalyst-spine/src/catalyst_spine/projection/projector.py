"""PostgreSQL -> Neo4j projector.

SCAFFOLD STATE: the loop and the prohibitions, not yet the mapping.

ADR-0001 point 3 and SPEC §10.3 constrain this process more tightly than anything
else in the system. The projector may NOT:

  - infer a fact
  - assess or accept a claim
  - call a model
  - fetch a source
  - write a canonical PostgreSQL domain row

It may only read a committed snapshot, publish a bounded graph in one Neo4j
transaction, and record a projection acknowledgment afterwards.

Those are listed here rather than in a doc because this is the file where someone
will eventually be tempted. "The projector already has a database connection, it
could just fix up this one field" is how a read model becomes a second authority.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
from typing import NoReturn

import structlog

log = structlog.get_logger(__name__)

POLL_INTERVAL_SECONDS = 2.0


class Projector:
    """Polls PostgreSQL for a desired projection revision and publishes to Neo4j."""

    def __init__(self) -> None:
        self._stop = asyncio.Event()

    def request_stop(self) -> None:
        self._stop.set()

    async def run_once(self) -> dict[str, object]:
        """Publish one snapshot if the graph is behind. Returns what it did."""
        # Milestone A implements: read dataset_state under a repeatable-read
        # snapshot, map published facts, publish the graph and its revision marker
        # atomically, then acknowledge in PostgreSQL.
        log.info("projector.noop", reason="scaffold: no schema or seed yet")
        return {"published": False, "reason": "not_initialised"}

    async def watch(self) -> None:
        """Poll until stopped. The P0 trigger is polling — no broker (SPEC §9.4)."""
        log.info("projector.started", interval_seconds=POLL_INTERVAL_SECONDS)
        while not self._stop.is_set():
            try:
                await self.run_once()
            except Exception:
                # A projection failure must never take the process down: the
                # canonical commit already succeeded and the graph is disposable.
                # Crash-looping here would turn a visibility delay into an outage.
                log.exception("projector.cycle_failed")
            # A timeout here is the NORMAL path: it means the poll interval elapsed
            # without a stop request, so the loop goes round again. suppress() rather
            # than try/except/pass because the latter reads like swallowed error
            # handling when it is in fact the expected control flow (ruff SIM105).
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=POLL_INTERVAL_SECONDS)
        log.info("projector.stopped")


async def main() -> None:
    projector = Projector()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, projector.request_stop)
    await projector.watch()


def run() -> NoReturn:
    asyncio.run(main())
    raise SystemExit(0)
