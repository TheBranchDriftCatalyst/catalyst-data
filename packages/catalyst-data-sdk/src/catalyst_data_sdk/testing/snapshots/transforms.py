"""Deprecated import path: ``testing.snapshots.transforms``.

Re-exports ``catalyst_data_sdk.capture.transforms`` and
``catalyst_data_sdk.testing.observer``. Kept because live host code imports this path -- notably
`research-desk/research-tools/research_tools/pipelines.py` imports
``PipelineSnapshotObserver`` and ``read_transform`` from this one module.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.transforms import read_transform as read_transform
from catalyst_data_sdk.capture.transforms import record_transform as record_transform
from catalyst_data_sdk.capture.transforms import stage_snapshot as stage_snapshot
from catalyst_data_sdk.testing.observer import (
    PipelineSnapshotObserver as PipelineSnapshotObserver,
)

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.transforms is deprecated; import from catalyst_data_sdk.capture.transforms / catalyst_data_sdk.testing.observer instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
