"""Report-level concerns around the pure scorer: chunk scoping and the source digest.

Two things live here rather than in :mod:`catalyst_data_sdk.benchmark.scoring`,
both for the same reason -- they are properties of a *published report*, not of
the (gold, prediction) comparison:

1. **Chunk scoping.** A run where one cell failed is publishable, so a model
   that covered 2 of 3 chunks must not be compared against the whole gold: the
   chunk it never saw would read as entities it MISSED, turning an
   infrastructure failure into a plausible, wrong, *lower* F1. The scorer stays
   a pure function; the gold is narrowed before it is called. Keeping the fix
   out of ``scoring.py`` is deliberate -- it was lost once already by relocating
   that file, and a future relocation cannot lose what was never in there.

2. **The source digest** (``sourceHash``), which binds a report to the exact
   corpus it scored. See :func:`source_hash` for why its byte format is frozen.

Mirrors ``image-compare/core/extraction_scoring.ts`` ``scoreReport()`` and
``image-compare/core/extraction.ts`` ``sourceHash()``. Parity to 4 decimal
places is asserted in ``tests/benchmark/test_scoring_parity.py``; the digest
bytes are pinned in ``tests/benchmark/test_source_hash.py``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from catalyst_data_sdk.benchmark.scoring import compute_model_scores, score_mentions

__all__ = [
    "chunk_id_of",
    "covered_chunk_ids",
    "scope_gold",
    "score_model",
    "score_report",
    "source_hash",
]

UNASSIGNED = "unassigned"
"""Fallback chunk id, matching the TypeScript importer's ``chunkId()`` default."""


def chunk_id_of(row: Mapping[str, Any], fallback: str = UNASSIGNED) -> str:
    """Resolve a mention's or assertion's chunk id across every wire shape.

    Checks ``chunkId`` (the TypeScript importer's normalized key), then
    ``chunk_id`` (legacy gold on disk), then ``provenance.chunk_id`` (the
    canonical ``catalyst_contracts_core`` shape) -- the same order as
    ``extraction_import.ts``.
    """
    provenance = row.get("provenance") or {}
    candidates = (
        row.get("chunkId"),
        row.get("chunk_id"),
        provenance.get("chunk_id") if isinstance(provenance, Mapping) else None,
    )
    for value in candidates:
        if value is None:
            continue
        if str(value).strip():
            return str(value)
    return fallback


def covered_chunk_ids(model: Mapping[str, Any]) -> frozenset[str] | None:
    """The chunks this model actually produced predictions for.

    Returns ``None`` when the model declares no coverage at all, which means
    **scored on everything** -- reports published before partial runs were
    supported carry no coverage field, and their historical scores must not
    move.

    Returns an **empty frozenset** when the model declares coverage of nothing,
    which means exactly that: covered no chunks, so the scoped gold is empty.
    ``None`` and ``frozenset()`` are opposite answers and the difference is not
    cosmetic -- collapsing them (``if not covered:``) silently inverts a model
    that produced nothing into a model scored against the full gold.
    """
    declared = [key for key in ("chunk_ids", "chunkIds") if model.get(key) is not None]
    if not declared:
        return None
    sets = {frozenset(str(chunk) for chunk in model[key]) for key in declared}
    if len(sets) > 1:
        raise ValueError(f"Conflicting chunk coverage keys on model {model.get('name', '?')!r}: {sorted(declared)}")
    return next(iter(sets))


def scope_gold(
    gold: Mapping[str, Any],
    covered: frozenset[str] | None,
) -> dict[str, list[dict]]:
    """Narrow ``gold`` to the chunks in ``covered``.

    ``covered is None`` returns the gold unchanged (full coverage). An empty
    ``covered`` returns empty lists. The ``is None`` test is load-bearing: see
    :func:`covered_chunk_ids`.
    """
    mentions = list(gold.get("mentions") or [])
    assertions = list(gold.get("assertions") or [])
    if covered is None:
        return {"mentions": mentions, "assertions": assertions}
    return {
        "mentions": [m for m in mentions if chunk_id_of(m) in covered],
        "assertions": [a for a in assertions if chunk_id_of(a) in covered],
    }


