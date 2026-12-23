"""Extraction quality scoring — mention F1 and proposition F1.

Standalone module with no Dagster dependencies. Used by the benchmark tests to
compare model extraction output against ground truth. Relocated verbatim from
``catalyst-data/tests/shared/extraction_scoring.py``, then split: the wire-shape
accessors and F1 arithmetic went to :mod:`~catalyst_data_sdk.benchmark.fields`,
the terminal output to :mod:`~catalyst_data_sdk.benchmark.console`. The
TypeScript port in ``image-compare/core/extraction_scoring.ts`` tracks this
module and is held to 4-decimal parity by
``tests/benchmark/test_scoring_parity.py``.

**This is a pure function over (gold, prediction) and must stay one.** It does
NOT know which chunks a model actually covered: restricting the gold to a
partial run's chunks is a *reporting* concern and lives in
:mod:`catalyst_data_sdk.benchmark.reports`. That separation is deliberate --
the scoping fix was lost once already by relocating this file, and keeping it
out of here means the next relocation cannot lose it again.
``test_the_scorer_itself_stays_unaware_of_coverage`` asserts it against the AST
of ``scoring``, ``fields`` and ``console`` alike, so the rule cannot now be
satisfied by moving coverage logic one module sideways.

Usage:
    from catalyst_data_sdk.benchmark.scoring import score_mentions

    result = score_mentions(predicted, ground_truth, source_text)
    print(f"Mention F1: {result['strict_f1']:.3f}")
"""

from __future__ import annotations

# Both imports below are re-exports as well as uses: the pre-split path
# ``benchmark.scoring`` must keep resolving all 15 of its original names for the
# deprecation shim at ``catalyst-data/tests/shared/extraction_scoring.py`` and,
# through it, ``media_ingest.assets.training``. The ``fields`` names are also
# genuinely called below; the ``console`` ones are pure back-compat and go away
# with the shim in 0.3.0. New call sites should import from the canonical home.
from catalyst_data_sdk.benchmark.console import (  # noqa: F401  (re-export)
    print_benchmark_report,
    print_comparison_table,
    print_scores,
)
from catalyst_data_sdk.benchmark.fields import (  # noqa: F401  (also re-export)
    _assertion_object,
    _assertion_subject,
    _f1,
    _mention_chunk_id,
    _mention_type,
    _normalize,
)


def score_provenance(mentions: list[dict], assertions: list[dict]) -> dict:
    """Score provenance chain completeness for a model's extraction output.

    Measures how many of the provenance fields are actually populated.
    Returns per-field coverage rates (0.0-1.0) and an overall completeness score.
    """
    if not mentions and not assertions:
        return {
            "overall": 0.0,
            "mention_count": 0,
            "assertion_count": 0,
            "mention_has_provenance": 0.0,
            "has_document_id": 0.0,
            "has_chunk_id": 0.0,
            "has_span": 0.0,
            "has_extraction_model": 0.0,
            "has_code_location": 0.0,
            "assertion_has_provenance": 0.0,
            "assertion_linked_subject": 0.0,
            "assertion_linked_object": 0.0,
        }

    # Mention provenance fields
    m_total = len(mentions)
    m_has_prov = 0
    m_has_doc = 0
    m_has_chunk = 0
    m_has_span = 0
    m_has_model = 0
    m_has_loc = 0

    for m in mentions:
        prov = m.get("provenance") or {}
        if isinstance(prov, dict) and prov:
            m_has_prov += 1
            if prov.get("source_document_id"):
                m_has_doc += 1
            if prov.get("chunk_id"):
                m_has_chunk += 1
            if prov.get("span_start") is not None and prov.get("span_end") is not None:
                m_has_span += 1
            if prov.get("extraction_model"):
                m_has_model += 1
            if prov.get("code_location"):
                m_has_loc += 1

    # Assertion provenance + linkage
    a_total = len(assertions)
    a_has_prov = 0
    a_linked_subj = 0
    a_linked_obj = 0

    for a in assertions:
        prov = a.get("provenance") or {}
        if isinstance(prov, dict) and prov:
            a_has_prov += 1
        if a.get("subject_mention_id"):
            a_linked_subj += 1
        if a.get("object_mention_id"):
            a_linked_obj += 1

    def _rate(n: int, total: int) -> float:
        return round(n / total, 4) if total else 0.0

    fields = {
        "mention_count": m_total,
        "assertion_count": a_total,
        "mention_has_provenance": _rate(m_has_prov, m_total),
        "has_document_id": _rate(m_has_doc, m_total),
        "has_chunk_id": _rate(m_has_chunk, m_total),
        "has_span": _rate(m_has_span, m_total),
        "has_extraction_model": _rate(m_has_model, m_total),
        "has_code_location": _rate(m_has_loc, m_total),
        "assertion_has_provenance": _rate(a_has_prov, a_total),
        "assertion_linked_subject": _rate(a_linked_subj, a_total),
        "assertion_linked_object": _rate(a_linked_obj, a_total),
    }

    # Overall = average of all rates
    rates = [v for k, v in fields.items() if k not in ("mention_count", "assertion_count")]
    fields["overall"] = round(sum(rates) / len(rates), 4) if rates else 0.0

    return fields


