"""Wire-shape accessors and the scoring arithmetic the scorer is built from.

These are not scoring decisions. They are the two kinds of detail that the
scoring functions in :mod:`catalyst_data_sdk.benchmark.scoring` need but that
say nothing about *what* a good extraction is:

* **Shape tolerance** -- ``_mention_type``, ``_mention_chunk_id``,
  ``_assertion_subject`` and ``_assertion_object`` each read one logical field
  out of whichever wire shape the row happens to be in.
* **Arithmetic** -- ``_normalize`` (the matching key) and ``_f1`` (the harmonic
  mean), neither of which knows what it is averaging.

The names keep their leading underscore. They are private to the SDK by
intent, but four of them are imported directly by name from
``catalyst-data/tests/shared/report.py`` and
``catalyst-data/tests/test_bench_reads_amr_gold_shape.py`` via the deprecation
shim, so renaming them is a breaking change and not a tidy-up. These
definitions are canonical; ``benchmark.scoring`` re-exports them for the old
import path.

Field-name compatibility
------------------------
Wave 1 (bead llm-g0b) unified the gold-layer wire shape on the canonical
``catalyst_contracts_core`` ``Mention`` / ``Assertion`` schemas:

  Mention   : ``canonical_type``, ``provenance.chunk_id``
  Assertion : ``subject_text``, ``object_text``, ``predicted``, ``amr_frame``,
              ``polarity``, ``modality``, ``provenance.chunk_id``

Bench fixtures written by ``benchmark_harness.py`` (via ``model_dump``)
always carry the new field names. Legacy GT files on disk (and the
human-edited ``active.json``) still use ``mention_type`` / ``subject`` /
``object``. The accessor helpers below prefer the new field, falling back
to the legacy name so the scorer is shape-agnostic across both inputs.

``provenance.chunk_id`` is read here as a *mention's own* field. That is not
chunk scoping: narrowing the gold to the chunks a run covered lives in
:mod:`catalyst_data_sdk.benchmark.reports` and must stay there.
"""

from __future__ import annotations

__all__ = [
    "_assertion_object",
    "_assertion_subject",
    "_f1",
    "_mention_chunk_id",
    "_mention_type",
    "_normalize",
]


def _mention_type(m: dict) -> str:
    """Return the canonical mention type from either the new wire shape
    (``canonical_type``) or the legacy GT shape (``mention_type``)."""
    return m.get("canonical_type") or m.get("mention_type") or ""


def _mention_chunk_id(m: dict) -> str:
    """Resolve a mention's chunk_id from ``provenance.chunk_id`` (new shape)
    or a top-level ``chunk_id`` (legacy GT shape)."""
    prov = m.get("provenance") or {}
    return prov.get("chunk_id") or m.get("chunk_id") or ""


def _assertion_subject(p: dict) -> str:
    """Resolve an assertion's subject text from ``subject_text`` (new shape)
    or ``subject`` (legacy GT shape)."""
    return p.get("subject_text") or p.get("subject") or ""


def _assertion_object(p: dict) -> str:
    """Resolve an assertion's object text from ``object_text`` (new shape)
    or ``object`` (legacy GT shape). May be ``None`` for intransitive AMR
    predicates."""
    val = p.get("object_text")
    if val is None:
        val = p.get("object")
    return val or ""


def _normalize(text: str) -> str:
    """Lowercase + strip for fuzzy matching."""
    return text.strip().lower()


def _f1(precision: float, recall: float) -> float:
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)
