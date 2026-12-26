"""Credential scrubbing for anything that enters a retained capture.

Split out of ``store.py``: refusing credentials is a primitive every producer
needs, including ``benchmark/``, so it must not live behind ``testing/``.
"""

from __future__ import annotations

import re
from typing import Any

CREDENTIAL_FIELD_NAMES = frozenset(
    {
        "authorization",
        "apikey",
        "clientsecret",
        "usersecret",
        "accesstoken",
        "refreshtoken",
        "idtoken",
        "password",
        "cookie",
        "setcookie",
        "headers",
    }
)
"""Normalized field names that may never appear in a capture, at any depth."""


def check_metadata(value: Any) -> None:
    """Raise if any nested mapping key normalizes to a credential field name."""
    if isinstance(value, dict):
        for key, child in value.items():
            if re.sub(r"[^a-z0-9]", "", str(key).lower()) in CREDENTIAL_FIELD_NAMES:
                raise ValueError("Credential fields cannot enter provider snapshots")
            check_metadata(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            check_metadata(child)
