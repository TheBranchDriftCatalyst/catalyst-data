"""Deprecated import path: ``testing.snapshots.config``.

Re-exports ``catalyst_data_sdk.capture.config``. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/config.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.config import DEFAULT_ROOT as DEFAULT_ROOT
from catalyst_data_sdk.capture.config import DEFAULT_TABLE_PATH as DEFAULT_TABLE_PATH
from catalyst_data_sdk.capture.config import SnapshotConfig as SnapshotConfig

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.config is deprecated; import from catalyst_data_sdk.capture.config instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
