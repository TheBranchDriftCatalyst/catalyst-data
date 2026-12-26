"""Test results bound to an exact manifest; newer captures cannot inherit success.

``manifest_digest`` moved to ``capture/digest.py`` and is re-exported here for
compatibility. The viewer and the benchmarking harness both need that digest;
leaving it behind ``testing/`` is what made every viewer module import this one.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from catalyst_data_sdk.capture.atomic import write_private
from catalyst_data_sdk.capture.digest import manifest_digest as manifest_digest
from catalyst_data_sdk.capture.store import SnapshotStore
from catalyst_data_sdk.catalog.contracts import CheckReceipt


def record_receipt(store: SnapshotStore, path: Path, receipt: CheckReceipt) -> None:
    store.read(path)
    if manifest_digest(path) != receipt.subject_digest:
        raise ValueError("Snapshot changed during verification")
    destination = store.resolve_path("check_receipts") / (uuid4().hex + ".json")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(destination, receipt.model_dump_json())


def receipts(store: SnapshotStore, path: Path) -> tuple[CheckReceipt, ...]:
    digest = manifest_digest(path)
    folder = store.resolve_path("check_receipts")
    files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns)
    if len(files) > 1000:
        raise ValueError("Check receipt history exceeds local bound")
    found = {}
    for file in files:
        if file.resolve().parent != folder or file.stat().st_size > 8192:
            raise ValueError("Invalid check receipt")
        receipt = CheckReceipt.model_validate_json(file.read_bytes())
        if receipt.subject_digest == digest:
            found[receipt.check] = receipt
    return tuple(found.values())


def descriptor(store: SnapshotStore, path: Path) -> bytes:
    manifest, _ = store.read(path)
    return json.dumps(
        {
            "provider": manifest["provider_id"],
            "generation": path.parent.name,
            "capture_origin": manifest["capture_origin"],
            "manifest_sha256": manifest_digest(path),
            "responses": [{"sha256": r["sha256"], "byte_length": r["byte_length"]} for r in manifest["responses"]],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
