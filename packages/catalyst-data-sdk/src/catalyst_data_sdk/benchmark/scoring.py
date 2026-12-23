"""Extraction quality scoring — mention F1 and proposition F1.

Standalone module with no Dagster dependencies. Used by the benchmark
tests to compare model extraction output against ground truth.

Relocated verbatim from ``catalyst-data/tests/shared/extraction_scoring.py``;
the old path is now a deprecation shim. The TypeScript port in
``image-compare/core/extraction_scoring.ts`` tracks this module and is held to
4-decimal parity by ``tests/benchmark/test_scoring_parity.py``.

**This is a pure function over (gold, prediction) and must stay one.** It does
NOT know which chunks a model actually covered: restricting the gold to a
partial run's chunks is a *reporting* concern and lives in
:mod:`catalyst_data_sdk.benchmark.reports`. That separation is deliberate --
the scoping fix was lost once already by relocating this file, and keeping it
out of here means the next relocation cannot lose it again.

Usage:
    from catalyst_data_sdk.benchmark.scoring import score_mentions, score_propositions

    result = score_mentions(predicted, ground_truth, source_text)
    print(f"Mention F1: {result['f1']:.3f}")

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
"""

from __future__ import annotations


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


def _normalize(text: str) -> str:
    """Lowercase + strip for fuzzy matching."""
    return text.strip().lower()


def _f1(precision: float, recall: float) -> float:
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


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


def print_scores(
    mention_scores: dict,
    proposition_scores: dict,
    model: str = "",
    stats: dict | None = None,
) -> None:
    """Pretty-print benchmark results including model performance stats."""
    header = f"  Benchmark Results ({model})" if model else "  Benchmark Results"
    print(f"\n{'=' * 60}")
    print(header)
    print(f"{'=' * 60}")

    if stats:
        print("\n  Performance")
        if stats.get("duration_s"):
            print(f"    Total time:    {stats['duration_s']:.1f}s")
        if stats.get("chunk_count"):
            print(f"    Chunks:        {stats['chunk_count']}")
        if stats.get("duration_s") and stats.get("chunk_count"):
            per_chunk = stats["duration_s"] / stats["chunk_count"]
            print(f"    Per chunk:     {per_chunk:.1f}s")
        if stats.get("total_tokens"):
            print(f"    Total tokens:  {stats['total_tokens']:,}")
        if stats.get("tokens_per_sec"):
            print(f"    Tokens/sec:    {stats['tokens_per_sec']:.1f}")
        if stats.get("mention_retries") or stats.get("proposition_retries"):
            print(
                f"    Retries:       {stats.get('mention_retries', 0)} mention, "
                f"{stats.get('proposition_retries', 0)} proposition"
            )

    print(
        f"\n  Mentions ({mention_scores['predicted_count']} predicted, "
        f"{mention_scores['ground_truth_count']} ground truth)"
    )
    print(
        f"    Strict  — P: {mention_scores['strict_precision']:.3f}  "
        f"R: {mention_scores['strict_recall']:.3f}  F1: {mention_scores['strict_f1']:.3f}"
    )
    print(
        f"    Relaxed — P: {mention_scores['relaxed_precision']:.3f}  "
        f"R: {mention_scores['relaxed_recall']:.3f}  F1: {mention_scores['relaxed_f1']:.3f}"
    )
    print(f"    Type accuracy: {mention_scores['type_accuracy']:.3f}")
    print(f"    Span accuracy: {mention_scores['span_accuracy']:.3f}")
    if mention_scores["missed"]:
        print(f"    Missed: {mention_scores['missed'][:5]}")
    if mention_scores["extra"]:
        print(f"    Extra:  {mention_scores['extra'][:5]}")

    print(
        f"\n  Propositions ({proposition_scores['predicted_count']} predicted, "
        f"{proposition_scores['ground_truth_count']} ground truth)"
    )
    print(
        f"    Strict  — P: {proposition_scores['strict_precision']:.3f}  "
        f"R: {proposition_scores['strict_recall']:.3f}  F1: {proposition_scores['strict_f1']:.3f}"
    )
    print(
        f"    Relaxed — P: {proposition_scores['relaxed_precision']:.3f}  "
        f"R: {proposition_scores['relaxed_recall']:.3f}  F1: {proposition_scores['relaxed_f1']:.3f}"
    )
    if proposition_scores["missed"]:
        print(f"    Missed: {proposition_scores['missed'][:5]}")
    if proposition_scores["extra"]:
        print(f"    Extra:  {proposition_scores['extra'][:5]}")
    print(f"{'=' * 60}\n")