def _supports_relationships(model: Mapping[str, Any]) -> bool:
    """Whether to report proposition scores at all.

    Only the explicit flag is honoured here, matching ``scoreReport()``, which
    receives an already-resolved boolean. Deriving it from ``type``/``tags``
    (encoder, extraction-specialist) is the importer's job, not the scorer's.
    """
    for key in ("supports_relationships", "supportsRelationships"):
        value = model.get(key)
        if value is not None:
            return bool(value)
    return True


def score_model(
    model: Mapping[str, Any],
    gold: Mapping[str, Any],
    chunks: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Score one model, with the gold narrowed to the chunks it covered.

    Note which metrics the narrowing applies to, because the TypeScript is
    asymmetric here and this mirrors it exactly:

    * precision / recall / F1 (mention and proposition, strict and relaxed) are
      computed against the **scoped** gold -- the partial-run fix.
    * ``mention_type_accuracy`` is computed against the **full** gold.
      ``extraction_scoring.ts`` builds its ``types`` map from ``gold.mentions``
      at line 56, outside the per-model loop that scopes at line 63, so a
      predicted entity whose text only appears in an uncovered chunk still
      counts toward type accuracy.
    * ``mention_span_accuracy`` / ``hallucination_rate`` use the full chunk
      corpus; they compare a prediction to its own source text and never touch
      the gold.
    """
    fixture = model.get("fixture") or model
    covered = covered_chunk_ids(model)
    scoped = scope_gold(gold, covered)
    chunk_texts = {str(chunk["id"]): chunk["text"] for chunk in chunks or []}

    scores = compute_model_scores(
        fixture,
        scoped["mentions"],
        scoped["assertions"],
        chunk_texts=chunk_texts or None,
    )

    # Type accuracy against the FULL gold -- see the docstring.
    full = score_mentions(fixture.get("mentions", []), list(gold.get("mentions") or []))
    scores["mention_type_accuracy"] = round(full["type_accuracy"], 4)

    if not _supports_relationships(model):
        for key in list(scores):
            if key.startswith("proposition_"):
                del scores[key]
    return scores


def score_report(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Score every model in a report, in report order.

    Returns ``[{"name": ..., "scores": {...}}, ...]``.
    """
    gold = report.get("gold") or {}
    chunks = report.get("chunks") or []
    return [
        {"name": model.get("name"), "scores": score_model(model, gold, chunks)} for model in report.get("models") or []
    ]


def _quote(value: str) -> str:
    """JSON-quote a string with every character above ``\\x7f`` escaped.

    ``ensure_ascii=True`` is the default and is spelled out because it is the
    whole point: the TypeScript equivalent reproduces it by post-processing
    ``JSON.stringify`` output with a ``[\\x7f-\\uffff]`` replacement.
    """
    return json.dumps(value, ensure_ascii=True)


def source_hash(run: str, chunks: Iterable[Mapping[str, Any]]) -> str:
    """SHA-256 over the corpus a report scored. **The byte format is frozen.**

    The separators below are Python's ``json.dumps`` *defaults* -- ``', '``
    between items and ``': '`` after a key, visible as ``'{"id": '`` and
    ``', "text": '``. They are NOT the compact ``separators=(",", ":")`` used
    by the capture-side descriptors elsewhere in this SDK. Copying the compact
    form here would change every digest and orphan every approved golden: the
    review UI would report "no golden approved", a fully reviewed corpus would
    read as unreviewed, and someone would re-approve a different one. Nothing
    would raise. ``tests/benchmark/test_source_hash.py`` pins exact 64-hex
    literals, computed from the TypeScript implementation, so this cannot drift
    quietly.

    Chunks are hashed in the order given; ``"id"`` precedes ``"text"``, which is
    also what ``sort_keys=True`` produced in the original Python.

    When any chunk's text is empty the run id is mixed in, so two different runs
    over a corpus that failed to load do not collide on one digest.
    """
    rows = list(chunks)
    corpus = "[" + ", ".join(f'{{"id": {_quote(str(c["id"]))}, "text": {_quote(c["text"])}}}' for c in rows) + "]"
    payload = corpus if all(c["text"] for c in rows) else "[" + _quote(run) + ", " + corpus + "]"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
