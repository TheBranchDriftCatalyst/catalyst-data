"""Snapshot review UI, promoted out of ``testing/``.

``viewer/`` sits at the top level on purpose. ``testing/`` and ``benchmark/``
must never cross-import, but both need to render a capture, so the renderer
cannot live inside either of them: the first page that showed a score next to a
receipt would force exactly the edge the seam forbids.

Known boundary debt: ``viewer/browser.py`` and ``viewer/pipeline.py`` still
import ``testing.receipts.receipts`` to render check-receipt status. That is the
one remaining ``viewer -> testing`` edge and it is pinned by
``tests/architecture/test_package_boundaries.py`` so it cannot grow silently.
"""
