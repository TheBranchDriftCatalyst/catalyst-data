"""Deprecated import path: ``testing.snapshots.store``.

Re-exports ``catalyst_data_sdk.capture.store``. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/web/snapshots.py` (a mounted route),
`portfoliarr/src/portfoliarr/snapshot_review.py` and
`research-desk/research_desk/snapshots.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.store import SnapshotResponse as SnapshotResponse
from catalyst_data_sdk.capture.store import SnapshotStore as SnapshotStore

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.store is deprecated; import from catalyst_data_sdk.capture.store instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
