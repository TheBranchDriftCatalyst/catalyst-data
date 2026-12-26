"""Correctness of the Python scorer, with the TypeScript demoted to a diagnostic.

This file used to assert exact dict equality between
:func:`catalyst_data_sdk.benchmark.reports.score_report` and
``image-compare/core/extraction_scoring.ts``, across every model and every key.
That made the TypeScript an **oracle**: any Python value that disagreed with it
was by definition a bug, and the only way to go green was to reproduce whatever
the TypeScript did -- including its mistakes. It had already cost us one: the
asymmetry in which chunk scoping reached precision / recall / F1 but not
``mention_type_accuracy`` was mirrored into ``reports.py`` deliberately, to keep
this test passing, leaving a half-applied fix in the shipping code.

The governing rule is **functional parity, not 1:1 TypeScript parity**. The
TypeScript is a sibling implementation with its own bugs, not a specification.
So the structure here is now:

* **The gate** is :data:`EXPECTED` -- values derived from the definitions of
  precision, recall, F1 and type accuracy applied to
  ``fixtures/parity_report.json`` by hand, and asserted exactly. These are
  *ours*. If the TypeScript disagrees with one of them, the TypeScript is wrong.
* **The diagnostic** is :func:`test_typescript_differences_are_all_expected`,
  opt-in behind ``CATALYST_BENCHMARK_TS_PARITY``. It compares the two
  implementations and *reports* every difference. Differences on
  :data:`EXPECTED_DIVERGENCES` are expected and do not fail; anything else does.
  Drift we did not choose is still worth catching while the harness migrates --
  but it can no longer block a correct fix, because it cannot run at all in a
  default pytest invocation.

Rounding is a separate matter and is **not** a TypeScript concession. Both sides
round to 4 decimal places, and Python's round-half-to-even is the correct
behaviour; the TypeScript compensates for ``toFixed``'s half-up to match it. The
fixture carries a model engineered onto the exact 4-decimal halfway point so
that stays guarded by real arithmetic, independent of whether the TypeScript
exists at all -- see :func:`test_half_to_even_is_preserved`.

``fixtures/parity_scores_ts.json`` is the committed output of piping
``fixtures/parity_report.json`` through the real TypeScript (its
``import.meta.url`` CLI entry point) under ``tsx``, so the diagnostic runs
without that repo present. :func:`test_committed_typescript_scores_are_current`
re-derives it from the live reference when the repo is available.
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
MODELS = ("full-coverage", "partial-run", "encoder-only", "half-even", "uncovered-type-leak")


# --- What we expect, and why -------------------------------------------------
#
# Derived from the fixture by hand. The gold is 8 mentions and 3 assertions over
# chunks c1 / c2 / c3; matching is on normalized text (strict also on uppercased
# type), and precision / recall are over *sets*, so duplicates collapse.
#
# full-coverage (no chunkIds -> scored on the whole gold, 8 mentions):
#   7 predictions, all distinct. Strict matches: Ada Lovelace/PERSON,
#   London/GPE, cafe/FOOD, Mark I/PRODUCT, Alan Turing/PERSON = 5.
#   Charles Babbage is typed ORG against gold PERSON (text match, type miss) and
#   Hypothetical Corp is not in the gold at all.
#     strict precision 5/7 = 0.7143, recall 5/8 = 0.625, F1 = 0.6667
#   Relaxed ignores type, so Charles Babbage matches too: 6.
#     relaxed precision 6/7 = 0.8571, recall 6/8 = 0.75, F1 = 0.8
#   Type accuracy is over text-matched predictions: 6 matched, 5 correctly
#   typed = 0.8333.
#   Propositions: 3 predicted, 3 gold; "worked at" vs gold "joined" breaks one
#   strict triple -> strict 2/3 = 0.6667 each way; relaxed drops the predicate
#   -> 3/3 = 1.0 each way.
#   Spans: 5 predictions carry spans; London's 0:6 points at "Ada Lo" ->
#   4/5 = 0.8 aligned, hallucination 0.2.
#   quality_speed_ratio 0.6667/2.5 = 0.2667; per_chunk_latency 2.5/3 = 0.8333.
#
# partial-run (chunkIds c1, c2 -> gold narrowed to 6 mentions, 2 assertions):
#   3 predictions, all correct and all inside covered chunks.
#     precision 3/3 = 1.0, recall 3/6 = 0.5, F1 = 0.6667 (strict == relaxed).
#   Propositions: 1 predicted, 1 of the 2 scoped gold -> 1.0 / 0.5 / 0.6667.
#   Without the scoping fix recall would be 3/8 = 0.375 -- the number this
#   fixture exists to keep out of the report.
#
# encoder-only (chunkIds c3, supportsRelationships false):
#   Both c3 gold mentions predicted with correct types -> every mention metric
#   1.0, and no proposition_* keys at all.
#
# half-even (no chunkIds):
#   8 predictions, 2 of them in the gold -> 2/8 = 0.25 precision and 2/8 = 0.25
#   recall, so F1 = 0.25 exactly. 0.25 / 8 seconds = 0.03125, dead on the
#   4-decimal halfway point. No spans at all -> span accuracy 0 and
#   hallucination_rate None (there is nothing to be wrong about).
#   No assertions on either side of the comparison -> all proposition_* are 0.
#
# uncovered-type-leak (chunkIds c1 -> gold narrowed to 3 mentions, 1 assertion):
#   Added to exercise the type-accuracy asymmetry, which NONE of the four models
#   above happens to touch. 2 predictions: Ada Lovelace/PERSON (correct) and
#   Bletchley Park/GPE, whose gold evidence lives only in uncovered chunk c3.
#     strict and relaxed: precision 1/2 = 0.5, recall 1/3 = 0.3333, F1 = 0.4
#   Type accuracy: only Ada Lovelace is a text match within the scoped gold, and
#   it is correctly typed -> 1/1 = 1.0. See EXPECTED_DIVERGENCES.
#   No predicted assertions against 1 scoped gold assertion -> proposition_* 0.
#   Ada's span 0:12 is aligned, Bletchley Park carries none -> 1/1 = 1.0.
EXPECTED: dict[str, dict[str, float | None]] = {
    "full-coverage": {
        "mention_strict_precision": 0.7143,
        "mention_strict_recall": 0.625,
        "mention_strict_f1": 0.6667,
        "mention_relaxed_precision": 0.8571,
        "mention_relaxed_recall": 0.75,
        "mention_relaxed_f1": 0.8,
        "mention_type_accuracy": 0.8333,
        "mention_span_accuracy": 0.8,
        "proposition_strict_precision": 0.6667,
        "proposition_strict_recall": 0.6667,
        "proposition_strict_f1": 0.6667,
        "proposition_relaxed_precision": 1.0,
        "proposition_relaxed_recall": 1.0,
        "proposition_relaxed_f1": 1.0,
        "hallucination_rate": 0.2,
        "quality_speed_ratio": 0.2667,
        "per_chunk_latency": 0.8333,
    },
    "partial-run": {
        "mention_strict_precision": 1.0,
        "mention_strict_recall": 0.5,
        "mention_strict_f1": 0.6667,
        "mention_relaxed_precision": 1.0,
        "mention_relaxed_recall": 0.5,
        "mention_relaxed_f1": 0.6667,
        "mention_type_accuracy": 1.0,
        "mention_span_accuracy": 1.0,
        "proposition_strict_precision": 1.0,
        "proposition_strict_recall": 0.5,
        "proposition_strict_f1": 0.6667,
        "proposition_relaxed_precision": 1.0,
        "proposition_relaxed_recall": 0.5,
        "proposition_relaxed_f1": 0.6667,
        "hallucination_rate": 0.0,
        "quality_speed_ratio": 0.1667,
        "per_chunk_latency": 2.0,
    },
    "encoder-only": {
        "mention_strict_precision": 1.0,
        "mention_strict_recall": 1.0,
        "mention_strict_f1": 1.0,
        "mention_relaxed_precision": 1.0,
        "mention_relaxed_recall": 1.0,
        "mention_relaxed_f1": 1.0,
        "mention_type_accuracy": 1.0,
        "mention_span_accuracy": 1.0,
        "hallucination_rate": 0.0,
        "quality_speed_ratio": 1.0,
        "per_chunk_latency": 1.0,
    },
    "half-even": {
        "mention_strict_precision": 0.25,
        "mention_strict_recall": 0.25,
        "mention_strict_f1": 0.25,
        "mention_relaxed_precision": 0.25,
        "mention_relaxed_recall": 0.25,
        "mention_relaxed_f1": 0.25,
        "mention_type_accuracy": 1.0,
        "mention_span_accuracy": 0.0,
        "proposition_strict_precision": 0.0,
        "proposition_strict_recall": 0.0,
        "proposition_strict_f1": 0.0,
        "proposition_relaxed_precision": 0.0,
        "proposition_relaxed_recall": 0.0,
        "proposition_relaxed_f1": 0.0,
        "hallucination_rate": None,
        "quality_speed_ratio": 0.0312,
        "per_chunk_latency": 2.0,
    },
    "uncovered-type-leak": {
        "mention_strict_precision": 0.5,
        "mention_strict_recall": 0.3333,
        "mention_strict_f1": 0.4,
        "mention_relaxed_precision": 0.5,
        "mention_relaxed_recall": 0.3333,
        "mention_relaxed_f1": 0.4,
        "mention_type_accuracy": 1.0,
        "mention_span_accuracy": 1.0,
        "proposition_strict_precision": 0.0,
        "proposition_strict_recall": 0.0,
        "proposition_strict_f1": 0.0,
        "proposition_relaxed_precision": 0.0,
        "proposition_relaxed_recall": 0.0,
        "proposition_relaxed_f1": 0.0,
        "hallucination_rate": 0.0,
        "quality_speed_ratio": 0.2,
        "per_chunk_latency": 2.0,
    },
}

EXPECTED_DIVERGENCES: dict[tuple[str, str], str] = {
    ("uncovered-type-leak", "mention_type_accuracy"): (
        "Python 1.0 vs TypeScript 0.5. extraction_scoring.ts builds its `types` map from "
        "gold.mentions at line 56, OUTSIDE the per-model loop that scopes coverage at line 63, "
        "so its chunk scoping reaches precision/recall/F1 but not type accuracy. It therefore "
        "looks 'Bletchley Park' up in chunk c3 -- which this model never processed -- finds ORG, "
        "compares it to the predicted GPE and counts a miss. We scope the type map like every "
        "other gold-reading metric, so the prediction is not a text match at all and never "
        "enters the denominator. Scoring a model on chunks it never saw is the exact defect the "
        "scoping fix exists to remove; the TypeScript applies that fix to three metrics out of "
        "four. This divergence is intended and must not be 'fixed' by reintroducing the "
        "full-gold lookup in reports.score_model."
    ),
}
"""Differences from the TypeScript we have chosen, keyed by ``(model, score)``.

