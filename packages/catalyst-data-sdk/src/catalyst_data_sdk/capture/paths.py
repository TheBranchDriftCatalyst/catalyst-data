"""Path hardening for capture storage roots.

Split out of ``SnapshotStore``: ``benchmark/`` needs to resolve a path under a
root, and validate a provider name, without constructing a store. The store's
``resolve_path`` / ``_provider`` methods now delegate here, so there is exactly
one implementation of "this path may not escape its root".
"""

from __future__ import annotations

import re
from pathlib import Path

PROVIDER_ID_PATTERN = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
"""Provider directory names are a closed alphabet; links are rendered from them."""


def resolve_within(root: Path, relative: str) -> Path:
    """Resolve ``relative`` under ``root``, refusing anything that escapes it."""
    supplied = Path(relative)
    candidate = (root / supplied).resolve()
    if supplied.is_absolute() or ".." in supplied.parts or not candidate.is_relative_to(root):
        raise ValueError("Path escapes snapshot root")
    return candidate


def provider_dir(root: Path, provider_id: str) -> Path:
    """Resolve a validated provider directory under ``root``."""
    if not PROVIDER_ID_PATTERN.fullmatch(provider_id):
        raise ValueError("Invalid provider snapshot name")
    return resolve_within(root, provider_id)
