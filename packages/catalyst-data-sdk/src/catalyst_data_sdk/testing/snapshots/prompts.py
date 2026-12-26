"""Deprecated import path: ``testing.snapshots.prompts``.

Re-exports ``catalyst_data_sdk.testing.prompts``. Kept because live host code imports this path -- notably
the SDK's own prompt contract tests.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.testing.prompts import snapshot_prompts as snapshot_prompts

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.prompts is deprecated; import from catalyst_data_sdk.testing.prompts instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
