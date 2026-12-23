"""Private, durable writes for capture artifacts and anything derived from them.

``write_private`` used to live in ``testing/snapshots/viewer/review.py``. That
placement caused two separate defects, both of which this module retires:

* a genuine import cycle -- ``testing/snapshots/receipts.py`` imported it from
  the viewer while every viewer module imported ``receipts``;
* a production-code-imports-testing leak -- ``integrations/dagster.py`` reached
  into ``testing.snapshots.viewer.review`` for it.

Atomicity is the point: a reader must never observe half-written content.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def write_private(path: Path, content: str) -> None:
    """Replace ``path`` with ``content`` atomically, owner-readable only.

    Derived files only. Readers never see half-written HTML, previews or
    receipts because the visible name is swapped by ``rename``, not written
    into.
    """
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        staged = Path(handle.name)
        try:
            os.chmod(staged, 0o600)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def write_sealed(path: Path, data: bytes) -> None:
    """Create ``path`` exclusively and durably; refuse to overwrite.

    This is the write captures themselves use: a retained capture is immutable,
    so an existing name is an error rather than something to replace. Both the
    response bodies and the manifest went through two byte-identical copies of
    this block inside ``SnapshotStore.record``.
    """
    with path.open("xb") as handle:
        os.chmod(path, 0o600)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
