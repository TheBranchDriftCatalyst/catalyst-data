"""Terminal rendering of benchmark scores. Presentation only -- no scoring.

These three functions were the reason ``scoring.py`` was 634 lines: ~180 of
them were ``print()`` calls living inside a module whose own docstring calls it
a pure function over ``(gold, prediction)``. Printing is a different concern
and it is now a different module.

They are deliberately **not** in :mod:`catalyst_data_sdk.benchmark.reports`.
That module shapes data -- narrowing the gold to covered chunks, computing the
frozen ``source_hash`` digest -- and every one of its functions has a
TypeScript counterpart held to parity. Nothing here has a counterpart or a
return value; mixing stdout side effects into the module that owns the digest
format would blur a boundary that two parity tests depend on being sharp.

Nor is this ``viewer/``, which renders HTML for snapshot review and carries the
one pinned ``viewer -> testing`` edge. Terminal output is benchmark-only and
borrows nothing from it; routing through ``viewer`` would hand every consumer
of ``print_scores`` an indirect dependency on the receipt reader.

This module imports nothing from the rest of the package. Each function takes
already-computed dicts -- which is the check that the split is real: a
presentation layer that needed to reach back into the scorer would not be one.

The score-dict shapes consumed here:

* :func:`print_scores` -- raw ``score_mentions`` / ``score_propositions``
  output plus a ``stats`` dict.
* :func:`print_comparison_table` -- rows of
  ``{model, mention_scores, proposition_scores, stats}``.
* :func:`print_benchmark_report` -- rows of ``{model, tags, fixture, scores}``,
  where ``scores`` is :func:`~catalyst_data_sdk.benchmark.scoring.compute_model_scores`
  output. Only the harness assembles this shape.
"""

from __future__ import annotations

__all__ = [
    "print_benchmark_report",
    "print_comparison_table",
    "print_scores",
]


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
