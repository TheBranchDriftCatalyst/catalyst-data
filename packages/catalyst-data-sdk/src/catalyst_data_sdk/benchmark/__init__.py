"""Scoring, matrices, goldens and review -- the Phase 3 landing zone.

Established as the landing zone for mac-sdlc-node's benchmarking harness,
rather than carving it out of ``testing/`` afterwards under pressure.

The scorer arrived here as a single 634-line module and was then split five
ways, bottom to top. Each module below depends only on the ones above it:

* :mod:`~catalyst_data_sdk.benchmark.fields` -- wire-shape accessors
  (``canonical_type`` vs ``mention_type``, ``provenance.chunk_id`` vs
  ``chunk_id``, ``subject_text`` vs ``subject``) and the F1 arithmetic. Imports
  nothing. Shape tolerance is not a scoring decision, so it is not in the
  scorer.
* :mod:`~catalyst_data_sdk.benchmark.provenance` -- the provenance-completeness
  audit. Imports nothing. It is *unary*: it takes one extraction and counts how
  many provenance fields that extraction populated, and never sees a gold. That
  is why it is not in the scorer, whose entry condition is a function over
  ``(gold, prediction)``.
* :mod:`~catalyst_data_sdk.benchmark.scoring` -- the pure scorer, a function
  over ``(gold, prediction)``. Relocated verbatim from
  ``catalyst-data/tests/shared/extraction_scoring.py``.
* :mod:`~catalyst_data_sdk.benchmark.reports` -- the report-level concerns the
  scorer deliberately does not own: narrowing the gold to the chunks a partial
  run actually covered, and the frozen ``source_hash`` digest.
* :mod:`~catalyst_data_sdk.benchmark.console` -- terminal rendering of scores.
  Imports nothing either: it takes already-computed dicts. This was ~180 lines
  of ``print()`` sitting inside a module documented as a pure scorer.

``scoring`` re-exports the ``fields``, ``console`` and ``provenance`` names so
the pre-split import path keeps resolving for the deprecation shim at
``catalyst-data/tests/shared/extraction_scoring.py``. That block is removed
with the shim in 0.3.0; new call sites import from the canonical module.

**This package must not import ``catalyst_data_sdk.testing``, and ``testing``
must not import it.** They are siblings over ``capture/``: shared primitives go
down into ``capture/``, shared rendering goes sideways into ``viewer/``.
``console`` is terminal output for the benchmark harness alone and borrows
nothing from ``viewer/``, which renders HTML and carries the one pinned
``viewer -> testing`` edge -- routing print output through there would hand
every caller of ``print_scores`` an indirect dependency on the receipt reader.
The rule is enforced in both directions by
``tests/architecture/test_package_boundaries.py``.
"""
