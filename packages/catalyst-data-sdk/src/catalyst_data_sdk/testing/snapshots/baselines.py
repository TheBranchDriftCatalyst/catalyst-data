"""Explicit, digest-pinned baseline selection; immutable captures remain unchanged."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from catalyst_data_sdk.testing.snapshots.identity import capture_case_id
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore


class BaselineSelections:
    def __init__(self, store: SnapshotStore):
        self.store = store

    def _selection(self, case_id: str) -> Path:
        if not case_id or len(case_id) > 500:
            raise ValueError("Invalid snapshot case identity")
        digest = hashlib.sha256(case_id.encode()).hexdigest()
        return self.store.resolve_path("baselines/" + digest + ".json")

    def accept(self, case_id: str, candidate: Path, *, expected_digest: str) -> None:
        manifest, responses = self.store.read(candidate)
        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if digest != expected_digest:
            raise ValueError("Candidate digest changed before acceptance")
        if capture_case_id(manifest, responses) != case_id:
            raise ValueError("Candidate case identity does not match baseline selection")
        target = self._selection(case_id)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = target.with_name(uuid4().hex + ".tmp")
        content = json.dumps(
            {
                "version": 1,
                "case_id": case_id,
                "manifest": str(candidate.resolve().relative_to(self.store.root)),
                "sha256": digest,
            },
            sort_keys=True,
        )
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
    args = parser.parse_args()
    BaselineSelections(SnapshotStore(args.root, capture_origin="synthetic")).accept(
        args.case, args.candidate, expected_digest=args.digest
    )


if __name__ == "__main__":
    main()
