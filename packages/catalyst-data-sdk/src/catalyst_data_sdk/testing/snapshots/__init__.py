"""Deprecated import path: ``testing.snapshots``.

Re-exports nothing itself; its submodules are the shims. Kept because live host code imports this path -- notably
`portfoliarr`, `research-desk` and `research-tools` all import
``catalyst_data_sdk.testing.snapshots.*`` from the published 0.2.0 wheel.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

warnings.warn(
    "catalyst_data_sdk.testing.snapshots is deprecated; import from catalyst_data_sdk.capture / .testing / .viewer instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
