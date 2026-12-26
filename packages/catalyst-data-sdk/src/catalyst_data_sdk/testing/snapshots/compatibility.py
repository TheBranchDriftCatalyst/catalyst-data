"""Deprecated import path: ``testing.snapshots.compatibility``.

Re-exports ``catalyst_data_sdk.testing.compatibility``. Kept because live host code imports this path -- notably
`research-desk/research_desk/compatibility.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.testing.compatibility import ComparisonPolicy as ComparisonPolicy
from catalyst_data_sdk.testing.compatibility import Difference as Difference
from catalyst_data_sdk.testing.compatibility import compare_json as compare_json

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.compatibility is deprecated; import from catalyst_data_sdk.testing.compatibility instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
