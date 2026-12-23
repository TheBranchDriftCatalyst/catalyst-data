"""Deprecated import path: ``testing.snapshots.viewer``.

Re-exports nothing itself; its submodules are the shims. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/web/snapshots.py` serves a mounted route from
``viewer.browser.render_browser``.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.viewer is deprecated; import from catalyst_data_sdk.viewer instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
