"""Deprecated import path: ``testing.snapshots.receipts``.

Re-exports ``catalyst_data_sdk.testing.receipts`` and
``catalyst_data_sdk.capture.digest``. Kept because live host code imports this path -- notably
`portfoliarr/src/portfoliarr/catalog.py`,
`portfoliarr/src/portfoliarr/dagster_provider_checks.py` and
`research-desk/research_desk/replay.py`.

Removal target: 0.3.0.
"""

from __future__ import annotations

import warnings

from catalyst_data_sdk.capture.digest import manifest_digest as manifest_digest
from catalyst_data_sdk.testing.receipts import descriptor as descriptor
from catalyst_data_sdk.testing.receipts import receipts as receipts
from catalyst_data_sdk.testing.receipts import record_receipt as record_receipt

warnings.warn(
    "catalyst_data_sdk.testing.snapshots.receipts is deprecated; import from catalyst_data_sdk.testing.receipts / catalyst_data_sdk.capture.digest instead. "
    "This shim is removed in 0.3.0.",
    DeprecationWarning,
    stacklevel=2,
)
