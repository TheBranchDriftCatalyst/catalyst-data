"""Deprecated import path: ``testing.snapshots.viewer.pipeline``.

Re-exports ``catalyst_data_sdk.viewer.pipeline``. Kept because live host code imports this path -- notably
the viewer's own transformation-chain rendering, reachable from both mounted
host routes.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.viewer.pipeline import PIPELINE_STYLES as PIPELINE_STYLES
from catalyst_data_sdk.viewer.pipeline import (
    render_pipeline_runs as render_pipeline_runs,
)
from catalyst_data_sdk.viewer.pipeline import stage_preview as stage_preview

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.viewer.pipeline is deprecated; import from catalyst_data_sdk.viewer.pipeline instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
