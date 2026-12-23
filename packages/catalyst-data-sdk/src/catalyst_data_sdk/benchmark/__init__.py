"""Scoring, matrices, goldens and review -- the Phase 3 landing zone.

Deliberately empty. This package exists now so the seam is established before
mac-sdlc-node's benchmarking harness lands in it, rather than being carved out
of ``testing/`` afterwards under pressure.

**This package must not import ``catalyst_data_sdk.testing``, and ``testing``
must not import it.** They are siblings over ``capture/``: shared primitives go
down into ``capture/``, shared rendering goes sideways into ``viewer/``. The
rule is enforced in both directions by
``tests/architecture/test_package_boundaries.py``.
"""
