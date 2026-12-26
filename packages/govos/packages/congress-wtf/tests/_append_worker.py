"""One concurrent appender, run as a SUBPROCESS by `tests/test_store.py`.

A separate file and a real subprocess rather than a thread or a
`multiprocessing.Pool`, for three reasons:

1. **Threads would not prove the property.** The failure being guarded against is
   two OS processes appending to one file. A thread test shares a file descriptor
   table and the GIL, and would pass against implementations that corrupt under
   real concurrency.
2. **`multiprocessing` with the `spawn` start method re-imports the worker by module
   name**, and this suite runs under `--import-mode=importlib`, where a test module
   is not reliably importable by name in a fresh interpreter.
3. **The barrier below needs all eight appenders inside the append loop at once.**
   Without it, Python's ~150ms interpreter startup dominates the ~50ms of appends
   and the processes barely overlap — the test would pass against a broken
   implementation most of the time, which is worse than no test.

Leading underscore so pytest does not collect it.
"""

from __future__ import annotations

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from congress_wtf.store import LocalArtifactStore, Observation

#: A fixed instant so every worker's records land in ONE day's log — the file under
#: contention has to be a single file for the test to mean anything.
FIXED_INSTANT = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
FIXED_DAY = "2026-10-05"

#: A valid sha256 that is not the digest of nothing. The test is about the log, not
#: about the artifact, so no bytes are stored.
ARBITRARY_DIGEST = "a" * 64


def _barrier(root: Path, worker: int, expected: int, timeout: float = 60.0) -> None:
    """Block until all `expected` workers have arrived.

    A file-based barrier because the participants are unrelated processes with no
    shared memory. Each worker drops a marker, then polls the directory.
    """
    gate = root / "_barrier"
    gate.mkdir(parents=True, exist_ok=True)
    (gate / f"{worker}.ready").write_text("ready", encoding="utf-8")
    deadline = time.monotonic() + timeout
    while len(list(gate.glob("*.ready"))) < expected:
        if time.monotonic() > deadline:
            raise TimeoutError(f"worker {worker} waited {timeout}s for {expected} peers")
        time.sleep(0.002)


def main(argv: list[str]) -> int:
    root = Path(argv[1])
    worker = int(argv[2])
    appends = int(argv[3])
    expected = int(argv[4])

    store = LocalArtifactStore(root)
    _barrier(root, worker, expected)

    for sequence in range(appends):
        store.record_observation(
            Observation(
                artifact_digest=ARBITRARY_DIGEST,
                request_url=f"https://clerk.house.gov/evs/2025/roll{sequence:03d}.xml",
                request_method="GET",
                retrieved_at=FIXED_INSTANT,
                http_status=200,
                # UNIQUE PER RECORD. "400 lines survived" is a weaker claim than "400
                # DISTINCT records survived": an implementation that duplicated one
                # line 400 times would satisfy the first.
                population_scope=f"worker_{worker}_seq_{sequence}",
                window=None,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
