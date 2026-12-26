"""Deprecated import path: ``testing.snapshots.baselines``.

Re-exports ``catalyst_data_sdk.testing.baselines``. Kept because live host code imports this path -- notably
`research-desk/research_desk/compatibility.py` and
`research-desk/research-tools/research_tools/pipelines.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.testing.baselines import BaselineSelections as BaselineSelections
from catalyst_data_sdk.testing.baselines import main as main

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.baselines is deprecated; import from catalyst_data_sdk.testing.baselines instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
