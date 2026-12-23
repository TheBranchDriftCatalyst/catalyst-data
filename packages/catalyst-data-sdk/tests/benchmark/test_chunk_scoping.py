"""A partial run is scored on the chunks it covered, not on the whole gold.

The failure this guards against is silent: a model that completed 2 of 3 chunks
and is compared against the full gold reads as having *missed* every entity in
the chunk it never saw. The F1 that comes out is plausible, wrong, and lower --
an infrastructure failure wearing a bad model's face.

The second thing guarded here is the ``None``-versus-empty distinction. No
declared coverage means "scored on everything"; a declared coverage of nothing
means "covered nothing". They are opposite answers, and the natural-looking
``if not covered:`` collapses them -- which inverts the fix for exactly the
model that produced no output at all.
"""

from __future__ import annotations

import pytest
from catalyst_data_sdk.benchmark.reports import covered_chunk_ids, scope_gold, score_model
from catalyst_data_sdk.benchmark.scoring import score_mentions

GOLD = {
    "mentions": [
        {"text": "Ada", "canonical_type": "PERSON", "provenance": {"chunk_id": "c1"}},
        {"text": "London", "canonical_type": "GPE", "provenance": {"chunk_id": "c1"}},
        {"text": "Grace", "canonical_type": "PERSON", "provenance": {"chunk_id": "c2"}},
        {"text": "Alan", "canonical_type": "PERSON", "provenance": {"chunk_id": "c3"}},
    ],
    "assertions": [
        {
            "subject_text": "Ada",
            "predicate": "met",
            "object_text": "Charles",
            "provenance": {"chunk_id": "c1"},
        },
        {
            "subject_text": "Alan",
            "predicate": "joined",
            "object_text": "Bletchley",
            "provenance": {"chunk_id": "c3"},
        },
    ],
}

PREDICTED = [
    {"text": "Ada", "canonical_type": "PERSON", "provenance": {"chunk_id": "c1"}},
    {"text": "London", "canonical_type": "GPE", "provenance": {"chunk_id": "c1"}},
    {"text": "Grace", "canonical_type": "PERSON", "provenance": {"chunk_id": "c2"}},
]


def model(**overrides):
    base = {"name": "m", "stats": {"duration_s": 1, "chunk_count": 1}, "mentions": PREDICTED, "assertions": []}
    return {**base, **overrides}


# --- covered_chunk_ids: None vs empty ---------------------------------------


def test_absent_coverage_means_everything():
    assert covered_chunk_ids(model()) is None


def test_explicit_none_coverage_means_everything():
    assert covered_chunk_ids(model(chunk_ids=None)) is None


def test_empty_coverage_means_nothing():
    """Empty is a real answer, not a missing one."""
    covered = covered_chunk_ids(model(chunk_ids=[]))
    assert covered == frozenset()
    assert covered is not None


def test_camel_case_coverage_key_is_accepted():
    assert covered_chunk_ids(model(chunkIds=["c1"])) == {"c1"}


def test_conflicting_coverage_keys_raise():
    with pytest.raises(ValueError, match="Conflicting chunk coverage"):
        covered_chunk_ids(model(chunk_ids=["c1"], chunkIds=["c2"]))


# --- scope_gold --------------------------------------------------------------


def test_scope_none_returns_the_whole_gold():
    scoped = scope_gold(GOLD, None)
    assert len(scoped["mentions"]) == 4
    assert len(scoped["assertions"]) == 2


def test_scope_partial_keeps_only_covered_chunks():
    scoped = scope_gold(GOLD, frozenset({"c1", "c2"}))
    assert [m["text"] for m in scoped["mentions"]] == ["Ada", "London", "Grace"]
    assert [a["subject_text"] for a in scoped["assertions"]] == ["Ada"]


def test_scope_empty_keeps_nothing():
    scoped = scope_gold(GOLD, frozenset())
    assert scoped == {"mentions": [], "assertions": []}


def test_scope_full_set_is_the_same_as_none():
    assert scope_gold(GOLD, frozenset({"c1", "c2", "c3"})) == scope_gold(GOLD, None)


# --- end to end through score_model ------------------------------------------


def test_partial_run_is_not_punished_for_the_chunk_it_never_saw():
    """The whole point. Without scoping the recall is 0.75 and the F1 0.8571."""
    partial = score_model(model(chunk_ids=["c1", "c2"]), GOLD)
    assert partial["mention_strict_recall"] == 1.0
    assert partial["mention_strict_f1"] == 1.0

    unscoped = score_model(model(), GOLD)
    assert unscoped["mention_strict_recall"] == 0.75
    assert unscoped["mention_strict_f1"] == 0.8571
    assert partial["mention_strict_f1"] > unscoped["mention_strict_f1"]


def test_full_coverage_declared_explicitly_matches_no_declaration():
    assert score_model(model(chunk_ids=["c1", "c2", "c3"]), GOLD) == score_model(model(), GOLD)


