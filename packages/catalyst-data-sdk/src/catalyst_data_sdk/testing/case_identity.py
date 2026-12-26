"""Legacy comparison-case identity for the pass/fail harness.

Split out of ``snapshots/identity.py``. Response identity is a capture
primitive and stayed in ``capture/identity.py``; this fold did not, for two
reasons:

* it is consumed only by ``testing/baselines.py`` and ``testing/suite.py``;
* it is **slated for replacement**. The approved plan resolves to keep a stable
  ``(prompt, model)`` key and to demote this request fold to a non-identity
  ``compatibility_sha256`` with an explicit ``incompatible`` verdict, because
  the fold fails silently on a matrix: change one prompt and every cell gets a
  new key, every baseline resolves to ``None``, and a changed prompt becomes
  indistinguishable from a never-baselined one.

That replacement changes comparison semantics and is **deliberately not done
here**. It lands with the benchmarking harness, which is the first caller that
can tell the two failure modes apart. This module is a pure relocation --
byte-for-byte the same key for the same input.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from catalyst_data_sdk.capture.store import SnapshotResponse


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
