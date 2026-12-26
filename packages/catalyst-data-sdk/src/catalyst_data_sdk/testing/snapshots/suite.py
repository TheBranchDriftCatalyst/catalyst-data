"""Deprecated import path: ``testing.snapshots.suite``.

Re-exports ``catalyst_data_sdk.testing.suite``. Kept because live host code imports this path -- notably
`research-desk/research_desk/compatibility.py` and
`research-desk/research-tools/research_tools/pipelines.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.testing.suite import compare_capture as compare_capture

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.suite is deprecated; import from catalyst_data_sdk.testing.suite instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