def validate_ground_truth(ground_truth: list[dict], source_text: str) -> list[str]:
    """Self-check: verify all ground truth mention spans are correct.

    Returns list of error messages (empty = all valid).
    """
    errors = []
    for i, m in enumerate(ground_truth):
        text = m.get("text", "")
        span_start = m.get("span_start")
        span_end = m.get("span_end")
        if span_start is None or span_end is None:
            continue
        if span_start < 0 or span_end > len(source_text) or span_end <= span_start:
            errors.append(f"[{i}] Invalid span [{span_start}:{span_end}] for source text of length {len(source_text)}")
            continue
        actual = source_text[span_start:span_end]
        if actual != text:
            errors.append(f"[{i}] Span mismatch: mention text '{text}' != source[{span_start}:{span_end}] = '{actual}'")
    return errors


def score_mentions(
    predicted: list[dict],
    ground_truth: list[dict],
    source_text: str | None = None,
    chunk_texts: dict[str, str] | None = None,
) -> dict:
    """Compare predicted mentions against ground truth.

    Matching modes:
    - strict: text + mention_type both match
    - relaxed: text matches (type may differ)

    Returns dict with precision, recall, f1 (strict and relaxed),
    type_accuracy, span_accuracy, and per-mention details.
    """
    gt_strict = {(_normalize(m["text"]), _mention_type(m).upper()) for m in ground_truth}
    gt_relaxed = {_normalize(m["text"]) for m in ground_truth}

    pred_strict = {(_normalize(m["text"]), _mention_type(m).upper()) for m in predicted}
    pred_relaxed = {_normalize(m["text"]) for m in predicted}

    # Strict match (text + type)
    strict_tp = len(pred_strict & gt_strict)
    strict_precision = strict_tp / len(pred_strict) if pred_strict else 0.0
    strict_recall = strict_tp / len(gt_strict) if gt_strict else 0.0
    strict_f1 = _f1(strict_precision, strict_recall)

    # Relaxed match (text only)
    relaxed_tp = len(pred_relaxed & gt_relaxed)
    relaxed_precision = relaxed_tp / len(pred_relaxed) if pred_relaxed else 0.0
    relaxed_recall = relaxed_tp / len(gt_relaxed) if gt_relaxed else 0.0
    relaxed_f1 = _f1(relaxed_precision, relaxed_recall)

    # Type accuracy: among text-matched mentions, what fraction have correct type
    type_correct = 0
    type_total = 0
    gt_by_text = {_normalize(m["text"]): _mention_type(m).upper() for m in ground_truth}
    for m in predicted:
        norm = _normalize(m["text"])
        if norm in gt_by_text:
            type_total += 1
            if _mention_type(m).upper() == gt_by_text[norm]:
                type_correct += 1
    type_accuracy = type_correct / type_total if type_total else 0.0

    # Span accuracy: for predicted mentions with spans, check source_text alignment
    span_correct = 0
    span_total = 0
    for m in predicted:
        s, e = m.get("span_start"), m.get("span_end")
        if s is None or e is None:
            continue
        # Resolve source text: per-chunk dict takes priority, then single source_text
        src = None
        if chunk_texts:
            src = chunk_texts.get(_mention_chunk_id(m))
        elif source_text:
            src = source_text
        if src and 0 <= s < e <= len(src):
            span_total += 1
            if src[s:e] == m.get("text", ""):
                span_correct += 1
    # None when source text unavailable (can't compute), 0.0-1.0 otherwise
    span_accuracy: float | None = span_correct / span_total if span_total else None

    # Detail: what was missed and what was extra
    missed = gt_relaxed - pred_relaxed
    extra = pred_relaxed - gt_relaxed

    return {
        "strict_precision": strict_precision,
        "strict_recall": strict_recall,
        "strict_f1": strict_f1,
        "relaxed_precision": relaxed_precision,
        "relaxed_recall": relaxed_recall,
        "relaxed_f1": relaxed_f1,
        "type_accuracy": type_accuracy,
        "span_accuracy": span_accuracy,
        "predicted_count": len(predicted),
        "ground_truth_count": len(ground_truth),
        "strict_tp": strict_tp,
        "relaxed_tp": relaxed_tp,
        "missed": sorted(missed),
        "extra": sorted(extra),
    }