def test_a_model_that_covered_nothing_scores_zero_recall_not_full_gold():
    """``frozenset()`` must not be read as "no coverage declared".

    With the gold emptied, there is nothing to recall and nothing to be right
    about: precision collapses too, because every prediction is now extra. A
    collapsed ``None``/empty would instead report the full-gold numbers and make
    a model that produced nothing look like one that produced three correct
    entities.
    """
    scores = score_model(model(chunk_ids=[]), GOLD)
    assert scores["mention_strict_recall"] == 0.0
    assert scores["mention_strict_precision"] == 0.0
    assert scores["mention_strict_f1"] == 0.0
    assert scores != score_model(model(), GOLD)


# --- type accuracy is scoped too (the TypeScript's remaining asymmetry) ------

# A model that covered c1 and c2 but still emitted "Alan" -- an entity whose
# gold evidence lives only in c3, the chunk it never processed -- and typed it
# wrongly. This is the exact shape that exposes the asymmetry: the prediction's
# text is findable in the full gold but not in the scoped gold.
LEAKED_TYPE_PREDICTION = [
    *PREDICTED,
    {"text": "Alan", "canonical_type": "GPE", "provenance": {"chunk_id": "c2"}},
]


def test_type_accuracy_is_scoped_to_covered_chunks():
    """A partial run's type accuracy no longer reads evidence it never saw.

    Before: 0.75. Type accuracy was computed against the FULL gold, so "Alan"
    was looked up in chunk c3 -- which this model never processed -- found to be
    PERSON there, compared against the predicted GPE, and counted as one wrong
    out of four. 3/4 == 0.75.

    After: 1.0. The gold is narrowed to {c1, c2} first, so "Alan" is not in the
    type map at all, is not a text match, and never enters the denominator. The
    three predictions drawn from chunks the model actually processed are all
    correctly typed. 3/3 == 1.0.

    The point is not that 1.0 is a nicer number. It is that 0.75 was an answer
    about chunk c3, reported for a model that never read chunk c3 -- the same
    "infrastructure failure reads as a bad model" defect already fixed for
    precision / recall / F1, which was left applied to three metrics out of
    four. ``extraction_scoring.ts`` still has it (``types`` is built at line 56,
    outside the loop that scopes at line 63); we deliberately differ. See
    ``test_scoring_parity.py``.
    """
    covering = model(chunk_ids=["c1", "c2"], mentions=LEAKED_TYPE_PREDICTION)

    # BEFORE: what the old full-gold override computed, reproduced directly.
    before = score_mentions(LEAKED_TYPE_PREDICTION, GOLD["mentions"])
    assert round(before["type_accuracy"], 4) == 0.75

    # AFTER: what score_model reports now.
    after = score_model(covering, GOLD)
    assert after["mention_type_accuracy"] == 1.0, (
        f"type accuracy must be scoped to covered chunks: "
        f"full-gold (old) == {round(before['type_accuracy'], 4)}, "
        f"scoped (new) == {after['mention_type_accuracy']}"
    )


def test_scoping_type_accuracy_can_lower_it_too():
    """Scoping is not a thumb on the scale -- it cuts the other way as well.

    Here the uncovered-chunk entity "Alan" was typed *correctly*, so the old
    full-gold lookup counted it as a free win: Ada right, London wrong, Grace
    right, Alan right == 3/4 == 0.75, with one quarter of that score earned on
    a chunk the model never opened. Scoped, Alan drops out of both numerator and
    denominator and the genuine London error stands alone: 2/3 == 0.6667.

    So the fix *lowers* this model's reported type accuracy. Correct is correct
    in both directions -- the old number was diluted by evidence that was not
    the model's to be credited for.
    """
    predictions = [
        PREDICTED[0],
        # London mistyped -- a real error inside a covered chunk.
        {"text": "London", "canonical_type": "ORG", "provenance": {"chunk_id": "c1"}},
        PREDICTED[2],
        # Correctly typed, but its gold evidence is in uncovered c3.
        {"text": "Alan", "canonical_type": "PERSON", "provenance": {"chunk_id": "c2"}},
    ]
    before = score_mentions(predictions, GOLD["mentions"])
    assert round(before["type_accuracy"], 4) == 0.75

    after = score_model(model(chunk_ids=["c1", "c2"], mentions=predictions), GOLD)
    assert after["mention_type_accuracy"] == 0.6667, (
        f"full-gold (old) == {round(before['type_accuracy'], 4)} credited an uncovered chunk; "
        f"scoped (new) == {after['mention_type_accuracy']}"
    )


def test_absent_coverage_still_scores_type_accuracy_on_everything():
    """The ``None``-versus-empty distinction holds for type accuracy as well.

    No declared coverage means scored on everything, so the full gold is the
    scoped gold and the uncovered-chunk entity is legitimately in scope.
    """
    unscoped = score_model(model(mentions=LEAKED_TYPE_PREDICTION), GOLD)
    assert unscoped["mention_type_accuracy"] == 0.75


