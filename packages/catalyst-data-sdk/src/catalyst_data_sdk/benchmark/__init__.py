"""Scoring, matrices, goldens and review -- the Phase 3 landing zone.

Established as the landing zone for mac-sdlc-node's benchmarking harness,
rather than carving it out of ``testing/`` afterwards under pressure. Contents
so far:

* :mod:`~catalyst_data_sdk.benchmark.scoring` -- the pure scorer, a function
  over ``(gold, prediction)``. Relocated verbatim from
  ``catalyst-data/tests/shared/extraction_scoring.py``.
* :mod:`~catalyst_data_sdk.benchmark.reports` -- the report-level concerns the
  scorer deliberately does not own: narrowing the gold to the chunks a partial
  run actually covered, and the frozen ``source_hash`` digest.

**This package must not import ``catalyst_data_sdk.testing``, and ``testing``
must not import it.** They are siblings over ``capture/``: shared primitives go
down into ``capture/``, shared rendering goes sideways into ``viewer/``. The
rule is enforced in both directions by
``tests/architecture/test_package_boundaries.py``.
"""
