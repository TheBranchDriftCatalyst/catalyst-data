"""Stable response keys; array position is never a comparison identity.

Split: this module keeps *response* identity, which is a capture primitive --
every reader of a capture needs to address a response by key. The legacy
*case* identity (``capture_case_id``) moved to ``testing/case_identity.py``,
because it folds the whole request into the key and is only consumed by the
pass/fail harness. See ``testing/case_identity.py`` for why that fold is not
promoted into ``capture/``.
"""

from __future__ import annotations

import hashlib
import json

from catalyst_data_sdk.capture.store import SnapshotResponse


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