def test_a_model_that_covered_nothing_has_no_type_accuracy_to_report():
    """Empty coverage empties the type map, so nothing is a text match."""
    scores = score_model(model(chunk_ids=[], mentions=LEAKED_TYPE_PREDICTION), GOLD)
    assert scores["mention_type_accuracy"] == 0.0


def test_scoping_narrows_propositions_too():
    predicted = [
        {
            "subject_text": "Ada",
            "predicate": "met",
            "object_text": "Charles",
            "provenance": {"chunk_id": "c1"},
        }
    ]
    scoped = score_model(model(chunk_ids=["c1"], assertions=predicted), GOLD)
    unscoped = score_model(model(assertions=predicted), GOLD)
    assert scoped["proposition_strict_recall"] == 1.0
    assert unscoped["proposition_strict_recall"] == 0.5


def _executable_source(module) -> str:
    """The module's source with every docstring stripped.

    Comments are already absent from the AST; docstrings are removed explicitly
    because these modules' own prose necessarily discusses coverage.
    """
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(module))
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = node.body
            first = body[0] if body else None
            if isinstance(first, ast.Expr) and isinstance(getattr(first.value, "value", None), str):
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(ast.fix_missing_locations(tree))


@pytest.mark.parametrize("module_name", ["fields", "scoring", "console", "provenance"])
def test_the_scorer_itself_stays_unaware_of_coverage(module_name):
    """Neither the scorer nor the modules it was split into may learn coverage.

    It is a pure function over (gold, prediction); scoping is this module's job.
    If a future change teaches the scorer about coverage, the fix becomes
    relocatable-away again -- which is how it was lost the first time.

    All four non-scoper modules are checked, not just ``scoring``. Asserting
    only against ``scoring.py`` would let the next change satisfy this test by
    putting coverage logic in ``fields.py`` (which already reads a *mention's
    own* ``provenance.chunk_id``, so it is the natural place to reach for), in
    ``console.py`` or in ``provenance.py`` -- and ``scoring`` re-exports from
    all three, so the scorer's own callers would pick it up and the guard would
    read green.
    """
    import importlib

    module = importlib.import_module(f"catalyst_data_sdk.benchmark.{module_name}")
    code = _executable_source(module)
    assert "chunk_ids" not in code
    assert "chunkIds" not in code
    assert "covered" not in code


def test_the_split_modules_are_all_covered_by_the_coverage_guard():
    """Every module in ``benchmark/`` is either guarded above or is the scoper.

    The guard is parametrized by hand, so a module added to the package would
    silently acquire an exemption. ``reports`` is the one module that is
    *supposed* to know about coverage -- it owns the scoping -- so it is the
    only permitted absence.
    """
    from pathlib import Path

    import catalyst_data_sdk.benchmark as pkg

    found = {path.stem for path in Path(pkg.__file__).parent.glob("*.py") if path.stem != "__init__"}
    assert found == {"fields", "scoring", "console", "reports", "provenance"}, found


def test_the_pre_split_import_path_still_resolves_every_name():
    """All 15 names the shim re-exports must stay importable from ``scoring``.

    ``catalyst-data/tests/shared/extraction_scoring.py`` imports them from
    ``catalyst_data_sdk.benchmark.scoring`` by name, and production code
    (``media_ingest.assets.training``) reaches through that shim. The split
    moved nine of these to ``fields`` and ``console``; ``scoring`` re-exports
    them. ``is`` rather than ``hasattr``: a re-export that became a copy would
    pass a name check and then diverge.
    """
    from catalyst_data_sdk.benchmark import console, fields, provenance, scoring

    for module in (fields, console, provenance):
        for name in module.__all__:
            assert getattr(scoring, name) is getattr(module, name), name

    defined_here = (
        "compute_model_scores",
        "score_mentions",
        "score_per_chunk",
        "score_propositions",
        "validate_ground_truth",
    )
    for name in defined_here:
        assert getattr(scoring, name).__module__ == "catalyst_data_sdk.benchmark.scoring", name

    # ``score_provenance`` is reached through ``scoring`` but is no longer
    # defined there: it is a unary audit of one extraction, with no ground truth
    # in its signature, so it does not belong among functions over
    # (gold, prediction). The shim's import must keep working regardless.
    assert provenance.__all__ == ["score_provenance"]
    assert scoring.score_provenance.__module__ == "catalyst_data_sdk.benchmark.provenance"

    exported = set(fields.__all__) | set(console.__all__) | set(provenance.__all__) | set(defined_here)
    assert len(exported) == 15, sorted(exported)
    assert score_mentions.__module__ == "catalyst_data_sdk.benchmark.scoring"