Entries here are reported by the diagnostic and do not fail it. Anything not
listed here does fail -- that is the drift signal the comparison is kept for.
Adding an entry is a deliberate act: it asserts that the Python is right and the
TypeScript is wrong, with the reason recorded as the value.
"""


@pytest.fixture(scope="session")
def python_scores(parity_report) -> dict[str, dict]:
    return {entry["name"]: entry["scores"] for entry in score_report(parity_report)}


# --- The gate: our own expectations ------------------------------------------


def test_every_fixture_model_is_scored(python_scores):
    assert tuple(python_scores) == MODELS


@pytest.mark.parametrize("model", MODELS)
def test_scores_match_our_own_expectations(model, python_scores):
    """Same keys, same values, including which keys are absent.

    Exact equality rather than a tolerance: both sides are already rounded to 4
    decimal places, and a tolerance wide enough to be safe would be wide enough
    to hide the half-to-even case the fixture exists to catch.
    """
    assert python_scores[model] == EXPECTED[model]


def test_half_to_even_is_preserved(python_scores):
    """0.25 / 8 == 0.03125 lands exactly on a 4-decimal halfway point.

    Python's ``round`` goes to even (0.0312); JavaScript's ``toFixed`` goes half
    up (0.0313). Round-half-to-even is the correct behaviour and this assertion
    is not a concession to the TypeScript -- it stands whether or not that port
    exists. The fixture carries a model engineered to hit the case (strict
    mention F1 of exactly 0.25 over a run of exactly 8 seconds) so a future
    change that reaches for ``Decimal``, ``f"{x:.4f}"`` or any half-up rounding
    fails loudly instead of drifting by one unit in the last place.
    """
    assert python_scores["half-even"]["mention_strict_f1"] == 0.25
    assert python_scores["half-even"]["quality_speed_ratio"] == 0.0312


def test_non_ascii_spans_are_measured_in_code_points(python_scores):
    """``café`` sits at code points 42:46 of its chunk but bytes 47:52.

    A byte-offset implementation scores that span as misaligned and reports a
    hallucination. Python strings are code points already; the TypeScript needs
    ``Array.from(text)`` to get here.
    """
    assert python_scores["full-coverage"]["mention_span_accuracy"] == 0.8
    assert python_scores["full-coverage"]["hallucination_rate"] == 0.2


def test_entity_only_model_reports_no_proposition_scores(python_scores):
    scores = python_scores["encoder-only"]
    assert not [key for key in scores if key.startswith("proposition_")]
    assert scores["mention_strict_f1"] == 1.0


def test_type_accuracy_is_scoped_like_every_other_gold_reading_metric(python_scores):
    """The behaviour change, asserted on the cross-language fixture.

    ``uncovered-type-leak`` covered only c1 and predicted ``Bletchley Park``,
    whose gold evidence is in c3. The full-gold lookup scored that 0.5 (the
    TypeScript still reports it; see EXPECTED_DIVERGENCES). Scoped, it is 1.0,
    because the only prediction judged is the one drawn from a chunk the model
    actually processed.
    """
    assert python_scores["uncovered-type-leak"]["mention_type_accuracy"] == 1.0


# --- The diagnostic: non-gating, opt-in --------------------------------------


def typescript_differences(
    python_scores: dict[str, dict],
    typescript_scores: dict[str, dict],
) -> list[tuple[str, str, object, object]]:
    """Every ``(model, key, python, typescript)`` where the two disagree.

    A key present on one side and absent on the other counts as a difference,
    reported with ``"<absent>"`` -- dropping or adding a whole metric is drift
    too, and comparing only shared keys would hide it.
    """
    out = []
    for model in python_scores:
        py, ts = python_scores[model], typescript_scores.get(model, {})
        for key in sorted(set(py) | set(ts)):
            left, right = py.get(key, "<absent>"), ts.get(key, "<absent>")
            if left != right:
                out.append((model, key, left, right))
    return out


@pytest.mark.skipif(
    not os.environ.get("CATALYST_BENCHMARK_TS_PARITY"),
    reason="set CATALYST_BENCHMARK_TS_PARITY=1 to run the TypeScript drift diagnostic",
)
def test_typescript_differences_are_all_expected(python_scores, typescript_scores):
    """Report every Python/TypeScript difference; fail only on unexpected ones.

    This is a **diagnostic, not a gate**. It is opt-in so it cannot block a
    correct fix in a default run, and the differences we chose are printed and
    passed over rather than failed on. What it still catches is the thing worth
    catching: a difference nobody decided on, which means one of the two
    implementations moved without the other.
    """
    differences = typescript_differences(python_scores, typescript_scores)
    expected = [d for d in differences if (d[0], d[1]) in EXPECTED_DIVERGENCES]
    unexpected = [d for d in differences if (d[0], d[1]) not in EXPECTED_DIVERGENCES]

    print(f"\nTypeScript comparison: {len(differences)} difference(s) over {len(python_scores)} models.")
    for model, key, py, ts in expected:
        print(f"  EXPECTED   {model}.{key}: python={py} typescript={ts}")
        print(f"             reason: {EXPECTED_DIVERGENCES[model, key]}")
    for model, key, py, ts in unexpected:
        print(f"  UNEXPECTED {model}.{key}: python={py} typescript={ts}")
    stale = sorted(set(EXPECTED_DIVERGENCES) - {(d[0], d[1]) for d in differences})
    for model, key in stale:
        print(f"  NO LONGER DIVERGENT {model}.{key} -- the TypeScript may have been fixed")

    assert not unexpected, (
        "Python and the TypeScript differ on scores nobody chose to diverge on. Either the "
        "Python is wrong, or the TypeScript moved, or this is a deliberate divergence that "
        "belongs in EXPECTED_DIVERGENCES with its reasoning:\n"
        + "\n".join(f"  {m}.{k}: python={p} typescript={t}" for m, k, p, t in unexpected)
    )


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