def print_comparison_table(results: list[dict]) -> None:
    """Print a comparison table across multiple models.

    Each result dict should have: model, mention_scores, proposition_scores, stats.
    """
    print(f"\n{'=' * 100}")
    print("  Multi-Model Benchmark Comparison")
    print(f"{'=' * 100}")
    print(
        f"\n  {'Model':<22} {'M-F1(s)':<9} {'M-F1(r)':<9} {'P-F1(s)':<9} {'P-F1(r)':<9} "
        f"{'Time(s)':<9} {'Tok/s':<8} {'Retries':<8} {'Mentions':<9}"
    )
    print(f"  {'-' * 92}")

    for r in results:
        m = r.get("mention_scores", {})
        p = r.get("proposition_scores", {})
        s = r.get("stats", {})
        name = r.get("model", "?")[:22]
        time_s = f"{s.get('duration_s', 0):.1f}" if s.get("duration_s") else "—"
        tok_s = f"{s.get('tokens_per_sec', 0):.0f}" if s.get("tokens_per_sec") else "—"
        retries = s.get("mention_retries", 0) + s.get("proposition_retries", 0)
        print(
            f"  {name:<22} {m.get('strict_f1', 0):<9.3f} {m.get('relaxed_f1', 0):<9.3f} "
            f"{p.get('strict_f1', 0):<9.3f} {p.get('relaxed_f1', 0):<9.3f} "
            f"{time_s:<9} {tok_s:<8} {retries:<8} {m.get('predicted_count', 0):<9}"
        )

    print(f"{'=' * 100}\n")


def print_benchmark_report(results: list[dict]) -> None:
    """Print a concise benchmark summary to the terminal.

    Full entity/SPO matrices and detailed charts are in the viewer SPA —
    the CLI output focuses on the stats table, pipeline health, and scores.
    """
    if not results:
        return

    # ── Classify models ─────────────────────────────────────────────────
    groups: dict[str, list[dict]] = {"encoder": [], "specialist": [], "llm": []}
    for r in results:
        tags = r.get("tags", [])
        if "encoder" in tags:
            groups["encoder"].append(r)
        elif "extraction-specialist" in tags:
            groups["specialist"].append(r)
        else:
            groups["llm"].append(r)

    # ── Quick counts ────────────────────────────────────────────────────
    total_mentions = sum(r["fixture"].get("stats", {}).get("mention_count", 0) for r in results)
    total_asserts = sum(r["fixture"].get("stats", {}).get("assertion_count", 0) for r in results)
    unique_entities: set[str] = set()
    for r in results:
        for m in r["fixture"].get("mentions", []):
            t = m.get("text", "").strip()
            if t:
                unique_entities.add(t.lower())

    print(
        f"\n  {len(results)} models | {len(unique_entities)} unique entities | {total_mentions} mentions | {total_asserts} assertions"
    )

    # ── Stats Table ─────────────────────────────────────────────────────
    print(f"\n  {'Model':<22} {'Type':<10} {'NER':>5} {'SPO':>5} {'Time':>7} {'Tok/s':>6} {'Retry':>5} {'Err':>4}")
    print(f"  {'-' * 70}")

    group_labels = {"encoder": "ENC", "specialist": "SPEC", "llm": "LLM"}
    for gkey in ["encoder", "specialist", "llm"]:
        for r in sorted(groups[gkey], key=lambda x: x["fixture"].get("stats", {}).get("duration_s", 999)):
            s = r["fixture"].get("stats", {})
            retries = s.get("mention_retries", 0) + s.get("proposition_retries", 0)
            print(
                f"  {r['model']:<22} {group_labels[gkey]:<10} "
                f"{s.get('mention_count', 0):>5} {s.get('assertion_count', 0):>5} "
                f"{s.get('duration_s', 0):>6.1f}s {s.get('tokens_per_sec', 0):>6.0f} "
                f"{retries:>5} {s.get('errors', 0):>4}"
            )

    # ── Pipeline error summary (one line) ───────────────────────────────
    all_error_codes: dict[str, int] = {}
    for r in results:
        pipeline = r["fixture"].get("stats", {}).get("pipeline", {})
        for stage_info in pipeline.values():
            for code, count in (stage_info.get("error_codes") or {}).items():
                all_error_codes[code] = all_error_codes.get(code, 0) + count
    if all_error_codes:
        errs = ", ".join(f"{code}: {count}" for code, count in sorted(all_error_codes.items(), key=lambda x: -x[1]))
        print(f"\n  MCP errors: {errs}")

    # ── F1 scores (if ground truth available) ───────────────────────────
    scored = [r for r in results if r.get("scores")]
    if scored:
        print(f"\n  {'Model':<22} {'Strict F1':>10} {'Relax F1':>10} {'SPO F1':>10} {'Span Acc':>10}")
        print(f"  {'-' * 62}")
        for r in sorted(scored, key=lambda x: -(x["scores"].get("mention_strict_f1", 0))):
            sc = r["scores"]
            span = sc.get("mention_span_accuracy", 0)
            print(
                f"  {r['model']:<22} "
                f"{sc['mention_strict_f1'] * 100:>9.1f}% "
                f"{sc['mention_relaxed_f1'] * 100:>9.1f}% "
                f"{sc.get('proposition_relaxed_f1', 0) * 100:>9.1f}% "
                f"{span * 100:>9.1f}%"
            )

    print("\n  Full report: open the benchmark viewer SPA for entity/SPO matrices and charts.")
    print()
