"""The digest that binds a result to an exact manifest.

Lifted out of ``testing/snapshots/receipts.py``. ``viewer/`` needs it to label
a capture, and ``benchmark/`` needs it to bind a score, so it cannot live
behind ``testing/`` -- that placement is what forced the viewer to import the
receipt module just to print a hash.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def manifest_digest(path: Path) -> str:
    """SHA-256 over the exact manifest bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()
