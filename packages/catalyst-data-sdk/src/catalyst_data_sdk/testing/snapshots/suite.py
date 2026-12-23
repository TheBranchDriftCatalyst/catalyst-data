"""Framework-neutral comparison and reporting for exact retained provider cases."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from pydantic import JsonValue

from catalyst_data_sdk.catalog.contracts import CheckReceipt
from catalyst_data_sdk.testing.snapshots.baselines import BaselineSelections
from catalyst_data_sdk.testing.snapshots.compatibility import (
    ComparisonPolicy,
    Difference,
    compare_json,
)
from catalyst_data_sdk.testing.snapshots.identity import keyed_responses
from catalyst_data_sdk.testing.snapshots.receipts import manifest_digest, record_receipt
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse, SnapshotStore


def compare_capture(
    store: SnapshotStore,
    candidate: Path,
    *,
    case_id: str,
    policy: ComparisonPolicy = ComparisonPolicy(),
) -> CheckReceipt:
    current, responses = store.read(candidate)
    baseline = BaselineSelections(store).resolve(case_id)
    details: dict[str, JsonValue] = {
        "case_id": case_id,
        "policy_version": policy.version,
        "policy_sha256": hashlib.sha256(policy.model_dump_json().encode()).hexdigest(),
        "candidate_digest": manifest_digest(candidate),
    }
    if baseline is None:
        receipt = CheckReceipt(
            check="api_compatibility",
            subject_digest=manifest_digest(candidate),
            status="incomplete",
            skipped=1,
            details=details,
            tested_at=datetime.now(UTC).isoformat(),
        )
    else:
        previous, originals = store.read(baseline)
        details["baseline_digest"] = manifest_digest(baseline)
        differences = compare_responses(originals, responses, policy)
        if previous["provider_id"] != current["provider_id"]:
            differences.append(Difference(path="/provider_id", kind="value_changed"))
        failed = any(not item.compatible for item in differences)
        receipt = CheckReceipt(
            check="api_compatibility",
            subject_digest=manifest_digest(candidate),
            status="failed" if failed else "warning" if differences else "passed",
            passed=int(not failed),
            failed=int(failed),
            warnings=int(bool(differences) and not failed),
            details=details,
            differences=tuple(
                item.model_copy(update={"path": item.path[:200]}).model_dump()
                for item in differences[:20]
            ),
            difference_count=len(differences),
            tested_at=datetime.now(UTC).isoformat(),
        )
    record_receipt(store, candidate, receipt)
    return receipt


def compare_responses(
    originals: list[SnapshotResponse],
    responses: list[SnapshotResponse],
    policy: ComparisonPolicy,
) -> list[Difference]:
    """Pure keyed comparison, suitable for in-memory test replay too."""
    try:
        before, after = keyed_responses(originals), keyed_responses(responses)
    except ValueError:
        return [Difference(path="/responses/identity", kind="value_changed")]
    differences = []
    for key in sorted(before.keys() | after.keys()):
        location = "/responses/" + key.replace("~", "~0").replace("/", "~1")
        if key not in before or key not in after:
            differences.append(
                Difference(path=location, kind="removed" if key not in after else "added")
            )
        else:
            differences.extend(_response_diff(before[key], after[key], location, policy))
    return differences


def _response_diff(
    left: SnapshotResponse, right: SnapshotResponse, location: str, policy: ComparisonPolicy
) -> list[Difference]:
    differences = [
        Difference(path=location + "/metadata/" + field, kind="value_changed")
        for field in ("stage_version", "transform_version", "media_type", "input_ids")
        if left.metadata.get(field) != right.metadata.get(field)
    ]
    left_media = left.metadata.get("envelope", {}).get("media_type")
    right_media = right.metadata.get("envelope", {}).get("media_type")
    if left_media != right_media:
        differences.append(
            Difference(path=location + "/metadata/envelope/media_type", kind="value_changed")
        )
    media = right.metadata.get("media_type", right_media or "")
    if "json" in media or right.content.lstrip().startswith((b"{", b"[")):
        result = compare_json(left.content, right.content, policy)
        differences.extend(
            item.model_copy(update={"path": location + item.path}) for item in result.differences
        )
    elif left.content != right.content:
        differences.append(Difference(path=location, kind="value_changed"))
    return differences
