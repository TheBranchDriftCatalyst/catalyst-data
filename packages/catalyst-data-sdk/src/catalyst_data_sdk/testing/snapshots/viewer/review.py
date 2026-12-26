"""Deprecated import path: ``testing.snapshots.viewer.review``.

Re-exports ``catalyst_data_sdk.viewer.review`` and
``catalyst_data_sdk.capture.atomic``. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/snapshot_review.py`, which imports
``write_private`` -- now a ``capture/`` primitive -- from this path.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.atomic import write_private as write_private
from catalyst_data_sdk.formatting.json import pretty_json as pretty_json
from catalyst_data_sdk.viewer.review import SnapshotReview as SnapshotReview
from catalyst_data_sdk.viewer.review import (
    build_snapshot_review as build_snapshot_review,
)

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.viewer.review is deprecated; import from catalyst_data_sdk.viewer.review / catalyst_data_sdk.capture.atomic instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
