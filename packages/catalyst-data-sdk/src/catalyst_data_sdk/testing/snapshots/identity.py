"""Deprecated import path: ``testing.snapshots.identity``.

Re-exports ``catalyst_data_sdk.capture.identity`` and
``catalyst_data_sdk.testing.case_identity``. Kept because live host code imports this path -- notably
`research-desk/research_desk/compatibility.py` imports both
``capture_case_id`` and ``response_key`` from this one module.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.identity import keyed_responses as keyed_responses
from catalyst_data_sdk.capture.identity import response_key as response_key
from catalyst_data_sdk.testing.case_identity import capture_case_id as capture_case_id

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.identity is deprecated; import from catalyst_data_sdk.capture.identity / catalyst_data_sdk.testing.case_identity instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
