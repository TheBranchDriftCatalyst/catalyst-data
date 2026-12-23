"""The Python scorer and the TypeScript scorer must agree to 4 decimal places.

``fixtures/parity_scores_ts.json`` was produced by piping
``fixtures/parity_report.json`` through the real
``image-compare/core/extraction_scoring.ts`` (its ``import.meta.url`` CLI entry
point) under ``tsx``. It is committed so the parity check runs without the
TypeScript repo present; :func:`test_committed_typescript_scores_are_current`
regenerates it from the live reference when that repo is available.

Both sides round to 4 decimal places, so the comparison is exact dict equality
rather than a tolerance -- a tolerance wide enough to be safe would be wide
enough to hide the half-to-even case this fixture exists to catch.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from catalyst_data_sdk.benchmark.reports import score_report

FIXTURES = Path(__file__).parent / "fixtures"
MODELS = ("full-coverage", "partial-run", "encoder-only", "half-even")


@pytest.fixture(scope="session")
def python_scores(parity_report) -> dict[str, dict]:
    return {entry["name"]: entry["scores"] for entry in score_report(parity_report)}


def test_every_fixture_model_is_scored(python_scores):
    assert tuple(python_scores) == MODELS


@pytest.mark.parametrize("model", MODELS)
def test_scores_match_typescript(model, python_scores, typescript_scores):
    """Same keys, same values, including which keys are absent."""
    assert python_scores[model] == typescript_scores[model]


def test_half_to_even_is_preserved(python_scores):
    """0.25 / 8 == 0.03125 lands exactly on a 4-decimal halfway point.

    Python's ``round`` goes to even (0.0312); JavaScript's ``toFixed`` goes half
    up (0.0313). The TypeScript compensates for this explicitly, so the fixture
    carries a model engineered to hit the case -- strict mention F1 of exactly
    0.25 over a run of exactly 8 seconds. Asserting the literal here means a
    future port that drops the compensation fails loudly instead of drifting by
    one unit in the last place.
    """
    assert python_scores["half-even"]["mention_strict_f1"] == 0.25
    assert python_scores["half-even"]["quality_speed_ratio"] == 0.0312


def test_non_ascii_spans_are_measured_in_code_points(python_scores):
    """``café`` sits at code points 42:46 of its chunk but bytes 47:52.

    A byte-offset implementation scores that span as misaligned and reports a
    hallucination. The TypeScript uses ``Array.from(text)`` for exactly this
    reason; Python strings are code points already.
    """
    assert python_scores["full-coverage"]["mention_span_accuracy"] == 0.8
    assert python_scores["full-coverage"]["hallucination_rate"] == 0.2


def test_entity_only_model_reports_no_proposition_scores(python_scores):
    scores = python_scores["encoder-only"]
    assert not [key for key in scores if key.startswith("proposition_")]
    assert scores["mention_strict_f1"] == 1.0


@pytest.mark.skipif(
    not os.environ.get("CATALYST_BENCHMARK_TS_PARITY"),
    reason="set CATALYST_BENCHMARK_TS_PARITY=1 (and CATALYST_IMAGE_COMPARE_ROOT) to re-run the TypeScript",
)
def test_committed_typescript_scores_are_current(tmp_path: Path, typescript_scores):
    """Re-derive the committed scores from the live TypeScript reference.

    Opt-in: it needs node/tsx and a checkout of the reference repo. The scorer
    is **copied** into ``tmp_path`` before running, so nothing is written into
    that working tree.
    """
    root = Path(
        os.environ.get(
            "CATALYST_IMAGE_COMPARE_ROOT",
            Path.home() / "catalyst-devspace/workspace/mac-sdlc-node/image-compare",
        )
    )
    source = root / "core" / "extraction_scoring.ts"
    if not source.is_file() or not shutil.which("npx"):
        pytest.skip(f"TypeScript reference not available at {source}")

    scorer = tmp_path / "extraction_scoring.ts"
    scorer.write_bytes(source.read_bytes())
    result = subprocess.run(
        ["npx", "--yes", "tsx", scorer.name],
        cwd=tmp_path,
        input=(FIXTURES / "parity_report.json").read_bytes(),
        capture_output=True,
        check=True,
    )
    live = json.loads(result.stdout)
    assert {name: entry["scores"] for name, entry in zip(MODELS, live, strict=True)} == typescript_scores