def score_propositions(
    predicted: list[dict],
    ground_truth: list[dict],
) -> dict:
    """Compare predicted propositions against ground truth.

    Matching modes:
    - strict: subject + predicate + object all match (normalized)
    - relaxed: subject + object match, predicate ignored

    Returns dict with precision, recall, f1, and per-proposition details.
    """

    def _triple_strict(p: dict) -> tuple:
        return (
            _normalize(_assertion_subject(p)),
            _normalize(p.get("predicate", "")),
            _normalize(_assertion_object(p)),
        )

    def _triple_relaxed(p: dict) -> tuple:
        return (
            _normalize(_assertion_subject(p)),
            _normalize(_assertion_object(p)),
        )

    gt_strict = {_triple_strict(p) for p in ground_truth}
    gt_relaxed = {_triple_relaxed(p) for p in ground_truth}

    pred_strict = {_triple_strict(p) for p in predicted}
    pred_relaxed = {_triple_relaxed(p) for p in predicted}

    # Strict
    strict_tp = len(pred_strict & gt_strict)
    strict_precision = strict_tp / len(pred_strict) if pred_strict else 0.0
    strict_recall = strict_tp / len(gt_strict) if gt_strict else 0.0
    strict_f1 = _f1(strict_precision, strict_recall)

    # Relaxed (subject + object only)
    relaxed_tp = len(pred_relaxed & gt_relaxed)
    relaxed_precision = relaxed_tp / len(pred_relaxed) if pred_relaxed else 0.0
    relaxed_recall = relaxed_tp / len(gt_relaxed) if gt_relaxed else 0.0
    relaxed_f1 = _f1(relaxed_precision, relaxed_recall)

    missed = gt_relaxed - pred_relaxed
    extra = pred_relaxed - gt_relaxed

    return {
        "strict_precision": strict_precision,
        "strict_recall": strict_recall,
        "strict_f1": strict_f1,
        "relaxed_precision": relaxed_precision,
        "relaxed_recall": relaxed_recall,
        "relaxed_f1": relaxed_f1,
        "predicted_count": len(predicted),
        "ground_truth_count": len(ground_truth),
        "strict_tp": strict_tp,
        "relaxed_tp": relaxed_tp,
        "missed": sorted(str(m) for m in missed),
        "extra": sorted(str(e) for e in extra),
    }


