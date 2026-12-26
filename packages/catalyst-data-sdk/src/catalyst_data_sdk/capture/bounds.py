"""Hard limits on a single retained capture, named rather than inlined.

These were four magic numbers repeated across ``store.py``'s write and read
paths. ``benchmark/`` needs to reason about them when it plans a matrix, so
they are primitives here instead of constants behind ``testing/``.

They are deliberately **constants**, not injected policy: making bounds a
recorded, per-capture ``CaptureBounds`` is a schema change (see the plan's
"Bounds recorded vs enforced" risk) and belongs with the benchmarking harness,
not with this seam move.
"""

from __future__ import annotations

MAX_RESPONSES = 100
"""Maximum number of responses in one capture."""

MAX_CAPTURE_BYTES = 40 * 1024 * 1024
"""Maximum total response bytes across one capture."""

MAX_RESPONSE_BYTES = 40 * 1024 * 1024
"""Maximum bytes for any single response within a capture."""

MAX_MANIFEST_BYTES = 2 * 1024 * 1024
"""Maximum serialized manifest size."""
