"""Child process for the genuine two-process locking tests.

Run as a *script*, never imported: the point is a separate interpreter with its
own pid, because thread-level contention tests pass against locks that corrupt
under real processes.

Protocol -- ``python _lock_child.py <mode> <signals> <name> [extra...]``:

1. announce ``<name>.ready``;
2. block until the parent creates ``go``;
3. act, and record the outcome as ``<name>.<outcome>``;
4. in ``lock`` mode, keep holding until the parent creates ``stop``.

Step 4 is what makes the race deterministic: the parent only writes ``stop``
after both outcomes exist, so a refused child cannot have been refused merely
because the winner had already finished and let go.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

TIMEOUT = 60.0


def await_file(path: Path) -> None:
    deadline = time.monotonic() + TIMEOUT
    while not path.exists():
        if time.monotonic() > deadline:
            raise TimeoutError(f"waited {TIMEOUT}s for {path}")
        time.sleep(0.002)


def lock_mode(signals: Path, name: str, extra: list[str]) -> str:
    """Contend for one run directory and hold it until told to let go."""
    from catalyst_data_sdk.capture.locking import RunLocked, acquire_run_lock

    try:
        release = acquire_run_lock(Path(extra[0]))
    except RunLocked:
        return "refused"
    (signals / f"{name}.acquired").write_text("")
    await_file(signals / "stop")
    release()
    return "acquired"


def baseline_mode(signals: Path, name: str, extra: list[str]) -> str:
    """Accept a baseline from a stale read, exactly as two browser tabs would.

    ``previous`` is the state both children observed before racing, supplied by
    the parent, so whichever child loses must see the guard fire.
    """
    from catalyst_data_sdk.capture.digest import manifest_digest
    from catalyst_data_sdk.capture.store import SnapshotStore
    from catalyst_data_sdk.testing.baselines import BaselineConflict, BaselineSelections

    root, case_id, candidate, previous = Path(extra[0]), extra[1], Path(extra[2]), extra[3]
    selections = BaselineSelections(SnapshotStore(root, capture_origin="synthetic"))
    try:
        selections.accept(
            case_id,
            candidate,
            expected_digest=manifest_digest(candidate),
            previous=None if previous == "absent" else previous,
        )
    except BaselineConflict:
        return "conflict"
    return "accepted"


MODES = {"lock": lock_mode, "baseline": baseline_mode}

if __name__ == "__main__":
    mode, signals_dir, child = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    (signals_dir / f"{child}.ready").write_text("")
    await_file(signals_dir / "go")
    outcome = MODES[mode](signals_dir, child, sys.argv[4:])
    (signals_dir / f"{child}.{outcome}").write_text("")
    print(f"{child} {outcome}")
