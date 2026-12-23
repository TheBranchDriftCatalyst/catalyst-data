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


@pytest.mark.parametrize("module_name", ["fields", "scoring", "console"])
def test_the_scorer_itself_stays_unaware_of_coverage(module_name):
    """Neither the scorer nor the modules it was split into may learn coverage.

    It is a pure function over (gold, prediction); scoping is this module's job.
    If a future change teaches the scorer about coverage, the fix becomes
    relocatable-away again -- which is how it was lost the first time.

    All three modules of the split are checked, not just ``scoring``. Asserting
    only against ``scoring.py`` would let the next change satisfy this test by
    putting coverage logic in ``fields.py`` (which already reads a *mention's
    own* ``provenance.chunk_id``, so it is the natural place to reach for) or in
    ``console.py``, and ``scoring`` re-exports from both -- so the scorer's own
    callers would pick it up and the guard would read green.
    """
    import importlib

    module = importlib.import_module(f"catalyst_data_sdk.benchmark.{module_name}")
    code = _executable_source(module)
    assert "chunk_ids" not in code
    assert "chunkIds" not in code
    assert "covered" not in code


def test_the_split_modules_are_all_covered_by_the_coverage_guard():
    """Every module in ``benchmark/`` is either guarded above or is the scoper.

    The guard is parametrized by hand, so a fifth module added to the package
    would silently acquire an exemption. ``reports`` is the one module that is
    *supposed* to know about coverage -- it owns the scoping -- so it is the
    only permitted absence.
    """
    from pathlib import Path

    import catalyst_data_sdk.benchmark as pkg

    found = {path.stem for path in Path(pkg.__file__).parent.glob("*.py") if path.stem != "__init__"}
    assert found == {"fields", "scoring", "console", "reports"}, found


def test_the_pre_split_import_path_still_resolves_every_name():
    """All 15 names the shim re-exports must stay importable from ``scoring``.

    ``catalyst-data/tests/shared/extraction_scoring.py`` imports them from
    ``catalyst_data_sdk.benchmark.scoring`` by name, and production code
    (``media_ingest.assets.training``) reaches through that shim. The split
    moved nine of these to ``fields`` and ``console``; ``scoring`` re-exports
    them. ``is`` rather than ``hasattr``: a re-export that became a copy would
    pass a name check and then diverge.
    """
    from catalyst_data_sdk.benchmark import console, fields, scoring

    for name in fields.__all__:
        assert getattr(scoring, name) is getattr(fields, name), name
    for name in console.__all__:
        assert getattr(scoring, name) is getattr(console, name), name

    defined_here = (
        "compute_model_scores",
        "score_mentions",
        "score_per_chunk",
        "score_propositions",
        "score_provenance",
        "validate_ground_truth",
    )
    for name in defined_here:
        assert getattr(scoring, name).__module__ == "catalyst_data_sdk.benchmark.scoring", name

    assert len(set(fields.__all__) | set(console.__all__) | set(defined_here)) == 15
    assert score_mentions.__module__ == "catalyst_data_sdk.benchmark.scoring"
