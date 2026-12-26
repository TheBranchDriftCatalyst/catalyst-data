"""Explicit, digest-pinned baseline selection; immutable captures remain unchanged."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from catalyst_data_sdk.capture.locking import run_lock
from catalyst_data_sdk.capture.store import SnapshotStore
from catalyst_data_sdk.testing.case_identity import capture_case_id

ACCEPT_TIMEOUT_SECONDS = 30.0
"""How long one acceptance waits for another to finish before giving up."""

UNCHECKED: Any = object()
"""Default for ``accept(previous=...)``: write without comparing prior state.

Distinct from ``None``, which asserts *no* selection exists. A plain default of
``None`` would make "I did not look" and "I verified it was absent" the same
call, which is the ambiguity this whole guard exists to remove.
"""


class BaselineConflict(ValueError):
    """The selection moved under the caller: reload and merge, never blind-retry."""


class BaselineSelections:
    def __init__(self, store: SnapshotStore):
        self.store = store

    def _selection(self, case_id: str) -> Path:
        if not case_id or len(case_id) > 500:
            raise ValueError("Invalid snapshot case identity")
        digest = hashlib.sha256(case_id.encode()).hexdigest()
        return self.store.resolve_path("baselines/" + digest + ".json")

    def _transaction(self, case_id: str) -> Path:
        """The lock directory guarding one case's read-check-write transaction.

        Per case, not per store: accepting a baseline for one case must not
        refuse an unrelated one.
        """
        digest = hashlib.sha256(case_id.encode()).hexdigest()
        return self.store.resolve_path("baselines/.locks/" + digest)

    def current_digest(self, case_id: str) -> str | None:
        """The manifest digest this case currently points at, or ``None``.

        Read this, decide, then pass it back as ``accept(previous=...)``. The
        comparison happens *inside* the lock, so the decision cannot go stale
        between the two calls without being caught.
        """
        selection = self._selection(case_id)
        try:
            if selection.stat().st_size > 8192:
                raise ValueError("Baseline selection exceeds bounds")
            data = json.loads(selection.read_bytes())
        except FileNotFoundError:
            return None
        return str(data["sha256"])

    def accept(self, case_id: str, candidate: Path, *, expected_digest: str, previous: Any = UNCHECKED) -> None:
        """Pin ``case_id`` to ``candidate``, holding the case for the whole transaction.

        Before this acquired a lock, two concurrent acceptances of *different*
        candidates both validated independently and both called ``os.replace``.
        The file never tore -- ``replace`` is atomic -- but the loser was told it
        had succeeded while its selection no longer existed. Reproduced
        repeatedly with two real processes; which one survived was arbitrary.

        The lock serialises the transaction. ``previous`` is what makes the lock
        mean something: supply the digest you believe is current (or ``None`` for
        "must not exist yet") and a concurrent acceptance raises
        ``BaselineConflict`` instead of being silently overwritten. It defaults
        to ``UNCHECKED`` so existing callers keep their re-pointing behaviour --
        re-pointing a baseline at a new capture is the normal operation, not an
        error -- but any caller that reports success to a human should pass it.
        """
        target = self._selection(case_id)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # A bounded wait, not an instant refusal: two reviewers hitting the same
        # case must be serialised so the loser gets a conflict it can reconcile,
        # not a "run is busy" that says nothing about the baseline.
        with run_lock(self._transaction(case_id), timeout=ACCEPT_TIMEOUT_SECONDS):
            manifest, responses = self.store.read(candidate)
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
            if digest != expected_digest:
                raise ValueError("Candidate digest changed before acceptance")
            if capture_case_id(manifest, responses) != case_id:
                raise ValueError("Candidate case identity does not match baseline selection")
            if previous is not UNCHECKED:
                current = self.current_digest(case_id)
                if current != previous:
                    raise BaselineConflict(
                        f"Baseline for {case_id} is pinned to {current}, not {previous}; reload before accepting"
                    )
            content = json.dumps(
                {
                    "version": 1,
                    "case_id": case_id,
                    "manifest": str(candidate.resolve().relative_to(self.store.root)),
                    "sha256": digest,
                },
                sort_keys=True,
            )
            temporary = target.with_name(uuid4().hex + ".tmp")
            try:
                with temporary.open("x") as handle:
                    temporary.chmod(0o600)
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)

    def resolve(self, case_id: str) -> Path | None:
        selection = self._selection(case_id)
        if not selection.exists():
            return None
        if selection.stat().st_size > 8192:
            raise ValueError("Baseline selection exceeds bounds")
        data = json.loads(selection.read_bytes())
        if data["version"] != 1 or data["case_id"] != case_id:
            raise ValueError("Baseline selection identity mismatch")
        path = self.store.resolve_path(data["manifest"])
        self.store.read(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != data["sha256"]:
            raise ValueError("Baseline manifest changed")
        return path


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Accept an exact retained snapshot as a baseline")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--digest", required=True)
    # Opt-in compare-and-swap. Without one of these the command keeps its old
    # behaviour of overwriting whatever is pinned.
    guard = parser.add_mutually_exclusive_group()
    guard.add_argument("--previous", help="sha256 this case must currently be pinned to")
    guard.add_argument("--previous-absent", action="store_true", help="require that no baseline is pinned yet")
    args = parser.parse_args()
    previous = None if args.previous_absent else (args.previous if args.previous else UNCHECKED)
    BaselineSelections(SnapshotStore(args.root, capture_origin="synthetic")).accept(
        args.case, args.candidate, expected_digest=args.digest, previous=previous
    )


if __name__ == "__main__":
    main()