def score_per_chunk(
    predicted_mentions: list[dict],
    gt_mentions: list[dict],
    predicted_propositions: list[dict] | None = None,
    gt_propositions: list[dict] | None = None,
) -> dict[str, dict[str, float]]:
    """Score predictions chunk-by-chunk against per-chunk ground truth.

    Inputs are flat lists with a ``chunk_id`` field on each item (gold layer
    convention: provenance.chunk_id, but the scorer only needs the raw key).
    Returns a dict keyed by chunk_id with a small per-chunk score record:

        {
          "chunk-42": {
            "mention_strict_f1": 0.81,
            "mention_relaxed_f1": 0.91,
            "proposition_relaxed_f1": 0.5,
            "predicted_count": 7,
            "ground_truth_count": 8,
          },
          ...
        }

    DPO consumer (training.dpo_dataset) uses this to pick the
    closest-to-GT model and the worst-scoring model per chunk to form
    preference pairs. The proposition scores are optional — pass empty
    lists if a model only emits mentions.
    """

    # Bucket by chunk — ``_mention_chunk_id`` handles both shapes
    # (``provenance.chunk_id`` for the new wire shape; top-level ``chunk_id``
    # for legacy GT entries).
    pred_m_by_chunk: dict[str, list[dict]] = {}
    for m in predicted_mentions or []:
        cid = _mention_chunk_id(m)
        if cid:
            pred_m_by_chunk.setdefault(cid, []).append(m)

    gt_m_by_chunk: dict[str, list[dict]] = {}
    for m in gt_mentions or []:
        cid = _mention_chunk_id(m)
        if cid:
            gt_m_by_chunk.setdefault(cid, []).append(m)

    pred_p_by_chunk: dict[str, list[dict]] = {}
    for p in predicted_propositions or []:
        cid = _mention_chunk_id(p)
        if cid:
            pred_p_by_chunk.setdefault(cid, []).append(p)

    gt_p_by_chunk: dict[str, list[dict]] = {}
    for p in gt_propositions or []:
        cid = _mention_chunk_id(p)
        if cid:
            gt_p_by_chunk.setdefault(cid, []).append(p)

    # Score every chunk that appears in either side — chunks the model
    # didn't extract anything for still count (with 0 precision/recall).
    all_chunks = set(pred_m_by_chunk) | set(gt_m_by_chunk) | set(pred_p_by_chunk) | set(gt_p_by_chunk)

    out: dict[str, dict[str, float]] = {}
    for cid in all_chunks:
        m_scores = score_mentions(pred_m_by_chunk.get(cid, []), gt_m_by_chunk.get(cid, []))
        p_scores = score_propositions(pred_p_by_chunk.get(cid, []), gt_p_by_chunk.get(cid, []))
        out[cid] = {
            "mention_strict_f1": round(m_scores["strict_f1"], 4),
            "mention_relaxed_f1": round(m_scores["relaxed_f1"], 4),
            "proposition_strict_f1": round(p_scores["strict_f1"], 4),
            "proposition_relaxed_f1": round(p_scores["relaxed_f1"], 4),
            "predicted_count": m_scores["predicted_count"],
            "ground_truth_count": m_scores["ground_truth_count"],
        }
    return out


def compute_model_scores(
    fixture: dict,
    gt_mentions: list[dict],
    gt_propositions: list[dict],
    chunk_texts: dict[str, str] | None = None,
) -> dict:
    """Compute the full score dict for one model against ground truth.

    Returns the canonical score dict used by the benchmark report JSON and
    CLI output.  Both ``build_report_json`` and the benchmark harness
    delegate here so the metrics are defined in exactly one place.
    """
    m_scores = score_mentions(fixture.get("mentions", []), gt_mentions, chunk_texts=chunk_texts)
    p_scores = score_propositions(fixture.get("assertions", []), gt_propositions)
    stats = fixture.get("stats", {})

    duration = stats.get("duration_s", 0)
    chunk_count = stats.get("chunk_count", 1)

    return {
        "mention_strict_precision": round(m_scores["strict_precision"], 4),
        "mention_strict_recall": round(m_scores["strict_recall"], 4),
        "mention_strict_f1": round(m_scores["strict_f1"], 4),
        "mention_relaxed_precision": round(m_scores["relaxed_precision"], 4),
        "mention_relaxed_recall": round(m_scores["relaxed_recall"], 4),
        "mention_relaxed_f1": round(m_scores["relaxed_f1"], 4),
        "mention_type_accuracy": round(m_scores["type_accuracy"], 4),
        "mention_span_accuracy": round(m_scores["span_accuracy"], 4) if m_scores["span_accuracy"] is not None else 0.0,
        "proposition_strict_precision": round(p_scores["strict_precision"], 4),
        "proposition_strict_recall": round(p_scores["strict_recall"], 4),
        "proposition_strict_f1": round(p_scores["strict_f1"], 4),
        "proposition_relaxed_precision": round(p_scores["relaxed_precision"], 4),
        "proposition_relaxed_recall": round(p_scores["relaxed_recall"], 4),
        "proposition_relaxed_f1": round(p_scores["relaxed_f1"], 4),
        "hallucination_rate": round(1.0 - m_scores["span_accuracy"], 4)
        if m_scores["span_accuracy"] is not None
        else None,
        "quality_speed_ratio": round(m_scores["strict_f1"] / max(duration, 0.1), 4),
        "per_chunk_latency": round(duration / max(chunk_count, 1), 4),
    }
