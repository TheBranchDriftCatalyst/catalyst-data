"""Deprecated shim — the extraction scorer now lives in the SDK.

The implementation moved to
``catalyst_data_sdk.benchmark.scoring`` (packages/catalyst-data-sdk) so the
benchmark harness can be consumed outside this repo's test tree. Nothing here
is new code: every name below is re-exported from the relocated module.

Import from ``catalyst_data_sdk.benchmark.scoring`` instead. This shim exists
because the scorer had eight importers at relocation time, including a lazy
import inside ``packages/media-ingest/src/media_ingest/assets/training.py`` --
i.e. production code reaching into ``tests/``. Rewriting those call sites is a
separate change; breaking them was not part of the relocation.

Note on partial runs: restricting the gold to the chunks a model actually
covered is NOT done here and never was. It lives in
``catalyst_data_sdk.benchmark.reports``. A caller that scores resumed or
partial runs through this module scores them against the whole gold.
"""

from __future__ import annotations

from catalyst_data_sdk.benchmark.scoring import (
    _assertion_object,
    _assertion_subject,
    _f1,
    _mention_chunk_id,
    _mention_type,
    _normalize,
    compute_model_scores,
    print_benchmark_report,
    print_comparison_table,
    print_scores,
    score_mentions,
    score_per_chunk,
    score_propositions,
    score_provenance,
    validate_ground_truth,
)

__all__ = [
    "_assertion_object",
    "_assertion_subject",
    "_f1",
    "_mention_chunk_id",
    "_mention_type",
    "_normalize",
    "compute_model_scores",
    "print_benchmark_report",
    "print_comparison_table",
    "print_scores",
    "score_mentions",
    "score_per_chunk",
    "score_propositions",
    "score_provenance",
    "validate_ground_truth",
]
