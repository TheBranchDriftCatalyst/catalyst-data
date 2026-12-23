"""Deprecated import path: ``testing.snapshots.viewer.browser``.

Re-exports ``catalyst_data_sdk.viewer.browser``. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/web/snapshots.py` -- a **mounted** route -- and
`research-desk/research_desk/snapshots.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.viewer.browser import STYLES as STYLES
from catalyst_data_sdk.viewer.browser import render_browser as render_browser

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.viewer.browser is deprecated; import from catalyst_data_sdk.viewer.browser instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
