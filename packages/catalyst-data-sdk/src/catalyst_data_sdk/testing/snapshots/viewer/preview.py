"""Deprecated import path: ``testing.snapshots.viewer.preview``.

Re-exports ``catalyst_data_sdk.capture.preview``. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/web/snapshots.py` and
`research-desk/research_desk/snapshots.py`, both of which import
``response_format`` to set a Content-Type on a mounted raw-bytes route.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.preview import formatted_response as formatted_response
from catalyst_data_sdk.capture.preview import readable_response as readable_response
from catalyst_data_sdk.capture.preview import response_format as response_format

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.viewer.preview is deprecated; import from catalyst_data_sdk.capture.preview instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
