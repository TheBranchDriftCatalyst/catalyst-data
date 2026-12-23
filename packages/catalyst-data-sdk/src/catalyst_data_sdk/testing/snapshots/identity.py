"""Stable response keys; array position is never a comparison identity."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse


def response_key(response: SnapshotResponse, *, singleton: bool = False) -> str:
    metadata = response.metadata
    for field in ("case_id", "stage"):
        value = metadata.get(field)
        if isinstance(value, str) and value:
            return field + ":" + value
    envelope = metadata.get("envelope", {})
    origin = envelope.get("origin", {}) if isinstance(envelope, dict) else {}
    locator = origin.get("locator") if isinstance(origin, dict) else None
    if locator:
        identity = {
            "origin": {key: origin.get(key) for key in ("namespace", "native_key", "locator")},
            "source_type": envelope.get("source_type"),
            "representation": envelope.get("representation"),
        }
        return "source:" + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    if singleton:
        return "single-response"
    raise ValueError("Response needs an explicit case_id or stable source identity")


def keyed_responses(responses: list[SnapshotResponse]) -> dict[str, SnapshotResponse]:
    keyed: dict[str, SnapshotResponse] = {}
    for response in responses:
        key = response_key(response, singleton=len(responses) == 1)
        if key in keyed:
            raise ValueError("Duplicate or ambiguous snapshot response identity")
        keyed[key] = response
    return keyed


def capture_case_id(manifest: dict[str, Any], responses: list[SnapshotResponse]) -> str:
    """Bind review identity to the captured request, or exact pipeline input/version."""
    request = manifest["request"]
    if manifest["provider_id"] != "pipeline":
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        return f"provider:{manifest['provider_id']}:{digest}"
    provider = request.get("source_provider_id")
    source_hash = request.get("source_sha256")
    transforms = {(item.metadata.get("transform"), item.metadata.get("transform_version")) for item in responses}
    if not provider or not source_hash or len(transforms) != 1:
        raise ValueError("Transformation case identity unavailable; refresh before baseline acceptance")
    name, version = next(iter(transforms))
    if not name or not version:
        raise ValueError("Transformation case identity incomplete")
    return f"{provider}:{name}:{version}:{source_hash}"
